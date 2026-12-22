"""Test doubles for the page-side objects ``dom/`` talks to.

:class:`FakePage` owns a REAL :class:`~camoufox_mcp.dom.registry.ElementRegistry` over
scripted :class:`FakeHandle` objects, so the store's own behaviour (locking, retiring,
disposing, error classification) is what runs.

Specialise by composition: pass a ``respond`` callable (sync or async) rather than
subclassing.
"""

from __future__ import annotations

import asyncio
import inspect
from typing import TYPE_CHECKING, Any

from camoufox_mcp.dom.registry import ElementRegistry
from camoufox_mcp.sessions.errors import PLAYWRIGHT_TARGET_CLOSED_ERROR

if TYPE_CHECKING:
    from collections.abc import Callable

_DEFAULT_ANSWER = {"ok": True}


class FakeHandle:
    """One execution context's handle: scripted answers, counted disposals.

    ``respond`` receives the dispatched payload and returns the answer, an exception
    to raise, or an awaitable of either (which is how a handle that blocks or never
    answers is expressed). ``order`` is an optional shared log, so a test can assert
    WHEN the release ran relative to the operations around it instead of when a clock
    said it should have.
    """

    def __init__(
        self,
        respond: Callable[[dict[str, Any]], Any] | None = None,
        *,
        dispose_error: BaseException | None = None,
        hang_dispose: bool = False,
        order: list[str] | None = None,
    ) -> None:
        self._respond = respond or (lambda _payload: _DEFAULT_ANSWER)
        self._dispose_error = dispose_error
        self._hang_dispose = hang_dispose
        self._order = order
        self.ops: list[str] = []
        self.disposed = 0

    async def evaluate(self, expression: str, arg: Any = None) -> Any:
        payload = dict(arg or {})
        self.ops.append(str(payload.get("op")))
        outcome = self._respond(payload)
        if inspect.isawaitable(outcome):
            outcome = await outcome
        if isinstance(outcome, BaseException):
            raise outcome
        return outcome

    async def dispose(self) -> None:
        self.disposed += 1
        if self._order is not None:
            self._order.append("released")
        if self._hang_dispose:
            await asyncio.sleep(3600)
        if self._dispose_error is not None:
            raise self._dispose_error


class FakePage:
    """An evaluatable page owning a real registry, over scripted handles.

    Each ``evaluate_handle`` stands for one execution context, so ``built`` counts
    exactly how many times the tab's uid namespace was thrown away and rebuilt.
    """

    def __init__(self, *handles: FakeHandle) -> None:
        self._handles = list(handles)
        self.built = 0
        self.elements = ElementRegistry(self, target_closed=PLAYWRIGHT_TARGET_CLOSED_ERROR)

    async def evaluate(self, expression: str, arg: Any = None) -> Any:
        return None

    async def evaluate_handle(self, expression: str, arg: Any = None) -> FakeHandle:
        self.built += 1
        return self._handles.pop(0)
