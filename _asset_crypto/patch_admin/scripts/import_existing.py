#!/usr/bin/env python3
"""
Fast local CLI to bulk-import an existing asset folder (e.g. D:\\PokeMew_Assets_Original
or D:\\PokeMew_Assets_Encrypted) straight into the Patch Admin DB & deduplicated blob store.

Usage:
  python scripts/import_existing.py --version 73.0.274 --src D:\\PokeMew_Assets_Encrypted --publish prod
"""

from __future__ import annotations

import argparse
import os
import sys
import time
from pathlib import Path

_PROJECT_DIR = Path(__file__).resolve().parent.parent
_BACKEND_DIR = _PROJECT_DIR / "backend"
if str(_BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(_BACKEND_DIR))

from sqlalchemy import select  # noqa: E402

from app.database import SessionLocal  # noqa: E402
from app.main import bootstrap_initial_data  # noqa: E402
from app.models import Channel, Release, ReleaseAsset, utcnow  # noqa: E402
from app.pmac_service import pmac_service  # noqa: E402
from app.routers.releases import _refresh_release_totals, _upsert_asset  # noqa: E402
from app.security import sanitize_rel_path, write_audit  # noqa: E402

_SKIP_EXTS = {".so", ".dex", ".apk", ".jar", ".zip", ".tsv", ".tmp", ".pmac_tmp", ".jks", ".keystore"}


def main() -> int:
    ap = argparse.ArgumentParser(description="Bulk-import assets into PokeMew Patch Admin.")
    ap.add_argument("--version", required=True, help="Release version (e.g. 73.0.274)")
    ap.add_argument("--src", required=True, help="Folder containing DataAndroid/ and jpg/")
    ap.add_argument("--min-client", default="69.0.0", help="Minimum APK versionName")
    ap.add_argument("--notes", default="", help="Release notes")
    ap.add_argument("--mode", choices=["full", "head"], default="full")
    ap.add_argument("--nonce", choices=["deterministic", "random"], default="deterministic")
    ap.add_argument("--key-id", type=int, default=None)
    ap.add_argument("--include-obb", action="store_true", help="Also import _obb/*.obb")
    ap.add_argument("--publish", default="", help="Optional channel to publish after import (e.g. prod)")
    args = ap.parse_args()

    src = Path(args.src).resolve()
    if not src.is_dir():
        print(f"[ERROR] Source directory not found: {src}", file=sys.stderr)
        return 1

    bootstrap_initial_data()

    t0 = time.time()
    files: list[tuple[Path, str]] = []
    for root_s, dirs, fns in os.walk(src):
        dirs[:] = sorted(
            d for d in dirs if d not in {".git", "__pycache__", "_asset_crypto"} and (args.include_obb or d != "_obb")
        )
        for fn in sorted(fns):
            ext = Path(fn).suffix.lower()
            if ext in _SKIP_EXTS or (ext == ".obb" and not args.include_obb) or fn == "obb_info.txt":
                continue
            full = Path(root_s) / fn
            files.append((full, sanitize_rel_path(full.relative_to(src).as_posix())))

    print(f"[INFO] Found {len(files):,} file(s) in {src} | backend={pmac_service.backend_name}")
    with SessionLocal() as db:
        rel = db.scalar(select(Release).where(Release.version == args.version))
        if rel is None:
            rel = Release(
                version=args.version,
                status="draft",
                min_client_version=args.min_client,
                notes=args.notes or f"Imported from {src.name}",
                created_by="cli-import",
            )
            db.add(rel)
            db.flush()
        elif rel.status != "draft":
            print(f"[ERROR] Release '{args.version}' is already '{rel.status}' (immutable).", file=sys.stderr)
            return 1

        reused = encrypted = 0
        for idx, (full, rel_path) in enumerate(files, 1):
            meta = pmac_service.ingest_file(
                full, rel_path, mode=args.mode, nonce_mode=args.nonce, key_id=args.key_id
            )
            _upsert_asset(db, rel.id, rel_path, meta)
            if meta.was_already_pmac:
                reused += 1
            else:
                encrypted += 1
            if idx % 500 == 0 or idx == len(files):
                db.flush()
                print(f"  [{idx:,}/{len(files):,}] encrypted={encrypted:,} reused_pmac={reused:,} ({time.time()-t0:.1f}s)")

        _refresh_release_totals(db, rel)
        write_audit(
            db,
            actor="cli-import",
            action="asset.cli_import",
            target=rel.version,
            detail=f"src={src} total={len(files)} encrypted={encrypted} reused_pmac={reused}",
            ip_address="127.0.0.1",
        )

        if args.publish:
            ch_name = args.publish.strip().lower()
            rel.status = "published"
            rel.published_at = utcnow()
            ch = db.get(Channel, ch_name)
            if ch is None:
                ch = Channel(name=ch_name, description=f"Channel {ch_name}")
                db.add(ch)
                db.flush()
            if ch.active_release_id != rel.id:
                ch.previous_release_id = ch.active_release_id
                ch.active_release_id = rel.id
            ch.updated_by = "cli-import"
            ch.updated_at = utcnow()
            write_audit(
                db,
                actor="cli-import",
                action="release.publish",
                target=f"{ch_name}:{rel.version}",
                detail=f"files={rel.file_count}",
                ip_address="127.0.0.1",
            )
            print(f"[OK] Published '{rel.version}' -> channel '{ch_name}'")

        db.commit()
        print(
            f"[DONE] Release {rel.version}: {rel.file_count:,} files | "
            f"plain={rel.total_plain_bytes:,} B | enc={rel.total_enc_bytes:,} B | {time.time()-t0:.1f}s"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
