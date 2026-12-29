"""FastAPI application entrypoint."""
import asyncio
import logging
from contextlib import asynccontextmanager
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from app.core.config import settings
from app.core.database import SessionLocal, engine
from app.models import Base
from app.api import api_router
from app.services import daily, online

logger = logging.getLogger("fiyox")


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Dev convenience: auto-create tables on SQLite. In prod use Alembic migrations.
    if settings.is_sqlite:
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
    # Email deliverability guard: many hosts (Render included) block outbound
    # SMTP ports, so a prod deployment configured with SMTP but no Resend key
    # will silently fail or hang when sending verification / sign-in / reset
    # codes. Warn loudly at startup so it's caught before users are.
    if settings.ENV == "prod" and settings.SMTP_HOST and not settings.RESEND_API_KEY:
        logger.warning(
            "Email is configured via SMTP (%s) but RESEND_API_KEY is not set. "
            "Many hosts block outbound SMTP, which delays or drops verification "
            "and sign-in codes. Set RESEND_API_KEY to send over HTTPS instead.",
            settings.SMTP_HOST)
    # Auth-integrity guard: the JWT signing key must never be the built-in
    # default in production, or anyone could forge a token for any user/school.
    if settings.ENV == "prod" and settings.SECRET_KEY == "change-me-in-prod":
        logger.error(
            "SECRET_KEY is still the built-in default in production. Set a strong, "
            "secret SECRET_KEY immediately and rotate it — tokens are forgeable "
            "until you do.")
    loops = []
    if settings.ENV == "prod":
        # each proprietor's morning summary
        loops.append(asyncio.create_task(daily.run_forever(SessionLocal)))
        if settings.PAYSTACK_SECRET_KEY:
            # look again at open checkouts and compare each day with Paystack
            loops.append(asyncio.create_task(online.run_forever(SessionLocal)))
    yield
    for loop in loops:
        loop.cancel()


app = FastAPI(title=settings.APP_NAME, version="0.1.0", lifespan=lifespan)

def _cors_origins() -> list[str]:
    """FRONTEND_ORIGIN may hold one origin or a comma-separated list.
    Trailing slashes are stripped — 'https://x.vercel.app/' and
    'https://x.vercel.app' must both work, since a stray slash would
    otherwise silently break every browser preflight.
    """
    raw = (settings.FRONTEND_ORIGIN or "*").strip()
    if raw == "*":
        return ["*"]
    origins = []
    for part in raw.split(","):
        o = part.strip().rstrip("/")
        if o:
            origins.append(o)
    return origins or ["*"]


_origins = _cors_origins()

app.add_middleware(
    CORSMiddleware,
    allow_origins=_origins,
    # Vercel gives every deployment a preview URL; allow those too so testing
    # from a preview build does not fail with an opaque "Failed to fetch".
    allow_origin_regex=None if _origins == ["*"] else r"https://.*\.vercel\.app",
    allow_credentials=True,
    allow_methods=["GET", "POST", "PATCH", "PUT", "DELETE", "OPTIONS"],
    allow_headers=["*"],
    expose_headers=["Content-Disposition"],   # so the browser can name PDFs
    max_age=3600,                              # cache preflights for an hour
)


@app.middleware("http")
async def _no_store(request: Request, call_next):
    """Schools share computers: the browser must not keep its own copy of pupil
    records, report cards or exports after someone signs out."""
    response = await call_next(request)
    if request.url.path.startswith("/api/"):
        response.headers.setdefault("Cache-Control", "no-store")
    return response


app.include_router(api_router)


@app.get("/")
async def root():
    return {"app": settings.APP_NAME, "version": "0.1.0", "docs": "/docs"}
