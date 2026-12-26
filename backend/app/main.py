import logging
from time import monotonic

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm.exc import StaleDataError
from starlette.exceptions import HTTPException

from app.api.v1.endpoints.health import list_models
from app.api.v1.router import api_router
from app.core.config import settings
from app.core.rate_limit import allow_ip
from app.shared.llm import LLMConfigError, LLMError

logger = logging.getLogger("uvicorn.error.prepgenius")
if settings.SENTRY_DSN:
    import sentry_sdk

    # Explicit, category-only reports. Never forward request bodies or provider errors.
    sentry_sdk.init(
        dsn=settings.SENTRY_DSN,
        environment=settings.ENVIRONMENT,
        default_integrations=False,
        auto_enabling_integrations=False,
        send_default_pii=False,
        max_breadcrumbs=0,
    )


def report_failure(exc):
    if settings.SENTRY_DSN:
        sentry_sdk.capture_message("Backend failure: " + type(exc).__name__, level="error")


app = FastAPI(title=settings.PROJECT_NAME, version="2.0.0")


def failure(code, message, headers=None):
    return JSONResponse({"detail": message, "status": code}, status_code=code, headers=headers)


@app.exception_handler(HTTPException)
async def http_error(request, exc):
    return failure(exc.status_code, exc.detail, exc.headers)


@app.exception_handler(RequestValidationError)
async def invalid(request, exc):
    return failure(422, [{"loc": e["loc"], "msg": e["msg"], "type": e["type"]} for e in exc.errors()])


@app.exception_handler(LLMError)
@app.exception_handler(LLMConfigError)
@app.exception_handler(SQLAlchemyError)
@app.exception_handler(StaleDataError)
async def unavailable(request, exc):
    logger.warning("Request failed (%s)", type(exc).__name__)
    if isinstance(exc, (IntegrityError, StaleDataError)):
        return failure(409, "Record changed. Reload and try again.")
    report_failure(exc)
    return failure(503, "Service temporarily unavailable. Please try again.")


@app.middleware("http")
async def guard(request: Request, call_next):
    start = monotonic()
    if request.client and not allow_ip(request.client.host):
        return failure(429, "Request limit exceeded.", {"Retry-After": "60"})
    limit = (
        settings.max_upload_size_bytes + 65536
        if request.url.path.endswith("/resumes/analyze")
        else 131072
    )
    too_large = failure(413, "Request body too large.")
    length = request.headers.get("content-length", "0")
    if not length.isdigit() or len(length) > 12 or int(length) > limit:
        return too_large
    if request.method in ("POST", "PATCH", "PUT", "DELETE"):
        # Bound chunked uploads too, before multipart parsing or disk spooling.
        data = bytearray()
        async for chunk in request.stream():
            if len(data) + len(chunk) > limit:
                return too_large
            data.extend(chunk)
        request._body = bytes(data)
    try:
        response = await call_next(request)
    except Exception as exc:
        logger.error("Unexpected failure (%s)", type(exc).__name__)
        report_failure(exc)
        return failure(500, "Internal server error.")
    logger.info(
        "%s %s %d %.3fs",
        request.method,
        getattr(request.scope.get("route"), "path", "unknown"),
        response.status_code,
        monotonic() - start,
    )
    response.headers["Cache-Control"] = "no-store"
    return response


app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
    allow_headers=["Authorization", "Content-Type"],
)
app.include_router(api_router, prefix=settings.API_V1_STR)
app.get("/v1/models", include_in_schema=False)(list_models)


@app.get("/health", tags=["Health"])
def root_health():
    return {"status": "healthy", "app": settings.PROJECT_NAME, "version": app.version}
