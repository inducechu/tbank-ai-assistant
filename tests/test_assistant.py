import asyncio
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import httpx
from icalendar import Calendar, Event

from core import agent, compaction, integrations, tools
from core.telemetry import gateway_headers, tracer
from interfaces import tg_bot
from memory import store
from skills.calendars import tool as local_calendar
from skills.reminders import tool as reminders

ROOT = Path(__file__).resolve().parents[1]
real_client = httpx.Client


class FilesAndContextTest(unittest.TestCase):
    def test_nested_rules_and_tree(self):
        with tempfile.TemporaryDirectory() as path:
            workspace = Path(path)
            (workspace / "AGENTS.md").write_text("ROOT", encoding="utf-8")
            (workspace / "nested").mkdir()
            (workspace / "nested" / "AGENTS.md").write_text("CHILD", encoding="utf-8")
            with patch.object(tools, "WORKSPACE_DIR", workspace):
                tools.write_file("nested/test.txt", "foo")
                tools.edit_file("nested/test.txt", "foo", "bar")
                text = tools.read_file("nested/test.txt")
                self.assertIn("bar", text)
                self.assertLess(text.index("ROOT"), text.index("CHILD"))
                self.assertIn("test.txt", tools.list_directory())
                self.assertNotIn("test.txt", tools.list_directory(max_depth=1))
        self.assertIn("java-study", tools.get_skills_index())
        self.assertIn("platform", tools.read_skill_resource("env-check", "scripts/info.py"))

    def test_compaction_preserves_current_tool_batch(self):
        calls = [
            {"role": "assistant", "tool_calls": [{"id": "test", "function": {"name": "read_file"}}]},
            {"role": "tool", "tool_call_id": "test", "content": "значимый результат"},
        ]
        messages = [{"role": "system", "content": "Вводные"}]
        messages.extend({"role": "user", "content": "Старый запрос " * 100} for _ in range(7))
        messages.extend([{"role": "user", "content": "Текущий запрос"}, *calls])
        def summarize(request):
            self.assertEqual(request.url.path, "/v1/chat/completions")
            return httpx.Response(200, json={"choices": [{"message": {"content": "Краткая сводка"}}]})
        client = lambda **kwargs: real_client(transport=httpx.MockTransport(summarize), **kwargs)
        with patch.object(compaction, "MAX_CONTEXT_TOKENS", 2500), patch.object(compaction.httpx, "Client", client):
            result, summary, retained = compaction.compact_if_needed(messages)
            self.assertEqual(summary, "Краткая сводка")
            self.assertEqual(result[-2:], calls)
            self.assertEqual(retained[0]["content"], "Текущий запрос")
            with self.assertRaises(compaction.ContextLimitError):
                compaction.compact_if_needed([messages[0], {"role": "user", "content": "z" * 10000}])

    def test_gateway_propagates_trace_id(self):
        with tracer.start_as_current_span("test.turn") as span:
            trace_id = f"{span.get_span_context().trace_id:032x}"
            self.assertIn(trace_id, gateway_headers()["traceparent"])

    def test_gateway_memory_and_fts_fallback(self):
        requests = []
        def mock(request):
            payload = json.loads(request.content)
            requests.append((request.url.path, payload["model"]))
            if payload["input"] == "JVM":
                return httpx.Response(503)
            return httpx.Response(200, json={"data": [{"embedding": [1.0, 0.0]}]})
        client = lambda **kwargs: real_client(transport=httpx.MockTransport(mock), **kwargs)
        with tempfile.TemporaryDirectory() as folder, patch.object(store, "DB_PATH", Path(folder) / "db"):
            with patch.object(store, "EMBED_MODEL", "test-embed"), patch.object(store.httpx, "Client", client):
                store.init_db()
                store.remember_fact("owner", "JVM использует сборку мусора")
                self.assertIn("сборку мусора", store.recall_facts("owner", "виртуальная машина"))
                self.assertIn("сборку мусора", store.recall_facts("owner", "JVM"))
        self.assertEqual(requests, [("/v1/embeddings", "test-embed")] * 3)

    def test_shell_uses_the_sandbox_service(self):
        def mock(request):
            self.assertEqual(str(request.url), "http://sandbox.test/run")
            self.assertEqual(json.loads(request.content), {"shell": "pwsh", "command": "Write-Output OK"})
            return httpx.Response(200, json={"output": "exit_code: 0\nOK"})
        client = lambda **kwargs: real_client(transport=httpx.MockTransport(mock), **kwargs)
        with patch.object(tools, "SANDBOX_URL", "http://sandbox.test"), patch.object(tools.httpx, "Client", client):
            self.assertIn("OK", tools.run_shell("Write-Output OK", "pwsh"))


