"""Build the website and view it on this computer: python preview.py"""
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

from pipeline import build_site

PORT = 8765


class Handler(SimpleHTTPRequestHandler):
    def end_headers(self):
        self.send_header("Cache-Control", "no-store")
        super().end_headers()


class Server(ThreadingHTTPServer):
    request_queue_size = 64  # browsers open many connections at once


if __name__ == "__main__":
    build_site.build()
    print(f"Preview: http://localhost:{PORT}/  (Ctrl+C to stop)")
    Server(("127.0.0.1", PORT), partial(Handler, directory=str(build_site.OUTPUT))).serve_forever()
