#!/usr/bin/env python3
"""
PMAC v1 (PokeMew Asset Container) - RFC 8439 ChaCha20 + Poly1305 implementation.

Zero required third-party dependencies. Automatically accelerates ChaCha20 via
`cryptography` (OpenSSL) when installed, falling back to pure Python otherwise.
"""

from __future__ import annotations

import hashlib
import hmac
import os
import secrets
import struct
from dataclasses import dataclass
from typing import BinaryIO, Dict, Optional, Tuple

PMAC_MAGIC = b"PMAC"
PMAC_VERSION = 1
PMAC_HEADER_SIZE = 40
PMAC_HEADER_AUTH_LEN = 28  # bytes [0..27] authenticated by Poly1305
PMAC_TAG_SIZE = 12         # truncated 96-bit Poly1305 tag
PMAC_NONCE_SIZE = 12
PMAC_KEY_SIZE = 32

PMAC_FLAG_FULL = 0x00
PMAC_FLAG_HEAD_ONLY = 0x01
PMAC_KNOWN_FLAGS_MASK = PMAC_FLAG_HEAD_ONLY
PMAC_HEAD_ENCRYPT_SIZE = 16384  # 16 KiB

# Max payload size for 32-bit block counter starting at 1: (2^32 - 1) * 64
PMAC_MAX_PLAIN_SIZE = ((1 << 32) - 1) * 64

_HEADER_STRUCT = struct.Struct("<4sBBHQ12s12s")
_HEADER_PREFIX_STRUCT = struct.Struct("<4sBBHQ12s")
_U32_MASK = 0xFFFFFFFF
_POLY_P = (1 << 130) - 5

assert _HEADER_STRUCT.size == PMAC_HEADER_SIZE
assert _HEADER_PREFIX_STRUCT.size == PMAC_HEADER_AUTH_LEN

# Optional OpenSSL acceleration via `cryptography`
try:
    from cryptography.hazmat.primitives.ciphers import Cipher as _OsslCipher
    from cryptography.hazmat.primitives.ciphers.algorithms import ChaCha20 as _OsslChaCha20
    HAS_OPENSSL_BACKEND = True
except Exception:  # pragma: no cover - optional dependency
    _OsslCipher = None
    _OsslChaCha20 = None
    HAS_OPENSSL_BACKEND = False


class PmacError(Exception):
    """Base error for invalid or corrupted PMAC containers."""


class PmacKeyNotFoundError(PmacError):
    """Raised when header key_id is missing from the provided keyring."""


class PmacAuthError(PmacError):
    """Raised when the Poly1305 header tag check fails (wrong key or tampered header)."""


@dataclass(frozen=True)
class PmacHeader:
    version: int
    flags: int
    key_id: int
    plain_size: int
    nonce: bytes
    hdr_tag: bytes

    @property
    def is_head_only(self) -> bool:
        return bool(self.flags & PMAC_FLAG_HEAD_ONLY)

    @property
    def mode_name(self) -> str:
        return "head-16k" if self.is_head_only else "full"

    def prefix_bytes(self) -> bytes:
        return _HEADER_PREFIX_STRUCT.pack(
            PMAC_MAGIC,
            self.version,
            self.flags,
            self.key_id,
            self.plain_size,
            self.nonce,
        )

    def to_bytes(self) -> bytes:
        return _HEADER_STRUCT.pack(
            PMAC_MAGIC,
            self.version,
            self.flags,
            self.key_id,
            self.plain_size,
            self.nonce,
            self.hdr_tag,
        )


def _rotl32(v: int, c: int) -> int:
    v &= _U32_MASK
    return ((v << c) | (v >> (32 - c))) & _U32_MASK


