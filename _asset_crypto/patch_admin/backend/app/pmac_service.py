"""PMAC v1 keyring manager + content-addressed deduplicated encrypted blob store."""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import secrets
import shutil
import sys
import tempfile
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, Iterable, Optional, Set, Tuple

from .config import settings

# Import shared pmac_crypto.py & pmac_tool.py from _asset_crypto/tools (or /app/pmac_tools in Docker)
_tools_str = str(settings.pmac_tools_dir)
if _tools_str not in sys.path:
    sys.path.insert(0, _tools_str)

import pmac_crypto as pc  # type: ignore  # noqa: E402
import pmac_tool as pt    # type: ignore  # noqa: E402

CHUNK_SIZE = 1 << 20  # 1 MiB streaming buffer


@dataclass(frozen=True)
class StoredAssetMeta:
    key_id: int
    flags: int
    plain_size: int
    plain_md5: str
    enc_size: int
    enc_md5: str
    nonce_hex: str
    blob_sha256: str
    was_already_pmac: bool


@dataclass(frozen=True)
class KeyRecord:
    key_id: int
    fingerprint: str
    is_active: bool
    note: str
    created_at: dt.datetime


class PmacService:
    def __init__(self, keyring_path: Path, storage_dir: Path, seed_keyring: Optional[Path] = None):
        self.keyring_path = keyring_path
        self.storage_dir = storage_dir
        self.blobs_dir = storage_dir / "blobs"
        self.tmp_dir = storage_dir / "tmp"
        self.seed_keyring = seed_keyring
        self._lock = threading.RLock()
        self.blobs_dir.mkdir(parents=True, exist_ok=True)
        self.tmp_dir.mkdir(parents=True, exist_ok=True)
        self._ensure_keyring()

    @property
    def backend_name(self) -> str:
        return "OpenSSL (cryptography)" if pc.HAS_OPENSSL_BACKEND else "pure-Python"

    def _ensure_keyring(self) -> None:
        with self._lock:
            if self.keyring_path.is_file():
                return
            self.keyring_path.parent.mkdir(parents=True, exist_ok=True)
            if self.seed_keyring and self.seed_keyring.is_file():
                shutil.copy2(self.seed_keyring, self.keyring_path)
                return
            now = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
            doc = {
                "schema": 1,
                "active_key_id": 1,
                "keys": [
                    {
                        "key_id": 1,
                        "key_hex": secrets.token_bytes(pc.PMAC_KEY_SIZE).hex(),
                        "created_utc": now,
                        "note": "auto-initialized",
                    }
                ],
            }
            self._write_json_atomic(self.keyring_path, doc)

    @staticmethod
    def _write_json_atomic(path: Path, doc: dict) -> None:
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")
        try:
            os.chmod(tmp, 0o600)
        except OSError:
            pass
        os.replace(tmp, path)

    def _load_doc(self) -> Tuple[int, Dict[int, bytes], dict]:
        with self._lock:
            return pt.load_keyring(self.keyring_path)

    def list_key_records(self) -> list[KeyRecord]:
        with self._lock:
            active_id, keyring, doc = self._load_doc()
            out: list[KeyRecord] = []
            for entry in doc["keys"]:
                kid = int(entry["key_id"])
                fp = hashlib.sha256(keyring[kid]).hexdigest()
                raw_ts = entry.get("created_utc") or ""
                try:
                    created = dt.datetime.strptime(raw_ts, "%Y-%m-%dT%H:%M:%SZ").replace(
                        tzinfo=dt.timezone.utc
                    )
                except ValueError:
                    created = dt.datetime.now(dt.timezone.utc)
                out.append(
                    KeyRecord(
                        key_id=kid,
                        fingerprint=fp,
                        is_active=(kid == active_id),
                        note=str(entry.get("note", "")),
                        created_at=created,
                    )
                )
            out.sort(key=lambda r: r.key_id)
            return out

    def get_active_key_id(self) -> int:
        active_id, _, _ = self._load_doc()
        return active_id

    def rotate_key(self, *, note: str = "", explicit_key_id: Optional[int] = None) -> KeyRecord:
        with self._lock:
            _, keyring, doc = self._load_doc()
            new_id = explicit_key_id if explicit_key_id is not None else (max(keyring.keys()) + 1)
            if not (1 <= new_id <= 0xFFFF):
                raise ValueError(f"key_id must be in 1..65535, got {new_id}")
            if new_id in keyring:
                raise ValueError(f"key_id={new_id} already exists")
            new_bytes = secrets.token_bytes(pc.PMAC_KEY_SIZE)
            now_dt = dt.datetime.now(dt.timezone.utc)
            now_str = now_dt.strftime("%Y-%m-%dT%H:%M:%SZ")
            doc["keys"].append(
                {
                    "key_id": new_id,
                    "key_hex": new_bytes.hex(),
                    "created_utc": now_str,
                    "note": note,
                }
            )
            doc["active_key_id"] = new_id
            self._write_json_atomic(self.keyring_path, doc)
            return KeyRecord(
                key_id=new_id,
                fingerprint=hashlib.sha256(new_bytes).hexdigest(),
                is_active=True,
                note=note,
                created_at=now_dt,
            )

    def set_active_key(self, key_id: int) -> KeyRecord:
        with self._lock:
            _, keyring, doc = self._load_doc()
            if key_id not in keyring:
                raise ValueError(f"key_id={key_id} not found")
            doc["active_key_id"] = key_id
            self._write_json_atomic(self.keyring_path, doc)
            for rec in self.list_key_records():
                if rec.key_id == key_id:
                    return rec
            raise RuntimeError("Key vanished unexpectedly")

    def render_obfuscated_header(self) -> str:
        with self._lock:
            active_id, keyring, _ = self._load_doc()
            return pt.render_obfuscated_key_header(active_id, keyring, is_dev_sample=False)

    def encrypt_bytes_active(self, plaintext: bytes, *, rel_path: str = "patch_seed.tsv") -> bytes:
        with self._lock:
            active_id, keyring, _ = self._load_doc()
            return pc.encrypt_bytes(
                plaintext,
                keyring[active_id],
                key_id=active_id,
                flags=pc.PMAC_FLAG_FULL,
                deterministic_rel_path=rel_path,
            )

    def blob_path(self, blob_sha256: str) -> Path:
        return self.blobs_dir / blob_sha256[:2] / blob_sha256

    def _commit_blob(self, tmp_file: Path, blob_sha256: str) -> Path:
        dest = self.blob_path(blob_sha256)
        dest.parent.mkdir(parents=True, exist_ok=True)
        if dest.is_file():
            tmp_file.unlink(missing_ok=True)
            return dest
        os.replace(tmp_file, dest)
        return dest

    def inspect_file(self, path: Path, filename: str) -> dict:
        disk_size = path.stat().st_size
        with open(path, "rb") as f:
            head = f.read(pc.PMAC_HEADER_SIZE)
        hdr = pc.parse_header_unverified(head)
        if hdr is not None:
            _, keyring, _ = self._load_doc()
            try:
                pc.verify_header(hdr, keyring, total_size=disk_size)
                return {
                    "filename": filename,
                    "kind": "pmac_valid",
                    "disk_size": disk_size,
                    "version": hdr.version,
                    "mode_name": hdr.mode_name,
                    "key_id": hdr.key_id,
                    "plain_size": hdr.plain_size,
                    "nonce_hex": hdr.nonce.hex(),
                    "detail": "Poly1305 header tag verified (TAG_OK)",
                }
            except pc.PmacError as exc:
                return {
                    "filename": filename,
                    "kind": "pmac_invalid",
                    "disk_size": disk_size,
                    "version": hdr.version,
                    "mode_name": hdr.mode_name if (hdr.flags & ~pc.PMAC_KNOWN_FLAGS_MASK) == 0 else f"0x{hdr.flags:02x}",
                    "key_id": hdr.key_id,
                    "plain_size": hdr.plain_size,
                    "nonce_hex": hdr.nonce.hex(),
                    "detail": str(exc),
                }
        if head.startswith(b"crypto++"):
            return {
                "filename": filename,
                "kind": "legacy_cryptopp",
                "disk_size": disk_size,
                "detail": "Legacy UE3 crypto++ header",
            }
        return {
            "filename": filename,
            "kind": "plain",
            "disk_size": disk_size,
            "detail": "Unencrypted file (passthrough)",
        }

    def ingest_file(
        self,
        src_path: Path,
        rel_path: str,
        *,
        mode: str = "full",
        nonce_mode: str = "deterministic",
        key_id: Optional[int] = None,
    ) -> StoredAssetMeta:
        """
        Store an asset into the deduplicated encrypted blob store.
        - If `src_path` is already a valid PMAC v1 file for a known key_id, it is verified
          and stored without double-encryption (streaming plain_md5 computed in memory).
        - If `src_path` is plaintext (or legacy crypto++), it is encrypted using PMAC v1.
        - If `src_path` starts with 'PMAC' magic but fails tag/size/key check, raises ValueError.
        """
        active_id, keyring, _ = self._load_doc()
        disk_size = src_path.stat().st_size

        with open(src_path, "rb") as f:
            head = f.read(pc.PMAC_HEADER_SIZE)
        existing_hdr = pc.parse_header_unverified(head)

        if existing_hdr is not None:
            try:
                existing_key = pc.verify_header(existing_hdr, keyring, total_size=disk_size)
            except pc.PmacError as exc:
                raise ValueError(f"Invalid PMAC container '{rel_path}': {exc}") from exc

            # Copy into content-addressed blob while hashing enc (md5 + sha256) and plain (md5)
            h_enc_md5 = hashlib.md5()
            h_enc_sha = hashlib.sha256()
            h_pt_md5 = hashlib.md5()
            fd, tmp_name = tempfile.mkstemp(prefix="pmac_ing_", dir=str(self.tmp_dir))
            tmp_path = Path(tmp_name)
            try:
                with os.fdopen(fd, "wb") as fout, open(src_path, "rb") as fin:
                    raw_hdr = fin.read(pc.PMAC_HEADER_SIZE)
                    fout.write(raw_hdr)
                    h_enc_md5.update(raw_hdr)
                    h_enc_sha.update(raw_hdr)
                    offset = 0
                    while True:
                        chunk = fin.read(CHUNK_SIZE)
                        if not chunk:
                            break
                        fout.write(chunk)
                        h_enc_md5.update(chunk)
                        h_enc_sha.update(chunk)
                        pt_chunk = pc.transform_payload_range(
                            existing_key, existing_hdr.nonce, existing_hdr.flags, offset, chunk
                        )
                        h_pt_md5.update(pt_chunk)
                        offset += len(chunk)
                blob_sha = h_enc_sha.hexdigest()
                self._commit_blob(tmp_path, blob_sha)
                return StoredAssetMeta(
                    key_id=existing_hdr.key_id,
                    flags=existing_hdr.flags,
                    plain_size=existing_hdr.plain_size,
                    plain_md5=h_pt_md5.hexdigest(),
                    enc_size=disk_size,
                    enc_md5=h_enc_md5.hexdigest(),
                    nonce_hex=existing_hdr.nonce.hex(),
                    blob_sha256=blob_sha,
                    was_already_pmac=True,
                )
            except Exception:
                tmp_path.unlink(missing_ok=True)
                raise

        # Plaintext -> encrypt with requested/active key
        use_kid = key_id if key_id is not None else active_id
        if use_kid not in keyring:
            raise ValueError(f"Unknown key_id={use_kid}")
        key = keyring[use_kid]
        flags = pc.PMAC_FLAG_HEAD_ONLY if mode == "head" else pc.PMAC_FLAG_FULL

        # Pass 1: compute plaintext MD5 (+ SHA-256 for deterministic nonce)
        h_pt_md5 = hashlib.md5()
        h_pt_sha = hashlib.sha256() if nonce_mode == "deterministic" else None
        plain_size = 0
        with open(src_path, "rb") as fin:
            while True:
                buf = fin.read(CHUNK_SIZE)
                if not buf:
                    break
                h_pt_md5.update(buf)
                if h_pt_sha is not None:
                    h_pt_sha.update(buf)
                plain_size += len(buf)

        nonce = (
            pc.derive_deterministic_nonce(key, rel_path, h_pt_sha.digest())
            if h_pt_sha is not None
            else secrets.token_bytes(pc.PMAC_NONCE_SIZE)
        )
        hdr = pc.build_header(key, plain_size, key_id=use_kid, flags=flags, nonce=nonce)
        hdr_bytes = hdr.to_bytes()

        # Pass 2: stream encrypt into temp file and compute enc_md5 + blob_sha256
        h_enc_md5 = hashlib.md5()
        h_enc_sha = hashlib.sha256()
        fd, tmp_name = tempfile.mkstemp(prefix="pmac_enc_", dir=str(self.tmp_dir))
        tmp_path = Path(tmp_name)
        try:
            with os.fdopen(fd, "wb") as fout, open(src_path, "rb") as fin:
                fout.write(hdr_bytes)
                h_enc_md5.update(hdr_bytes)
                h_enc_sha.update(hdr_bytes)
                offset = 0
                while True:
                    buf = fin.read(CHUNK_SIZE)
                    if not buf:
                        break
                    ct = pc.transform_payload_range(key, hdr.nonce, flags, offset, buf)
                    fout.write(ct)
                    h_enc_md5.update(ct)
                    h_enc_sha.update(ct)
                    offset += len(buf)
                if offset != plain_size:
                    raise ValueError(f"File changed during upload/encryption: {rel_path}")
            blob_sha = h_enc_sha.hexdigest()
            self._commit_blob(tmp_path, blob_sha)
            return StoredAssetMeta(
                key_id=use_kid,
                flags=flags,
                plain_size=plain_size,
                plain_md5=h_pt_md5.hexdigest(),
                enc_size=pc.PMAC_HEADER_SIZE + plain_size,
                enc_md5=h_enc_md5.hexdigest(),
                nonce_hex=hdr.nonce.hex(),
                blob_sha256=blob_sha,
                was_already_pmac=False,
            )
        except Exception:
            tmp_path.unlink(missing_ok=True)
            raise

    def reencrypt_blob(
        self,
        old_blob_sha256: str,
        rel_path: str,
        *,
        target_key_id: int,
        mode: str = "full",
        nonce_mode: str = "deterministic",
    ) -> StoredAssetMeta:
        """Stream-decrypt an existing blob and re-encrypt it under `target_key_id`."""
        old_path = self.blob_path(old_blob_sha256)
        if not old_path.is_file():
            raise FileNotFoundError(f"Missing blob on disk: {old_blob_sha256}")

        _, keyring, _ = self._load_doc()
        if target_key_id not in keyring:
            raise ValueError(f"Unknown target_key_id={target_key_id}")
        new_key = keyring[target_key_id]
        new_flags = pc.PMAC_FLAG_HEAD_ONLY if mode == "head" else pc.PMAC_FLAG_FULL

        old_size = old_path.stat().st_size
        with open(old_path, "rb") as fin:
            old_hdr = pc.parse_header_unverified(fin.read(pc.PMAC_HEADER_SIZE))
            if old_hdr is None:
                raise ValueError(f"Blob {old_blob_sha256} is not a PMAC container")
            old_key = pc.verify_header(old_hdr, keyring, total_size=old_size)

            h_pt_md5 = hashlib.md5()
            h_pt_sha = hashlib.sha256() if nonce_mode == "deterministic" else None
            offset = 0
            while True:
                buf = fin.read(CHUNK_SIZE)
                if not buf:
                    break
                pt_buf = pc.transform_payload_range(old_key, old_hdr.nonce, old_hdr.flags, offset, buf)
                h_pt_md5.update(pt_buf)
                if h_pt_sha is not None:
                    h_pt_sha.update(pt_buf)
                offset += len(pt_buf)

        nonce = (
            pc.derive_deterministic_nonce(new_key, rel_path, h_pt_sha.digest())
            if h_pt_sha is not None
            else secrets.token_bytes(pc.PMAC_NONCE_SIZE)
        )
        new_hdr = pc.build_header(
            new_key, old_hdr.plain_size, key_id=target_key_id, flags=new_flags, nonce=nonce
        )
        hdr_bytes = new_hdr.to_bytes()

        h_enc_md5 = hashlib.md5()
        h_enc_sha = hashlib.sha256()
        fd, tmp_name = tempfile.mkstemp(prefix="pmac_re_", dir=str(self.tmp_dir))
        tmp_path = Path(tmp_name)
        try:
            with os.fdopen(fd, "wb") as fout, open(old_path, "rb") as fin:
                fin.seek(pc.PMAC_HEADER_SIZE)
                fout.write(hdr_bytes)
                h_enc_md5.update(hdr_bytes)
                h_enc_sha.update(hdr_bytes)
                offset = 0
                while True:
                    buf = fin.read(CHUNK_SIZE)
                    if not buf:
                        break
                    pt_buf = pc.transform_payload_range(old_key, old_hdr.nonce, old_hdr.flags, offset, buf)
                    ct_buf = pc.transform_payload_range(new_key, new_hdr.nonce, new_flags, offset, pt_buf)
                    fout.write(ct_buf)
                    h_enc_md5.update(ct_buf)
                    h_enc_sha.update(ct_buf)
                    offset += len(ct_buf)
            blob_sha = h_enc_sha.hexdigest()
            self._commit_blob(tmp_path, blob_sha)
            return StoredAssetMeta(
                key_id=target_key_id,
                flags=new_flags,
                plain_size=old_hdr.plain_size,
                plain_md5=h_pt_md5.hexdigest(),
                enc_size=pc.PMAC_HEADER_SIZE + old_hdr.plain_size,
                enc_md5=h_enc_md5.hexdigest(),
                nonce_hex=new_hdr.nonce.hex(),
                blob_sha256=blob_sha,
                was_already_pmac=False,
            )
        except Exception:
            tmp_path.unlink(missing_ok=True)
            raise

    def disk_blob_stats(self) -> Tuple[int, int]:
        count = 0
        total = 0
        if not self.blobs_dir.exists():
            return 0, 0
        for p in self.blobs_dir.rglob("*"):
            if p.is_file():
                count += 1
                total += p.stat().st_size
        return count, total

    def gc_orphans(self, referenced: Iterable[str]) -> Tuple[int, int, int]:
        keep: Set[str] = set(referenced)
        removed = 0
        freed = 0
        remaining = 0
        if not self.blobs_dir.exists():
            return 0, 0, 0
        for p in list(self.blobs_dir.rglob("*")):
            if not p.is_file():
                continue
            if p.name not in keep:
                sz = p.stat().st_size
                p.unlink(missing_ok=True)
                removed += 1
                freed += sz
            else:
                remaining += 1
        return removed, freed, remaining


pmac_service = PmacService(
    keyring_path=settings.keyring_path,
    storage_dir=settings.storage_dir,
    seed_keyring=settings.source_keyring_seed,
)
