import os
import re
from datetime import date, datetime, time, timedelta
from uuid import uuid4

import caldav
import httpx
import recurring_ical_events
from icalendar import Calendar, Event

from core.config import APP_TIMEZONE
from core.telemetry import log_event


def _window(days: int) -> tuple[datetime, datetime]:
    if not 1 <= days <= 31:
        raise ValueError("Диапазон просмотра — от 1 до 31 дня.")
    start = datetime.now(APP_TIMEZONE)
    return start, start + timedelta(days=days)


def _events_as_text(events: list, source: str) -> str:
    lines = []
    for event in events[:30]:
        start = event.decoded("dtstart", None)
        if isinstance(start, datetime):
            if start.tzinfo is None:
                start = start.replace(tzinfo=APP_TIMEZONE)
            label = start.astimezone(APP_TIMEZONE).isoformat(timespec="minutes")
        elif isinstance(start, date):
            label = start.isoformat()
        else:
            continue
        lines.append(f"- {label} | {event.get('summary', 'Событие без названия')}")
    return f"{source}\n" + ("\n".join(lines) or "В этом диапазоне событий нет.")


def _load_ics(content: bytes, start: datetime, end: datetime) -> list:
    events = recurring_ical_events.of(Calendar.from_ical(content)).between(start, end)
    def event_start(event):
        value = event.decoded("dtstart", start)
        if not isinstance(value, datetime):
            return datetime.combine(value, time.min, tzinfo=APP_TIMEZONE)
        return value if value.tzinfo is not None else value.replace(tzinfo=APP_TIMEZONE)
    return sorted(events, key=event_start)


def external_calendar(days: int = 7) -> str:
    url = os.getenv("EXTERNAL_ICS_URL", "").strip()
    if not url:
        return "Укажите EXTERNAL_ICS_URL для внешнего расписания."
    start, end = _window(days)
    try:
        with httpx.Client(timeout=12, follow_redirects=True) as client:
            with client.stream("GET", url) as response:
                response.raise_for_status()
                content = bytearray()
                for block in response.iter_bytes():
                    content.extend(block)
                    if len(content) > 2_000_000:
                        return "Внешний календарь превышает лимит в 2 МБ."
        return _events_as_text(_load_ics(bytes(content), start, end), "Внешнее расписание")
    except Exception as exc:
        log_event("calendar.external_error", error=type(exc).__name__)
        return "Не удалось прочитать внешний календарь. Проверьте конфигурацию и формат iCalendar."


def _calendar(client: caldav.DAVClient):
    candidates = client.principal().calendars()
    wanted = os.getenv("CALDAV_CALENDAR_NAME", "").strip()
    for candidate in candidates:
        if not wanted or candidate.name == wanted:
            return candidate
    raise LookupError("Календарь CalDAV не найден.")


def _caldav_client():
    url = os.getenv("CALDAV_URL", "").strip()
    if not url:
        return None
    return caldav.DAVClient(
        url=url, username=os.getenv("CALDAV_USERNAME") or None,
        password=os.getenv("CALDAV_PASSWORD") or None, timeout=15,
    )


def personal_calendar(days: int = 7) -> str:
    start, end = _window(days)
    client = None
    try:
        client = _caldav_client()
        if client is None:
            return "Укажите CALDAV_URL и учётные данные личного календаря."
        events = []
        for record in _calendar(client).search(start=start, end=end, event=True, expand=True)[:50]:
            events.extend(_load_ics(record.data.encode("utf-8"), start, end))
        return _events_as_text(events, "Личный календарь")
    except Exception as exc:
        log_event("calendar.personal_error", error=type(exc).__name__)
        return "Личный календарь недоступен. Проверьте настройки CalDAV."
    finally:
        if client is not None:
            client.close()


def add_personal_event(title: str, start: str, end: str) -> str:
    beginning, ending = (datetime.fromisoformat(value) for value in (start, end))
    beginning = beginning if beginning.tzinfo else beginning.replace(tzinfo=APP_TIMEZONE)
    ending = ending if ending.tzinfo else ending.replace(tzinfo=APP_TIMEZONE)
    if ending <= beginning or not title.strip() or len(title) > 250:
        raise ValueError("Нужно название события и окончание позже начала.")
    client = None
    try:
        client = _caldav_client()
        if client is None:
            return "Укажите CALDAV_URL для записи в личный календарь."
        calendar = Calendar()
        calendar.add("prodid", "-//Ogryzok//Personal assistant//RU")
        calendar.add("version", "2.0")
        event = Event()
        event.add("uid", f"{uuid4()}@ogryzok")
        event.add("dtstamp", datetime.now(APP_TIMEZONE))
        event.add("summary", title)
        event.add("dtstart", beginning)
        event.add("dtend", ending)
        calendar.add_component(event)
        _calendar(client).save_event(calendar.to_ical().decode("utf-8"))
        return f"Событие добавлено в личный календарь: {title} ({beginning.isoformat(timespec='minutes')})."
    except Exception as exc:
        log_event("calendar.write_error", error=type(exc).__name__)
        return "Не удалось подтвердить запись в CalDAV. Проверьте календарь перед повтором."
    finally:
        if client is not None:
            client.close()


