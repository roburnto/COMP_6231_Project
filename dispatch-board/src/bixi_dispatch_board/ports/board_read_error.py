"""Error raised when a refresh cannot read every row."""


class BoardReadError(Exception):
    """Some reads failed, so the refresh is incomplete at that consistency level.

    Attributes:
        requests: Requests made before giving up.
        failed_requests: Requests that failed.
    """

    def __init__(self, message: str, requests: int, failed_requests: int) -> None:
        """Initialize the error.

        Args:
            message: What failed.
            requests: Requests made before giving up.
            failed_requests: Requests that failed.
        """
        super().__init__(message)
        self.requests = requests
        self.failed_requests = failed_requests
