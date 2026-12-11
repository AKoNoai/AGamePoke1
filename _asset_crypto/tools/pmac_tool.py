#!/usr/bin/env python3
"""
PokeMew Client Asset Encryption CLI (PMAC v1).

Subcommands:
  gen-key          Generate a new 256-bit key JSON + obfuscated C header
  export-header    Regenerate obfuscated native/src/pmac_key_gen.h from key JSON
  encrypt          Encrypt a file or directory tree into PMAC v1 format
  decrypt          Decrypt a PMAC v1 file or directory tree back to plaintext
  inspect          Inspect PMAC headers and summarize a file/directory
  update-manifest  Recalculate size & MD5 entries in patch_seed.tsv
  verify-manifest  Verify files on disk against patch_seed.tsv
  export-cert      Convert a DER/PEM signing certificate into official_cert.hex format
"""

from __future__ import annotations

import argparse
import base64
import concurrent.futures
import datetime as _dt
import json
import os
import secrets
import shutil
import sys
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Set, Tuple

# Allow running directly as `python tools/pmac_tool.py`
_THIS_DIR = Path(__file__).resolve().parent
if str(_THIS_DIR) not in sys.path:
    sys.path.insert(0, str(_THIS_DIR))

from pmac_crypto import (
    HAS_OPENSSL_BACKEND,
    PMAC_FLAG_FULL,
    PMAC_FLAG_HEAD_ONLY,
    PMAC_HEADER_SIZE,
    PMAC_KEY_SIZE,
    PmacError,
    decrypt_file,
    encrypt_file,
    md5_and_size_file,
    parse_header_unverified,
    verify_header,
)

DEFAULT_EXCLUDE_EXTS: Set[str] = {
    ".so", ".dex", ".vdex", ".odex", ".oat", ".art",
    ".apk", ".aab", ".jar", ".zip", ".7z", ".rar",
    ".prof", ".profm", ".rsa", ".sf", ".mf", ".dsa", ".ec",
    ".keystore", ".jks", ".p12", ".pmac_tmp",
}

DEFAULT_EXCLUDE_NAMES: Set[str] = {
    "official_cert.hex",
    "tele_hot_manifest.json",
    "tele_hot_module.jar",
    "DONT_DELETE_ME.txt",
    "AndroidManifest.xml",
    "resources.arsc",
}


def load_keyring(key_file: Path) -> Tuple[int, Dict[int, bytes], dict]:
    raw = json.loads(key_file.read_text(encoding="utf-8"))
    if raw.get("schema") != 1 or not raw.get("keys"):
        raise ValueError(f"Invalid key file format: {key_file}")
    keyring: Dict[int, bytes] = {}
    for entry in raw["keys"]:
        kid = int(entry["key_id"])
        kbytes = bytes.fromhex(entry["key_hex"])
        if len(kbytes) != PMAC_KEY_SIZE:
            raise ValueError(f"key_id={kid} has invalid length {len(kbytes)} (expected 32)")
        keyring[kid] = kbytes
    active_id = int(raw["active_key_id"])
    if active_id not in keyring:
        raise ValueError(f"active_key_id={active_id} missing in keys list")
    return active_id, keyring, raw


def _rol8(v: int, r: int) -> int:
    r &= 7
    v &= 0xFF
    return ((v << r) | (v >> (8 - r))) & 0xFF


def _ror8(v: int, r: int) -> int:
    r &= 7
    v &= 0xFF
    return ((v >> r) | (v << (8 - r))) & 0xFF


def _fmt_c_bytes(data: Iterable[int], indent: str = "    ") -> str:
    vals = [f"0x{b:02X}u" for b in data]
    lines = []
    for i in range(0, len(vals), 8):
        lines.append(indent + ", ".join(vals[i : i + 8]))
    return ",\n".join(lines)


