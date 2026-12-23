"""Run the browser exercises against throwaway local workspaces."""

import os
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
servers = []
with tempfile.TemporaryDirectory() as temp:
    # Serve the source under test without replacing the live web/dist bundle.
    workspace = Path(temp)
    shutil.copytree(
        ROOT / "backend",
        workspace / "backend",
        ignore=shutil.ignore_patterns("__pycache__"),
    )
    shutil.copytree(ROOT / "ai-workforce", workspace / "ai-workforce")
    subprocess.run(
        [
            "node",
            "node_modules/vite/bin/vite.js",
            "build",
            "--outDir",
            str(workspace / "web" / "dist"),
        ],
        cwd=ROOT / "web",
        check=True,
    )
    try:
        for port in (18765, 18766):
            env = dict(
                os.environ,
                SAIL_DB=str(Path(temp) / f"qa{port}.db"),
                SAIL_OLLAMA="",
                SAIL_MODEL_PROVIDER="off",
                SAIL_EMBED_PROVIDER="off",
                SAIL_SELECTION_QWEN="",
                SAIL_DEMO_V32="",
                LANGSMITH_TRACING="false",
                LANGCHAIN_TRACING_V2="false",
                SAIL_DATABASE_URL="",
                SAIL_REDIS_URL="",
                SAIL_LANGFUSE="0",
                SAIL_READ_ONLY=str(int(port == 18766)),
            )
            servers.append(
                subprocess.Popen(
                    [
                        sys.executable,
                        "-m",
                        "uvicorn",
                        "backend.main:app",
                        "--host",
                        "127.0.0.1",
                        "--port",
                        str(port),
                        "--no-access-log",
                    ],
                    cwd=workspace,
                    env=env,
                )
            )
        for port in (18765, 18766):
            for _ in range(90):
                if any(p.poll() is not None for p in servers):
                    raise RuntimeError("QA port busy or server failed")
                try:
                    with urllib.request.urlopen(
                        f"http://127.0.0.1:{port}/api/health", timeout=1
                    ):
                        break
                except OSError:
                    time.sleep(0.35)
            else:
                raise RuntimeError("QA service unavailable")
        for script in ("qa.mjs", "workflows.mjs"):
            subprocess.run(
                ["node", script],
                cwd=ROOT / "web",
                env=dict(
                    os.environ,
                    QA_URL="http://127.0.0.1:18765",
                    QA_OUTPUT=os.getenv("QA_OUTPUT", temp),
                ),
                check=True,
            )
    finally:
        for p in servers:
            p.terminate()
            p.wait()
