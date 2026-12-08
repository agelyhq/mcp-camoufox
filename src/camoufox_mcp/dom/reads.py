"""One read per element property, run against live elements through the element store.

Every script in ``js/reads`` is one synchronous expression returning one record per
element, with ``ok: false`` when the property does not apply to that element: an
empty string would be indistinguishable from an empty field. Rendering those records
is the caller's business; producing them is this module's.

The bundle's own rules apply to these scripts in full — no ``for...of``, no
``Array.prototype`` method, collect with ``out[out.length] = x`` — and for a stronger
reason than they apply to ``js/*.js``. A read is compiled by the ``Function``
constructor of the world the element store lives in and runs in that world's global
scope, with none of the boot-time built-in table in scope, so every name it touches
resolves there at call time. From the 159 build that world is the driver's own, which
the page cannot reach; on a build whose driver shares the page's world (152 and
before, selectable by a pin, which under camoufox 0.5.9 also launches without uBlock
Origin) it is the page's, and a read is then more exposed
than the bundle, not less: ``value.js`` decides there whether a typed password is
elided. A read is never compiled in the page's world on purpose: only a caller's own
function is (``evaluate_with_uids(..., in_page_world=True)``).
``tests/test_dom_layering.py`` scans this directory with the same patterns it scans
the bundle with.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import TYPE_CHECKING, Any

from camoufox_mcp.dom.errors import DeadContextError, stale_uid
from camoufox_mcp.dom.identity import scroll_uid
from camoufox_mcp.dom.scripting import evaluate_with_uids

if TYPE_CHECKING:
    from camoufox_mcp.dom.page_protocol import RegistryPage

_READS_DIR = Path(__file__).resolve().parent / "js" / "reads"

# Every property that has a read, in the order the tool surface advertises them.
READABLE_PROPS = ("text", "value", "attribute", "state", "box", "style")

# Properties whose script needs a name from the caller, substituted for this token.
NAMED_PROPS = ("attribute", "style")
_NAME_TOKEN = "__NAME__"

# A box is only worth reading if the caller can act on it, and click_at takes viewport
# pixels, so the element has to be inside the viewport when it is measured. That is the
# same scroll the uid action path performs before it acts: without it an element below
# the fold reports a point no click can reach, and both tools report success while
# nothing happens.
_SCROLLED_PROP = "box"

# The read whose answer may hold a typed vault secret, and the store op naming those.
_VALUE_PROP = "value"
_VAULT_OP = "vaultFilled"
_ELIDED_KEY = "elided"

_CACHE: dict[str, str] = {}


async def read_property(
    page: RegistryPage, prop: str, uids: list[str], name: str | None = None
) -> list[Any]:
    """One record per uid for ``prop``, read in a single page turn where possible.

    ``name`` is the attribute or CSS property the named reads need. ``box`` is the
    exception to the single turn: each element is scrolled into view and measured on
    its own, because a measurement taken outside the viewport cannot be clicked.
    """
    script = _script_for(prop, name)
    records = await _run(page, prop, script, uids)
    if len(records) != len(uids):
        raise ValueError(f"the page returned no readable record for prop '{prop}'")
    if prop == _VALUE_PROP:
        await _elide_vault_filled(page, uids, records)
    return records


async def vault_filled(page: RegistryPage, uids: list[str]) -> list[bool]:
    """Whether each uid's element holds a secret ``fill_credential`` typed, in this document.

    Raises the stale-uid ``ValueError`` when the document is gone: a cross-document
    navigation discards the store, and the marks with it.
    """
    try:
        answer = await page.elements.call(_VAULT_OP, {"ids": list(uids)})
    except DeadContextError as exc:
        raise ValueError(stale_uid(uids[0] if uids else "")) from exc
    flags = answer.get("flags") if isinstance(answer, dict) else None
    if not isinstance(flags, list) or len(flags) != len(uids):
        raise ValueError("the page returned no vault marks")
    return [flag is True for flag in flags]


async def _elide_vault_filled(page: RegistryPage, uids: list[str], records: list[Any]) -> None:
    """Redact, in place, the value of every element ``fill_credential`` typed into.

    The mark lives in the element store, out of reach of ``value.js``, which runs in the
    page's scope; it is asked for after the read, so a mark set in between can only
    concern a value read before the secret was typed. Either way the marker reports the
    length of the value itself, never of an earlier marker.
    """
    for flag, record in zip(await vault_filled(page, uids), records, strict=True):
        if not isinstance(record, dict):
            continue
        # ``value.js`` already elided a password box, with the value's own length.
        already = record.pop(_ELIDED_KEY, False) is True
        if flag and not already and isinstance(record.get("value"), str):
            record["value"] = f"<redacted {len(record['value'])} chars>"


async def _run(page: RegistryPage, prop: str, script: str, uids: list[str]) -> list[Any]:
    if prop != _SCROLLED_PROP:
        result = await evaluate_with_uids(page, script, uids)
        return result if isinstance(result, list) else []
    records: list[Any] = []
    for uid in uids:
        await scroll_uid(page, uid)
        measured = await evaluate_with_uids(page, script, [uid])
        records.extend(measured if isinstance(measured, list) else [measured])
    return records


def _script_for(prop: str, name: str | None) -> str:
    """The read for ``prop``, with ``name`` embedded as a JSON string literal.

    JSON encoding is what keeps a caller-supplied name a value: interpolating it raw
    would let it close the string and continue as code in the page.
    """
    if prop not in READABLE_PROPS:
        raise ValueError(f"no page read exists for prop '{prop}'")
    script = _source(prop)
    if prop in NAMED_PROPS:
        return script.replace(_NAME_TOKEN, json.dumps(name))
    return script


def _source(prop: str) -> str:
    """The script's text, cached, with its full-line comments stripped.

    The rationale in those comments is written for whoever edits the file; the page
    is sent the expression only, on every call, so it does not pay for the prose.
    """
    if prop not in _CACHE:
        raw = (_READS_DIR / f"{prop}.js").read_text(encoding="utf-8")
        kept = [line for line in raw.splitlines() if not line.lstrip().startswith("//")]
        _CACHE[prop] = "\n".join(kept).strip()
    return _CACHE[prop]
