"""Application factory: the shared core plus the installed app modules.

Run with `uv run uvicorn server.main:app --reload`.
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Sequence
from contextlib import asynccontextmanager

from fastapi import FastAPI

from . import core
from .apps import creneau
from .core.config import Settings
from .core.errors import install_error_handlers
from .core.mail import Mailer, SmtpMailer
from .core.migrations import migrate
from .core.modules import AppModule

# Order matters for migrations: apps reference core tables (users).
INSTALLED_APPS: Sequence[AppModule] = (creneau.module,)


def create_app(
    settings: Settings | None = None,
    *,
    mailer: Mailer | None = None,
    apps: Sequence[AppModule] = INSTALLED_APPS,
) -> FastAPI:
    settings = settings or Settings.from_env()
    modules = (core.module, *apps)

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        migrate(settings.database_path, [(module.name, module.migrations) for module in modules])
        yield

    app = FastAPI(title="Créneau", version="0.2.0", lifespan=lifespan)
    app.state.settings = settings
    app.state.mailer = mailer or SmtpMailer(settings.smtp)
    install_error_handlers(app)
    for module in modules:
        app.include_router(module.router)
    return app


app = create_app()
