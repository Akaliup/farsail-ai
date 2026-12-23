"""Start the local workstation and optionally open its web interface."""

import os
import shutil
import socket
import subprocess
import sys
import time
import urllib.request
import webbrowser
from pathlib import Path

ROOT = Path(__file__).resolve().parent
URL = "http://127.0.0.1:8765"
LOG = ROOT / "data"
LOG.mkdir(exist_ok=True)


def available(url):
    try:
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(url, timeout=4) as response:
            return response.status == 200
    except OSError:
        return False


def model_listening():
    try:
        with socket.create_connection(("127.0.0.1", 11457), timeout=2):
            return True
    except OSError:
        return False


def uses_local_model():
    providers = (
        os.getenv("SAIL_MODEL_PROVIDER", "ollama"),
        os.getenv("SAIL_EMBED_PROVIDER", "ollama"),
    )
    return any(
        (provider or "ollama").strip().lower() == "ollama" for provider in providers
    )


def start(command, name, env=None):
    flags = (
        (subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP)
        if os.name == "nt"
        else 0
    )
    with open(LOG / (name + ".log"), "ab") as log:
        return subprocess.Popen(
            command,
            cwd=ROOT,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=log,
            stderr=log,
            creationflags=flags,
            start_new_session=os.name != "nt",
        )


def main():
    if not (ROOT / "web/dist/index.html").exists():
        raise SystemExit("Build the frontend first: cd web && npm ci && npm run build")
    if (
        "SAIL_OLLAMA" not in os.environ
        and uses_local_model()
        and shutil.which("ollama")
        and not model_listening()
    ):
        env = dict(
            os.environ,
            OLLAMA_HOST="127.0.0.1:11457",
            OLLAMA_NO_CLOUD="1",
            OLLAMA_CONTEXT_LENGTH="4096",
        )
        start([shutil.which("ollama"), "serve"], "models", env)
    if not available(URL + "/api/health"):
        if (LOG / "stack.enabled").is_file() and not any(
            k in os.environ for k in ("SAIL_DB", "SAIL_DATABASE_URL")
        ):
            from backend.local_stack import start as start_storage

            os.environ.update(start_storage())
        server = start(
            [
                sys.executable,
                "-m",
                "uvicorn",
                "backend.main:app",
                "--host",
                "127.0.0.1",
                "--port",
                "8765",
                "--no-access-log",
            ],
            "api",
        )
        for _ in range(80):
            if available(URL + "/api/health"):
                break
            if server.poll() is not None:
                raise SystemExit("Startup failed. See data/api.log")
            time.sleep(0.4)
        else:
            raise SystemExit("Startup timed out. See data/api.log")
    print(URL)
    if "--no-browser" not in sys.argv:
        webbrowser.open(URL)


if __name__ == "__main__":
    main()
