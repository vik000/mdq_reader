"""Per-document permission (R5.3): what a document asks for, what the user has approved, and what Refresh may do.

The roadmap rule: user settings are the only grants; a document's `requirements.network/hosts` are requests the user
approves per document. This module only *describes* the situation for the page; mdq enforces the policy itself
when Refresh runs (it is given the user's layer and the reader's, and intersects them with the requests).

States, in the order they are checked:
- `unsupported`: a source needs a `reader:` integration this reader does not have; it can never be fetched.
- `document_off`: the document itself switches the network off (`requirements.network: none` or
  `security.network: none` in one of its files); only a snapshot can supply its values.
- `network_off`: the user's settings have the network off (the default).
- `not_requested`: a host the sources use is missing from the document's own `requirements.hosts`; mdq would
  refuse it, whatever the user approves.
- `needs_approval`: some host is neither approved for this document nor trusted for every document.
- `approved`: every host is approved or trusted: Refresh may fetch.
"""
from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

from mdq_reader.host.data import SourceSpec
from mdq_reader.host.policy import Grant, Settings

__all__ = ["Permission", "decide", "host_matches"]


def host_matches(host: str, pattern: str) -> bool:
    """mdq's host pattern rule (E6.4), for display only: an exact name (any letter case), or `*.suffix` matching any
    name below the suffix but not the suffix itself. mdq applies the real rule when it fetches."""
    host, pattern = host.lower().rstrip("."), pattern.lower().rstrip(".")
    if pattern.startswith("*."):
        return host.endswith(pattern[1:]) and host != pattern[2:]
    return host == pattern


def _covered(host: str, patterns: Iterable[str]) -> bool:
    return any(host_matches(host, p) for p in patterns)


@dataclass(frozen=True)
class Permission:
    state: str  # see the module docstring
    hosts: tuple[str, ...]  # the hosts the document's sources use, sorted
    missing: tuple[str, ...]  # hosts still needing the user's approval (needs_approval) or the document's (not_requested)
    trusted: tuple[str, ...]  # hosts covered by the user's trusted hosts
    grant: Grant | None  # the user's approval of this document, if any (even if it no longer covers every host)
    message: str  # one sentence for the page

    @property
    def may_refresh(self) -> bool:
        return self.state == "approved"


def decide(sources: tuple[SourceSpec, ...], requested_network: str, requested_hosts: tuple[str, ...] | None,
           off_files: tuple[str, ...], settings: Settings, grant: Grant | None) -> Permission:
    """The permission state of a document with these sourced variables. `off_files`: the document's files that
    switch the network off."""
    hosts = tuple(sorted({s.host for s in sources if s.host}))
    trusted = tuple(h for h in hosts if _covered(h, settings.trusted_hosts))
    approved = set(trusted) | ({h for h in hosts if grant and h in grant.hosts})
    unsupported = [s.name for s in sources if s.kind != "http"]
    if unsupported:
        return Permission("unsupported", hosts, (), trusted, grant,
                          f"{', '.join(unsupported)} need a reader integration this reader does not have.")
    if requested_network == "none":
        where = f" ({', '.join(off_files)})" if off_files else ""
        return Permission("document_off", hosts, (), trusted, grant,
                          f"The document switches the network off for itself{where}: its values can only come from "
                          "a recorded snapshot.")
    if settings.network != "on":
        return Permission("network_off", hosts, (), trusted, grant,
                          "The network is off in your settings: nothing can be fetched. Turn it on in Settings to "
                          "approve documents.")
    if requested_hosts is not None:
        outside = tuple(h for h in hosts if not _covered(h, requested_hosts))
        if outside:
            return Permission("not_requested", hosts, outside, trusted, grant,
                              f"The document's own requirements.hosts leave out {', '.join(outside)}: mdq refuses "
                              "to fetch from a host the document did not ask for.")
    missing = tuple(h for h in hosts if h not in approved)
    if missing:
        asks = (f"You approved this document for {', '.join(grant.hosts) or 'no host'}; it now also asks to fetch from "
                f"{', '.join(missing)}." if grant else f"This document asks to fetch values from {', '.join(hosts)}.")
        return Permission("needs_approval", hosts, missing, trusted, grant,
                          f"{asks} Nothing is fetched until you approve it, and then only when you press Refresh.")
    return Permission("approved", hosts, (), trusted, grant,
                      f"Approved for {', '.join(hosts)}. Press Refresh to fetch and record the values.")
