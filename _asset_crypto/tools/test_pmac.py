#!/usr/bin/env python3
"""
Unit & integration tests for PMAC v1 (RFC 8439 ChaCha20 + Poly1305, C limb mirror,
obfuscated key header round-trip, CLI encrypt/decrypt/inspect/manifest/export-cert).
"""

from __future__ import annotations

import hashlib
import os
import random
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

_TOOLS_DIR = Path(__file__).resolve().parent
_CRYPTO_ROOT = _TOOLS_DIR.parent
_APK_ROOT = _CRYPTO_ROOT.parent
if str(_TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(_TOOLS_DIR))

import pmac_crypto as pc
import pmac_tool as pt


def _load32_le(b: bytes, off: int) -> int:
    return (b[off] | (b[off + 1] << 8) | (b[off + 2] << 16) | (b[off + 3] << 24)) & 0xFFFFFFFF


def _poly1305_c_5x26_mirror(otk: bytes, msg: bytes) -> bytes:
    """
    Bit-exact mirror of `pmac_poly1305_mac` in native/src/chacha20_poly1305.c
    (5x26-bit limbs, strict uint32/uint64 overflow checks).
    """
    u32 = 0xFFFFFFFF
    u64 = 0xFFFFFFFFFFFFFFFF

    r0 = (_load32_le(otk, 0)) & 0x3FFFFFF
    r1 = (_load32_le(otk, 3) >> 2) & 0x3FFFF03
    r2 = (_load32_le(otk, 6) >> 4) & 0x3FFC0FF
    r3 = (_load32_le(otk, 9) >> 6) & 0x3F03FFF
    r4 = (_load32_le(otk, 12) >> 8) & 0x00FFFFF

    s1, s2, s3, s4 = r1 * 5, r2 * 5, r3 * 5, r4 * 5
    h0 = h1 = h2 = h3 = h4 = 0

    pos = 0
    length = len(msg)
    while pos < length:
        if length - pos >= 16:
            blk = msg[pos : pos + 16]
            hibit = 1 << 24
            pos += 16
        else:
            rem = length - pos
            tmp = bytearray(16)
            tmp[:rem] = msg[pos:]
            tmp[rem] = 0x01
            blk = bytes(tmp)
            hibit = 0
            pos = length

        h0 = (h0 + ((_load32_le(blk, 0)) & 0x3FFFFFF)) & u32
        h1 = (h1 + ((_load32_le(blk, 3) >> 2) & 0x3FFFFFF)) & u32
        h2 = (h2 + ((_load32_le(blk, 6) >> 4) & 0x3FFFFFF)) & u32
        h3 = (h3 + ((_load32_le(blk, 9) >> 6) & 0x3FFFFFF)) & u32
        h4 = (h4 + ((_load32_le(blk, 12) >> 8) | hibit)) & u32

        d0 = h0 * r0 + h1 * s4 + h2 * s3 + h3 * s2 + h4 * s1
        d1 = h0 * r1 + h1 * r0 + h2 * s4 + h3 * s3 + h4 * s2
        d2 = h0 * r2 + h1 * r1 + h2 * r0 + h3 * s4 + h4 * s3
        d3 = h0 * r3 + h1 * r2 + h2 * r1 + h3 * r0 + h4 * s4
        d4 = h0 * r4 + h1 * r3 + h2 * r2 + h3 * r1 + h4 * r0
        # Ensure zero uint64_t overflow in C
        assert max(d0, d1, d2, d3, d4) <= u64

        c = (d0 >> 26) & u32; h0 = d0 & 0x3FFFFFF
        d1 += c; assert d1 <= u64; c = (d1 >> 26) & u32; h1 = d1 & 0x3FFFFFF
        d2 += c; assert d2 <= u64; c = (d2 >> 26) & u32; h2 = d2 & 0x3FFFFFF
        d3 += c; assert d3 <= u64; c = (d3 >> 26) & u32; h3 = d3 & 0x3FFFFFF
        d4 += c; assert d4 <= u64; c = (d4 >> 26) & u32; h4 = d4 & 0x3FFFFFF
        h0 = (h0 + c * 5) & u32; c = h0 >> 26; h0 &= 0x3FFFFFF
        h1 = (h1 + c) & u32

    c = h1 >> 26; h1 &= 0x3FFFFFF
    h2 = (h2 + c) & u32; c = h2 >> 26; h2 &= 0x3FFFFFF
    h3 = (h3 + c) & u32; c = h3 >> 26; h3 &= 0x3FFFFFF
    h4 = (h4 + c) & u32; c = h4 >> 26; h4 &= 0x3FFFFFF
    h0 = (h0 + c * 5) & u32; c = h0 >> 26; h0 &= 0x3FFFFFF
    h1 = (h1 + c) & u32

    g0 = (h0 + 5) & u32; c = g0 >> 26; g0 &= 0x3FFFFFF
    g1 = (h1 + c) & u32; c = g1 >> 26; g1 &= 0x3FFFFFF
    g2 = (h2 + c) & u32; c = g2 >> 26; g2 &= 0x3FFFFFF
    g3 = (h3 + c) & u32; c = g3 >> 26; g3 &= 0x3FFFFFF
    g4 = (h4 + c - (1 << 26)) & u32

    mask = ((g4 >> 31) - 1) & u32
    g0 &= mask; g1 &= mask; g2 &= mask; g3 &= mask; g4 &= mask
    mask = (~mask) & u32
    h0 = (h0 & mask) | g0
    h1 = (h1 & mask) | g1
    h2 = (h2 & mask) | g2
    h3 = (h3 & mask) | g3
    h4 = (h4 & mask) | g4

    w0 = (h0 | (h1 << 26)) & u32
    w1 = ((h1 >> 6) | (h2 << 20)) & u32
    w2 = ((h2 >> 12) | (h3 << 14)) & u32
    w3 = ((h3 >> 18) | (h4 << 8)) & u32

    f = w0 + _load32_le(otk, 16); w0 = f & u32
    f = w1 + _load32_le(otk, 20) + (f >> 32); w1 = f & u32
    f = w2 + _load32_le(otk, 24) + (f >> 32); w2 = f & u32
    f = w3 + _load32_le(otk, 28) + (f >> 32); w3 = f & u32

    return struct.pack("<4I", w0, w1, w2, w3)


