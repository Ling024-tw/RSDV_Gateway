
import base64
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError

GATEWAY = "http://127.0.0.1:8000"


class TamperProxy(BaseHTTPRequestHandler):
    def do_GET(self):
        self.forward()

    def do_POST(self):
        self.forward()

    def forward(self):
        length = int(self.headers.get("Content-Length", 0))
        body = self.rfile.read(length) if length else None

        if self.command == "POST" and self.path == "/transfer_encrypted":
            try:
                payload = json.loads(body)
                ciphertext = bytearray(
                    base64.b64decode(payload["ciphertext"], validate=True)
                )

                if not ciphertext:
                    raise ValueError("密文為空")

                # 將第一個密文字節的最低位元翻轉
                ciphertext[0] ^= 0x01

                payload["ciphertext"] = base64.b64encode(
                    ciphertext
                ).decode("ascii")

                body = json.dumps(payload).encode("utf-8")
                print("[TAMPER] 已修改 ciphertext 的 1 個位元", flush=True)

            except (KeyError, ValueError, TypeError) as exc:
                print(f"[ERROR] 無法修改密文：{exc}", flush=True)
                self.send_error(400, "Invalid encrypted payload")
                return

        request = Request(
            GATEWAY + self.path,
            data=body,
            method=self.command,
            headers={"Content-Type": self.headers.get(
                "Content-Type", "application/json"
            )},
        )

        try:
            response = urlopen(request, timeout=15)
        except HTTPError as exc:
            response = exc
        except URLError as exc:
            self.send_error(502, str(exc.reason))
            return

        with response:
            result = response.read()
            self.send_response(response.status)
            self.send_header(
                "Content-Type",
                response.headers.get("Content-Type", "application/json"),
            )
            self.send_header("Content-Length", str(len(result)))
            self.send_header("Connection", "close")
            self.end_headers()
            self.wfile.write(result)


print("Tamper Proxy: 127.0.0.1:8001 → Gateway: 127.0.0.1:8000")
ThreadingHTTPServer(("127.0.0.1", 8001), TamperProxy).serve_forever()
