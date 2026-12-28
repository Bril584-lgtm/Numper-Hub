"""Launches Numper Hub (all sections included)."""
import sys
import os
import time
import webbrowser
import socket
import subprocess
from pathlib import Path

HUB_PORT = 7778
HUB_DIR  = Path(__file__).parent


def hub_is_up() -> bool:
    with socket.socket() as s:
        s.settimeout(0.5)
        return s.connect_ex(("127.0.0.1", HUB_PORT)) == 0


if __name__ == "__main__":
    if hub_is_up():
        print(f"Port {HUB_PORT} is already in use - opening the running hub.")
        webbrowser.open(f"http://127.0.0.1:{HUB_PORT}")
        sys.exit(0)

    print("=" * 48)
    print(f"  Numper Hub  ->  http://127.0.0.1:{HUB_PORT}")
    print("  Anime · Movies · Spanish · Hentai")
    print("  Press Ctrl+C to stop")
    print("=" * 48)

    env = os.environ.copy()
    env["PYTHONUNBUFFERED"] = "1"

    proc = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "server:app",
         "--host", "127.0.0.1", "--port", str(HUB_PORT)],
        cwd=HUB_DIR, env=env,
    )

    deadline = time.time() + 60
    while not hub_is_up():
        if proc.poll() is not None:
            sys.exit(f"Server failed to start (exit code {proc.returncode}) - see the error above.")
        if time.time() > deadline:
            proc.terminate()
            sys.exit("Server did not start within 60 seconds.")
        time.sleep(0.25)
    webbrowser.open(f"http://127.0.0.1:{HUB_PORT}")

    try:
        proc.wait()
    except KeyboardInterrupt:
        print("\nShutting down...")
        proc.terminate()
