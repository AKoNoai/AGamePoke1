"""Application configuration loaded from environment variables (and optional .env)."""

from __future__ import annotations

import os
import secrets
from dataclasses import dataclass
from pathlib import Path
from typing import List


def _load_dotenv(env_path: Path) -> None:
    if not env_path.is_file():
        return
    for raw in env_path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        k = k.strip()
        v = v.strip().strip('"').strip("'")
        if k and k not in os.environ:
            os.environ[k] = v


_BACKEND_DIR = Path(__file__).resolve().parent.parent
_PROJECT_DIR = _BACKEND_DIR.parent
_load_dotenv(_PROJECT_DIR / ".env")


def _resolve_dir(raw: str, base: Path) -> Path:
    p = Path(raw)
    return p if p.is_absolute() else (base / p).resolve()


@dataclass(frozen=True)
class Settings:
    env: str
    database_url: str
    data_dir: Path
    storage_dir: Path
    keyring_path: Path
    cdn_base_url: str
    jwt_secret: str
    jwt_expire_minutes: int
    admin_username: str
    admin_password: str
    cors_origins: List[str]
    max_upload_bytes: int
    import_allowed_roots: List[Path]
    frontend_dist_dir: Path
    pmac_tools_dir: Path
    source_keyring_seed: Path | None

    @property
    def is_production(self) -> bool:
        return self.env.lower() == "production"


def load_settings() -> Settings:
    env = os.environ.get("PMAC_ENV", "development").strip()
    data_dir = _resolve_dir(os.environ.get("DATA_DIR", "./data"), _PROJECT_DIR)
    storage_dir = _resolve_dir(os.environ.get("STORAGE_DIR", "./storage"), _PROJECT_DIR)
    data_dir.mkdir(parents=True, exist_ok=True)
    storage_dir.mkdir(parents=True, exist_ok=True)

    raw_db = os.environ.get("DATABASE_URL", "").strip()
    if not raw_db:
        raw_db = f"sqlite:///{(data_dir / 'patch_admin.db').as_posix()}"
    elif raw_db.startswith("sqlite:///./"):
        rel = raw_db[len("sqlite:///./") :]
        raw_db = f"sqlite:///{(_PROJECT_DIR / rel).resolve().as_posix()}"

    keyring_path = _resolve_dir(
        os.environ.get("KEYRING_PATH", str(data_dir / "pmac_key.json")),
        _PROJECT_DIR,
    )

    jwt_secret = os.environ.get("JWT_SECRET", "").strip()
    if not jwt_secret:
        if env.lower() == "production":
            raise RuntimeError("JWT_SECRET must be set when PMAC_ENV=production")
        secret_file = data_dir / "jwt_secret.key"
        if secret_file.is_file():
            jwt_secret = secret_file.read_text(encoding="ascii").strip()
        else:
            jwt_secret = secrets.token_urlsafe(48)
            secret_file.write_text(jwt_secret + "\n", encoding="ascii")

    cors_raw = os.environ.get("CORS_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173")
    cors_origins = [x.strip() for x in cors_raw.split(",") if x.strip()]

    roots_raw = os.environ.get("IMPORT_ALLOWED_ROOTS", "")
    import_roots = [Path(x.strip()).resolve() for x in roots_raw.split(",") if x.strip()]

    max_mib = int(os.environ.get("MAX_UPLOAD_MIB", "2048"))

    # Locate shared pmac_crypto.py / pmac_tool.py (supports both local workspace and Docker image)
    candidates = [
        _PROJECT_DIR.parent / "tools",
        _BACKEND_DIR / "pmac_tools",
        Path("/app/pmac_tools"),
    ]
    tools_dir = next((c for c in candidates if (c / "pmac_crypto.py").is_file()), candidates[0])

    seed_candidate = _PROJECT_DIR.parent / "pmac_key.json"
    source_seed = seed_candidate if seed_candidate.is_file() else None

    return Settings(
        env=env,
        database_url=raw_db,
        data_dir=data_dir,
        storage_dir=storage_dir,
        keyring_path=keyring_path,
        cdn_base_url=os.environ.get("CDN_BASE_URL", "").strip().rstrip("/"),
        jwt_secret=jwt_secret,
        jwt_expire_minutes=int(os.environ.get("JWT_EXPIRE_MINUTES", "720")),
        admin_username=os.environ.get("ADMIN_USERNAME", "admin").strip() or "admin",
        admin_password=os.environ.get("ADMIN_PASSWORD", "").strip(),
        cors_origins=cors_origins,
        max_upload_bytes=max_mib * 1024 * 1024,
        import_allowed_roots=import_roots,
        frontend_dist_dir=_PROJECT_DIR / "frontend" / "dist",
        pmac_tools_dir=tools_dir,
        source_keyring_seed=source_seed,
    )


settings = load_settings()
