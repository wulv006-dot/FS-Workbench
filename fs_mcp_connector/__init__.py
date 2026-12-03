"""Read-only, per-user FS MCP connector."""


class BackendError(RuntimeError):
    """An upstream or projected response failure suitable for the connector client."""

    def __init__(self, code, status_code=503, retry_after=None):
        self.code, self.status_code = code, status_code
        self.retry_after = retry_after
        super().__init__(code)
