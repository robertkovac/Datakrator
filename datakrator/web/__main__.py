import argparse

from .server import serve

p = argparse.ArgumentParser(prog="python -m datakrator.web", description="Datakrator – web interface")
p.add_argument("--host", default="127.0.0.1", help="address (default 127.0.0.1 – this computer only)")
p.add_argument("--port", type=int, default=8765, help="port (default 8765)")
p.add_argument("--no-browser", action="store_true", help="do not open a browser")
a = p.parse_args()
serve(a.host, a.port, not a.no_browser)
