from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from fastapi.responses import JSONResponse
from contextlib import asynccontextmanager
import os

_db_ok = False

@asynccontextmanager
async def lifespan(app: FastAPI):
    global _db_ok
    try:
        from web.app.db import get_pool
        get_pool()
        _db_ok = True
    except Exception as e:
        print(f"WARNING: DB unavailable at startup: {e}", flush=True)
    yield

app = FastAPI(title="Victorian Hansard", lifespan=lifespan)

_static_dir = os.path.join(os.path.dirname(__file__), "static")
app.mount("/static", StaticFiles(directory=_static_dir), name="static")

from web.app.routers import debates as debates_router
app.include_router(debates_router.router)

from web.app.routers import speakers as speakers_router
app.include_router(speakers_router.router)

from web.app.routers import search as search_router
app.include_router(search_router.router)

from web.app.routers import rag as rag_router
app.include_router(rag_router.router)

@app.get("/health")
def health():
    return JSONResponse({"status": "ok", "db": "ok" if _db_ok else "unavailable"})
