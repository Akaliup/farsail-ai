"""Local demo only. Always use a separate SQLite database and local rules and optional loopback-only selection review."""

import os
from pathlib import Path
import sys
import threading
import urllib.request
import json
import webbrowser
import time

ROOT = Path(__file__).resolve().parent
SMOKE = "--smoke" in sys.argv
PORT = 18770 if SMOKE else 18769
URL = f"http://127.0.0.1:{PORT}/"
LOCAL_MODEL = "http://127.0.0.1:11457/api/"


def environment(*, smoke=False, rules_only=False):
    local_review = not smoke and not rules_only
    return dict(
        SAIL_MODEL="qwen3.5:4b",
        SAIL_DEMO_V32="1",
        SAIL_DEMO_V31="0",
        SAIL_SELECTION_REVIEW="1" if local_review else "0",
        SAIL_SELECTION_QWEN="1" if local_review else "0",
        SAIL_DEMO_V3="0",
        SAIL_DB=str(
            (
                Path(os.environ.get("LOCALAPPDATA") or Path.home())
                / "FarSailAI"
                / "demo-v32"
            )
            / "sample.db"
        ),
        SAIL_DATABASE_URL="",
        SAIL_REDIS_URL="",
        SAIL_MODEL_PROVIDER="ollama" if local_review else "off",
        SAIL_EMBED_PROVIDER="off",
        SAIL_OLLAMA=LOCAL_MODEL if local_review else "",
        SAIL_READ_ONLY="0",
        SAIL_LANGFUSE="0",
        LANGCHAIN_TRACING_V2="false",
        LANGSMITH_TRACING="false",
        OTEL_SDK_DISABLED="true",
    )


def ready():
    try:
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(
            URL + "api/health", timeout=1
        ) as response:
            info = json.load(response)
            return info.get("demo") is True and info.get("version") == "3.2"
    except (OSError, ValueError, AttributeError):
        return False


def open_when_ready():
    for _ in range(90):
        if ready():
            webbrowser.open(URL + "#%E8%BF%90%E8%90%A5%20Copilot")
            return
        time.sleep(0.5)


def main():
    launch_browser = "--no-browser" not in sys.argv
    if ready():
        if launch_browser:
            webbrowser.open(URL + "#%E8%BF%90%E8%90%A5%20Copilot")
        print(URL)
        return
    if not (ROOT / "web/dist/index.html").is_file():
        raise SystemExit("Run npm ci and npm run build in web/ before launching.")
    directory = Path(
        environment(smoke=SMOKE, rules_only="--rules-only" in sys.argv)["SAIL_DB"]
    ).parent
    directory.mkdir(parents=True, exist_ok=True)
    os.environ.update(environment(smoke=SMOKE, rules_only="--rules-only" in sys.argv))
    import uvicorn

    if launch_browser:
        threading.Thread(target=open_when_ready, daemon=True).start()
    uvicorn.run("backend.main:app", host="127.0.0.1", port=PORT, access_log=False)


if __name__ == "__main__":
    main()