def _decode_keys_from_c_header(header_text: str) -> dict[int, bytes]:
    """Parse generated pmac_key_gen.h and simulate C `pmac_load_key()` exactly."""
    arrays: dict[str, list[int]] = {}
    for m in re.finditer(r"static const uint8_t (k_pmac_[a-z]+_\d+)\[32\] = \{([^}]+)\};", header_text):
        vals = [int(x, 16) for x in re.findall(r"0x([0-9A-Fa-f]{2})u", m.group(2))]
        assert len(vals) == 32
        arrays[m.group(1)] = vals

    result: dict[int, bytes] = {}
    for m in re.finditer(
        r"\{\s*(\d+)u,\s*0x([0-9A-Fa-f]{2})u,\s*(k_pmac_sa_\d+),\s*(k_pmac_sb_\d+),\s*(k_pmac_ac_\d+),\s*(k_pmac_pm_\d+)\s*\}",
        header_text,
    ):
        kid = int(m.group(1))
        salt = int(m.group(2), 16)
        sa = arrays[m.group(3)]
        sb = arrays[m.group(4)]
        ac = arrays[m.group(5)]
        pm = arrays[m.group(6)]
        out = bytearray(32)
        for s in range(32):
            idx = pm[s] & 31
            rot = ((idx * 3) + salt) & 7
            x = sa[s] ^ sb[s]
            ror = x if rot == 0 else ((x >> rot) | ((x << (8 - rot)) & 0xFF))
            out[idx] = (ror - ac[s]) & 0xFF
        result[kid] = bytes(out)
    return result


