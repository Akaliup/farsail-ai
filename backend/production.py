"""ASGI entry point that never falls back to the local workspace."""

from . import runtime


def create_app():
    if not runtime.production():
        raise RuntimeError("生产入口要求 SAIL_ENV=production")
    runtime.validate()
    from .main import app

    return app