def chacha20_block_pure(key: bytes, counter: int, nonce: bytes) -> bytes:
    """RFC 8439 Section 2.3 ChaCha20 block function (64 bytes output)."""
    if len(key) != PMAC_KEY_SIZE:
        raise ValueError(f"ChaCha20 key must be 32 bytes, got {len(key)}")
    if len(nonce) != PMAC_NONCE_SIZE:
        raise ValueError(f"ChaCha20 nonce must be 12 bytes, got {len(nonce)}")
    if not (0 <= counter <= _U32_MASK):
        raise ValueError(f"ChaCha20 block counter out of uint32 range: {counter}")

    k0, k1, k2, k3, k4, k5, k6, k7 = struct.unpack("<8I", key)
    n0, n1, n2 = struct.unpack("<3I", nonce)

    c0, c1, c2, c3 = 0x61707865, 0x3320646E, 0x79622D32, 0x6B206574
    x0, x1, x2, x3 = c0, c1, c2, c3
    x4, x5, x6, x7 = k0, k1, k2, k3
    x8, x9, x10, x11 = k4, k5, k6, k7
    x12, x13, x14, x15 = counter, n0, n1, n2

    m = _U32_MASK
    for _ in range(10):
        # Column rounds
        x0 = (x0 + x4) & m; x12 ^= x0; x12 = ((x12 << 16) | (x12 >> 16)) & m
        x8 = (x8 + x12) & m; x4 ^= x8; x4 = ((x4 << 12) | (x4 >> 20)) & m
        x0 = (x0 + x4) & m; x12 ^= x0; x12 = ((x12 << 8) | (x12 >> 24)) & m
        x8 = (x8 + x12) & m; x4 ^= x8; x4 = ((x4 << 7) | (x4 >> 25)) & m

        x1 = (x1 + x5) & m; x13 ^= x1; x13 = ((x13 << 16) | (x13 >> 16)) & m
        x9 = (x9 + x13) & m; x5 ^= x9; x5 = ((x5 << 12) | (x5 >> 20)) & m
        x1 = (x1 + x5) & m; x13 ^= x1; x13 = ((x13 << 8) | (x13 >> 24)) & m
        x9 = (x9 + x13) & m; x5 ^= x9; x5 = ((x5 << 7) | (x5 >> 25)) & m

        x2 = (x2 + x6) & m; x14 ^= x2; x14 = ((x14 << 16) | (x14 >> 16)) & m
        x10 = (x10 + x14) & m; x6 ^= x10; x6 = ((x6 << 12) | (x6 >> 20)) & m
        x2 = (x2 + x6) & m; x14 ^= x2; x14 = ((x14 << 8) | (x14 >> 24)) & m
        x10 = (x10 + x14) & m; x6 ^= x10; x6 = ((x6 << 7) | (x6 >> 25)) & m

        x3 = (x3 + x7) & m; x15 ^= x3; x15 = ((x15 << 16) | (x15 >> 16)) & m
        x11 = (x11 + x15) & m; x7 ^= x11; x7 = ((x7 << 12) | (x7 >> 20)) & m
        x3 = (x3 + x7) & m; x15 ^= x3; x15 = ((x15 << 8) | (x15 >> 24)) & m
        x11 = (x11 + x15) & m; x7 ^= x11; x7 = ((x7 << 7) | (x7 >> 25)) & m

        # Diagonal rounds
        x0 = (x0 + x5) & m; x15 ^= x0; x15 = ((x15 << 16) | (x15 >> 16)) & m
        x10 = (x10 + x15) & m; x5 ^= x10; x5 = ((x5 << 12) | (x5 >> 20)) & m
        x0 = (x0 + x5) & m; x15 ^= x0; x15 = ((x15 << 8) | (x15 >> 24)) & m
        x10 = (x10 + x15) & m; x5 ^= x10; x5 = ((x5 << 7) | (x5 >> 25)) & m

        x1 = (x1 + x6) & m; x12 ^= x1; x12 = ((x12 << 16) | (x12 >> 16)) & m
        x11 = (x11 + x12) & m; x6 ^= x11; x6 = ((x6 << 12) | (x6 >> 20)) & m
        x1 = (x1 + x6) & m; x12 ^= x1; x12 = ((x12 << 8) | (x12 >> 24)) & m
        x11 = (x11 + x12) & m; x6 ^= x11; x6 = ((x6 << 7) | (x6 >> 25)) & m

        x2 = (x2 + x7) & m; x13 ^= x2; x13 = ((x13 << 16) | (x13 >> 16)) & m
        x8 = (x8 + x13) & m; x7 ^= x8; x7 = ((x7 << 12) | (x7 >> 20)) & m
        x2 = (x2 + x7) & m; x13 ^= x2; x13 = ((x13 << 8) | (x13 >> 24)) & m
        x8 = (x8 + x13) & m; x7 ^= x8; x7 = ((x7 << 7) | (x7 >> 25)) & m

        x3 = (x3 + x4) & m; x14 ^= x3; x14 = ((x14 << 16) | (x14 >> 16)) & m
        x9 = (x9 + x14) & m; x4 ^= x9; x4 = ((x4 << 12) | (x4 >> 20)) & m
        x3 = (x3 + x4) & m; x14 ^= x3; x14 = ((x14 << 8) | (x14 >> 24)) & m
        x9 = (x9 + x14) & m; x4 ^= x9; x4 = ((x4 << 7) | (x4 >> 25)) & m

    return struct.pack(
        "<16I",
        (x0 + c0) & m, (x1 + c1) & m, (x2 + c2) & m, (x3 + c3) & m,
        (x4 + k0) & m, (x5 + k1) & m, (x6 + k2) & m, (x7 + k3) & m,
        (x8 + k4) & m, (x9 + k5) & m, (x10 + k6) & m, (x11 + k7) & m,
        (x12 + counter) & m, (x13 + n0) & m, (x14 + n1) & m, (x15 + n2) & m,
    )