class TestRfc8439Vectors(unittest.TestCase):
    def test_chacha20_block_rfc8439_2_3_2(self) -> None:
        key = bytes(range(32))
        nonce = bytes.fromhex("000000090000004a00000000")
        expected = bytes.fromhex(
            "10f1e7e4d13b5915500fdd1fa32071c4"
            "c7d1f4c733c068030422aa9ac3d46c4e"
            "d2826446079faa0914c2d705d98b02a2"
            "b5129cd1de164eb9cbd083e8a2503c4e"
        )
        self.assertEqual(pc.chacha20_block_pure(key, 1, nonce), expected)

    def test_chacha20_encrypt_rfc8439_2_4_2(self) -> None:
        key = bytes(range(32))
        nonce = bytes.fromhex("000000000000004a00000000")
        pt = (
            b"Ladies and Gentlemen of the class of '99: If I could offer you only "
            b"one tip for the future, sunscreen would be it."
        )
        expected = bytes.fromhex(
            "6e2e359a2568f98041ba0728dd0d6981"
            "e97e7aec1d4360c20a27afccfd9fae0b"
            "f91b65c5524733ab8f593dabcd62b357"
            "1639d624e65152ab8f530c359f0861d8"
            "07ca0dbf500d6a6156a38e088a22b65e"
            "52bc514d16ccf806818ce91ab7793736"
            "5af90bbf74a35be6b40b8eedf2785e42"
            "874d"
        )
        self.assertEqual(pc.chacha20_xor(key, nonce, pt, 0, 1, force_pure=True), expected)
        self.assertEqual(pc.chacha20_xor(key, nonce, pt, 0, 1, force_pure=False), expected)

    def test_poly1305_rfc8439_2_5_2_and_c_mirror(self) -> None:
        otk = bytes.fromhex("85d6be7857556d337f4452fe42d506a80103808afb0db2fd4abff6af4149f51b")
        msg = b"Cryptographic Forum Research Group"
        expected = bytes.fromhex("a8061dc1305136c6c22b8baf0c0127a9")
        self.assertEqual(pc.poly1305_mac(otk, msg), expected)
        self.assertEqual(_poly1305_c_5x26_mirror(otk, msg), expected)

    def test_poly1305_keygen_rfc8439_2_6_2(self) -> None:
        key = bytes.fromhex("808182838485868788898a8b8c8d8e8f909192939495969798999a9b9c9d9e9f")
        nonce = bytes.fromhex("000000000001020304050607")
        expected = bytes.fromhex("8ad5a08b905f81cc815040274ab29471a833b637e3fd0da508dbb8e2fdd1a646")
        self.assertEqual(pc.poly1305_key_gen(key, nonce), expected)

    def test_poly1305_c_mirror_fuzz_and_edges(self) -> None:
        rng = random.Random(1337)
        # Edge case: all-0xFF stresses carries and final h >= (2^130 - 5) reduction
        edge_otk = b"\xff" * 32
        for sz in (0, 1, 15, 16, 17, 28, 31, 32, 48, 64, 127):
            msg = b"\xff" * sz
            self.assertEqual(pc.poly1305_mac(edge_otk, msg), _poly1305_c_5x26_mirror(edge_otk, msg))
        # Boundary reduction case: h exactly equals 2^130 - 5 (r = 1, single block)
        otk_one = b"\x01" + b"\x00" * 15 + b"\x00" * 16
        for m in (b"\xfb" + b"\xff" * 15, b"\xfa" + b"\xff" * 15, b"\xfc" + b"\xff" * 15):
            self.assertEqual(pc.poly1305_mac(otk_one, m), _poly1305_c_5x26_mirror(otk_one, m))
        # 200 randomized inputs
        for _ in range(200):
            otk = rng.randbytes(32)
            msg = rng.randbytes(rng.randint(0, 200))
            self.assertEqual(pc.poly1305_mac(otk, msg), _poly1305_c_5x26_mirror(otk, msg))