def render_obfuscated_key_header(
    active_id: int,
    keyring: Dict[int, bytes],
    *,
    is_dev_sample: bool = False,
) -> str:
    """
    Generate C header where each 32-byte key is split across three randomized
    tables (share_a, share_b, add_c) with a per-byte rotation, reconstructed
    only into a caller-supplied stack buffer at runtime.

    Encoding per byte i:
      rot = ((i * 3) + salt) & 7
      k[i] = ROR8((share_a[i] ^ share_b[i]), rot) - add_c[i]   (mod 256)
    So during generation:
      t = (k[i] + add_c[i]) & 0xFF
      masked = ROL8(t, rot)
      share_b[i] = share_a[i] ^ masked
    """
    now = _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    blocks: List[str] = []
    entries: List[str] = []

    for kid in sorted(keyring.keys()):
        key = keyring[kid]
        share_a = secrets.token_bytes(PMAC_KEY_SIZE)
        add_c = secrets.token_bytes(PMAC_KEY_SIZE)
        salt = secrets.randbelow(256)
        share_b = bytearray(PMAC_KEY_SIZE)
        for i in range(PMAC_KEY_SIZE):
            rot = ((i * 3) + salt) & 7
            t = (key[i] + add_c[i]) & 0xFF
            masked = _rol8(t, rot)
            share_b[i] = share_a[i] ^ masked
            # Self-check decode formula
            dec = (_ror8(share_a[i] ^ share_b[i], rot) - add_c[i]) & 0xFF
            assert dec == key[i]

        # Also obfuscate index permutation to avoid linear reading order
        perm = list(range(PMAC_KEY_SIZE))
        for i in range(PMAC_KEY_SIZE - 1, 0, -1):
            j = secrets.randbelow(i + 1)
            perm[i], perm[j] = perm[j], perm[i]

        sa_p = [share_a[p] for p in perm]
        sb_p = [share_b[p] for p in perm]
        ac_p = [add_c[p] for p in perm]

        blocks.append(
            f"static const uint8_t k_pmac_sa_{kid}[32] = {{\n{_fmt_c_bytes(sa_p)}\n}};\n"
            f"static const uint8_t k_pmac_sb_{kid}[32] = {{\n{_fmt_c_bytes(sb_p)}\n}};\n"
            f"static const uint8_t k_pmac_ac_{kid}[32] = {{\n{_fmt_c_bytes(ac_p)}\n}};\n"
            f"static const uint8_t k_pmac_pm_{kid}[32] = {{\n{_fmt_c_bytes(perm)}\n}};\n"
        )
        entries.append(
            f"    {{ {kid}u, 0x{salt:02X}u, k_pmac_sa_{kid}, k_pmac_sb_{kid}, k_pmac_ac_{kid}, k_pmac_pm_{kid} }}"
        )

    dev_flag = 1 if is_dev_sample else 0
    dev_warn = (
        '#if PMAC_IS_DEV_SAMPLE_KEY && !defined(PMAC_ALLOW_DEV_KEY)\n'
        '#error "Placeholder DEV SAMPLE key active! Run `python tools/pmac_tool.py gen-key` '
        'to generate your private key (or define PMAC_ALLOW_DEV_KEY=1 for local testing only)."\n'
        '#endif\n'
    )

    return (
        "/*\n"
        " * AUTO-GENERATED by tools/pmac_tool.py - DO NOT EDIT BY HAND.\n"
        f" * Generated UTC: {now}\n"
        f" * Active key_id: {active_id} | Total keys: {len(keyring)}\n"
        " * Keep your source pmac_key.json private and NEVER ship it inside the APK.\n"
        " */\n"
        "#ifndef PMAC_KEY_GEN_H\n"
        "#define PMAC_KEY_GEN_H\n\n"
        "#include <stddef.h>\n"
        "#include <stdint.h>\n\n"
        f"#define PMAC_IS_DEV_SAMPLE_KEY {dev_flag}\n"
        f"#define PMAC_ACTIVE_KEY_ID {active_id}u\n"
        f"#define PMAC_KEY_COUNT {len(keyring)}u\n\n"
        f"{dev_warn}\n"
        "typedef struct {\n"
        "    uint16_t key_id;\n"
        "    uint8_t salt;\n"
        "    const uint8_t *sa;\n"
        "    const uint8_t *sb;\n"
        "    const uint8_t *ac;\n"
        "    const uint8_t *pm;\n"
        "} pmac_obf_key_t;\n\n"
        + "\n".join(blocks)
        + "\nstatic const pmac_obf_key_t k_pmac_keys[PMAC_KEY_COUNT] = {\n"
        + ",\n".join(entries)
        + "\n};\n\n"
        "static inline uint8_t pmac_ror8_u(uint8_t v, unsigned r) {\n"
        "    r &= 7u;\n"
        "    return (uint8_t)((r == 0u) ? v : ((v >> r) | (v << (8u - r))));\n"
        "}\n\n"
        "/* Reconstruct 32-byte key into caller stack buffer `out_key`. Returns 1 if found. */\n"
        "static inline int pmac_load_key(uint16_t key_id, uint8_t out_key[32]) {\n"
        "    for (size_t k = 0; k < PMAC_KEY_COUNT; ++k) {\n"
        "        if (k_pmac_keys[k].key_id == key_id) {\n"
        "            const volatile uint8_t *sa = k_pmac_keys[k].sa;\n"
        "            const volatile uint8_t *sb = k_pmac_keys[k].sb;\n"
        "            const volatile uint8_t *ac = k_pmac_keys[k].ac;\n"
        "            const uint8_t *pm = k_pmac_keys[k].pm;\n"
        "            const uint8_t salt = k_pmac_keys[k].salt;\n"
        "            for (size_t s = 0; s < 32u; ++s) {\n"
        "                uint8_t idx = pm[s] & 31u;\n"
        "                unsigned rot = ((unsigned)idx * 3u + (unsigned)salt) & 7u;\n"
        "                uint8_t x = (uint8_t)(sa[s] ^ sb[s]);\n"
        "                out_key[idx] = (uint8_t)(pmac_ror8_u(x, rot) - ac[s]);\n"
        "            }\n"
        "            return 1;\n"
        "        }\n"
        "    }\n"
        "    return 0;\n"
        "}\n\n"
        "#endif /* PMAC_KEY_GEN_H */\n"
    )