def chacha20_xor(
    key: bytes,
    nonce: bytes,
    data: bytes,
    byte_offset: int = 0,
    initial_counter: int = 1,
    *,
    force_pure: bool = False,
) -> bytes:
    """
    XOR `data` with RFC 8439 ChaCha20 keystream at arbitrary `byte_offset`.

    With `initial_counter=1`, byte offset 0 corresponds to block counter 1 byte 0
    (reserving block counter 0 for Poly1305 one-time key generation).
    """
    if not data:
        return b""
    if byte_offset < 0:
        raise ValueError("byte_offset must be non-negative")

    block_idx, block_off = divmod(byte_offset, 64)
    start_counter = initial_counter + block_idx
    end_blocks = (block_off + len(data) + 63) // 64
    if start_counter + end_blocks - 1 > _U32_MASK:
        raise ValueError("ChaCha20 counter overflow (> 256 GiB)")

    if HAS_OPENSSL_BACKEND and not force_pure:
        # `cryptography`'s ChaCha20 takes 16-byte nonce = uint32_le(counter) || nonce12
        nonce16 = struct.pack("<I", start_counter) + nonce
        enc = _OsslCipher(_OsslChaCha20(key, nonce16), mode=None).encryptor()
        if block_off:
            enc.update(b"\x00" * block_off)
        return enc.update(data)

    mv = memoryview(data)
    out = bytearray(len(data))
    pos = 0
    counter = start_counter
    total = len(data)
    while pos < total:
        ks = chacha20_block_pure(key, counter, nonce)
        take = min(64 - block_off, total - pos)
        ks_slice = ks[block_off : block_off + take]
        chunk = mv[pos : pos + take]
        val = int.from_bytes(chunk, "little") ^ int.from_bytes(ks_slice, "little")
        out[pos : pos + take] = val.to_bytes(take, "little")
        pos += take
        block_off = 0
        counter += 1
    return bytes(out)


def poly1305_mac(otk: bytes, msg: bytes) -> bytes:
    """RFC 8439 Section 2.5 Poly1305 MAC (16 bytes output)."""
    if len(otk) != 32:
        raise ValueError(f"Poly1305 one-time key must be 32 bytes, got {len(otk)}")
    r = int.from_bytes(otk[:16], "little")
    r &= 0x0FFFFFFC0FFFFFFC0FFFFFFC0FFFFFFF
    s = int.from_bytes(otk[16:32], "little")

    acc = 0
    for i in range(0, len(msg), 16):
        block = msg[i : i + 16]
        n = int.from_bytes(block + b"\x01", "little")
        acc = ((acc + n) * r) % _POLY_P

    acc = (acc + s) & ((1 << 128) - 1)
    return acc.to_bytes(16, "little")


