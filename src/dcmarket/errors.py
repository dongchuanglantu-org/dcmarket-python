"""Exceptions shared by the synchronous and asynchronous clients."""

from typing import Any


class DCMarketError(Exception):
    """Base class for DC Market request and task errors."""


class APIError(DCMarketError):
    """The API returned an unsuccessful HTTP status."""

    def __init__(self, status_code: int, message: str, *, code: str | None = None,
                 request_id: str | None = None) -> None:
        self.status_code = status_code
        self.message = message
        self.code = code
        self.request_id = request_id
        super().__init__(f"HTTP {status_code}: {message}")


class NetworkError(DCMarketError):
    """A connection or network operation failed. A submitted job may still exist."""


class ProtocolError(DCMarketError):
    """The API returned an unexpected successful response."""


class TaskFailedError(DCMarketError):
    """The server reported a failed video task."""

    def __init__(self, task: dict[str, Any]) -> None:
        self.task = task
        self.task_id = task.get("id")
        error = task.get("error")
        self.code = error.get("code") if isinstance(error, dict) else None
        self.message = error.get("message") if isinstance(error, dict) else error
        super().__init__(f"Video task {self.task_id} failed: {self.message or 'unknown error'}")


class TaskTimeoutError(DCMarketError, TimeoutError):
    """Local polling expired. The same task can be retrieved later."""

    def __init__(self, task_id: str) -> None:
        self.task_id = task_id
        super().__init__(f"Timed out waiting for video task {task_id}")
