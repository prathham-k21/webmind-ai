"""FastAPI application entry point for WebMind AI 2.0."""

from contextlib import asynccontextmanager
import logging
import uuid

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware

from app.api.routes.ask import router as ask_router
from app.api.routes.auth import router as auth_router
from app.api.routes.crawl_jobs import router as crawl_jobs_router
from app.api.routes.documents import router as documents_router
from app.api.routes.health import health_router, system_router
from app.api.routes.projects import router as projects_router
from app.api.routes.reports import router as reports_router
from app.api.routes.sources import router as sources_router
from app.api.routes.workspaces import router as workspaces_router
from app.core.config import Settings, get_settings
from app.core.exceptions import register_exception_handlers
from app.core.logging import configure_logging


def create_app(settings: Settings | None = None) -> FastAPI:
    """Construct and configure the FastAPI application instance."""
    resolved_settings = settings or get_settings()
    configure_logging(resolved_settings.LOG_LEVEL)
    logger = logging.getLogger("webmind.app")

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        logger.info(
            "Starting WebMind AI 2.0 backend",
            extra={
                "version": resolved_settings.APP_VERSION,
                "environment": resolved_settings.ENVIRONMENT,
            },
        )
        yield
        logger.info("Shutting down WebMind AI 2.0 backend")

    application = FastAPI(
        title=resolved_settings.APP_NAME,
        version=resolved_settings.APP_VERSION,
        lifespan=lifespan,
    )

    application.add_middleware(
        CORSMiddleware,
        allow_origins=resolved_settings.CORS_ORIGINS,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @application.middleware("http")
    async def attach_request_id(request: Request, call_next):
        request_id = request.headers.get("X-Request-ID") or str(uuid.uuid4())
        request.state.request_id = request_id
        response = await call_next(request)
        response.headers["X-Request-ID"] = request_id
        return response

    register_exception_handlers(application)

    # Expose root /health for container healthchecks and /api/v1/* for API clients.
    application.include_router(health_router)
    application.include_router(health_router, prefix=resolved_settings.API_V1_PREFIX)
    application.include_router(system_router, prefix=resolved_settings.API_V1_PREFIX)
    application.include_router(auth_router, prefix=resolved_settings.API_V1_PREFIX)
    application.include_router(workspaces_router, prefix=resolved_settings.API_V1_PREFIX)
    application.include_router(projects_router, prefix=resolved_settings.API_V1_PREFIX)
    application.include_router(sources_router, prefix=resolved_settings.API_V1_PREFIX)
    application.include_router(documents_router, prefix=resolved_settings.API_V1_PREFIX)
    application.include_router(crawl_jobs_router, prefix=resolved_settings.API_V1_PREFIX)
    application.include_router(ask_router, prefix=resolved_settings.API_V1_PREFIX)
    application.include_router(reports_router, prefix=resolved_settings.API_V1_PREFIX)

    return application


def get_application() -> FastAPI:
    """Lazy ASGI app wrapper used by Uvicorn when importing app.main:app."""
    return create_app()


app = create_app()
