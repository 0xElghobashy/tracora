# Limitations

- This milestone is a local development skeleton, not a security-audited release.
- Bind address is intentionally fixed to `127.0.0.1`; reverse proxies and remote agents are unsupported.
- PTY output capture is best-effort; shell hook behavior can vary with user-defined prompt hooks and shell plugins.
- Output is stored raw. Redaction applies when output is served, not at rest; access to the local database can reveal secrets.
- SQLite retention runs at service startup and periodically while the service is running. Back up or remove the data directory explicitly when needed.
- Dashboard authentication is intended for a local trusted browser; deployment beyond loopback is unsupported.
