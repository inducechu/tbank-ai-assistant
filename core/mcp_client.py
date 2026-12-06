import json
import os
import queue
import shutil
import subprocess
import threading
import time
from pathlib import Path
from typing import Any

BASE_DIR = Path(__file__).resolve().parent.parent
DEFAULT_CONFIG_PATH = BASE_DIR / "mcp_servers.json"


def resolve_workspace_path(command: str, raw_path: str = "workspace") -> str:
    p = Path(raw_path)
    if not p.is_absolute():
        p = (BASE_DIR / p).resolve()

    is_win_runner = command.lower().endswith(("cmd.exe", "powershell.exe", "pwsh.exe", ".cmd", ".bat"))
    if is_win_runner and str(p).startswith("/mnt/") and shutil.which("wslpath"):
        win_path = subprocess.check_output(["wslpath", "-w", str(p)], text=True).strip()
        return win_path

    return str(p)


class StdioMCPClient:
    """Минимальный клиент Model Context Protocol (JSON-RPC 2.0 по stdio)."""

    def __init__(self, name: str, command: str, args: list[str], env: dict[str, str] | None = None) -> None:
        self.name = name
        self.command = command
        self.args = args
        inherited = {
            "PATH", "HOME", "USERPROFILE", "APPDATA", "LOCALAPPDATA", "SYSTEMROOT", "COMSPEC",
            "PATHEXT", "TMP", "TEMP", "TMPDIR", "LANG", "LC_ALL", "HTTPS_PROXY", "HTTP_PROXY",
            "NO_PROXY", "NODE_EXTRA_CA_CERTS", "NPM_CONFIG_CACHE", "NPM_CONFIG_OFFLINE",
        }
        merged_env = {key: value for key, value in os.environ.items() if key.upper() in inherited}
        if env:
            merged_env.update(env)

        self._proc = subprocess.Popen(
            [command, *args],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            encoding="utf-8",
            bufsize=1,
            env=merged_env,
        )
        self._lock = threading.Lock()
        self._req_id = 0
        self._responses: queue.Queue[str | None] = queue.Queue()
        threading.Thread(target=self._read_stdout, daemon=True).start()
        self.tools: list[dict[str, Any]] = []
        try:
            self._initialize()
        except Exception:
            self.close()
            raise

    def _read_stdout(self) -> None:
        try:
            assert self._proc.stdout is not None
            for line in self._proc.stdout:
                self._responses.put(line)
        finally:
            self._responses.put(None)

    def _next_id(self) -> int:
        self._req_id += 1
        return self._req_id

    def _send(self, payload: dict[str, Any], expect_response: bool = True) -> dict[str, Any] | None:
        if self._proc.stdin is None or self._proc.stdout is None:
            raise RuntimeError(f"MCP-сервер '{self.name}' не имеет открытых потоков stdio.")

        raw = json.dumps(payload, ensure_ascii=False) + "\n"
        with self._lock:
            if self._proc.poll() is not None:
                raise RuntimeError(f"MCP-сервер '{self.name}' завершился (code={self._proc.returncode}).")

            self._proc.stdin.write(raw)
            self._proc.stdin.flush()

            if not expect_response:
                return None

            deadline = time.monotonic() + 15
            while True:
                try:
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        raise queue.Empty
                    line = self._responses.get(timeout=remaining)
                except queue.Empty as exc:
                    self.close()
                    raise TimeoutError(f"MCP-сервер '{self.name}' не ответил за 15 секунд.") from exc
                if not line:
                    raise RuntimeError(f"Пустой ответ от MCP-сервера '{self.name}'.")
                line = line.strip()
                if not line:
                    continue
                try:
                    msg = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if msg.get("id") == payload.get("id"):
                    if "error" in msg:
                        raise RuntimeError(f"Ошибка MCP ({self.name}): {msg['error']}")
                    return msg.get("result", {})

    def _initialize(self) -> None:
        self._send(
            {
                "jsonrpc": "2.0",
                "id": self._next_id(),
                "method": "initialize",
                "params": {
                    "protocolVersion": "2024-11-05",
                    "capabilities": {},
                    "clientInfo": {"name": "ogryzok-mcp-client", "version": "0.1.0"},
                },
            }
        )
        self._send(
            {
                "jsonrpc": "2.0",
                "method": "notifications/initialized",
            },
            expect_response=False,
        )
        result = self._send(
            {
                "jsonrpc": "2.0",
                "id": self._next_id(),
                "method": "tools/list",
                "params": {},
            }
        )
        self.tools = (result or {}).get("tools", [])

    def to_openai_tools(self) -> list[dict[str, Any]]:
        converted: list[dict[str, Any]] = []
        for t in self.tools:
            tool_name = f"mcp_{self.name}__{t['name']}"
            schema = t.get("inputSchema") or {"type": "object", "properties": {}}
            converted.append(
                {
                    "type": "function",
                    "function": {
                        "name": tool_name,
                        "description": f"[MCP:{self.name}] {t.get('description', '')}".strip(),
                        "parameters": schema,
                    },
                }
            )
        return converted

    def call_tool(self, mcp_tool_name: str, arguments: dict[str, Any]) -> str:
        res = self._send(
            {
                "jsonrpc": "2.0",
                "id": self._next_id(),
                "method": "tools/call",
                "params": {"name": mcp_tool_name, "arguments": arguments},
            }
        ) or {}
        content_blocks = res.get("content", [])
        parts: list[str] = []
        for block in content_blocks:
            if isinstance(block, dict):
                if block.get("type") == "text":
                    parts.append(block.get("text", ""))
                else:
                    parts.append(json.dumps(block, ensure_ascii=False))
            else:
                parts.append(str(block))
        return "\n".join(parts).strip() or "(пустой ответ MCP)"

    def close(self) -> None:
        if self._proc.stdin is not None and not self._proc.stdin.closed:
            try:
                self._proc.stdin.close()
            except BrokenPipeError:
                pass
        if self._proc.poll() is None:
            try:
                self._proc.wait(timeout=1)
            except subprocess.TimeoutExpired:
                self._proc.terminate()
                try:
                    self._proc.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    self._proc.kill()
                    self._proc.wait()


