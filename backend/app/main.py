"""Point d'entrée FastAPI de Prism (CORS, lifespan, montage des routeurs REST & SSE)."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.deps import AppContext
from app.api.routes_agents import router as agents_router
from app.api.routes_profile import router as profile_router
from app.api.routes_settings import router as settings_router


def create_app(ctx: AppContext | None = None) -> FastAPI:
    """Construit l'instance FastAPI Prism (injectable avec un `AppContext` de test)."""

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        if not getattr(app.state, "ctx", None):
            app.state.ctx = ctx or AppContext()
        yield

    application = FastAPI(
        title="Prism — Second Brain Multi-Agents",
        version="0.1.0",
        lifespan=lifespan,
    )

    if ctx is not None:
        application.state.ctx = ctx

    application.add_middleware(
        CORSMiddleware,
        allow_origins=[
            "http://localhost:5173",
            "http://127.0.0.1:5173",
            "http://localhost:4173",
            "tauri://localhost",
        ],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=["X-Conversation-Id"],
    )

    application.include_router(agents_router)
    application.include_router(profile_router)
    application.include_router(settings_router)

    return application


app = create_app()