def poly1305_key_gen(key: bytes, nonce: bytes) -> bytes:
    """RFC 8439 Section 2.6 one-time Poly1305 key from ChaCha20 block counter 0."""
    return chacha20_block_pure(key, 0, nonce)[:32]


def compute_header_tag(key: bytes, prefix_28: bytes, nonce: bytes) -> bytes:
    """Compute 12-byte truncated Poly1305 tag over the first 28 header bytes."""
    if len(prefix_28) != PMAC_HEADER_AUTH_LEN:
        raise ValueError(f"Expected {PMAC_HEADER_AUTH_LEN}-byte header prefix")
    otk = poly1305_key_gen(key, nonce)
    return poly1305_mac(otk, prefix_28)[:PMAC_TAG_SIZE]


def derive_deterministic_nonce(key: bytes, rel_path: str, plaintext_sha256: bytes) -> bytes:
    """
    Derive a unique 12-byte nonce from (key, normalized rel_path, sha256(plaintext)).
    Any change to either path or file contents produces a fresh nonce while keeping
    re-encryption of unchanged files bit-identical for CDN caching.
    """
    norm_path = rel_path.replace("\\", "/").lstrip("/").encode("utf-8")
    h = hashlib.sha256()
    h.update(key)
    h.update(b"pmac-nonce-v1\x00")
    h.update(norm_path)
    h.update(b"\x00")
    h.update(plaintext_sha256)
    return h.digest()[:PMAC_NONCE_SIZE]


def build_header(
    key: bytes,
    plain_size: int,
    *,
    key_id: int = 1,
    flags: int = PMAC_FLAG_FULL,
    nonce: Optional[bytes] = None,
) -> PmacHeader:
    if not (1 <= key_id <= 0xFFFF):
        raise ValueError(f"key_id must be in 1..65535, got {key_id}")
    if flags & ~PMAC_KNOWN_FLAGS_MASK:
        raise ValueError(f"Unsupported PMAC flags: 0x{flags:02x}")
    if not (0 <= plain_size <= PMAC_MAX_PLAIN_SIZE):
        raise ValueError(f"plain_size out of range: {plain_size}")
    if nonce is None:
        nonce = secrets.token_bytes(PMAC_NONCE_SIZE)
    elif len(nonce) != PMAC_NONCE_SIZE:
        raise ValueError(f"nonce must be 12 bytes, got {len(nonce)}")

    prefix = _HEADER_PREFIX_STRUCT.pack(
        PMAC_MAGIC, PMAC_VERSION, flags, key_id, plain_size, nonce
    )
    tag = compute_header_tag(key, prefix, nonce)
    return PmacHeader(
        version=PMAC_VERSION,
        flags=flags,
        key_id=key_id,
        plain_size=plain_size,
        nonce=nonce,
        hdr_tag=tag,
    )


def parse_header_unverified(data: bytes) -> Optional[PmacHeader]:
    """Parse a 40-byte PMAC header without checking the MAC tag. Returns None if not PMAC."""
    if len(data) < PMAC_HEADER_SIZE:
        return None
    magic, version, flags, key_id, plain_size, nonce, hdr_tag = _HEADER_STRUCT.unpack_from(data, 0)
    if magic != PMAC_MAGIC:
        return None
    return PmacHeader(
        version=version,
        flags=flags,
        key_id=key_id,
        plain_size=plain_size,
        nonce=nonce,
        hdr_tag=hdr_tag,
    )


