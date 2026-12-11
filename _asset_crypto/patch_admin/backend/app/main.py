"""FastAPI application entrypoint for PokeMew Patch / CDN & Asset Encryption Admin."""

from __future__ import annotations

import logging
import os
import secrets
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import func, select

from .config import settings
from .database import SessionLocal, engine, init_db
from .models import AdminUser, Channel, GameServer
from .pmac_service import pmac_service
from .routers import auth, cdn, dashboard, game_api, gameplay, keys, liveops, releases
from .security import hash_password

logger = logging.getLogger("pmac.admin")


def bootstrap_initial_data() -> None:
    init_db()
    with SessionLocal() as db:
        # 1. Default distribution channels
        for name, desc in (
            ("prod", "Kênh chính thức cho người chơi (Production)"),
            ("staging", "Kênh kiểm thử nội bộ trước khi phát hành"),
        ):
            if db.get(Channel, name) is None:
                db.add(Channel(name=name, description=desc))

        # 2. Seed initial sample servers if game_servers table is empty
        srv_count = int(db.scalar(select(func.count(GameServer.id))) or 0)
        if srv_count == 0:
            db.add_all(
                [
                    GameServer(
                        server_code="S1",
                        name="S1 - Khởi Nguyên",
                        host="127.0.0.1",
                        port=9001,
                        channel="prod",
                        status="online",
                        badge="hot",
                        sort_order=10,
                    ),
                    GameServer(
                        server_code="S2",
                        name="S2 - Phượng Hoàng",
                        host="127.0.0.1",
                        port=9002,
                        channel="prod",
                        status="online",
                        badge="new",
                        sort_order=20,
                    ),
                ]
            )

        # 3. Sync PMAC keyring metadata (fingerprints only — zero secrets in DB)
        keys.sync_keys_metadata(db)

        # 3. Initial admin account if no users exist yet
        user_count = int(db.scalar(select(func.count(AdminUser.id))) or 0)
        if user_count == 0:
            pw = settings.admin_password
            if not pw:
                if settings.is_production:
                    raise RuntimeError("ADMIN_PASSWORD must be set on first production boot")
                alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz23456789"
                pw = "".join(secrets.choice(alphabet) for _ in range(20))
                pw_file = settings.data_dir / "initial_admin_password.txt"
                pw_file.write_text(
                    f"username={settings.admin_username}\npassword={pw}\n",
                    encoding="utf-8",
                )
                logger.warning(
                    "Created initial admin '%s'. Password written to: %s (change after login!)",
                    settings.admin_username,
                    pw_file,
                )
            db.add(
                AdminUser(
                    username=settings.admin_username,
                    password_hash=hash_password(pw),
                    role="admin",
                    is_active=True,
                )
            )
        db.commit()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    bootstrap_initial_data()
    logger.info(
        "PokeMew Patch Admin started | env=%s | crypto=%s | active_key_id=%d",
        settings.env,
        pmac_service.backend_name,
        pmac_service.get_active_key_id(),
    )
    yield
    engine.dispose()


app = FastAPI(
    title="PokeMew Patch & PMAC v1 Asset Admin",
    version="1.0.0",
    description="Release management, automatic RFC 8439 ChaCha20+Poly1305 asset encryption, key rotation, rollback, and CDN server.",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth.router)
app.include_router(keys.router)
app.include_router(releases.router)
app.include_router(dashboard.router)
app.include_router(liveops.router)
app.include_router(game_api.router)
app.include_router(gameplay.router)
app.include_router(cdn.router)


@app.get("/api/health", tags=["health"])
def health() -> dict:
    return {
        "status": "ok",
        "crypto_backend": pmac_service.backend_name,
        "active_key_id": pmac_service.get_active_key_id(),
    }


# Serve built React SPA from frontend/dist when present (single-server mode)
_dist = settings.frontend_dist_dir
if _dist.is_dir() and (_dist / "index.html").is_file():
    _assets = _dist / "assets"
    if _assets.is_dir():
        app.mount("/assets", StaticFiles(directory=str(_assets)), name="spa-assets")

    @app.get("/play", include_in_schema=False)
    @app.get("/play/{sub_path:path}", include_in_schema=False)
    def serve_game_client(sub_path: str = ""):
        play_html = _dist / "play.html"
        if play_html.is_file():
            return FileResponse(str(play_html))
        raise HTTPException(status_code=404, detail="Game client not built yet (run npm run build)")

    @app.get("/{full_path:path}", include_in_schema=False)
    def serve_spa(full_path: str):
        if full_path.startswith("api/") or full_path.startswith("cdn/"):
            raise HTTPException(status_code=404, detail="Not found")
        dist_root = _dist.resolve()
        candidate = (dist_root / full_path).resolve()
        if (
            full_path
            and candidate.is_file()
            and str(candidate).startswith(str(dist_root) + os.sep)
        ):
            return FileResponse(str(candidate))
        return FileResponse(str(_dist / "index.html"))
