"""Pure transforms: the settings overlay and the Turnstile patch, driven directly.

The ``existing`` dict mirrors the real shipped ``defaultSettings.json`` (an AMO 1.4.6
bundle) so "every other field is preserved" is asserted against a realistic input.
"""

from __future__ import annotations

from camoufox_mcp.config_capmonster import CAPTCHA_LIST, CLICK_CAPTCHAS
from camoufox_mcp.sessions.capmonster_settings import (
    TURNSTILE_FILTER_SNIPPET,
    build_default_settings,
    patch_turnstile_filter,
    without_client_key,
)

SHIPPED = {
    "isEnabled": True,
    "clientKey": "demo-key-shipped-by-vendor",
    "captchaList": ["ReCaptcha2", "Turnstile"],
    "isManualResolving": True,
    "proxy": {"isEnabled": False, "port": 3128},
    "repeatsCount": 0,
    "ignoreList": [],
    "autoClick": {"ReCaptcha2": True, "HCaptcha": True, "ReCaptchaEnterprise": True},
    "autoSolve": {"ReCaptcha2": True, "HCaptcha": True, "ReCaptchaEnterprise": True},
    "delayAfterLoadPage": 2,
}


def test_the_client_key_is_injected() -> None:
    assert build_default_settings(SHIPPED, "my-key")["clientKey"] == "my-key"


def test_auto_solving_is_turned_on() -> None:
    out = build_default_settings(SHIPPED, "k")
    assert out["isEnabled"] is True
    assert out["isManualResolving"] is False


def test_the_full_captcha_list_is_set_including_turnstile() -> None:
    out = build_default_settings(SHIPPED, "k")
    assert out["captchaList"] == list(CAPTCHA_LIST)
    assert "Turnstile" in out["captchaList"]
    assert "ReCaptcha2" in out["captchaList"]
    assert "HCaptcha" in out["captchaList"]


def test_the_click_captchas_are_auto_solved() -> None:
    out = build_default_settings(SHIPPED, "k")
    for field in ("autoClick", "autoSolve"):
        for name in CLICK_CAPTCHAS:
            assert out[field][name] is True


def test_every_other_shipped_field_is_preserved() -> None:
    out = build_default_settings(SHIPPED, "k")
    assert out["proxy"] == {"isEnabled": False, "port": 3128}
    assert out["delayAfterLoadPage"] == 2
    assert out["ignoreList"] == []


def test_the_input_is_never_mutated() -> None:
    before = {**SHIPPED, "proxy": dict(SHIPPED["proxy"])}
    build_default_settings(SHIPPED, "k")
    assert SHIPPED["clientKey"] == before["clientKey"]
    assert SHIPPED["isManualResolving"] == before["isManualResolving"]
    assert SHIPPED["captchaList"] == before["captchaList"]


def test_without_client_key_blanks_only_the_key() -> None:
    out = without_client_key(SHIPPED)
    assert out["clientKey"] == ""
    assert out["captchaList"] == SHIPPED["captchaList"]
    assert SHIPPED["clientKey"] == "demo-key-shipped-by-vendor"


def test_the_turnstile_filter_is_removed() -> None:
    src = f"before{TURNSTILE_FILTER_SNIPPET}after"
    patched, matched = patch_turnstile_filter(src)
    assert matched is True
    assert TURNSTILE_FILTER_SNIPPET not in patched
    assert patched == "beforeafter"


def test_the_patch_is_idempotent() -> None:
    patched, _ = patch_turnstile_filter(f"x{TURNSTILE_FILTER_SNIPPET}y")
    again, matched = patch_turnstile_filter(patched)
    assert matched is False
    assert again == patched


def test_a_source_without_the_snippet_is_unchanged() -> None:
    src = "no filter here"
    out, matched = patch_turnstile_filter(src)
    assert matched is False
    assert out == src