def verify_header(
    header: PmacHeader,
    keyring: Dict[int, bytes],
    total_size: Optional[int] = None,
) -> bytes:
    """Validate version, flags, total_size (if given), key_id, and Poly1305 tag. Returns key."""
    if header.version != PMAC_VERSION:
        raise PmacError(f"Unsupported PMAC version: {header.version}")
    if header.flags & ~PMAC_KNOWN_FLAGS_MASK:
        raise PmacError(f"Unsupported PMAC flags: 0x{header.flags:02x}")
    if total_size is not None and total_size != PMAC_HEADER_SIZE + header.plain_size:
        raise PmacError(
            f"Size mismatch: container is {total_size} bytes, "
            f"header expects {PMAC_HEADER_SIZE + header.plain_size}"
        )
    key = keyring.get(header.key_id)
    if key is None:
        raise PmacKeyNotFoundError(f"key_id={header.key_id} not found in keyring")
    expected = compute_header_tag(key, header.prefix_bytes(), header.nonce)
    if not hmac.compare_digest(header.hdr_tag, expected):
        raise PmacAuthError(f"Header Poly1305 tag mismatch for key_id={header.key_id}")
    return key


def transform_payload_range(
    key: bytes,
    nonce: bytes,
    flags: int,
    byte_offset: int,
    data: bytes,
    *,
    force_pure: bool = False,
) -> bytes:
    """Encrypt or decrypt a slice `[byte_offset, byte_offset + len(data))` respecting flags."""
    if not data:
        return b""
    if flags & PMAC_FLAG_HEAD_ONLY:
        if byte_offset >= PMAC_HEAD_ENCRYPT_SIZE:
            return bytes(data)
        enc_len = min(len(data), PMAC_HEAD_ENCRYPT_SIZE - byte_offset)
        head = chacha20_xor(key, nonce, data[:enc_len], byte_offset, 1, force_pure=force_pure)
        if enc_len == len(data):
            return head
        return head + bytes(data[enc_len:])
    return chacha20_xor(key, nonce, data, byte_offset, 1, force_pure=force_pure)


def encrypt_bytes(
    plaintext: bytes,
    key: bytes,
    *,
    key_id: int = 1,
    flags: int = PMAC_FLAG_FULL,
    nonce: Optional[bytes] = None,
    deterministic_rel_path: Optional[str] = None,
) -> bytes:
    if nonce is None and deterministic_rel_path is not None:
        pt_hash = hashlib.sha256(plaintext).digest()
        nonce = derive_deterministic_nonce(key, deterministic_rel_path, pt_hash)
    hdr = build_header(key, len(plaintext), key_id=key_id, flags=flags, nonce=nonce)
    payload = transform_payload_range(key, hdr.nonce, flags, 0, plaintext)
    return hdr.to_bytes() + payload


def decrypt_bytes(
    blob: bytes,
    keyring: Dict[int, bytes],
    *,
    passthrough_plain: bool = False,
) -> Tuple[bytes, Optional[PmacHeader]]:
    hdr = parse_header_unverified(blob)
    if hdr is None:
        if passthrough_plain:
            return blob, None
        raise PmacError("Input does not start with PMAC magic header")
    key = verify_header(hdr, keyring, total_size=len(blob))
    payload = transform_payload_range(key, hdr.nonce, hdr.flags, 0, blob[PMAC_HEADER_SIZE:])
    return payload, hdr


def _sha256_file(path: str, chunk_size: int = 1 << 20) -> Tuple[bytes, int]:
    h = hashlib.sha256()
    total = 0
    with open(path, "rb") as f:
        while True:
            buf = f.read(chunk_size)
            if not buf:
                break
            h.update(buf)
            total += len(buf)
    return h.digest(), total


def encrypt_stream(
    src: BinaryIO,
    dst: BinaryIO,
    plain_size: int,
    key: bytes,
    *,
    key_id: int = 1,
    flags: int = PMAC_FLAG_FULL,
    nonce: Optional[bytes] = None,
    chunk_size: int = 1 << 20,
) -> PmacHeader:
    hdr = build_header(key, plain_size, key_id=key_id, flags=flags, nonce=nonce)
    dst.write(hdr.to_bytes())
    offset = 0
    while True:
        buf = src.read(chunk_size)
        if not buf:
            break
        dst.write(transform_payload_range(key, hdr.nonce, flags, offset, buf))
        offset += len(buf)
    if offset != plain_size:
        raise PmacError(f"Input size changed during encryption: expected {plain_size}, read {offset}")
    return hdr