def github_issues(repository: str, state: str = "open") -> str:
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9-]{0,38}/[a-zA-Z0-9_.-]{1,100}", repository):
        raise ValueError("Укажите репозиторий в формате owner/repo.")
    if state not in {"open", "closed", "all"}:
        raise ValueError("Поддерживаются состояния open, closed и all.")
    headers = {"Accept": "application/vnd.github+json", "User-Agent": "Ogryzok"}
    token = os.getenv("GITHUB_TOKEN", "").strip()
    if token:
        headers["Authorization"] = f"Bearer {token}"
    try:
        with httpx.Client(timeout=12) as client:
            response = client.get(
                f"https://api.github.com/repos/{repository}/issues",
                params={"state": state, "per_page": 25},
                headers=headers,
            )
            response.raise_for_status()
        issues = [item for item in response.json() if "pull_request" not in item][:10]
    except (httpx.HTTPError, ValueError) as exc:
        log_event("github.read_error", error=type(exc).__name__)
        return "GitHub недоступен. Проверьте имя репозитория и доступ к нему."
    return "\n".join(f"- #{i['number']} [{i['state']}] {i['title']} — {i['html_url']}" for i in issues) or "Задачи не найдены."


def _ebay(query: str, client: httpx.Client) -> list[str]:
    bearer = os.getenv("EBAY_ACCESS_TOKEN", "").strip()
    if not bearer:
        app_id = os.getenv("EBAY_CLIENT_ID", "").strip()
        app_secret = os.getenv("EBAY_CLIENT_SECRET", "").strip()
        if not app_id or not app_secret:
            raise LookupError("Нужны учётные данные eBay.")
        token = client.post("https://api.ebay.com/identity/v1/oauth2/token", auth=(app_id, app_secret),
                            data={"grant_type": "client_credentials", "scope": "https://api.ebay.com/oauth/api_scope"})
        token.raise_for_status()
        bearer = token.json()["access_token"]
    response = client.get("https://api.ebay.com/buy/browse/v1/item_summary/search", params={"q": query, "limit": 5},
                          headers={"Authorization": f"Bearer {bearer}", "X-EBAY-C-MARKETPLACE-ID": "EBAY_US"})
    response.raise_for_status()
    rows = response.json().get("itemSummaries", [])
    return [
        f"- {item.get('title')} | {item.get('price', {}).get('value', '—')} {item.get('price', {}).get('currency', '')} | "
        f"{item.get('condition', 'состояние не указано')} | {item.get('itemWebUrl', '')}"
        for item in rows
    ]


def _etsy(query: str, client: httpx.Client) -> list[str]:
    key = os.getenv("ETSY_API_KEY", "").strip()
    if not key:
        raise LookupError("Нужен ключ Etsy.")
    response = client.get("https://openapi.etsy.com/v3/application/listings/active",
                          params={"keywords": query, "limit": 5}, headers={"x-api-key": key})
    response.raise_for_status()
    rows = response.json().get("results", [])
    result = []
    for item in rows:
        price = item.get("price") or {}
        amount = price.get("amount")
        divisor = price.get("divisor") or 100
        label = f"{amount / divisor:g} {price.get('currency_code', '')}" if isinstance(amount, (int, float)) else "цена не указана"
        result.append(f"- {item.get('title')} | {label} | активное объявление | {item.get('url', '')}")
    return result


def search_marketplaces(query: str) -> str:
    if not query.strip() or len(query) > 200:
        raise ValueError("Укажите название товара длиной до 200 символов.")
    result = []
    with httpx.Client(timeout=12) as client:
        for market, search in (("eBay", _ebay), ("Etsy", _etsy)):
            try:
                items = search(query, client)
                detail = "\n".join(items) or "Совпадений нет."
            except LookupError as exc:
                detail = str(exc)
            except (httpx.HTTPError, ValueError, KeyError) as exc:
                log_event("marketplace.read_error", provider=market, error=type(exc).__name__)
                detail = "Площадка временно недоступна."
            result.append(f"{market}\n{detail}")
    return "\n\n".join(result)


def smart_home(entity_id: str, action: str = "status") -> str:
    allowed = {item.strip() for item in os.getenv("HA_ALLOWED_ENTITIES", "").split(",") if item.strip()}
    if not re.fullmatch(r"(light|switch)\.[a-z_0-9]+", entity_id) or entity_id not in allowed:
        return "Устройство отсутствует в списке разрешённых устройств Home Assistant."
    if action not in {"status", "on", "off"}:
        raise ValueError("Допустимые команды: status, on, off.")
    base = os.getenv("HA_URL", "").strip().rstrip("/")
    token = os.getenv("HA_TOKEN", "").strip()
    if not base or not token:
        return "Укажите HA_URL и HA_TOKEN."
    try:
        with httpx.Client(timeout=10, headers={"Authorization": f"Bearer {token}"}) as client:
            if action != "status":
                domain = entity_id.split(".", 1)[0]
                response = client.post(f"{base}/api/services/{domain}/turn_{action}", json={"entity_id": entity_id})
                response.raise_for_status()
            response = client.get(f"{base}/api/states/{entity_id}")
            response.raise_for_status()
        return f"{entity_id}: {response.json().get('state', 'неизвестно')}"
    except (httpx.HTTPError, ValueError) as exc:
        log_event("home_assistant.error", error=type(exc).__name__)
        return "Не удалось подтвердить состояние устройства Home Assistant."