class SchedulingTest(unittest.TestCase):
    def test_retry_claim_and_delivery(self):
        now = datetime.now(timezone.utc)
        with tempfile.TemporaryDirectory() as path, patch.object(reminders, "DB_PATH", Path(path) / "db"):
            reminder_id = reminders.add_reminder("Синтетическое напоминание", now - timedelta(seconds=1))
            barrier = threading.Barrier(2)
            def claim():
                barrier.wait(timeout=3)
                return reminders.claim_due(now)
            with ThreadPoolExecutor(max_workers=2) as pool:
                results = [f.result(timeout=5) for f in [pool.submit(claim), pool.submit(claim)]]
            ((_, _, due, attempts, repeat, token),) = [row for row in results if row is not None]
            reminders.finish(reminder_id, token, False, now, due, attempts, repeat)
            self.assertIsNone(reminders.claim_due(now + timedelta(seconds=1)))
            retry = now + timedelta(seconds=16)
            _, _, due, attempts, repeat, token = reminders.claim_due(retry)
            self.assertEqual(attempts, 1)
            reminders.finish(reminder_id, token, True, retry, due, attempts, repeat)
            self.assertIsNone(reminders.claim_due(retry))

    def test_legacy_reminder_and_repeat(self):
        now = datetime.now(timezone.utc)
        with tempfile.TemporaryDirectory() as path, patch.object(reminders, "DB_PATH", Path(path) / "db"):
            with sqlite3.connect(reminders.DB_PATH) as conn:
                conn.execute("""CREATE TABLE reminders (id INTEGER PRIMARY KEY, user_id TEXT DEFAULT 'owner',
                    text TEXT, due_at TEXT, delivered INTEGER DEFAULT 0, created_at TEXT)""")
                conn.execute("INSERT INTO reminders(text, due_at) VALUES (?,?)", ("legacy", "2020-01-01T10:00"))
            migrated = reminders.claim_due(now)
            self.assertEqual(migrated[1], "legacy")
            reminders.finish(migrated[0], migrated[-1], True, now, migrated[2], 0, None)
            reminder_id = reminders.add_reminder("Повтор", now - timedelta(minutes=5), repeat_minutes=1)
            _, _, due, attempts, repeat, token = reminders.claim_due(now)
            reminders.finish(reminder_id, token, True, now, due, attempts, repeat)
            self.assertIsNone(reminders.claim_due(now))
            self.assertEqual(reminders.claim_due(now + timedelta(minutes=1))[0], reminder_id)

    def test_local_calendar_handles_mixed_dates(self):
        with tempfile.TemporaryDirectory() as path, patch.object(local_calendar, "DB_PATH", Path(path) / "db"):
            local_calendar.add_event("work", "Встреча", "2027-01-01T10:00", "2027-01-01T11:00")
            app_start = datetime(2027, 1, 1, 10, 30, tzinfo=local_calendar.APP_TIMEZONE).astimezone(timezone.utc)
            local_calendar.add_event("study", "Занятие", app_start.isoformat(), (app_start + timedelta(hours=1)).isoformat())
            self.assertIn("Встреча", local_calendar.list_events("work"))
            self.assertIn("Конфликт", local_calendar.conflicts())

    def test_queue_serializes_across_processes(self):
        code = """
import os, time
from core import queue
def job(prompt, user_id):
    with open(os.environ['TEST_EVENTS'], 'a', encoding='utf-8') as file:
        file.write(f'start {prompt}\\n')
    time.sleep(0.5)
    with open(os.environ['TEST_EVENTS'], 'a', encoding='utf-8') as file:
        file.write(f'end {prompt}\\n')
    return prompt
queue.run_agent = job
print(queue.submit_task_sync(os.environ['TEST_TASK']))
"""
        with tempfile.TemporaryDirectory() as folder:
            log = Path(folder) / "events"
            env = {**os.environ, "DB_PATH": str(Path(folder) / "db"), "TEST_EVENTS": str(log)}
            first = subprocess.Popen([sys.executable, "-c", code], cwd=ROOT, env={**env, "TEST_TASK": "first"}, stdout=subprocess.PIPE)
            try:
                for _ in range(100):
                    if log.exists():
                        break
                    time.sleep(0.05)
                self.assertTrue(log.exists())
                second = subprocess.run([sys.executable, "-c", code], cwd=ROOT, env={**env, "TEST_TASK": "second"},
                                        capture_output=True, timeout=20, check=True)
                self.assertIn(b"second", second.stdout)
                self.assertIn(b"first", first.communicate(timeout=10)[0])
            finally:
                if first.poll() is None:
                    first.kill()
                    first.communicate()
            self.assertEqual(log.read_text().splitlines(), ["start first", "end first", "start second", "end second"])