def cmd_gen_key(args: argparse.Namespace) -> int:
    key_path = Path(args.out).resolve()
    header_path = Path(args.header).resolve() if args.header else (_THIS_DIR.parent / "native" / "src" / "pmac_key_gen.h")
    now = _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    if key_path.exists() and not args.rotate and not args.force:
        print(f"[ERROR] Key file already exists: {key_path}", file=sys.stderr)
        print("        Use --rotate to add a new key_id, or --force to overwrite.", file=sys.stderr)
        return 1

    if args.rotate and key_path.exists():
        _, keyring, doc = load_keyring(key_path)
        new_id = args.key_id if args.key_id is not None else (max(keyring.keys()) + 1)
        if new_id in keyring:
            print(f"[ERROR] key_id={new_id} already exists in {key_path}", file=sys.stderr)
            return 1
        keys_list = list(doc["keys"])
    else:
        new_id = args.key_id if args.key_id is not None else 1
        keys_list = []

    if not (1 <= new_id <= 0xFFFF):
        print(f"[ERROR] key_id must be in 1..65535, got {new_id}", file=sys.stderr)
        return 1

    new_key = secrets.token_bytes(PMAC_KEY_SIZE)
    keys_list.append({
        "key_id": new_id,
        "key_hex": new_key.hex(),
        "created_utc": now,
        "note": args.note or "",
    })
    doc = {
        "schema": 1,
        "active_key_id": new_id,
        "keys": keys_list,
    }
    key_path.parent.mkdir(parents=True, exist_ok=True)
    key_path.write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")

    keyring_all = {int(e["key_id"]): bytes.fromhex(e["key_hex"]) for e in keys_list}
    header_path.parent.mkdir(parents=True, exist_ok=True)
    header_path.write_text(
        render_obfuscated_key_header(new_id, keyring_all, is_dev_sample=False),
        encoding="utf-8",
    )

    print(f"[OK] Saved key file : {key_path} (active key_id={new_id}, total keys={len(keyring_all)})")
    print(f"[OK] Wrote C header : {header_path}")
    print("[IMPORTANT] Back up pmac_key.json offline and NEVER ship it inside the APK or public git!")
    return 0


def cmd_export_header(args: argparse.Namespace) -> int:
    active_id, keyring, _ = load_keyring(Path(args.key).resolve())
    header_path = Path(args.header).resolve()
    header_path.parent.mkdir(parents=True, exist_ok=True)
    header_path.write_text(
        render_obfuscated_key_header(active_id, keyring, is_dev_sample=False),
        encoding="utf-8",
    )
    print(f"[OK] Regenerated obfuscated C header: {header_path} (active key_id={active_id}, keys={sorted(keyring)})")
    return 0


def _collect_files(
    src: Path,
    include_exts: Optional[Set[str]],
    exclude_exts: Set[str],
    exclude_names: Set[str],
) -> List[Tuple[Path, str]]:
    if src.is_file():
        return [(src, src.name)]
    result: List[Tuple[Path, str]] = []
    for root, dirs, files in os.walk(src):
        dirs[:] = sorted(d for d in dirs if d not in {"_asset_crypto", ".git", "__pycache__"})
        for fname in sorted(files):
            if fname in exclude_names:
                continue
            ext = Path(fname).suffix.lower()
            if include_exts is not None:
                if ext not in include_exts:
                    continue
            elif ext in exclude_exts:
                continue
            full = Path(root) / fname
            rel = full.relative_to(src).as_posix()
            result.append((full, rel))
    return result


