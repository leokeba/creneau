"""The contract between the shared core and an app (Créneau, or a future sibling)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from fastapi import APIRouter

from .migrations import Migration


@dataclass(frozen=True)
class AppModule:
    # Short, stable identifier. It namespaces the module's migrations, and by
    # convention its API routes (`/api/<name>/...`).
    name: str
    router: APIRouter
    migrations: Sequence[Migration] = ()
