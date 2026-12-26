"""Start the API:  python -m app.serve [--reload] [--host 0.0.0.0] [--port 8000]"""
import argparse
import socket
import sys
from pathlib import Path

import uvicorn

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--reload", action="store_true", help="restart when code in app/ changes")
    args = parser.parse_args()

    # An exclusive bind fails if anything, even a hung server or one bound to a different
    # address, already uses the port. A connection test would miss a hung server.
    with socket.socket() as probe:
        if sys.platform == "win32":
            probe.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        try:
            probe.bind(("0.0.0.0", args.port))
        except OSError:
            sys.exit(f"Port {args.port} is already in use. Stop the other server first (netstat -ano | findstr :{args.port}).")

    uvicorn.run(
        "app.main:app", host=args.host, port=args.port, reload=args.reload,
        # only code: never uploads, staging or the preview cache
        reload_dirs=[str(Path(__file__).parent)] if args.reload else None,
        # Open event streams would otherwise block a restart or Ctrl+C forever.
        timeout_graceful_shutdown=5,
    )
