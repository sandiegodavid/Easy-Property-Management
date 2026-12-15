"""Transient edit authority; owning recovery revisions still govern saved content."""

from typing import Callable, TypedDict


class EditRequest(TypedDict, total=False):
    takeover: bool
    renew: bool


class LeaseClaimConditions(TypedDict):
    takeover: bool
    renew: bool
    check_revision: Callable[[], None]
