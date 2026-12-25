"""Runs the agent and its web page on this computer only.

Run:  python server.py [project folder]      or double-click start.bat
"""

import argparse
import hmac
import json
import secrets
import sys
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

APP = Path(__file__).resolve().parent

try:
    from agent import Agent
except ImportError as error:
    sys.exit(f"Setup isn't finished ({error}).\nDouble-click start.bat, or run:\n"
             f'  & "{sys.executable}" -m pip install -r "{APP / "requirements.txt"}"')

PAGES = {"/": ("index.html", "text/html"), "/style.css": ("style.css", "text/css"),
         "/app.js": ("app.js", "text/javascript")}
MAX_BODY = 1_000_000


class Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = False  # on Windows, True would let two copies share a port

    def handle_error(self, request, client_address):
        if not isinstance(sys.exception(), ConnectionError):  # a closed tab is not a problem
            super().handle_error(request, client_address)


def make_server(agent, port):
    token = secrets.token_urlsafe(32)  # proves a request came from our own page

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def reply(self, status, body, kind="application/json"):
            if not isinstance(body, bytes):
                body = json.dumps(body).encode()
            self.send_response(status)
            self.send_header("Content-Type", kind + "; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("Content-Security-Policy",
                             "default-src 'self'; img-src data:; frame-ancestors 'none'; base-uri 'none'")
            self.end_headers()
            self.wfile.write(body)

        def local(self):
            """Other websites must not be able to reach the agent through your browser."""
            port = self.server.server_port
            if self.headers.get("Host") in (f"127.0.0.1:{port}", f"localhost:{port}"):
                return True
            self.reply(403, {"error": "Not allowed."})
            return False

        def do_GET(self):
            if not self.local():
                return
            if self.path not in PAGES:
                return self.reply(404, {"error": "Not found."})
            name, kind = PAGES[self.path]
            body = (APP / "web" / name).read_bytes()
            if self.path == "/":
                body = body.replace(b"__TOKEN__", token.encode())
            self.reply(200, body, kind)

        def do_POST(self):
            if not self.local():
                return
            if not hmac.compare_digest(self.headers.get("X-Token", "").encode(), token.encode()):
                return self.reply(403, {"error": "This page is out of date. Reload it."})
            try:
                size = int(self.headers.get("Content-Length", 0))
                if not 0 <= size <= MAX_BODY:
                    return self.reply(413, {"error": "That message is too long."})
                data = json.loads(self.rfile.read(size) or b"{}")
                self.reply(200, self.handle_api(data) or {})
            except (ValueError, KeyError, TypeError) as error:
                self.reply(400, {"error": str(error)})

        def handle_api(self, data):
            if self.path == "/api/events":
                return agent.wait_events(int(data["chat"]), int(data["after"]))
            if self.path == "/api/send":
                text = str(data["text"]).strip()
                if not text:
                    raise ValueError("Type a message first.")
                return agent.start(text)
            if self.path == "/api/answer":
                return agent.answer(data["id"], data["allowed"] is True,
                                    data.get("allow_edits") is True)
            if self.path == "/api/stop":
                return agent.stop()
            if self.path == "/api/new":
                return agent.new_chat(data.get("project"))
            raise ValueError("Unknown request.")

    server = Server(("127.0.0.1", port), Handler)
    server.token = token
    return server


def main():
    parser = argparse.ArgumentParser(description="Run the AI agent.")
    parser.add_argument("project", nargs="?", help="folder to work in")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--no-browser", action="store_true")
    args = parser.parse_args()

    workspace = APP / "workspace"
    workspace.mkdir(exist_ok=True)
    try:
        agent = Agent(Path(args.project).resolve() if args.project else workspace)
        server = make_server(agent, args.port)
    except ValueError as error:
        sys.exit(str(error))
    except OSError as error:
        sys.exit(f"Couldn't start on port {args.port} ({error}).\n"
                 "The agent may already be running in another window. Close that one first.")

    url = f"http://127.0.0.1:{server.server_port}/"
    print(f"AI agent is running at {url}\nKeep this window open. Press Ctrl+C to stop.", flush=True)
    if not args.no_browser:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        agent.stop()


if __name__ == "__main__":
    main()
