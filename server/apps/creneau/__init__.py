"""Créneau: requesting, approving and scheduling the place's shared spaces."""

from server.core.modules import AppModule

from . import router, schema

module = AppModule(name="creneau", router=router.router, migrations=schema.MIGRATIONS)
