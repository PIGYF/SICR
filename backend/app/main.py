from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import text

from app.auth import ensure_bootstrap_admins
from app.config import Settings, settings as default_settings
from app.database import get_session_factory, init_db
from app.routers import auth_router, import_admin_router, sicr_router, supply_router, workflow_router


def create_app(cfg: Settings | None = None) -> FastAPI:
    app_settings = cfg or default_settings

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        init_db(app_settings.db_path)
        factory = get_session_factory()
        with factory() as db:
            ensure_bootstrap_admins(db, app_settings)
        yield

    app = FastAPI(
        title="SICR Management Platform",
        version="1.0.0",
        lifespan=lifespan,
    )
    app.state.settings = app_settings

    @app.get("/health", tags=["system"])
    def health():
        factory = get_session_factory()
        with factory() as db:
            mode = db.execute(text("PRAGMA journal_mode")).scalar()
        return JSONResponse(
            {
                "status": "ok",
                "app": "sicr",
                "auth_mode": app_settings.auth_mode,
                "db_journal_mode": mode,
            }
        )

    app.include_router(auth_router.router)
    app.include_router(sicr_router.router)
    app.include_router(workflow_router.router)
    app.include_router(supply_router.router)
    app.include_router(import_admin_router.router)

    static_dir: Path = app_settings.static_dir
    if static_dir.exists() and (static_dir / "index.html").exists():
        assets_dir = static_dir / "assets"
        if assets_dir.exists():
            app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="assets")
            # Also serve when accessed directly with base_path prefix (without Nginx stripping)
            if app_settings.base_path:
                app.mount(
                    f"{app_settings.base_path}/assets",
                    StaticFiles(directory=str(assets_dir)),
                    name="prefixed_assets",
                )

        index_html = static_dir / "index.html"

        @app.get("/", include_in_schema=False)
        def serve_root():
            return FileResponse(index_html)

        @app.get("/{full_path:path}", include_in_schema=False)
        def serve_spa(full_path: str):
            if full_path.startswith("api/") or full_path == "api":
                raise HTTPException(status_code=404, detail="API endpoint not found")
            candidate = (static_dir / full_path).resolve()
            if candidate.is_file() and static_dir.resolve() in candidate.parents:
                return FileResponse(candidate)
            return FileResponse(index_html)

    return app


app = create_app()
