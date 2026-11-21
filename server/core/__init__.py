"""Shared platform: accounts, sessions, invitations, mail, storage, errors.

Nothing in `core` may import from `server.apps`; apps depend on core, never
the other way round.
"""

from . import accounts, schema
from .modules import AppModule

module = AppModule(name="core", router=accounts.router, migrations=schema.MIGRATIONS)

__all__ = ["AppModule", "module"]
