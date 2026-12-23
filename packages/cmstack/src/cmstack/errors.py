import logging
import uuid

import anyio
from fastapi import HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.middleware.base import BaseHTTPMiddleware

logger = logging.getLogger("cmstack")


def problem(status: int, code: str, detail: str, request: Request, errors=None):
    body = {
        "type": f"urn:cmstack:problem:{code}",
        "title": code.replace("_", " "),
        "status": status,
        "detail": detail,
        "code": code,
        "request_id": getattr(request.state, "request_id", "unknown"),
    }
    if errors is not None:
        body["errors"] = errors
    return JSONResponse(
        body,
        status_code=status,
        media_type="application/problem+json",
        headers={
            "X-Request-ID": body["request_id"],
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )


class RequestContext(BaseHTTPMiddleware):
    async def dispatch(self, request, call_next):
        request.state.request_id = uuid.uuid4().hex
        if request.method in {"POST", "PUT", "PATCH", "DELETE"}:
            if request.headers.get("origin") != request.app.state.settings.origin:
                return problem(403, "origin_rejected", "Request origin is not allowed", request)
        # Bound JSON bodies before validation; reject chunked uploads beyond this limit too.
        stream_limit = getattr(request.app.state, "streaming_bodies", {}).get(
            (request.method, request.url.path)
        )
        if stream_limit:
            receive = request._receive
            received = 0

            async def bounded_receive():
                nonlocal received
                message = await receive()
                received += len(message.get("body", b""))
                if received > stream_limit:
                    reject(413, "body_too_large", "Upload exceeds configured size limit")
                return message

            request._receive = bounded_receive
        elif request.method in {"POST", "PUT", "PATCH"}:
            size = 0
            chunks = []
            async for chunk in request.stream():
                size += len(chunk)
                if size > 65536:
                    return problem(413, "body_too_large", "Maximum body size is 64 KiB", request)
                chunks.append(chunk)
            request._body = b"".join(chunks)
        gate = getattr(request.app.state, "sqlite_writer", None)
        independent = (request.method, request.url.path) in getattr(
            request.app.state, "independent_transactions", set()
        )
        if gate is not None and not stream_limit and not independent and request.method in {"POST", "PUT", "PATCH", "DELETE"}:
            try:
                # Wait before allocating a DB session: SQLite permits only one writer.
                with anyio.fail_after(5):
                    await gate.acquire()
            except TimeoutError:
                return problem(503, "write_capacity", "Write queue is busy; retry later", request)
            try:
                response = await call_next(request)
            finally:
                gate.release()
        else:
            response = await call_next(request)
        response.headers["X-Request-ID"] = request.state.request_id
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "same-origin"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; frame-ancestors 'none'; object-src 'none'; base-uri 'self'"
        )
        if request.url.path.startswith("/api"):
            response.headers["Cache-Control"] = "no-store"
        return response


def install_errors(app):
    app.add_middleware(RequestContext)

    @app.exception_handler(StarletteHTTPException)
    async def http_error(request, exc):
        detail = (
            exc.detail
            if isinstance(exc.detail, dict)
            else {"code": "http_error", "message": str(exc.detail)}
        )
        response = problem(exc.status_code, detail["code"], detail["message"], request)
        if exc.headers:
            response.headers.update(exc.headers)
        return response

    @app.exception_handler(RequestValidationError)
    async def validation_error(request, exc):
        # Do not echo input values (including passwords) in validation errors.
        errors = [
            {"path": list(e["loc"]), "message": e["msg"], "code": e["type"]} for e in exc.errors()
        ]
        return problem(422, "validation_error", "Invalid request", request, errors)


def reject(status, code, message):
    raise HTTPException(status, {"code": code, "message": message})
