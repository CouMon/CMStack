from contextlib import asynccontextmanager

import anyio
from fastapi import FastAPI
from fastapi.responses import FileResponse
from sqlalchemy import text
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.staticfiles import StaticFiles

from cmstack.database import make_engine, session_factory
from cmstack.errors import install_errors, problem
from cmstack.modules import load_modules

from . import __version__
from .schemas import Problem


class SPAFiles(StaticFiles):
    async def get_response(self, path, scope):
        try:
            return await super().get_response(path, scope)
        except StarletteHTTPException as exc:
            # Unknown assets and API paths must retain their actual 404 status.
            if (
                exc.status_code == 404
                and "." not in path
                and not path.startswith(("api", "health"))
            ):
                return FileResponse(self.directory / "index.html")
            raise


def create_application(settings, catalog, schema_heads, title="CMStack Application"):
    expected_heads = set(schema_heads)

    @asynccontextmanager
    async def lifespan(app):
        anyio.to_thread.current_default_thread_limiter().total_tokens = 8
        engine = make_engine(settings)
        app.state.engine = engine
        app.state.sessions = session_factory(engine)
        app.state.db_slots = anyio.Semaphore(engine.pool.size())
        app.state.db_cleanup = anyio.CapacityLimiter(engine.pool.size())
        app.state.sqlite_writer = anyio.Semaphore(1) if engine.dialect.name == "sqlite" else None
        with engine.connect() as connection:
            if (
                set(connection.scalars(text("select version_num from alembic_version")))
                != expected_heads
            ):
                raise RuntimeError("Database migration required before starting the API")
        if "auth" in settings.enabled_modules:
            from .auth.router import LoginLimiter

            app.state.login_limiter = LoginLimiter()
        try:
            yield
        finally:
            engine.dispose()

    errors = {
        status: {"model": Problem, "content": {"application/problem+json": {}}}
        for status in (401, 403, 404, 409, 413, 422, 429, 503)
    }
    app = FastAPI(
        title=title,
        version=__version__,
        lifespan=lifespan,
        docs_url=None if settings.production else "/docs",
        redoc_url=None,
        openapi_url=None if settings.production else "/openapi.json",
        responses=errors,
    )
    app.state.settings = settings
    name = "cmstack_session" if settings.app_id == "reference" else f"cmstack_{settings.app_id}"
    app.state.cookie_name = f"__Host-{name}" if settings.production else name
    install_errors(app)
    load_modules(app, catalog, settings.enabled_modules)

    original_openapi = app.openapi

    def contract():
        schema = original_openapi()
        schema["components"].setdefault("securitySchemes", {})["sessionCookie"] = {
            "type": "apiKey",
            "in": "cookie",
            "name": app.state.cookie_name,
            "description": "Revocable database session; browser credentials are same-origin. Production uses a Secure __Host- cookie.",
        }
        for path, methods in schema["paths"].items():
            for method, operation in methods.items():
                if path.startswith("/api/") and path != "/api/v1/auth/login":
                    operation["security"] = [{"sessionCookie": []}]
                    if method in {"post", "patch", "put", "delete"}:
                        operation["x-cmstack-csrf-header"] = "X-CSRF-Token"
                for status, response in operation.get("responses", {}).items():
                    if status.isdigit() and int(status) >= 400:
                        response["content"] = {
                            "application/problem+json": {
                                "schema": {"$ref": "#/components/schemas/Problem"}
                            }
                        }
        return schema

    app.openapi = contract

    @app.get("/health/live", operation_id="health_live")
    def live():
        return {"status": "ok"}

    @app.get("/health/ready", operation_id="health_ready")
    def ready():
        with app.state.engine.connect() as connection:
            if (
                set(connection.scalars(text("select version_num from alembic_version")))
                != expected_heads
            ):
                raise RuntimeError("Schema mismatch")
        return {"status": "ready"}

    @app.exception_handler(Exception)
    async def unavailable(request, exc):
        import logging

        logging.getLogger("cmstack").exception("Request failed: %s", request.state.request_id)
        return problem(503, "service_unavailable", "Request could not be completed", request)

    if settings.static_dir:
        app.mount("/", SPAFiles(directory=settings.static_dir, html=True), name="static")
    return app
