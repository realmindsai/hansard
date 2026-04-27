"""Tiny HTTP server that mimics the Vic Parliament search API.

Usage:
    python3 api_server.py <port> <fixture_dir>

- /api/search/debate?page=N&pageSize=10 -> serves pages/page_NNNN.json
- /pdfs/<name>.pdf -> serves pdfs/<name>.pdf
- Any unknown path -> 404
"""
import http.server
import sys
import os
import urllib.parse


def make_handler(fixture_dir: str):
    class H(http.server.BaseHTTPRequestHandler):
        def log_message(self, *_args, **_kwargs):
            pass  # silent

        def do_GET(self):
            parsed = urllib.parse.urlparse(self.path)
            qs = urllib.parse.parse_qs(parsed.query)
            if parsed.path == "/api/search/debate":
                page = int(qs.get("page", ["1"])[0])
                fp = os.path.join(fixture_dir, "pages", f"page_{page:04d}.json")
                if not os.path.exists(fp):
                    body = b'{"result":{"totalCount":25,"hits":[]}}'
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                    return
                with open(fp, "rb") as f:
                    body = f.read()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            if parsed.path.startswith("/pdfs/"):
                fp = os.path.join(fixture_dir, parsed.path.lstrip("/"))
                if not os.path.exists(fp):
                    fallback = os.path.join(fixture_dir, "pdfs", "sample.pdf")
                    if os.path.exists(fallback):
                        fp = fallback
                    else:
                        self.send_response(404)
                        self.end_headers()
                        return
                with open(fp, "rb") as f:
                    body = f.read()
                self.send_response(200)
                self.send_header("Content-Type", "application/pdf")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            self.send_response(404)
            self.end_headers()

    return H


def main() -> None:
    port = int(sys.argv[1])
    fixture_dir = sys.argv[2]
    server = http.server.HTTPServer(("127.0.0.1", port), make_handler(fixture_dir))
    server.serve_forever()


if __name__ == "__main__":
    main()
