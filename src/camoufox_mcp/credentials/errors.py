"""Typed errors of the credential feature.

A message never carries a secret, nor the stdout or stderr of a bw invocation: either
may hold vault content, and the ``@tool`` wrapper renders the message to the agent.
"""

from __future__ import annotations

# What a missing optional dependency of the extra tells the caller to do.
INSTALL_HINT = "install mcp-camoufox[bitwarden]"


class CredentialError(ValueError):
    """A credential request that cannot be served (refused, not found, ambiguous)."""


class BitwardenUnavailableError(CredentialError):
    """bw or the keyring cannot be used: missing, timed out, failed, unparsable output,
    or the ``mcp-camoufox[bitwarden]`` extra is not installed."""