class MCPManager:
    """Управляет несколькими MCP-серверами из конфига."""

    def __init__(self, config_path: Path = DEFAULT_CONFIG_PATH) -> None:
        self.clients: dict[str, StdioMCPClient] = {}
        if not config_path.exists():
            return
        data = json.loads(config_path.read_text(encoding="utf-8"))
        servers = data.get("mcpServers", data.get("servers")) or {}
        for name, cfg in servers.items():
            try:
                ws_resolved = resolve_workspace_path(cfg["command"], "workspace")
                raw_args = cfg.get("args", [])
                resolved_args = [
                    ws_resolved if arg in ("${WORKSPACE_DIR}", "WORKSPACE_DIR") else arg
                    for arg in raw_args
                ]
                client = StdioMCPClient(
                    name=name,
                    command=shutil.which(cfg["command"]) or cfg["command"],
                    args=resolved_args,
                    env=cfg.get("env"),
                )
                self.clients[name] = client
                print(f"[MCP] Подключён сервер '{name}' ({len(client.tools)} инструментов)")
            except Exception as exc:
                print(f"[MCP WARN] Не удалось запустить сервер '{name}': {exc}")

    def get_openai_tools(self) -> list[dict[str, Any]]:
        tools: list[dict[str, Any]] = []
        for client in self.clients.values():
            tools.extend(client.to_openai_tools())
        return tools

    def is_mcp_tool(self, tool_name: str) -> bool:
        return tool_name.startswith("mcp_") and "__" in tool_name

    def call_tool(self, full_tool_name: str, arguments: dict[str, Any]) -> str:
        without_prefix = full_tool_name[4:]
        server_name, mcp_tool_name = without_prefix.split("__", 1)
        client = self.clients.get(server_name)
        if not client:
            return f"Ошибка: MCP-сервер '{server_name}' не подключён."
        return client.call_tool(mcp_tool_name, arguments)

    def close_all(self) -> None:
        for client in self.clients.values():
            client.close()


if __name__ == "__main__":
    mgr = MCPManager()
    try:
        print("Инструменты:", [t["function"]["name"] for t in mgr.get_openai_tools()])
        if "fs" in mgr.clients:
            ws_arg = resolve_workspace_path(mgr.clients["fs"].command, "workspace")
            print(mgr.call_tool("mcp_fs__list_directory", {"path": ws_arg}))
    finally:
        mgr.close_all()
