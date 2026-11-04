from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import TYPE_CHECKING
from weakref import WeakKeyDictionary

from camoufox_mcp.sessions.log import (
    PreservingLog,
    is_main_frame_request,
    on_main_frame_navigation,
)

if TYPE_CHECKING:
    from playwright.async_api import Page, Request, Response

logger = logging.getLogger(__name__)


def format_status(status: int | None) -> str:
    """Render a captured request status: ``pending`` (no response), ``failed`` (errored), else the code."""
    if status is None:
        return "pending"
    if status == 0:
        return "failed"
    return str(status)


def read_post_data(request: Request) -> str | None:
    """Render a request body as text without ever raising out of the event listener.

    ``Request.post_data`` is a STRICT utf-8 decode of the raw body, so any binary
    payload (multipart upload, protobuf, gzip, a blob) raises ``UnicodeDecodeError``
    inside Playwright's event dispatch. Playwright catches that, stashes it on the
    connection and re-raises it on the NEXT api call, where ``rewrite_error`` does
    ``type(exc)(message)``, and ``UnicodeDecodeError`` needs 5 constructor
    arguments, so the caller gets the bare "TypeError: function takes exactly 5
    arguments (1 given)" of issue #13 on an unrelated tool. Read the raw buffer,
    which is a plain base64 decode and cannot fail that way.
    """
    raw = request.post_data_buffer
    if not raw:
        return None
    try:
        return raw.decode()
    except UnicodeDecodeError:
        return f"<{len(raw)} bytes of binary data>"


@dataclass(eq=False)
class NetworkEntry:
    """Pure DTO describing one captured HTTP request; holds no live Playwright objects."""

    reqid: int
    method: str
    url: str
    resource_type: str
    request_headers: dict[str, str]
    post_data: str | None
    status: int | None = None
    response_headers: dict[str, str] | None = None


