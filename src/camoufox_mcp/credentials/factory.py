"""Composition of the credential vault from a loaded Bitwarden configuration."""

from __future__ import annotations

from typing import TYPE_CHECKING

from camoufox_mcp.credentials.bw_cli import BwRunner
from camoufox_mcp.credentials.keystore import KeyringStore
from camoufox_mcp.credentials.session_keys import SessionKeys
from camoufox_mcp.credentials.vault import CredentialVault

if TYPE_CHECKING:
    from camoufox_mcp.config_bitwarden import BitwardenConfig


def build_credential_vault(config: BitwardenConfig) -> CredentialVault:
    """A vault reading ``config``'s accounts through ``bw``, keys in the OS keyring."""
    runner = BwRunner(config)
    keys = SessionKeys(KeyringStore(config.keyring_backend), runner)
    return CredentialVault(config, runner, keys)