class TestPmacContainer(unittest.TestCase):
    def setUp(self) -> None:
        self.key1 = hashlib.sha256(b"test-key-1").digest()
        self.key2 = hashlib.sha256(b"test-key-2").digest()
        self.keyring = {1: self.key1, 2: self.key2}

    def test_roundtrip_various_sizes_and_modes(self) -> None:
        rng = random.Random(42)
        sizes = [0, 1, 12, 39, 40, 41, 63, 64, 65, 128, 16383, 16384, 16385, 70000]
        for flags in (pc.PMAC_FLAG_FULL, pc.PMAC_FLAG_HEAD_ONLY):
            for sz in sizes:
                pt = rng.randbytes(sz)
                ct = pc.encrypt_bytes(pt, self.key1, key_id=1, flags=flags)
                self.assertEqual(len(ct), pc.PMAC_HEADER_SIZE + sz)
                if flags == pc.PMAC_FLAG_HEAD_ONLY and sz > pc.PMAC_HEAD_ENCRYPT_SIZE:
                    self.assertEqual(
                        ct[pc.PMAC_HEADER_SIZE + pc.PMAC_HEAD_ENCRYPT_SIZE :],
                        pt[pc.PMAC_HEAD_ENCRYPT_SIZE :],
                    )
                dec, hdr = pc.decrypt_bytes(ct, self.keyring)
                self.assertIsNotNone(hdr)
                self.assertEqual(dec, pt)
                assert hdr is not None
                self.assertEqual(hdr.plain_size, sz)
                self.assertEqual(hdr.flags, flags)

    def test_random_unaligned_seek_slices(self) -> None:
        rng = random.Random(99)
        pt = rng.randbytes(40000)
        for flags in (pc.PMAC_FLAG_FULL, pc.PMAC_FLAG_HEAD_ONLY):
            ct = pc.encrypt_bytes(pt, self.key1, key_id=1, flags=flags)
            hdr = pc.parse_header_unverified(ct)
            assert hdr is not None
            payload = ct[pc.PMAC_HEADER_SIZE :]

            explicit = [
                (0, 0), (0, 1), (63, 2), (64, 64), (1, 130),
                (16380, 16), (16383, 1), (16384, 1), (16384, 200), (39999, 1),
            ]
            for off, slen in explicit:
                got = pc.transform_payload_range(self.key1, hdr.nonce, flags, off, payload[off : off + slen])
                self.assertEqual(got, pt[off : off + slen])

            for _ in range(100):
                off = rng.randint(0, len(pt) - 1)
                slen = rng.randint(1, min(4096, len(pt) - off))
                got_fast = pc.transform_payload_range(
                    self.key1, hdr.nonce, flags, off, payload[off : off + slen], force_pure=False
                )
                got_pure = pc.transform_payload_range(
                    self.key1, hdr.nonce, flags, off, payload[off : off + slen], force_pure=True
                )
                self.assertEqual(got_fast, pt[off : off + slen])
                self.assertEqual(got_pure, pt[off : off + slen])

    def test_header_bitflip_tamper_rejected(self) -> None:
        pt = b"PokeMew secret asset content!" * 10
        ct = pc.encrypt_bytes(pt, self.key1, key_id=1)
        for byte_idx in range(pc.PMAC_HEADER_SIZE):
            bad = bytearray(ct)
            bad[byte_idx] ^= 0x01
            with self.assertRaises(pc.PmacError, msg=f"bitflip at byte {byte_idx} not rejected"):
                pc.decrypt_bytes(bytes(bad), self.keyring)

        # Truncated and extended container
        with self.assertRaises(pc.PmacError):
            pc.decrypt_bytes(ct[:-1], self.keyring)
        with self.assertRaises(pc.PmacError):
            pc.decrypt_bytes(ct + b"\x00", self.keyring)

        # Wrong key & unknown key_id
        with self.assertRaises(pc.PmacAuthError):
            pc.decrypt_bytes(ct, {1: self.key2})
        with self.assertRaises(pc.PmacKeyNotFoundError):
            pc.decrypt_bytes(ct, {2: self.key2})

    def test_deterministic_nonce_and_plaintext_passthrough(self) -> None:
        pt = b"sample texture data"
        c1 = pc.encrypt_bytes(pt, self.key1, deterministic_rel_path="DataAndroid/123.ast")
        c2 = pc.encrypt_bytes(pt, self.key1, deterministic_rel_path=r"DataAndroid\123.ast")
        c_diff_path = pc.encrypt_bytes(pt, self.key1, deterministic_rel_path="DataAndroid/124.ast")
        c_diff_data = pc.encrypt_bytes(pt + b"!", self.key1, deterministic_rel_path="DataAndroid/123.ast")
        self.assertEqual(c1, c2)
        self.assertNotEqual(c1[16:28], c_diff_path[16:28])
        self.assertNotEqual(c1[16:28], c_diff_data[16:28])

        raw_plain = b"hello world"
        out, hdr = pc.decrypt_bytes(raw_plain, self.keyring, passthrough_plain=True)
        self.assertEqual(out, raw_plain)
        self.assertIsNone(hdr)

    def test_obfuscated_c_header_decode_and_dev_sample(self) -> None:
        hdr_code = pt.render_obfuscated_key_header(2, self.keyring, is_dev_sample=False)
        decoded = _decode_keys_from_c_header(hdr_code)
        self.assertEqual(decoded, self.keyring)
        # Ensure raw 32-byte key hex bytes do not appear verbatim
        self.assertNotIn(", ".join(f"0x{b:02X}u" for b in self.key1[:8]), hdr_code)

        # Also verify the checked-in DEV sample header decodes to 00..1F
        dev_hdr = _CRYPTO_ROOT / "native" / "src" / "pmac_key_gen.h"
        if dev_hdr.exists():
            text = dev_hdr.read_text(encoding="utf-8")
            if "#define PMAC_IS_DEV_SAMPLE_KEY 1" in text:
                dec_dev = _decode_keys_from_c_header(text)
                self.assertEqual(dec_dev, {1: bytes(range(32))})


