"""FastAPI application entrypoint (single-process profile).

Boots the runtime (event bus + all workers + generator + monitor), exposes every
API, and serves the dashboard. One command - ``uvicorn app.main:app`` - runs the
entire system; the public demo needs nothing else.
"""
from __future__ import annotations

import os
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app import runtime
from app.routes import agents, data, demo, merchant, system
from shared.config import settings
from shared.logging import configure_logging, get_logger

configure_logging()
log = get_logger("app")

FRONTEND_DIR = os.path.join(os.path.dirname(os.path.dirname(__file__)), "frontend")


@asynccontextmanager
async def lifespan(app: FastAPI):
    seed = os.getenv("RAC_SEED", "1") == "1"
    await runtime.startup(seed=seed)
    yield
    await runtime.shutdown()


app = FastAPI(
    title="Reliable Agentic Commerce",
    description="AI agents should not execute operational actions unless their data and "
                "model dependencies are healthy. NDR recovery agent with data-aware guardrails.",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"],
)

# API routers (registered before the static mount so /api wins)
app.include_router(system.router)
app.include_router(data.router)
app.include_router(agents.router)
app.include_router(merchant.router)
app.include_router(demo.router)


@app.get("/config.json", include_in_schema=False)
async def config_json():
    return {"profile": settings.app_env, "model_version": settings.model_version}


# Serve the dashboard
if os.path.isdir(FRONTEND_DIR):
    @app.get("/", include_in_schema=False)
    async def index():
        return FileResponse(os.path.join(FRONTEND_DIR, "index.html"))

    app.mount("/", StaticFiles(directory=FRONTEND_DIR, html=True), name="frontend")