def _is_already_pmac(path: Path, keyring: Dict[int, bytes]) -> bool:
    size = path.stat().st_size
    if size < PMAC_HEADER_SIZE:
        return False
    with open(path, "rb") as f:
        head = f.read(PMAC_HEADER_SIZE)
    hdr = parse_header_unverified(head)
    if hdr is None or size != PMAC_HEADER_SIZE + hdr.plain_size:
        return False
    try:
        verify_header(hdr, keyring, total_size=size)
        return True
    except PmacError:
        return False


def _encrypt_worker(task: Tuple) -> Tuple[str, str, int, int, str]:
    src_str, dst_str, rel, key, key_id, flags, det_nonce, skip_enc, keyring, dry_run = task
    src = Path(src_str)
    dst = Path(dst_str)
    orig_size = src.stat().st_size
    if skip_enc and _is_already_pmac(src, keyring):
        if src.resolve() != dst.resolve() and not dry_run:
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)
        return ("skipped", rel, orig_size, orig_size, "already PMAC")
    if dry_run:
        return ("encrypted", rel, orig_size, orig_size + PMAC_HEADER_SIZE, "dry-run")
    hdr = encrypt_file(
        src_str,
        dst_str,
        key,
        key_id=key_id,
        flags=flags,
        deterministic_rel_path=rel if det_nonce else None,
    )
    return ("encrypted", rel, hdr.plain_size, hdr.plain_size + PMAC_HEADER_SIZE, hdr.mode_name)


def cmd_encrypt(args: argparse.Namespace) -> int:
    active_id, keyring, _ = load_keyring(Path(args.key).resolve())
    key_id = args.key_id if args.key_id is not None else active_id
    if key_id not in keyring:
        print(f"[ERROR] key_id={key_id} not in keyring (available: {sorted(keyring)})", file=sys.stderr)
        return 1
    key = keyring[key_id]

    src = Path(args.input).resolve()
    if not src.exists():
        print(f"[ERROR] Input not found: {src}", file=sys.stderr)
        return 1

    if args.in_place:
        if args.out:
            print("[ERROR] Cannot combine --in-place and --out", file=sys.stderr)
            return 1
        if not args.backup and not args.yes_no_backup and not args.dry_run:
            print(
                "[ERROR] --in-place requires --backup <dir> (or --yes-no-backup if you already backed up).",
                file=sys.stderr,
            )
            return 1
        out = src
    else:
        if not args.out:
            print("[ERROR] Specify --out <path> or --in-place", file=sys.stderr)
            return 1
        out = Path(args.out).resolve()

    flags = PMAC_FLAG_HEAD_ONLY if args.mode == "head" else PMAC_FLAG_FULL
    det_nonce = args.nonce == "deterministic"

    include_exts = None
    if args.include_ext:
        include_exts = {e.lower() if e.startswith(".") else f".{e.lower()}" for e in args.include_ext}
    exclude_exts = set(DEFAULT_EXCLUDE_EXTS)
    if args.exclude_ext:
        exclude_exts |= {e.lower() if e.startswith(".") else f".{e.lower()}" for e in args.exclude_ext}
    exclude_names = set(DEFAULT_EXCLUDE_NAMES)
    if args.exclude_name:
        exclude_names |= set(args.exclude_name)

    files = _collect_files(src, include_exts, exclude_exts, exclude_names)
    if not files:
        print("[WARN] No matching files found.")
        return 0

    if args.in_place and args.backup and not args.dry_run:
        backup_root = Path(args.backup).resolve()
        if src.is_file():
            backup_root.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, backup_root / src.name)
        else:
            for full, rel in files:
                b_dst = backup_root / rel
                if not b_dst.exists():
                    b_dst.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(full, b_dst)
        print(f"[OK] Backed up {len(files)} file(s) to: {backup_root}")

    tasks = []
    for full, rel in files:
        dst_file = out if src.is_file() else (out / rel)
        tasks.append((
            str(full), str(dst_file), rel, key, key_id, flags,
            det_nonce, not args.no_skip_encrypted, keyring, args.dry_run,
        ))

    backend = "OpenSSL (cryptography)" if HAS_OPENSSL_BACKEND else "pure-Python"
    print(
        f"[INFO] Encrypting {len(tasks)} file(s) | mode={args.mode} | nonce={args.nonce} "
        f"| key_id={key_id} | backend={backend} | workers={args.workers}"
    )

    enc_cnt = skip_cnt = err_cnt = 0
    total_in = total_out = 0

    if args.workers <= 1 or len(tasks) <= 4:
        iterator = (_encrypt_worker(t) for t in tasks)
        pool = None
    else:
        pool = concurrent.futures.ProcessPoolExecutor(max_workers=args.workers)
        iterator = pool.map(_encrypt_worker, tasks, chunksize=8)

    try:
        for idx, (status, rel, sz_in, sz_out, detail) in enumerate(iterator, 1):
            total_in += sz_in
            total_out += sz_out
            if status == "encrypted":
                enc_cnt += 1
            elif status == "skipped":
                skip_cnt += 1
            else:
                err_cnt += 1
            if args.verbose or idx == len(tasks) or idx % 500 == 0:
                print(f"  [{idx}/{len(tasks)}] {status}: {rel} ({sz_in:,} -> {sz_out:,} B, {detail})")
    finally:
        if pool is not None:
            pool.shutdown(wait=True)

    print(
        f"[DONE] encrypted={enc_cnt}, skipped={skip_cnt}, errors={err_cnt} | "
        f"bytes: {total_in:,} -> {total_out:,} (+{total_out - total_in:,} B headers)"
    )
    return 1 if err_cnt else 0