class TestCliEndToEnd(unittest.TestCase):
    def _run(self, *args: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            [sys.executable, str(_TOOLS_DIR / "pmac_tool.py"), *args],
            capture_output=True,
            text=True,
            check=False,
        )

    def test_full_pipeline_on_temp_copies(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            key_json = base / "pmac_key.json"
            key_hdr = base / "pmac_key_gen.h"

            # 1. gen-key + rotate
            r = self._run("gen-key", "-o", str(key_json), "--header", str(key_hdr), "--note", "v1")
            self.assertEqual(r.returncode, 0, r.stderr)
            r = self._run("gen-key", "-o", str(key_json), "--header", str(key_hdr), "--rotate", "--note", "v2")
            self.assertEqual(r.returncode, 0, r.stderr)

            active_id, keyring, _ = pt.load_keyring(key_json)
            self.assertEqual(active_id, 2)
            self.assertEqual(_decode_keys_from_c_header(key_hdr.read_text("utf-8")), keyring)

            # 2. Build mock asset tree (using real copies of APK files when present)
            orig = base / "orig"
            (orig / "DataAndroid").mkdir(parents=True)
            (orig / "jpg" / "BG").mkdir(parents=True)

            game_tip_src = _APK_ROOT / "assets" / "game_tip.txt"
            localize_src = _APK_ROOT / "assets" / "localize.CHS"
            f_ast = orig / "DataAndroid" / "1001.ast"
            f_jst = orig / "jpg" / "BG" / "2002.jst"
            f_tip = orig / "game_tip.txt"
            f_loc = orig / "localize.CHS"
            f_ast.write_bytes(os.urandom(32777))
            f_jst.write_bytes(os.urandom(5123))
            f_tip.write_bytes(game_tip_src.read_bytes() if game_tip_src.exists() else b"Tips: test")
            f_loc.write_bytes(localize_src.read_bytes() if localize_src.exists() else b"lscpp_1=ok")

            manifest = base / "patch_seed.tsv"
            orig_ast_md5 = hashlib.md5(f_ast.read_bytes()).hexdigest()
            orig_jst_md5 = hashlib.md5(f_jst.read_bytes()).hexdigest()
            manifest.write_text(
                f"DataAndroid/1001.ast\t{f_ast.stat().st_size}\t{orig_ast_md5}\n"
                f"jpg/BG/2002.jst\t{f_jst.stat().st_size}\t{orig_jst_md5}\n",
                encoding="utf-8",
            )

            # 3. Encrypt with key_id=1 on one file, then full tree with key_id=2 (tests skip + rotation!)
            enc = base / "enc"
            r = self._run(
                "encrypt", "-k", str(key_json), "--key-id", "1",
                "-i", str(f_ast), "-o", str(enc / "DataAndroid" / "1001.ast"), "-j", "1",
            )
            self.assertEqual(r.returncode, 0, r.stderr)
            (enc / "jpg" / "BG").mkdir(parents=True, exist_ok=True)
            shutil.copy2(f_jst, enc / "jpg" / "BG" / "2002.jst")
            shutil.copy2(f_tip, enc / "game_tip.txt")
            shutil.copy2(f_loc, enc / "localize.CHS")
            # Add two extra files so len(tasks) > 4 exercises ProcessPoolExecutor on Windows
            (enc / "DataAndroid" / "1002.ast").write_bytes(b"extra-a" * 300)
            (enc / "DataAndroid" / "1003.ast").write_bytes(b"extra-b" * 300)

            # Encrypt in-place with backup; 1001.ast must be skipped (already PMAC key_id=1)
            backup = base / "bak"
            r = self._run(
                "encrypt", "-k", str(key_json), "-i", str(enc), "--in-place",
                "--backup", str(backup), "--nonce", "deterministic", "-j", "2",
            )
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn("skipped=1", r.stdout)
            self.assertIn("encrypted=5", r.stdout)

            # 4. Inspect with key verification
            r = self._run("inspect", "-i", str(enc), "-k", str(key_json))
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn("pmac_ok=6", r.stdout)

            # 5. Update manifest (encrypted mode) & verify both encrypted and plaintext modes
            manifest_enc = base / "patch_seed_enc.tsv"
            r = self._run(
                "update-manifest", "-m", str(manifest), "-r", str(enc),
                "-o", str(manifest_enc), "--mode", "encrypted", "-k", str(key_json),
            )
            self.assertEqual(r.returncode, 0, r.stderr)
            r = self._run(
                "verify-manifest", "-m", str(manifest_enc), "-r", str(enc),
                "--mode", "encrypted", "-k", str(key_json), "--require-encrypted",
            )
            self.assertEqual(r.returncode, 0, r.stderr)
            # Plaintext manifest must still verify against encrypted files using --mode plaintext!
            r = self._run(
                "verify-manifest", "-m", str(manifest), "-r", str(enc),
                "--mode", "plaintext", "-k", str(key_json), "--require-encrypted",
            )
            self.assertEqual(r.returncode, 0, r.stderr)

            # 6. Decrypt entire tree and confirm byte-for-byte match across key_id=1 and key_id=2
            dec = base / "dec"
            r = self._run("decrypt", "-k", str(key_json), "-i", str(enc), "-o", str(dec), "-j", "1")
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertEqual((dec / "DataAndroid" / "1001.ast").read_bytes(), f_ast.read_bytes())
            self.assertEqual((dec / "jpg" / "BG" / "2002.jst").read_bytes(), f_jst.read_bytes())
            self.assertEqual((dec / "game_tip.txt").read_bytes(), f_tip.read_bytes())
            self.assertEqual((dec / "localize.CHS").read_bytes(), f_loc.read_bytes())

            # 7. export-cert round-trip
            fake_der = b"\x30\x82\x00\x04\xde\xad\xbe\xef"
            der_file = base / "sample.der"
            hex_out = base / "official_cert.hex"
            der_file.write_bytes(fake_der)
            r = self._run("export-cert", "-c", str(der_file), "-o", str(hex_out))
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertEqual(hex_out.read_text("ascii"), fake_der.hex())


if __name__ == "__main__":
    print(f"[INFO] ChaCha20 backend: {'OpenSSL (cryptography)' if pc.HAS_OPENSSL_BACKEND else 'pure-Python'}")
    unittest.main(verbosity=2)
