import json
import os
import selectors
import signal
import subprocess
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

MAX_BODY = 20_000
MAX_OUTPUT = 8000
TIMEOUT = 25
SLOTS = threading.BoundedSemaphore(2)
COMMANDS = {"bash": ["bash", "-c"], "pwsh": ["pwsh", "-NoProfile", "-NonInteractive", "-Command"]}


def run(command: str, shell: str) -> str:
    args = [*COMMANDS[shell], command]
    deadline = time.monotonic() + TIMEOUT
    captured = bytearray()
    timed_out = False
    with subprocess.Popen(
        args, cwd="/workspace", stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT, start_new_session=True,
    ) as process, selectors.DefaultSelector() as selector:
        assert process.stdout is not None
        selector.register(process.stdout, selectors.EVENT_READ)
        try:
            while True:
                remaining = deadline - time.monotonic()
                if remaining <= 0 or not selector.select(remaining):
                    timed_out = True
                    break
                block = os.read(process.stdout.fileno(), 65536)
                if not block:
                    process.wait(timeout=max(0, deadline - time.monotonic()))
                    break
                captured.extend(block[:MAX_OUTPUT + 1 - len(captured)])
        except subprocess.TimeoutExpired:
            timed_out = True
        finally:
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
    text = captured[:MAX_OUTPUT].decode("utf-8", errors="replace")
    if len(captured) > MAX_OUTPUT:
        text += "\n… вывод усечён"
    status = "Превышен таймаут песочницы" if timed_out else f"exit_code: {process.returncode}"
    return f"{status}\n{text}".strip()


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *_: object) -> None:
        pass

    def send_json(self, status: int, data: dict) -> None:
        content = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(content)))
        self.end_headers()
        self.wfile.write(content)

    def do_GET(self) -> None:
        self.send_json(200 if self.path == "/health" else 404, {"ok": self.path == "/health"})

    def do_POST(self) -> None:
        if self.path != "/run":
            self.send_json(404, {"error": "Unknown route"})
            return
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size <= MAX_BODY:
                raise ValueError
            request = json.loads(self.rfile.read(size))
            shell, command = request["shell"], request["command"]
            if shell not in COMMANDS or not isinstance(command, str) or not command or "\x00" in command:
                raise ValueError
        except (ValueError, KeyError, TypeError):
            self.send_json(400, {"error": "Invalid shell or command"})
            return
        if not SLOTS.acquire(blocking=False):
            self.send_json(429, {"error": "Sandbox busy"})
            return
        try:
            self.send_json(200, {"output": run(command, shell)})
        except OSError:
            self.send_json(500, {"error": "Shell could not start"})
        finally:
            SLOTS.release()


if __name__ == "__main__":
    with ThreadingHTTPServer(("0.0.0.0", 8765), Handler) as server:
        server.serve_forever()
