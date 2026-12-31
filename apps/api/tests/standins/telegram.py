"""A stand-in for the Telegram Bot API methods the launch uses (D-111, D-150):
getMe, setWebhook, getWebhookInfo, setChatMenuButton (D-202) and, for the chats of `chats` and the channels of
`channels` (each with whether the bot may post), getChat, getChatMember and
sendChatAction, for one bot whose token it knows. Any
other token is refused as Telegram does (401 Unauthorized). Standard library
only, so the rehearsal runs it inside the API image:

    python telegram.py --listen 0.0.0.0:8081 --token-file /run/token --username markx_test_bot

NEVER for a real server.
"""

from __future__ import annotations

import argparse
import json
import re
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any


class TelegramStandIn:
    def __init__(self, token: str, username: str = "markx_test_bot") -> None:
        self.token = token
        self.username = username
        # D-202: whether the bot has its main Mini App, and the button beside its chat.
        self.has_main_web_app = False
        self.menu_button: dict[str, Any] | None = None
        self.webhook: dict[str, Any] = {}
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.last_error_message: str | None = None
        self.chats: set[str] = set()
        self.channels: dict[str, bool] = {}
        self._server: ThreadingHTTPServer | None = None
        self.base_url = ""

    def start(self, host: str = "127.0.0.1", port: int = 0) -> str:
        standin = self

        class Handler(_Handler):
            state = standin

        self._server = ThreadingHTTPServer((host, port), Handler)
        self._server.daemon_threads = True
        self.base_url = f"http://{host}:{self._server.server_address[1]}"
        threading.Thread(target=self._server.serve_forever, daemon=True).start()
        return self.base_url

    def stop(self) -> None:
        if self._server is not None:
            self._server.shutdown()
            self._server.server_close()

    def answer(self, token: str, method: str, params: dict[str, Any]) -> tuple[int, dict[str, Any]]:
        self.calls.append((method, params))
        if token != self.token:
            return 401, {"ok": False, "error_code": 401, "description": "Unauthorized"}
        if method == "getMe":
            return 200, {"ok": True, "result": {"id": 7000000001, "is_bot": True,
                                                "first_name": "The bot", "username": self.username,
                                                "has_main_web_app": self.has_main_web_app}}  # fmt: skip
        if method == "setChatMenuButton":
            self.menu_button = params.get("menu_button")
            return 200, {"ok": True, "result": True}
        if method == "setWebhook":
            url = params.get("url", "")
            if not str(url).startswith("https://"):
                return 400, {"ok": False, "error_code": 400,
                             "description": "Bad Request: bad webhook: An HTTPS URL must be provided for webhook"}  # fmt: skip
            self.webhook = dict(params)
            return 200, {"ok": True, "result": True, "description": "Webhook was set"}
        if method == "getWebhookInfo":
            info: dict[str, Any] = {"url": self.webhook.get("url", ""), "has_custom_certificate": False,
                                    "pending_update_count": 0,
                                    "allowed_updates": self.webhook.get("allowed_updates", [])}  # fmt: skip
            if self.last_error_message:
                info["last_error_date"] = 1767225600
                info["last_error_message"] = self.last_error_message
            return 200, {"ok": True, "result": info}
        chat = str(params.get("chat_id"))
        if method == "getChat" and (chat in self.chats or chat in self.channels):
            kind = "channel" if chat in self.channels else "supergroup"
            return 200, {"ok": True, "result": {"id": int(chat), "type": kind}}
        if method == "getChatMember" and chat in self.channels:
            place = {"status": "administrator", "can_post_messages": self.channels[chat]}
            return 200, {"ok": True, "result": place}
        if method in ("getChat", "getChatMember", "sendChatAction"):
            if chat not in self.chats:
                return 400, {"ok": False, "error_code": 400,
                             "description": "Bad Request: chat not found"}  # fmt: skip
            return 200, {"ok": True, "result": True}
        return 404, {"ok": False, "error_code": 404, "description": "Not Found"}


class _Handler(BaseHTTPRequestHandler):
    state: TelegramStandIn
    protocol_version = "HTTP/1.1"

    def log_message(self, *_args: Any) -> None:
        pass

    def do_POST(self) -> None:
        match = re.fullmatch(r"/bot([^/]+)/([A-Za-z]+)", self.path)
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length) if length else b"{}"
        if not match:
            status, body = 404, {"ok": False, "error_code": 404, "description": "Not Found"}
        else:
            status, body = self.state.answer(
                match.group(1), match.group(2), json.loads(raw or b"{}")
            )
        data = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="A Telegram Bot API stand-in (tests only)")
    parser.add_argument("--listen", default="127.0.0.1:8081")
    parser.add_argument("--token-file", required=True)
    parser.add_argument("--username", default="markx_test_bot")
    parser.add_argument("--chat", action="append", default=[], help="a chat the bot may write to")
    arguments = parser.parse_args(argv)
    standin = TelegramStandIn(Path(arguments.token_file).read_text().strip(), arguments.username)
    standin.chats.update(arguments.chat)
    host, _, port = arguments.listen.rpartition(":")
    standin.start(host, int(port))
    print(f"telegram stand-in listening on {standin.base_url}", flush=True)  # noqa: T201
    threading.Event().wait()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
