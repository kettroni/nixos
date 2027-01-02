#!/usr/bin/env python3
"""Loopback-only HTTP gateway for the mobile RPC socket."""

import hmac
import json
import os
import re
import socket
import sys
from http.server import BaseHTTPRequestHandler, HTTPServer

TOKEN_RE = re.compile(r"\A[A-Za-z0-9_-]{43,128}\Z")
MAX_BODY = 8192
MAX_RPC_LINE = 1024 * 1024
DEFAULT_SOCKET_PATH = "/run/arki-mobile/rpc"


class GatewayHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.0"
    server_version = "MobileGateway"
    sys_version = ""

    def setup(self):
        super().setup()
        self.connection.settimeout(5)

    def log_message(self, fmt, *args):
        pass

    def send_json(self, status, payload):
        body = json.dumps(payload, ensure_ascii=False, separators=(",", ":"),
                          allow_nan=False).encode("utf-8") + b"\n"
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        try:
            self.wfile.write(body)
        except (OSError, socket.timeout):
            pass

    def reject(self, status=400):
        self.send_json(status, {"error": "request rejected"})

    def send_error(self, code, message=None, explain=None):
        self.reject(code)

    def do_POST(self):
        if self.path != "/v1/mobile":
            self.reject(404)
            return

        auth_values = self.headers.get_all("Authorization", [])
        content_types = self.headers.get_all("Content-Type", [])
        transfer_encodings = self.headers.get_all("Transfer-Encoding", [])
        lengths = self.headers.get_all("Content-Length", [])
        if len(auth_values) != 1:
            self.reject(401)
            return
        if transfer_encodings or len(content_types) != 1 or len(lengths) != 1:
            self.reject()
            return
        auth_match = re.fullmatch(r"Bearer ([A-Za-z0-9_-]{43,128})", auth_values[0])
        if not auth_match or not hmac.compare_digest(auth_match.group(1).encode("ascii"), self.server.token):
            self.reject(401)
            return
        if content_types[0].strip().lower() != "application/json":
            self.reject()
            return
        length_text = lengths[0]
        if not re.fullmatch(r"[0-9]+", length_text) or len(length_text) > 4:
            self.reject()
            return
        length = int(length_text)
        if not 1 <= length <= MAX_BODY:
            self.reject()
            return

        try:
            raw = self.rfile.read(length)
            if len(raw) != length:
                self.reject()
                return
            request = json.loads(raw.decode("utf-8"), parse_constant=self._reject_constant)
        except (UnicodeDecodeError, json.JSONDecodeError, ValueError, OSError, socket.timeout, RecursionError):
            self.reject()
            return
        if not isinstance(request, dict) or not self._valid_request(request) or not self._valid_unicode(request):
            self.reject()
            return

        try:
            result = self.server.rpc_call(request)
        except (OSError, socket.timeout, ValueError, UnicodeError, json.JSONDecodeError, RecursionError):
            self.reject(503)
            return
        try:
            valid_result = isinstance(result, dict) and self._valid_unicode(result)
        except RecursionError:
            valid_result = False
        if not valid_result:
            self.reject(503)
            return
        status = result.get("status")
        if status == "ok":
            if not self._valid_response(request["op"], result):
                self.reject(503)
                return
            self.send_json(200, result)
        elif status == "invalid":
            self.reject(400)
        elif status in ("conflict", "reused"):
            self.reject(409)
        else:
            self.reject(503)

    @staticmethod
    def _reject_constant(_value):
        raise ValueError("invalid JSON constant")

    @staticmethod
    def _valid_unicode(value):
        if isinstance(value, str):
            try:
                value.encode("utf-8")
            except UnicodeEncodeError:
                return False
            return True
        if isinstance(value, dict):
            return all(GatewayHandler._valid_unicode(k) and GatewayHandler._valid_unicode(v)
                       for k, v in value.items())
        if isinstance(value, list):
            return all(GatewayHandler._valid_unicode(item) for item in value)
        return True

    @staticmethod
    def _valid_response(operation, result):
        if operation == "capture":
            return set(result) == {"status"}
        if operation == "summary":
            return (set(result) == {"status", "open", "done"}
                    and type(result["open"]) is int and result["open"] >= 0
                    and type(result["done"]) is int and result["done"] >= 0)
        if operation in ("list", "search", "widget"):
            return (set(result) == {"status", "items"}
                    and isinstance(result["items"], list)
                    and all(type(item) is dict and set(item) == {"title", "state"}
                            and isinstance(item["title"], str) and 0 < len(item["title"]) <= 160
                            and item["state"] in ("TODO", "DONE")
                            for item in result["items"]))
        return False

    @staticmethod
    def _valid_request(value):
        if value == {"op": "list"} or value == {"op": "summary"} or value == {"op": "widget"}:
            return True
        if set(value) == {"op", "query"} and value.get("op") == "search":
            return isinstance(value["query"], str)
        if set(value) == {"op", "title", "id"} and value.get("op") == "capture":
            return isinstance(value["title"], str) and isinstance(value["id"], str)
        return False


def _rpc_call(socket_path, request):
    encoded = json.dumps(request, ensure_ascii=False, separators=(",", ":"),
                         allow_nan=False).encode("utf-8") + b"\n"
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as conn:
        conn.settimeout(5)
        conn.connect(socket_path)
        conn.sendall(encoded)
        with conn.makefile("rb") as stream:
            line = stream.readline(MAX_RPC_LINE + 1)
            if not line.endswith(b"\n") or len(line) > MAX_RPC_LINE:
                raise ValueError("bad RPC response")
            response = json.loads(line.decode("utf-8"), parse_constant=GatewayHandler._reject_constant)
            if not isinstance(response, dict):
                raise ValueError("bad RPC response")
            return response


def serve(port, token, socket_path=DEFAULT_SOCKET_PATH):
    class Server(HTTPServer):
        allow_reuse_address = True

        def handle_error(self, request, client_address):
            pass

        def __init__(self):
            self.token = token.encode("ascii")
            self.rpc_call = lambda request: _rpc_call(socket_path, request)
            super().__init__(("127.0.0.1", port), GatewayHandler)

    Server().serve_forever()


def main():
    try:
        if len(sys.argv) != 2:
            raise ValueError
        port = int(sys.argv[1])
        if not 1 <= port <= 65535:
            raise ValueError
        token_path = os.path.join(os.environ["CREDENTIALS_DIRECTORY"], "token")
        with open(token_path, "r", encoding="ascii") as token_file:
            token = token_file.read().strip()
        if not TOKEN_RE.fullmatch(token):
            raise ValueError
    except (ValueError, OSError, KeyError, UnicodeError):
        print("configuration error", file=sys.stderr)
        return 1
    try:
        serve(port, token)
    except (OSError, ValueError):
        print("server error", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
