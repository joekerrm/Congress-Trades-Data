"""Preview the website on this computer: python preview.py, then open the link."""
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent
PORT = 8765


class Handler(SimpleHTTPRequestHandler):
    """Serve site/ as the web root, with data/ beside it, as it will be online."""

    def translate_path(self, path):
        if path.startswith("/data/"):
            self.directory = str(ROOT)
        else:
            self.directory = str(ROOT / "site")
        return super().translate_path(path)

    def end_headers(self):
        self.send_header("Cache-Control", "no-store")
        super().end_headers()


class Server(ThreadingHTTPServer):
    request_queue_size = 64  # browsers open many connections at once


if __name__ == "__main__":
    print(f"Preview: http://localhost:{PORT}/  (Ctrl+C to stop)")
    Server(("127.0.0.1", PORT), Handler).serve_forever()
