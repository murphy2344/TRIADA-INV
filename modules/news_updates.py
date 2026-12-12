"""Signal archived Telegram publications to active Mini App clients."""

from threading import BoundedSemaphore, Condition
from uuid import uuid4

_instance = uuid4().hex
_revision = 0
_changed = Condition()
_waiters = BoundedSemaphore(16)


class NewsUpdatesBusy(Exception):
    """The client should refresh the archive instead of holding a connection."""


def revision() -> str:
    with _changed:
        return f"{_instance}:{_revision}"


def published() -> None:
    global _revision
    with _changed:
        _revision += 1
        _changed.notify_all()


def wait_for_update(since: str, timeout: float = 20) -> str:
    with _changed:
        current = revision()
        if current != since:
            return current
        if not _waiters.acquire(blocking=False):
            raise NewsUpdatesBusy
        try:
            _changed.wait_for(lambda: revision() != since, timeout)
            return revision()
        finally:
            _waiters.release()
