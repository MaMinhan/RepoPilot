from collections.abc import Callable
from contextvars import ContextVar

event_sink: ContextVar[Callable[[dict], None] | None] = ContextVar("event_sink", default=None)


def emit(kind: str, **data):
    sink = event_sink.get()
    if sink is not None:
        sink({"kind": kind, **data})