def _decrypt_worker(task: Tuple) -> Tuple[str, str, int, int, str]:
    src_str, dst_str, rel, keyring, copy_plain = task
    src = Path(src_str)
    dst = Path(dst_str)
    raw_size = src.stat().st_size
    with open(src, "rb") as f:
        head = f.read(PMAC_HEADER_SIZE)
    hdr = parse_header_unverified(head)
    if hdr is None:
        if copy_plain and src.resolve() != dst.resolve():
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)
        return ("plain", rel, raw_size, raw_size, "passthrough")
    try:
        out_hdr = decrypt_file(src_str, dst_str, keyring)
        return ("decrypted", rel, raw_size, out_hdr.plain_size, f"key_id={out_hdr.key_id}")
    except PmacError as exc:
        return ("error", rel, raw_size, 0, str(exc))


def cmd_decrypt(args: argparse.Namespace) -> int:
    _, keyring, _ = load_keyring(Path(args.key).resolve())
    src = Path(args.input).resolve()
    out = Path(args.out).resolve()
    if not src.exists():
        print(f"[ERROR] Input not found: {src}", file=sys.stderr)
        return 1

    files = _collect_files(src, None, set(), set())
    tasks = [
        (str(full), str(out if src.is_file() else out / rel), rel, keyring, args.copy_plain)
        for full, rel in files
    ]

    dec_cnt = plain_cnt = err_cnt = 0
    if args.workers <= 1 or len(tasks) <= 4:
        results = [_decrypt_worker(t) for t in tasks]
    else:
        with concurrent.futures.ProcessPoolExecutor(max_workers=args.workers) as pool:
            results = list(pool.map(_decrypt_worker, tasks, chunksize=8))

    for status, rel, sz_in, sz_out, detail in results:
        if status == "decrypted":
            dec_cnt += 1
        elif status == "plain":
            plain_cnt += 1
        else:
            err_cnt += 1
            print(f"  [ERROR] {rel}: {detail}", file=sys.stderr)
        if args.verbose:
            print(f"  {status}: {rel} ({sz_in:,} -> {sz_out:,} B, {detail})")

    print(f"[DONE] decrypted={dec_cnt}, plain={plain_cnt}, errors={err_cnt}")
    return 1 if err_cnt else 0