class NetworkMonitor:
    """The HTTP traffic of one tab, kept in a :class:`PreservingLog`."""

    def __init__(self) -> None:
        # Keyed by the Playwright Request object itself: identity is stable across the
        # request/response/requestfailed events, so the correct entry is always mutated.
        # _rotate drops the entries a navigation RETIRED and keeps every other one: a
        # retired entry can no longer be completed and holding its key would leak the
        # request object, while an entry still live has an answer coming.
        self._pending: dict[Request, NetworkEntry] = {}
        # Response objects live here, not on the DTO. Weak keys drop the response as
        # soon as its entry is evicted from the rings and garbage-collected.
        self._responses: WeakKeyDictionary[NetworkEntry, Response] = WeakKeyDictionary()
        self._log: PreservingLog[NetworkEntry] = PreservingLog()
        # Maintained on insert so a caller watching for a navigation does not have to
        # copy and re-filter the whole ring on every poll tick. Never reset: ids only
        # grow, so the newest document request stays the highest across a rotation.
        self._last_document_reqid = -1
        # The entry behind _last_document_reqid, read for its status by the commit wait.
        self._last_document: NetworkEntry | None = None
        # The rotation boundary, and the reason it is the FIRST main-frame document
        # request since the last rotation rather than the last one: see _rotate.
        self._first_document_since_rotation: int | None = None
        # The first request id issued once a vault credential was typed into this tab,
        # or None. A mark, never the value: see mark_vault_fill.
        self._vault_from: int | None = None

    def attach(self, page: Page) -> None:
        page.on("request", self._on_request)
        page.on("response", self._on_response)
        page.on("requestfailed", self._on_request_failed)
        on_main_frame_navigation(page, self._rotate)

    def _rotate(self) -> None:
        """Retire what the replaced document left behind, and only that.

        The tab's document request and the sub-resources that document then asks for
        are announced by the browser's own HTTP layer; the navigation commit is
        announced by the content process hosting the new document. Those are 2
        different sources, so their messages are ordered only within themselves. A
        cold session's first navigation spawns the content process that has to send
        the commit, and on a loaded machine that message lands well after the page's
        load-time fetch has been captured (measured here: 50 to 380 ms after, on 5 of
        6 cold navigations under contention). Rotating the whole ring then threw away
        requests belonging to the document the caller was asking about, and the
        default listing answered "No network requests captured." for a page that had
        already fetched and been answered: empty, not "pending", because the entry was
        complete before it was retired.

        Entry ids are the evidence the ring carries about documents: everything
        recorded AFTER a navigation's own document request was asked for by the
        document that request delivered. Only the tab's MAIN-FRAME document requests
        count as one (``is_main_frame_request``): an embed's document is announced
        under the same resource type, and taking the boundary from one put it inside
        the current document's life, so the next commit retired up to the ad slot and
        left everything the replaced document asked for after it live.

        The FIRST such request since the last rotation is the boundary, not the latest,
        because 2 of them can be outstanding when a commit lands: a redirect chain
        announces one request per hop, and a second navigation started before the first
        committed adds its own. The commit that lands belongs to 1 of them, and taking
        the latest would retire a document request whose own commit is still to come
        along with everything recorded after it. Erring the other way leaves a stale
        entry or 2 visible, which costs a caller nothing.

        No main-frame document request since the last rotation means this navigation
        has none of its own (about:blank, a data: URL, a same-document history move),
        and then nothing in the ring can belong to the new document: the whole ring is
        retired, as it always has been.
        """
        boundary = self._first_document_since_rotation
        self._first_document_since_rotation = None
        retired = self._log.rotate(None if boundary is None else (lambda e: e.reqid <= boundary))
        # Drop only the retired entries' requests. Clearing the whole table instead
        # left a new document's in-flight request with no entry to complete, so it
        # read "pending" for the rest of the session.
        dropped = set(retired)
        for request, entry in list(self._pending.items()):
            if entry in dropped:
                del self._pending[request]

    def _on_request(self, request: Request) -> None:
        entry = NetworkEntry(
            reqid=self._log.next_id(),
            method=request.method,
            url=request.url,
            resource_type=request.resource_type,
            request_headers=dict(request.headers),
            post_data=read_post_data(request),
        )
        self._log.record(entry)
        self._pending[request] = entry
        # Both marks are about the TAB's document, so an embed's document request is
        # neither a rotation boundary nor evidence that the tab is navigating.
        if entry.resource_type == "document" and is_main_frame_request(request):
            self._last_document_reqid = entry.reqid
            self._last_document = entry
            if self._first_document_since_rotation is None:
                self._first_document_since_rotation = entry.reqid

    def _on_response(self, response: Response) -> None:
        entry = self._pending.pop(response.request, None)
        if entry is None:
            return
        entry.status = response.status
        entry.response_headers = dict(response.headers)
        self._responses[entry] = response

    def _on_request_failed(self, request: Request) -> None:
        entry = self._pending.pop(request, None)
        if entry is None:
            return
        entry.status = 0

    @property
    def last_document_reqid(self) -> int:
        """Id of the tab's most recent document request, or -1 when it issued none.

        A main-frame document request is the earliest reliable evidence that a
        navigation has started, and this answers in O(1) so it can be polled every few
        milliseconds. An embed's document is excluded on purpose: it is what the
        settling wait in ``tools/_page_line.py`` would otherwise read as the tab moving.
        """
        return self._last_document_reqid

    def awaiting_commit(self) -> tuple[bool, bool]:
        """Whether a tab navigation is under way, and whether its server is still to answer.

        The first value is True from a main-frame document request until the commit
        that rotates the log; the second is True while the newest such request has
        neither a response nor a failure. A request that never commits (a download, a
        204) keeps the first True, which is why a caller bounds its wait by the second.
        """
        pending = self._first_document_since_rotation is not None
        newest = self._last_document
        return pending, pending and newest is not None and newest.status is None

    def list_entries(
        self,
        *,
        resource_types: list[str] | None = None,
        page_size: int | None = None,
        page_idx: int = 0,
        include_preserved: bool = False,
    ) -> tuple[list[NetworkEntry], int]:
        """Captured requests, oldest first, and the total that matched before paging."""
        wanted = {kind.lower() for kind in resource_types} if resource_types else None
        return self._log.select(
            keep=None if wanted is None else (lambda entry: entry.resource_type in wanted),
            page_size=page_size,
            page_idx=page_idx,
            include_preserved=include_preserved,
        )

    def mark_vault_fill(self) -> None:
        """Note that a vault credential is about to be typed into this tab.

        Every request issued from here on may carry it in its body, under a field name
        no word list foresees (``pass``, ``code``) or in a body no parser reads
        (multipart), so its body is withheld whole. Only the earliest mark is kept, and
        it holds no part of the secret.
        """
        if self._vault_from is None:
            self._vault_from = self._log.upcoming_id()

    def after_vault_fill(self, entry: NetworkEntry) -> bool:
        """Whether ``entry`` was issued after a vault credential was typed into this tab."""
        return self._vault_from is not None and entry.reqid >= self._vault_from

    def get_entry(self, reqid: int) -> NetworkEntry | None:
        return self._log.find(lambda entry: entry.reqid == reqid)

    async def get_response_body(self, entry: NetworkEntry) -> str | None:
        """The response body the browser still holds, or None when it has none.

        Returned whole: capping and the truncation note are the tools layer's, which
        owns the one note the product emits and the parameter that raises it.
        """
        response = self._responses.get(entry)
        if response is None:
            return None
        try:
            return await response.text()
        except Exception:
            logger.debug("Failed to read response body for reqid=%d", entry.reqid, exc_info=True)
            return None
