"""A stand-in for urlopen that answers with a fixed body."""

import io
import json
from typing import Any


class FakeOpener:
    """Answers each request with a fixed body, or raises, and records the requests.

    Attributes:
        requests: Each (URL, decoded body or None, timeout).
        headers: The headers of each request.
    """

    def __init__(self, answer: Any) -> None:
        """Initialize the opener.

        Args:
            answer: A JSON-compatible body to return, or an exception to raise.
        """
        self._answer = answer
        self.requests: list[tuple[str, Any, float]] = []
        self.headers: list[dict[str, str]] = []

    def __call__(self, request: Any, timeout: float) -> io.BytesIO:
        """Record the request and return the body."""
        body = json.loads(request.data) if request.data else None
        self.requests.append((request.full_url, body, timeout))
        self.headers.append(dict(request.header_items()))
        if isinstance(self._answer, Exception):
            raise self._answer
        return io.BytesIO(json.dumps(self._answer).encode())