def cmd_inspect(args: argparse.Namespace) -> int:
    keyring = None
    if args.key:
        _, keyring, _ = load_keyring(Path(args.key).resolve())

    target = Path(args.input).resolve()
    if not target.exists():
        print(f"[ERROR] Not found: {target}", file=sys.stderr)
        return 1

    files = _collect_files(target, None, set(), set())
    counts = {"pmac_ok": 0, "pmac_unverified": 0, "pmac_bad": 0, "legacy_cryptopp": 0, "plain": 0}

    for full, rel in files:
        size = full.stat().st_size
        with open(full, "rb") as f:
            head = f.read(PMAC_HEADER_SIZE)
        hdr = parse_header_unverified(head)
        if hdr is not None:
            status = "unverified"
            if size != PMAC_HEADER_SIZE + hdr.plain_size:
                status = f"BAD_SIZE(actual={size}, expected={PMAC_HEADER_SIZE + hdr.plain_size})"
                counts["pmac_bad"] += 1
            elif keyring is not None:
                try:
                    verify_header(hdr, keyring, total_size=size)
                    status = "TAG_OK"
                    counts["pmac_ok"] += 1
                except PmacError as exc:
                    status = f"BAD({exc})"
                    counts["pmac_bad"] += 1
            else:
                counts["pmac_unverified"] += 1
            if target.is_file() or args.verbose or status.startswith("BAD"):
                print(
                    f"PMAC  {rel} | v{hdr.version} {hdr.mode_name} key_id={hdr.key_id} "
                    f"plain={hdr.plain_size:,} disk={size:,} nonce={hdr.nonce.hex()} | {status}"
                )
        elif head.startswith(b"crypto++"):
            counts["legacy_cryptopp"] += 1
            if target.is_file() or args.verbose:
                print(f"CPP   {rel} | legacy crypto++ | disk={size:,}")
        else:
            counts["plain"] += 1
            if target.is_file() or args.verbose:
                print(f"PLAIN {rel} | disk={size:,}")

    print(
        f"[SUMMARY] total={len(files)} | pmac_ok={counts['pmac_ok']} "
        f"pmac_unverified={counts['pmac_unverified']} pmac_bad={counts['pmac_bad']} "
        f"legacy_cryptopp={counts['legacy_cryptopp']} plain={counts['plain']}"
    )
    return 1 if counts["pmac_bad"] else 0


def _read_manifest_lines(path: Path) -> Tuple[List[str], str]:
    raw = path.read_bytes()
    eol = "\r\n" if b"\r\n" in raw else "\n"
    text = raw.decode("utf-8")
    return text.splitlines(), eol


def cmd_update_manifest(args: argparse.Namespace) -> int:
    manifest_in = Path(args.manifest).resolve()
    manifest_out = Path(args.out).resolve() if args.out else manifest_in
    root = Path(args.root).resolve()

    keyring = None
    if args.key:
        _, keyring, _ = load_keyring(Path(args.key).resolve())
    plaintext_mode = args.mode == "plaintext"
    if plaintext_mode and keyring is None:
        print("[ERROR] --mode plaintext requires --key <pmac_key.json>", file=sys.stderr)
        return 1

    lines, eol = _read_manifest_lines(manifest_in)
    updated_lines: List[str] = []
    seen_paths: Set[str] = set()
    updated = unchanged = missing = pmac_seen = 0

    for line in lines:
        if not line.strip():
            updated_lines.append(line)
            continue
        parts = line.split("\t")
        if len(parts) < 3:
            updated_lines.append(line)
            continue
        rel, old_size, old_md5 = parts[0], parts[1], parts[2]
        seen_paths.add(rel.replace("\\", "/"))
        fpath = root / rel
        if not fpath.is_file():
            missing += 1
            if args.strict:
                print(f"[ERROR] Missing file in root: {fpath}", file=sys.stderr)
                return 1
            updated_lines.append(line)
            continue
        new_size, new_md5, is_pmac = md5_and_size_file(
            str(fpath), plaintext_mode=plaintext_mode, keyring=keyring
        )
        if is_pmac:
            pmac_seen += 1
        new_size_s = str(new_size)
        if new_size_s != old_size or new_md5.lower() != old_md5.lower():
            updated += 1
        else:
            unchanged += 1
        rest = parts[3:]
        updated_lines.append("\t".join([rel, new_size_s, new_md5] + rest))

    added = 0
    if args.add_new:
        for full, rel in _collect_files(root, None, DEFAULT_EXCLUDE_EXTS, DEFAULT_EXCLUDE_NAMES):
            if rel in seen_paths:
                continue
            new_size, new_md5, is_pmac = md5_and_size_file(
                str(full), plaintext_mode=plaintext_mode, keyring=keyring
            )
            if is_pmac:
                pmac_seen += 1
            updated_lines.append(f"{rel}\t{new_size}\t{new_md5}")
            added += 1

    manifest_out.parent.mkdir(parents=True, exist_ok=True)
    content = eol.join(updated_lines) + eol
    manifest_out.write_bytes(content.encode("utf-8"))
    print(
        f"[OK] Wrote {manifest_out} | mode={args.mode} | updated={updated} "
        f"unchanged={unchanged} added={added} missing={missing} pmac_files={pmac_seen}"
    )
    return 0


