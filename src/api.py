import os
import threading
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from slowapi import Limiter, _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded
from slowapi.util import get_remote_address

from .config import BUDGET
from .crag import answer
from .graph import Vectors, connect, meta
from .retriever import neighbors, retrieve

lock = threading.Lock()
limiter = Limiter(key_func=get_remote_address)


@asynccontextmanager
async def lifespan(app):
    db = connect()
    app.state.db = db
    if os.getenv("EMBEDDED_DEMO") == "1":
        if os.getenv("QDRANT_URL") or not meta(db, "ready"):
            raise RuntimeError("Embedded demo requires local vectors and no QDRANT_URL")
        app.state.vectors = Vectors(offline=True)
        vectors = app.state.vectors
        expected = db.execute("SELECT count(*) FROM chunks").fetchone()[0]
        if not expected or vectors.client.count(vectors.name).count != expected:
            raise RuntimeError("Incomplete embedded Qdrant index")
    else:
        app.state.vectors = Vectors() if meta(db, "ready") else None
    if os.getenv("HOSTED_DEMO") == "1":
        if (
            not app.state.vectors
            or not os.getenv("QDRANT_URL")
            or not os.getenv("QDRANT_API_KEY")
        ):
            raise RuntimeError("A populated Qdrant Cloud snapshot is required")
        app.state.vectors.use_snapshot(db)
    yield
    if app.state.vectors:
        app.state.vectors.client.close()
    db.close()


app = FastAPI(title="Tracegraph", lifespan=lifespan)
app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)
app.add_middleware(
    CORSMiddleware,
    allow_origins=os.getenv("FRONTEND_ORIGIN", "").split(","),
    allow_methods=["GET", "POST"],
    allow_headers=["Content-Type"],
)


def enabled():
    return bool(os.getenv("GEMINI_MODEL") and os.getenv("GEMINI_API_KEY"))


@app.get("/healthz")
async def health():
    return {"status": "ok"}


@app.get("/api/index")
def info():
    with lock:
        db = app.state.db
        repo = meta(db, "repo")
        return dict(
            repo=repo.removeprefix("https://github.com/")
            if repo.startswith("https://")
            else Path(repo).name,
            commit=meta(db, "commit"),
            files=db.execute("SELECT count(*) FROM files").fetchone()[0],
            chunks=db.execute("SELECT count(*) FROM chunks").fetchone()[0],
            edges=db.execute("SELECT count(*) FROM edges").fetchone()[0],
            dense=bool(app.state.vectors),
            storage="remote"
            if app.state.vectors and os.getenv("QDRANT_URL")
            else "local",
            generation=enabled(),
            budget=BUDGET,
            suggestions=[
                r[0]
                for r in db.execute(
                    """SELECT src FROM edges WHERE confidence='RESOLVED_STATIC'
                    AND src NOT LIKE '%test%' AND kind='CALLS'
                    AND EXISTS (SELECT 1 FROM chunks WHERE symbol=src AND name NOT GLOB '__*')
                    GROUP BY src ORDER BY count(*) DESC,src LIMIT 4"""
                )
            ],
        )


class Query(BaseModel):
    question: str = Field(min_length=1, max_length=500)
    rerank: bool = False
    generate: bool = False


@app.post("/api/search")
@limiter.limit(os.getenv("RATE_LIMIT", "10/minute"))
def search(request: Request, query: Query):
    if not lock.acquire(timeout=5):
        raise HTTPException(429, "Index busy. Retry shortly.")
    try:
        db = app.state.db
        vectors = app.state.vectors
        if query.generate:
            if not enabled():
                raise HTTPException(409, "Generation is disabled")
            result = answer(db, query.question, vectors)
        else:
            result = dict(
                status="SEARCH",
                evidence=retrieve(
                    db, query.question, vectors, 5 if query.rerank else 4
                ),
            )
        symbols = list(dict.fromkeys(r["symbol"] for r in result["evidence"]))
        edges = {}
        for s in symbols:
            for _, e in neighbors(db, s):
                edges[tuple(e.values())] = e
        return dict(**result, edges=list(edges.values())[:80])
    except ValueError as error:
        if str(error).startswith("Use a question"):
            raise HTTPException(422, str(error))
        raise HTTPException(502, "Unable to validate the model response")
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(
            503,
            "Search unavailable. Check index, model files and provider configuration.",
        )
    finally:
        lock.release()


app.mount(
    "/",
    StaticFiles(directory=Path(__file__).resolve().parents[1] / "frontend", html=True),
    name="ui",
)
