from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from starlette.concurrency import run_in_threadpool

from .config import settings
from .migrate import upgrade_to_head
from .routers import assets, auth, categories, goals, reports, transactions, wallets


@asynccontextmanager
async def lifespan(_: FastAPI):
    # Migrasi otomatis: setiap start, skema database dinaikkan ke versi terbaru (alembic upgrade head).
    # Matikan dengan AUTO_MIGRATE=false bila migrasi dijalankan terpisah di pipeline deploy.
    if settings.auto_migrate:
        await run_in_threadpool(upgrade_to_head)
    yield


app = FastAPI(title="CatatUang API", version="0.2.0", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_origin_regex=settings.cors_origin_regex or None,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

for r in (auth, categories, transactions, wallets, assets, goals, reports):
    app.include_router(r.router)


@app.get("/api/health")
def health():
    return {"status": "ok"}