def cmd_verify_manifest(args: argparse.Namespace) -> int:
    manifest = Path(args.manifest).resolve()
    root = Path(args.root).resolve()
    keyring = None
    if args.key:
        _, keyring, _ = load_keyring(Path(args.key).resolve())
    plaintext_mode = args.mode == "plaintext"
    if plaintext_mode and keyring is None:
        print("[ERROR] --mode plaintext requires --key <pmac_key.json>", file=sys.stderr)
        return 1

    lines, _ = _read_manifest_lines(manifest)
    ok = mismatch = missing = unencrypted = 0
    for line in lines:
        if not line.strip():
            continue
        parts = line.split("\t")
        if len(parts) < 3:
            continue
        rel, exp_size, exp_md5 = parts[0], parts[1], parts[2]
        fpath = root / rel
        if not fpath.is_file():
            missing += 1
            print(f"  [MISSING] {rel}")
            continue
        act_size, act_md5, is_pmac = md5_and_size_file(
            str(fpath), plaintext_mode=plaintext_mode, keyring=keyring
        )
        if args.require_encrypted and not is_pmac:
            unencrypted += 1
            print(f"  [UNENCRYPTED] {rel}")
        if str(act_size) != exp_size or act_md5.lower() != exp_md5.lower():
            mismatch += 1
            print(
                f"  [MISMATCH] {rel}: expected ({exp_size}, {exp_md5}), "
                f"got ({act_size}, {act_md5})"
            )
        else:
            ok += 1

    print(
        f"[VERIFY] mode={args.mode} | ok={ok} mismatch={mismatch} "
        f"missing={missing} unencrypted={unencrypted}"
    )
    return 1 if (mismatch or missing or unencrypted) else 0


