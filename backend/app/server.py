"""Official local-only server entry point."""

import os
from urllib.parse import urlencode

import uvicorn


def main() -> None:
    try:
        from .main import app
    except Exception as exc:
        raise SystemExit(f"Could not initialize the local Tracora backend: {exc}") from exc
    port = int(os.environ.get("TRACORA_PORT", "8765"))
    query = urlencode({"token": app.state.tokens.dashboard_token})
    print(f"Dashboard: http://127.0.0.1:{port}/?{query}", flush=True)
    # Do not accept a host override: Tracora is deliberately loopback-only.
    uvicorn.run(app, host="127.0.0.1", port=port)