class IntegrationsTest(unittest.TestCase):
    def test_marketplaces_issues_ics_and_home(self):
        calendar = Calendar()
        calendar.add("version", "2.0")
        calendar.add("prodid", "-//Test//EN")
        event = Event()
        event.add("summary", "Учебное событие")
        event.add("uid", "fixture")
        event.add("dtstart", datetime.now(timezone.utc) + timedelta(days=1))
        event.add("duration", timedelta(hours=1))
        calendar.add_component(event)
        visits = []
        def mock(request):
            visits.append((request.method, request.url.host, request.url.path))
            if request.url.host == "schedule.test":
                return httpx.Response(200, content=calendar.to_ical())
            if request.url.host == "api.github.com":
                return httpx.Response(200, json=[
                    {"number": 1, "state": "open", "title": "Issue", "html_url": "https://github.com/x/y/issues/1"},
                    {"number": 2, "pull_request": {}, "title": "PR"},
                ])
            if request.url.host == "api.ebay.com":
                return httpx.Response(200, json={"itemSummaries": [
                    {"title": "eBay вещь", "price": {"value": "3", "currency": "USD"}, "itemWebUrl": "https://example.test/ebay"},
                ]})
            if request.url.host == "openapi.etsy.com":
                return httpx.Response(200, json={"results": [
                    {"title": "Etsy вещь", "price": {"amount": 425, "divisor": 100, "currency_code": "EUR"}, "url": "https://example.test/etsy"},
                ]})
            return httpx.Response(200, json={"state": "on"})
        env = {"EXTERNAL_ICS_URL": "https://schedule.test/feed", "EBAY_ACCESS_TOKEN": "fixture",
               "ETSY_API_KEY": "fixture", "HA_URL": "https://home.test", "HA_TOKEN": "fixture", "HA_ALLOWED_ENTITIES": "light.desk"}
        client = lambda **kwargs: real_client(transport=httpx.MockTransport(mock), **kwargs)
        with patch.dict(os.environ, env), patch.object(integrations.httpx, "Client", client):
            products = integrations.search_marketplaces("лампа")
            self.assertIn("eBay вещь | 3 USD", products)
            self.assertIn("Etsy вещь | 4.25 EUR", products)
            self.assertIn("Учебное событие", integrations.external_calendar())
            self.assertIn("#1", integrations.github_issues("python/cpython"))
            self.assertIn("on", integrations.smart_home("light.desk", "on"))
            before = len(visits)
            self.assertIn("отсутствует", integrations.smart_home("light.other", "on"))
            self.assertEqual(len(visits), before)
        self.assertIn(("POST", "home.test", "/api/services/light/turn_on"), visits)

    def test_telegram_requires_owner_and_private_chat(self):
        def message(sender, chat_id, chat_type="private"):
            return SimpleNamespace(
                text="тест",
                from_user=SimpleNamespace(id=sender),
                chat=SimpleNamespace(id=chat_id, type=chat_type),
                bot=SimpleNamespace(send_chat_action=AsyncMock()),
                answer=AsyncMock(),
            )
        async def run():
            with patch.object(tg_bot, "submit_task", AsyncMock(return_value="OK")) as submit:
                with patch.dict(os.environ, {"ALLOWED_TG_ID": ""}):
                    await tg_bot.handle_message(message(12, 12))
                with patch.dict(os.environ, {"ALLOWED_TG_ID": "12"}):
                    await tg_bot.handle_message(message(13, 13))
                    await tg_bot.handle_message(message(12, -123, "group"))
                    submit.assert_not_awaited()
                    owner = message(12, 12)
                    await tg_bot.handle_message(owner)
                    submit.assert_awaited_once_with("тест", user_id="owner")
                    owner.answer.assert_awaited_once_with("OK")
        asyncio.run(run())

    def test_expected_native_tools(self):
        actual = {value["function"]["name"] for value in agent.TOOLS_SCHEMA}
        expected = {"run_shell", "skill_web_search", "skill_add_reminder", "personal_calendar", "external_calendar",
                    "github_issues", "search_marketplaces", "smart_home_status"}
        self.assertTrue(expected.issubset(actual))


if __name__ == "__main__":
    unittest.main()