def encrypt_file(
    src_path: str,
    dst_path: str,
    key: bytes,
    *,
    key_id: int = 1,
    flags: int = PMAC_FLAG_FULL,
    deterministic_rel_path: Optional[str] = None,
    chunk_size: int = 1 << 20,
) -> PmacHeader:
    if deterministic_rel_path is not None:
        pt_hash, plain_size = _sha256_file(src_path, chunk_size)
        nonce = derive_deterministic_nonce(key, deterministic_rel_path, pt_hash)
    else:
        plain_size = os.path.getsize(src_path)
        nonce = secrets.token_bytes(PMAC_NONCE_SIZE)

    os.makedirs(os.path.dirname(os.path.abspath(dst_path)), exist_ok=True)
    tmp_path = dst_path + ".pmac_tmp"
    try:
        with open(src_path, "rb") as fin, open(tmp_path, "wb") as fout:
            hdr = encrypt_stream(
                fin, fout, plain_size, key,
                key_id=key_id, flags=flags, nonce=nonce, chunk_size=chunk_size,
            )
        os.replace(tmp_path, dst_path)
        return hdr
    except Exception:
        if os.path.exists(tmp_path):
            os.remove(tmp_path)
        raise


def decrypt_file(
    src_path: str,
    dst_path: str,
    keyring: Dict[int, bytes],
    *,
    chunk_size: int = 1 << 20,
) -> PmacHeader:
    total_size = os.path.getsize(src_path)
    os.makedirs(os.path.dirname(os.path.abspath(dst_path)), exist_ok=True)
    tmp_path = dst_path + ".pmac_tmp"
    try:
        with open(src_path, "rb") as fin:
            raw_hdr = fin.read(PMAC_HEADER_SIZE)
            hdr = parse_header_unverified(raw_hdr)
            if hdr is None:
                raise PmacError(f"Not a PMAC file: {src_path}")
            key = verify_header(hdr, keyring, total_size=total_size)
            with open(tmp_path, "wb") as fout:
                offset = 0
                while True:
                    buf = fin.read(chunk_size)
                    if not buf:
                        break
                    fout.write(transform_payload_range(key, hdr.nonce, hdr.flags, offset, buf))
                    offset += len(buf)
                if offset != hdr.plain_size:
                    raise PmacError(
                        f"Truncated payload in {src_path}: expected {hdr.plain_size}, got {offset}"
                    )
        os.replace(tmp_path, dst_path)
        return hdr
    except Exception:
        if os.path.exists(tmp_path):
            os.remove(tmp_path)
        raise


def md5_and_size_file(
    path: str,
    *,
    plaintext_mode: bool = False,
    keyring: Optional[Dict[int, bytes]] = None,
    chunk_size: int = 1 << 20,
) -> Tuple[int, str, bool]:
    """
    Return `(size, md5_hex_lower, is_pmac_encrypted)`.
    When `plaintext_mode=True` and the file is a valid PMAC container, computes
    the size and MD5 of the decrypted plaintext without modifying the file.
    """
    raw_size = os.path.getsize(path)
    h = hashlib.md5()
    with open(path, "rb") as f:
        head = f.read(PMAC_HEADER_SIZE)
        hdr = parse_header_unverified(head)
        is_pmac = False
        if hdr is not None and raw_size == PMAC_HEADER_SIZE + hdr.plain_size:
            if keyring is not None:
                key = verify_header(hdr, keyring, total_size=raw_size)
                is_pmac = True
                if plaintext_mode:
                    offset = 0
                    while True:
                        buf = f.read(chunk_size)
                        if not buf:
                            break
                        h.update(transform_payload_range(key, hdr.nonce, hdr.flags, offset, buf))
                        offset += len(buf)
                    return hdr.plain_size, h.hexdigest(), True
            else:
                is_pmac = True
                if plaintext_mode:
                    raise ValueError("keyring is required for plaintext_mode on PMAC files")

        # Hash raw on-disk bytes
        h.update(head)
        while True:
            buf = f.read(chunk_size)
            if not buf:
                break
            h.update(buf)
    return raw_size, h.hexdigest(), is_pmac
