"""The uid layer: one snapshot vocabulary, one element store, one clock.

Everything a tool may reach is re-exported here, and this is the only name a tool
imports: the seam is worth nothing if half the surface is reached through submodule
paths that the facade never mentions.

The converse holds too: a name nothing outside ``dom/`` imports is not part of the
layer's surface and does not belong here, however public it is inside it. Re-exporting
one advertises a boundary the module was never designed to be.
"""

from __future__ import annotations

from camoufox_mcp.dom.actions import fill_field
from camoufox_mcp.dom.capture import (
    DEFAULT_INTERACTIVE_ONLY,
    DEFAULT_MAX_NODES,
    capture_snapshot,
    find_elements,
)
from camoufox_mcp.dom.errors import FocusLostError, KeyRepeatedError, PageMovedError, stale_uid
from camoufox_mcp.dom.guarded_typing import PAGE_MOVED
from camoufox_mcp.dom.identity import (
    Hit,
    bind_selector,
    locate_many,
    locate_visible,
    resolve,
    scroll_uid,
)
from camoufox_mcp.dom.keys import tap_key
from camoufox_mcp.dom.markup import MARKUP_MODES, read_markup
from camoufox_mcp.dom.page_protocol import ActionablePage, EvaluatablePage, RegistryPage
from camoufox_mcp.dom.plain_typing import UNSURE_TYPING
from camoufox_mcp.dom.pointer import click_point, unconfirmed_click_note
from camoufox_mcp.dom.reads import NAMED_PROPS, READABLE_PROPS, read_property, vault_filled
from camoufox_mcp.dom.registry import ElementRegistry
from camoufox_mcp.dom.scripting import evaluate_with_uids
from camoufox_mcp.dom.upload import MAX_UPLOAD_BYTES, set_files
from camoufox_mcp.dom.waiting import PollExpiredError, poll_until

__all__ = [
    "DEFAULT_INTERACTIVE_ONLY",
    "DEFAULT_MAX_NODES",
    "MARKUP_MODES",
    "MAX_UPLOAD_BYTES",
    "NAMED_PROPS",
    "PAGE_MOVED",
    "READABLE_PROPS",
    "UNSURE_TYPING",
    "ActionablePage",
    "ElementRegistry",
    "EvaluatablePage",
    "FocusLostError",
    "Hit",
    "KeyRepeatedError",
    "PageMovedError",
    "PollExpiredError",
    "RegistryPage",
    "bind_selector",
    "capture_snapshot",
    "click_point",
    "evaluate_with_uids",
    "fill_field",
    "find_elements",
    "locate_many",
    "locate_visible",
    "poll_until",
    "read_markup",
    "read_property",
    "resolve",
    "scroll_uid",
    "set_files",
    "stale_uid",
    "tap_key",
    "unconfirmed_click_note",
    "vault_filled",
]