def cmd_export_cert(args: argparse.Namespace) -> int:
    cert_path = Path(args.cert).resolve()
    raw = cert_path.read_bytes()
    if b"-----BEGIN CERTIFICATE-----" in raw:
        lines = [
            ln.strip()
            for ln in raw.decode("ascii").splitlines()
            if ln.strip() and not ln.startswith("-----")
        ]
        der = base64.b64decode("".join(lines))
    else:
        der = raw
    if not der or der[0] != 0x30:
        print("[WARN] Certificate does not start with ASN.1 SEQUENCE (0x30); check input format.")
    out = Path(args.out).resolve()
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(der.hex(), encoding="ascii")
    print(f"[OK] Exported DER cert ({len(der)} bytes -> {len(der) * 2} hex chars) to {out}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="pmac_tool.py",
        description="PokeMew Asset Container (PMAC v1) encryption & manifest utility.",
    )
    sub = p.add_subparsers(dest="cmd", required=True)

    # gen-key
    g = sub.add_parser("gen-key", help="Generate a 256-bit key JSON and obfuscated C header")
    g.add_argument("-o", "--out", default=str(_THIS_DIR.parent / "pmac_key.json"), help="Output key JSON path")
    g.add_argument("--header", default=None, help="Output C header path (default: native/src/pmac_key_gen.h)")
    g.add_argument("--key-id", type=int, default=None, help="Explicit key_id (1..65535)")
    g.add_argument("--rotate", action="store_true", help="Append a new key_id to an existing key file")
    g.add_argument("--force", action="store_true", help="Overwrite existing key file")
    g.add_argument("--note", default="", help="Optional metadata note")
    g.set_defaults(func=cmd_gen_key)

    # export-header
    eh = sub.add_parser("export-header", help="Regenerate obfuscated C header from existing key JSON")
    eh.add_argument("-k", "--key", required=True, help="Input pmac_key.json")
    eh.add_argument(
        "--header",
        default=str(_THIS_DIR.parent / "native" / "src" / "pmac_key_gen.h"),
        help="Output C header path",
    )
    eh.set_defaults(func=cmd_export_header)

    # encrypt
    e = sub.add_parser("encrypt", help="Encrypt a file or directory tree")
    e.add_argument("-k", "--key", required=True, help="Path to pmac_key.json")
    e.add_argument("-i", "--input", required=True, help="Input file or directory")
    e.add_argument("-o", "--out", default=None, help="Output file or directory")
    e.add_argument("--in-place", action="store_true", help="Encrypt files in place")
    e.add_argument("--backup", default=None, help="Backup folder when using --in-place")
    e.add_argument("--yes-no-backup", action="store_true", help="Allow --in-place without --backup")
    e.add_argument("--key-id", type=int, default=None, help="Override active key_id")
    e.add_argument("--mode", choices=["full", "head"], default="full", help="full (default) or head (first 16 KiB)")
    e.add_argument(
        "--nonce",
        choices=["random", "deterministic"],
        default="random",
        help="random (default) or deterministic (stable CDN MD5 for unchanged files)",
    )
    e.add_argument("--include-ext", nargs="*", help="Only encrypt these extensions (e.g. .ast .jst .txt)")
    e.add_argument("--exclude-ext", nargs="*", help="Additional extensions to exclude")
    e.add_argument("--exclude-name", nargs="*", help="Additional filenames to exclude")
    e.add_argument("--no-skip-encrypted", action="store_true", help="Do not skip already-encrypted PMAC files")
    e.add_argument("-j", "--workers", type=int, default=max(1, min(8, os.cpu_count() or 1)), help="Worker processes")
    e.add_argument("--dry-run", action="store_true", help="Print plan without writing files")
    e.add_argument("-v", "--verbose", action="store_true", help="Print every file")
    e.set_defaults(func=cmd_encrypt)

    # decrypt
    d = sub.add_parser("decrypt", help="Decrypt a PMAC file or directory tree")
    d.add_argument("-k", "--key", required=True, help="Path to pmac_key.json")
    d.add_argument("-i", "--input", required=True, help="Input file or directory")
    d.add_argument("-o", "--out", required=True, help="Output file or directory")
    d.add_argument("--copy-plain", action="store_true", help="Copy non-PMAC files to output")
    d.add_argument("-j", "--workers", type=int, default=max(1, min(8, os.cpu_count() or 1)), help="Worker processes")
    d.add_argument("-v", "--verbose", action="store_true", help="Print every file")
    d.set_defaults(func=cmd_decrypt)

    # inspect
    ins = sub.add_parser("inspect", help="Inspect PMAC headers of a file or directory")
    ins.add_argument("-i", "--input", required=True, help="File or directory to inspect")
    ins.add_argument("-k", "--key", default=None, help="Optional pmac_key.json to verify Poly1305 header tags")
    ins.add_argument("-v", "--verbose", action="store_true", help="List every file")
    ins.set_defaults(func=cmd_inspect)

    # update-manifest
    um = sub.add_parser("update-manifest", help="Update size & MD5 in patch_seed.tsv")
    um.add_argument("-m", "--manifest", required=True, help="Input patch_seed.tsv path")
    um.add_argument("-r", "--root", required=True, help="Asset root directory containing DataAndroid/ and jpg/")
    um.add_argument("-o", "--out", default=None, help="Output manifest path (default: overwrite input)")
    um.add_argument(
        "--mode",
        choices=["encrypted", "plaintext"],
        default="encrypted",
        help="encrypted (default, for Java FastNHelper/CDN) or plaintext (for native MD5 checks)",
    )
    um.add_argument("-k", "--key", default=None, help="pmac_key.json (required for plaintext mode, optional verify)")
    um.add_argument("--add-new", action="store_true", help="Append files present under root but absent from manifest")
    um.add_argument("--strict", action="store_true", help="Fail if any manifest entry is missing on disk")
    um.set_defaults(func=cmd_update_manifest)

    # verify-manifest
    vm = sub.add_parser("verify-manifest", help="Verify asset root matches patch_seed.tsv")
    vm.add_argument("-m", "--manifest", required=True, help="Manifest TSV path")
    vm.add_argument("-r", "--root", required=True, help="Asset root directory")
    vm.add_argument("--mode", choices=["encrypted", "plaintext"], default="encrypted")
    vm.add_argument("-k", "--key", default=None, help="pmac_key.json (verifies Poly1305 tag if passed)")
    vm.add_argument("--require-encrypted", action="store_true", help="Fail if any manifest file is not PMAC")
    vm.set_defaults(func=cmd_verify_manifest)

    # export-cert
    ec = sub.add_parser("export-cert", help="Convert DER/PEM certificate to official_cert.hex format")
    ec.add_argument("-c", "--cert", required=True, help="Input .der/.cer/.pem certificate exported from your keystore")
    ec.add_argument("-o", "--out", required=True, help="Output hex file (e.g. assets/official_cert.hex)")
    ec.set_defaults(func=cmd_export_cert)

    return p


def main(argv: Optional[List[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
