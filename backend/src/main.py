"""FastAPI application bootstrap."""

import asyncio
import logging
import sys
from contextlib import asynccontextmanager

import uvicorn
from fastapi import FastAPI
from fastapi.responses import JSONResponse
from fastapi.middleware.cors import CORSMiddleware

from src.api.router import api_router
from src.configs.config import config
from src.db.database import SessionLocal
from src.observability.health import get_readiness
from src.observability.middleware import ObservabilityMiddleware
from src.observability.security_headers import SecurityHeadersMiddleware
from src.services.operations import dispatch_lifecycle_outbox
from src.services.notifications import dispatch_notification_outbox


logger = logging.getLogger(__name__)


async def _lifecycle_outbox_worker() -> None:
    """Poll committed lifecycle events and recover expired processing leases."""
    while True:
        try:
            def dispatch() -> int:
                with SessionLocal() as db:
                    return dispatch_lifecycle_outbox(db, limit=25) + dispatch_notification_outbox(db, limit=25)

            processed = await asyncio.to_thread(dispatch)
            await asyncio.sleep(1 if processed else 15)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Lifecycle outbox worker pass failed")
            await asyncio.sleep(15)


@asynccontextmanager
async def _application_lifespan(_app: FastAPI):
    """Manage the outbox poller's startup and shutdown with the web app."""
    worker = None
    if "pytest" not in sys.modules:
        worker = asyncio.create_task(_lifecycle_outbox_worker())
    try:
        yield
    finally:
        if worker is not None:
            worker.cancel()
            try:
                await worker
            except asyncio.CancelledError:
                pass


def _frontend_origins() -> list[str]:
    """Return configured frontend origins with surrounding whitespace removed."""
    return [
        origin.strip()
        for origin in config.FRONTEND_ORIGINS.split(",")
        if origin.strip()
    ]


def create_app() -> FastAPI:
    """Create and configure the FastAPI application."""
    app = FastAPI(
        title="Food Ordering AI Agent",
        version="1.0.0",
        lifespan=_application_lifespan,
    )

    app.add_middleware(ObservabilityMiddleware)
    app.add_middleware(SecurityHeadersMiddleware)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=_frontend_origins(),
        allow_credentials=True,
        allow_methods=[
            "GET",
            "POST",
            "PATCH",
            "DELETE",
            "OPTIONS",
        ],
        allow_headers=[
            "Authorization",
            "Content-Type",
            "Accept",
            "X-Request-ID",
            "Idempotency-Key",
        ],
    )

    app.include_router(api_router)

    @app.get("/")
    def read_root():
        return {
            "status": "ok",
            "message": "Server is running.",
        }

    @app.get("/ready")
    def readiness():
        result = get_readiness()
        ready = result.get("status") == "ready"
        safe_result = {
            "status": "ready" if ready else "not_ready",
            "checks": {
                name: {"status": "ok" if check.get("status") == "ok" else "error"}
                for name, check in result.get("checks", {}).items()
                if isinstance(check, dict)
            },
        }
        return JSONResponse(status_code=200 if ready else 503, content=safe_result)

    @app.get("/health")
    def health_check():
        return {
            "status": "ok",
            "service": "ai-backend",
        }

    return app


app = create_app()


def main() -> None:
    """Run the application with the configured server settings."""
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    )

    logger.info(
        "Starting AI backend on port %s",
        config.PORT,
    )

    uvicorn.run(
        app,
        host="0.0.0.0",
        port=config.PORT,
    )


if __name__ == "__main__":
    main()
