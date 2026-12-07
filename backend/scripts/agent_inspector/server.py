"""Standalone developer process. Never mount on the platform API."""

from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated, Literal

from fastapi import Depends, FastAPI, Query
from fastapi.staticfiles import StaticFiles
from starlette.middleware.trustedhost import TrustedHostMiddleware

from short_drama.core.config import Settings
from short_drama.db.session import build_engine
from short_drama.schemas.base import Identifier

from . import store


def create_app():
    @asynccontextmanager
    async def lifespan(app):
        engine = build_engine(Settings())
        app.state.engine = engine
        try:
            yield
        finally:
            engine.dispose()

    app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])

    @app.middleware("http")
    async def local_headers(request, call_next):
        response = await call_next(request)
        response.headers.update(
            {
                "Cache-Control": "no-store",
                "X-Content-Type-Options": "nosniff",
                "Referrer-Policy": "no-referrer",
                "Content-Security-Policy": "default-src 'self'; object-src 'none'; "
                "frame-ancestors 'none'; base-uri 'none'; form-action 'none'",
            }
        )
        return response

    def connection():
        with app.state.engine.connect() as db:
            db.exec_driver_sql("START TRANSACTION READ ONLY")
            yield db

    DB = Annotated[object, Depends(connection)]

    @app.get("/api/conversations")
    def conversations(
        db: DB,
        q: Annotated[str, Query(max_length=120)] = "",
        offset: Annotated[int, Query(ge=0)] = 0,
    ):
        return store.conversations(db, q.strip(), offset)

    @app.get("/api/conversations/{cid}")
    def conversation(db: DB, cid: Identifier):
        return store.conversation(db, cid)

    @app.get("/api/conversations/{cid}/messages/{mid}")
    def message(db: DB, cid: Identifier, mid: Identifier):
        return store.message(db, cid, mid)

    @app.get("/api/conversations/{cid}/runs/{rid}")
    def timeline(db: DB, cid: Identifier, rid: Identifier):
        return store.timeline(db, cid, rid)

    @app.get("/api/conversations/{cid}/runs/{rid}/{kind}/{item}")
    def detail(
        db: DB,
        cid: Identifier,
        rid: Identifier,
        kind: Literal["model", "tool", "event"],
        item: Identifier,
    ):
        return store.detail(db, cid, rid, kind, item)

    app.mount("/", StaticFiles(directory=Path(__file__).with_name("static"), html=True))
    return app
