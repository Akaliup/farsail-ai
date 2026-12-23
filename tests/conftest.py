"""Prevent tests from inheriting deployment connections."""

import os

os.environ["SAIL_ENV"] = "local"
for key in (
    "SAIL_ORIGIN",
    "SAIL_DEMO_V3",
    "SAIL_DATABASE_URL",
    "SAIL_REDIS_URL",
    "SAIL_OLLAMA",
    "SAIL_LANGFUSE",
    "SAIL_READ_ONLY",
    "SAIL_DEMO_V31",
    "SAIL_DEMO_V32",
    "SAIL_MODEL",
    "SAIL_EMBED",
    "SAIL_SELECTION_QWEN",
    "SAIL_SELECTION_REVIEW",
    "SAIL_MODEL_PROVIDER",
    "SAIL_EMBED_PROVIDER",
    "SAIL_DSAPI_BASE_URL",
    "SAIL_DSAPI_API_KEY",
    "SAIL_DSAPI_MODEL",
    "SAIL_DSAPI_EMBED_MODEL",
    "DSAPI_BASE_URL",
    "DSAPI_API_KEY",
    "DSAPI_MODEL",
    "DSAPI_EMBED_MODEL",
):
    os.environ[key] = ""

for key in (
    "SAIL_REPORT_MAX_AGE_DAYS",
    "SAIL_MODEL_TIMEOUT",
    "PGSERVICE",
    "PGHOSTADDR",
):
    os.environ.pop(key, None)
