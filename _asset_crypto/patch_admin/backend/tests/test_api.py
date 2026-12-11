"""End-to-end pytest suite for PokeMew Patch & PMAC v1 Asset Admin API."""

from __future__ import annotations

import hashlib
import io
import os
import sys
import zipfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

_BACKEND_DIR = Path(__file__).resolve().parent.parent
_TOOLS_DIR = _BACKEND_DIR.parent.parent / "tools"


@pytest.fixture()
def client_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    data_dir = tmp_path / "data"
    storage_dir = tmp_path / "storage"
    import_dir = tmp_path / "imports"
    import_dir.mkdir(parents=True)

    monkeypatch.setenv("PMAC_ENV", "development")
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{(data_dir / 'test.db').as_posix()}")
    monkeypatch.setenv("DATA_DIR", str(data_dir))
    monkeypatch.setenv("STORAGE_DIR", str(storage_dir))
    monkeypatch.setenv("KEYRING_PATH", str(data_dir / "test_keys.json"))
    monkeypatch.setenv("JWT_SECRET", "unit-test-secret-do-not-use-in-prod-123456")
    monkeypatch.setenv("ADMIN_USERNAME", "admin")
    monkeypatch.setenv("ADMIN_PASSWORD", "SuperSecretTest123!")
    monkeypatch.setenv("IMPORT_ALLOWED_ROOTS", str(import_dir))

    # Ensure isolated module reload per test session fixture
    for mod in list(sys.modules.keys()):
        if mod == "app" or mod.startswith("app."):
            del sys.modules[mod]
    if str(_BACKEND_DIR) not in sys.path:
        sys.path.insert(0, str(_BACKEND_DIR))
    if str(_TOOLS_DIR) not in sys.path:
        sys.path.insert(0, str(_TOOLS_DIR))

    # Avoid copying workspace live pmac_key.json during isolated test run
    import app.config as cfg

    object.__setattr__(cfg.settings, "source_keyring_seed", None)
    import app.pmac_service as ps

    ps.pmac_service = ps.PmacService(
        keyring_path=data_dir / "test_keys.json",
        storage_dir=storage_dir,
        seed_keyring=None,
    )
    import app.main as main_mod

    with TestClient(main_mod.app) as client:
        yield client, data_dir, storage_dir, import_dir


def _auth(client: TestClient, username: str = "admin", password: str = "SuperSecretTest123!") -> dict:
    r = client.post("/api/auth/login", json={"username": username, "password": password})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def test_full_patch_admin_lifecycle(client_env) -> None:
    client, data_dir, _storage_dir, import_dir = client_env
    import pmac_crypto as pc
    import pmac_tool as pt

    # 1. Health & auth enforcement
    assert client.get("/api/health").status_code == 200
    assert client.get("/api/releases").status_code == 401
    assert client.post("/api/auth/login", json={"username": "admin", "password": "wrong"}).status_code == 401

    hdrs = _auth(client)

    # 2. RBAC: create viewer & operator users
    r = client.post("/api/auth/users", headers=hdrs, json={"username": "op1", "password": "OperatorPass99!", "role": "operator"})
    assert r.status_code == 201
    r = client.post("/api/auth/users", headers=hdrs, json={"username": "view1", "password": "ViewerPass99!", "role": "viewer"})
    assert r.status_code == 201
    op_hdrs = _auth(client, "op1", "OperatorPass99!")
    view_hdrs = _auth(client, "view1", "ViewerPass99!")

    # Viewer cannot create release; operator cannot rotate key
    assert client.post("/api/releases", headers=view_hdrs, json={"version": "1.0.0"}).status_code == 403
    assert client.post("/api/keys/rotate", headers=op_hdrs, json={"note": "blocked"}).status_code == 403

    # 3. Verify key_hex is NEVER leaked via /api/keys
    _, keyring_raw, _ = pt.load_keyring(data_dir / "test_keys.json")
    raw_k1_hex = keyring_raw[1].hex()
    keys_res = client.get("/api/keys", headers=hdrs)
    assert keys_res.status_code == 200
    assert raw_k1_hex not in keys_res.text
    assert keys_res.json()[0]["key_id"] == 1
    assert keys_res.json()[0]["is_active"] is True

    # 4. Create draft 73.0.274 & upload single file + ZIP batch + reject path traversal
    assert client.post("/api/releases", headers=op_hdrs, json={"version": "73.0.274", "notes": "Initial"}).status_code == 201

    pt_ast = b"UE3_COOKED_DATA_" * 2000  # 32,000 bytes
    up = client.post(
        "/api/releases/73.0.274/assets/upload",
        headers=op_hdrs,
        data={"prefix": "DataAndroid", "mode": "full", "nonce_mode": "deterministic"},
        files=[("files", ("1001.ast", pt_ast, "application/octet-stream"))],
    )
    assert up.status_code == 200, up.text
    assert up.json()["uploaded"] == 1
    assert up.json()["items"][0]["enc_size"] == len(pt_ast) + pc.PMAC_HEADER_SIZE

    # Path traversal rejected inside rel_paths_json
    trav = client.post(
        "/api/releases/73.0.274/assets/upload",
        headers=op_hdrs,
        data={"rel_paths_json": '["../../evil.txt"]', "mode": "full", "nonce_mode": "deterministic"},
        files=[("files", ("evil.txt", b"nope", "text/plain"))],
    )
    assert trav.status_code == 200
    assert trav.json()["uploaded"] == 0
    assert len(trav.json()["errors"]) == 1

    # ZIP batch upload (with one already-encrypted PMAC file + one plaintext head-16k)
    pt_jst = b"\xff\xd8\xff\xe0FAKE_JPEG_DATA" * 150
    pre_enc_cfg = pc.encrypt_bytes(b"tips=hello", keyring_raw[1], key_id=1)
    zbuf = io.BytesIO()
    with zipfile.ZipFile(zbuf, "w") as zf:
        zf.writestr("jpg/BG/2001.jst", pt_jst)
        zf.writestr("DataAndroid/pre.nst", pre_enc_cfg)
        zf.writestr("../escape.txt", b"bad")
    zres = client.post(
        "/api/releases/73.0.274/assets/upload-zip",
        headers=op_hdrs,
        data={"mode": "full", "nonce_mode": "deterministic"},
        files={"archive": ("batch.zip", zbuf.getvalue(), "application/zip")},
    )
    assert zres.status_code == 200, zres.text
    assert zres.json()["uploaded"] == 2
    assert zres.json()["skipped_already_encrypted_imported"] == 1
    assert len(zres.json()["errors"]) == 1  # ../escape.txt blocked

    # Local directory import (whitelisted)
    (import_dir / "DataAndroid").mkdir(parents=True)
    (import_dir / "DataAndroid" / "3001.fst").write_bytes(b"FONT_DATA" * 50)
    imp = client.post(
        "/api/releases/73.0.274/assets/import-dir",
        headers=op_hdrs,
        json={"source_dir": str(import_dir), "mode": "full", "nonce_mode": "deterministic"},
    )
    assert imp.status_code == 200, imp.text
    assert imp.json()["imported"] == 1 and imp.json()["encrypted_new"] == 1

    # Outside whitelist rejected
    assert client.post(
        "/api/releases/73.0.274/assets/import-dir",
        headers=op_hdrs,
        json={"source_dir": str(data_dir)},
    ).status_code == 403

    # 5. Draft is hidden from unauthenticated /cdn/ even with ?allow_draft=true
    assert client.get("/cdn/releases/73.0.274/manifest.json").status_code == 404
    assert client.get("/cdn/releases/73.0.274/manifest.json?allow_draft=true").status_code == 404
    assert client.get("/cdn/releases/73.0.274/manifest.json?allow_draft=true", headers=view_hdrs).status_code == 200

    # 6. Publish 73.0.274 to prod -> becomes immutable
    pub = client.post("/api/releases/73.0.274/publish", headers=op_hdrs, json={"channel": "prod"})
    assert pub.status_code == 200
    assert pub.json()["active_version"] == "73.0.274"
    # Mutating published release returns 409 Conflict
    assert client.delete("/api/releases/73.0.274/assets/DataAndroid/1001.ast", headers=op_hdrs).status_code == 409

    # 7. Public CDN endpoints: latest.json, patch_seed.tsv (encrypted, plaintext, wrap_pmac), HTTP Range
    latest = client.get("/cdn/channels/prod/latest.json")
    assert latest.status_code == 200
    assert latest.json()["version"] == "73.0.274"
    assert latest.json()["file_count"] == 4

    full_blob = client.get("/cdn/releases/73.0.274/files/DataAndroid/1001.ast")
    assert full_blob.status_code == 200
    assert full_blob.headers["accept-ranges"] == "bytes"
    dec_ast, hdr_ast = pc.decrypt_bytes(full_blob.content, keyring_raw)
    assert dec_ast == pt_ast and hdr_ast is not None and hdr_ast.key_id == 1

    # Conditional 304 Not Modified via ETag
    etag = full_blob.headers["etag"]
    assert client.get("/cdn/releases/73.0.274/files/DataAndroid/1001.ast", headers={"If-None-Match": etag}).status_code == 304

    # HTTP Range request (206 Partial Content)
    r206 = client.get("/cdn/releases/73.0.274/files/DataAndroid/1001.ast", headers={"Range": "bytes=40-139"})
    assert r206.status_code == 206
    assert len(r206.content) == 100
    assert r206.content == full_blob.content[40:140]
    assert client.get("/cdn/releases/73.0.274/files/DataAndroid/1001.ast", headers={"Range": "bytes=9999999-"}).status_code == 416

    # patch_seed.tsv (both modes + wrap_pmac)
    tsv_enc = client.get("/cdn/releases/73.0.274/patch_seed.tsv?mode=encrypted").text
    assert f"DataAndroid/1001.ast\t{len(full_blob.content)}\t{hashlib.md5(full_blob.content).hexdigest()}" in tsv_enc
    tsv_pt = client.get("/cdn/releases/73.0.274/patch_seed.tsv?mode=plaintext").text
    assert f"DataAndroid/1001.ast\t{len(pt_ast)}\t{hashlib.md5(pt_ast).hexdigest()}" in tsv_pt
    tsv_pmac = client.get("/cdn/releases/73.0.274/patch_seed.tsv?mode=encrypted&wrap_pmac=true").content
    dec_tsv, _ = pc.decrypt_bytes(tsv_pmac, keyring_raw)
    assert dec_tsv.decode("utf-8") == tsv_enc

    # 8. Inspect valid & tampered PMAC files
    ins_ok = client.post("/api/assets/inspect", headers=view_hdrs, files={"file": ("1001.ast", full_blob.content)})
    assert ins_ok.status_code == 200 and ins_ok.json()["kind"] == "pmac_valid"
    tampered = bytearray(full_blob.content)
    tampered[30] ^= 0xFF
    ins_bad = client.post("/api/assets/inspect", headers=view_hdrs, files={"file": ("bad.ast", bytes(tampered))})
    assert ins_bad.status_code == 200 and ins_bad.json()["kind"] == "pmac_invalid"

    # 9. Rotate key (key_id=2), export obfuscated C header, clone release, re-encrypt, diff, publish & rollback!
    rot = client.post("/api/keys/rotate", headers=hdrs, json={"note": "season-2"})
    assert rot.status_code == 201 and rot.json()["key_id"] == 2
    _, keyring_2, _ = pt.load_keyring(data_dir / "test_keys.json")
    assert keyring_2[2].hex() not in rot.text

    chdr = client.get("/api/keys/export-header", headers=hdrs)
    assert chdr.status_code == 200
    assert "#define PMAC_ACTIVE_KEY_ID 2u" in chdr.text
    assert "#define PMAC_KEY_COUNT 2u" in chdr.text
    assert "#define PMAC_IS_DEV_SAMPLE_KEY 0" in chdr.text

    # Clone 73.0.274 -> 73.0.275 (zero-copy dedup!)
    cl = client.post("/api/releases", headers=op_hdrs, json={"version": "73.0.275", "clone_from": "73.0.274"})
    assert cl.status_code == 201 and cl.json()["file_count"] == 4
    st = client.get("/api/dashboard/stats", headers=view_hdrs).json()
    assert st["unique_blobs"] == 4 and st["total_asset_refs"] == 8 and st["dedup_saved_bytes"] > 0

    # Re-encrypt 73.0.275 to key_id=2 and add one file
    reenc = client.post("/api/keys/reencrypt/73.0.275", headers=hdrs, json={"mode": "full", "nonce_mode": "deterministic"})
    assert reenc.status_code == 200 and reenc.json()["reencrypted"] == 4
    client.post(
        "/api/releases/73.0.275/assets/upload",
        headers=op_hdrs,
        data={"prefix": "DataAndroid", "mode": "head", "nonce_mode": "deterministic"},
        files=[("files", ("9999.ast", b"NEW_EVENT_" * 3000, "application/octet-stream"))],
    )
    client.post("/api/releases/73.0.275/publish", headers=op_hdrs, json={"channel": "prod"})
    assert client.get("/cdn/channels/prod/latest.json").json()["version"] == "73.0.275"

    # Decrypt key_id=2 blob served by CDN
    b2 = client.get("/cdn/releases/73.0.275/files/DataAndroid/1001.ast").content
    dec2, h2 = pc.decrypt_bytes(b2, keyring_2)
    assert dec2 == pt_ast and h2 is not None and h2.key_id == 2

    # Delta diff
    diff = client.get("/cdn/releases/73.0.275/diff/73.0.274.json").json()
    assert diff["added_count"] == 1 and diff["modified_count"] == 4 and diff["removed_count"] == 0

    # 1-click rollback prod back to 73.0.274!
    rb = client.post("/api/channels/prod/rollback", headers=op_hdrs, json={})
    assert rb.status_code == 200 and rb.json()["active_version"] == "73.0.274"
    assert client.get("/cdn/channels/prod/latest.json").json()["version"] == "73.0.274"

    # Audit logs recorded
    logs = client.get("/api/audit-logs", headers=view_hdrs).json()
    assert logs["total"] >= 10


def test_liveops_and_game_client_flow(client_env) -> None:
    client, _data_dir, _storage_dir, _import_dir = client_env
    hdrs = _auth(client)

    # 1. Seeded servers (S1, S2) + create S3 (hidden) -> public hides hidden servers
    srvs = client.get("/api/liveops/servers", headers=hdrs).json()
    assert {s["server_code"] for s in srvs} >= {"S1", "S2"}
    r = client.post(
        "/api/liveops/servers",
        headers=hdrs,
        json={"server_code": "S3", "name": "S3 Test", "host": "10.0.0.3", "port": 9003, "status": "hidden"},
    )
    assert r.status_code == 201
    pub_srvs = client.get("/api/game/servers?channel=prod").json()
    assert "S3" not in {s["server_code"] for s in pub_srvs}
    assert "S2" in {s["server_code"] for s in pub_srvs}

    # 2. Announcements + server_scope filtering
    assert client.post(
        "/api/liveops/announcements",
        headers=hdrs,
        json={"title": "Notice All", "content": "Welcome", "server_scope": "all", "is_pinned": True},
    ).status_code == 201
    assert client.post(
        "/api/liveops/announcements",
        headers=hdrs,
        json={"title": "S2 Only", "content": "Phoenix open", "server_scope": "S2"},
    ).status_code == 201
    s1_anns = client.get("/api/game/announcements?server_code=S1").json()
    s2_anns = client.get("/api/game/announcements?server_code=S2").json()
    assert [a["title"] for a in s1_anns] == ["Notice All"]
    assert {a["title"] for a in s2_anns} == {"Notice All", "S2 Only"}

    # 3. Player register/login + strict JWT audience isolation (player JWT rejected on admin routes!)
    p1 = client.post(
        "/api/game/auth/register",
        json={"username": "ash_s2", "password": "PlayerPass1!", "nickname": "Ash", "server_code": "S2"},
    )
    assert p1.status_code == 201, p1.text
    p1_tok = {"Authorization": f"Bearer {p1.json()['access_token']}"}
    p1_id = p1.json()["player"]["id"]
    p1_uid = p1.json()["player"]["uid"]

    p2 = client.post(
        "/api/game/auth/register",
        json={"username": "misty_s1", "password": "PlayerPass2!", "nickname": "Misty", "server_code": "S1"},
    )
    assert p2.status_code == 201
    p2_tok = {"Authorization": f"Bearer {p2.json()['access_token']}"}

    # Player token MUST NOT access admin endpoints
    assert client.get("/api/releases", headers=p1_tok).status_code == 401
    assert client.get("/api/liveops/servers", headers=p1_tok).status_code == 401
    # Admin token MUST NOT access player endpoints
    assert client.get("/api/game/auth/me", headers=hdrs).status_code == 401
    assert client.get("/api/game/auth/me", headers=p1_tok).json()["uid"] == p1_uid

    # 4. Ban & Unban enforcement
    assert client.post(f"/api/liveops/players/{p1_id}/ban", headers=hdrs, json={"reason": "Speed hack"}).status_code == 200
    assert client.get("/api/game/auth/me", headers=p1_tok).status_code == 403
    assert client.post("/api/game/auth/login", json={"username": "ash_s2", "password": "PlayerPass1!"}).status_code == 403
    assert client.post(f"/api/liveops/players/{p1_id}/unban", headers=hdrs).status_code == 200
    assert client.get("/api/game/auth/me", headers=p1_tok).status_code == 200

    # 5. Giftcode single + batch + CSV export + atomic redeem & double-redeem rejection
    gc = client.post(
        "/api/liveops/giftcodes",
        headers=hdrs,
        json={
            "code": "OPEN_S2",
            "title": "Quà S2",
            "rewards_json": '[{"item_id":"diamond","qty":1000},{"item_id":"gold","qty":50000}]',
            "max_uses": 1,
            "per_player_limit": 1,
            "server_scope": "S2",
        },
    )
    assert gc.status_code == 201
    # Wrong server S1 rejected
    assert client.post("/api/game/giftcodes/redeem", headers=p2_tok, json={"code": "OPEN_S2"}).status_code == 400
    # Valid redeem by S2 player creates mail
    red = client.post("/api/game/giftcodes/redeem", headers=p1_tok, json={"code": "open_s2"})
    assert red.status_code == 200, red.text
    mail_id = red.json()["mail_id"]
    # Duplicate redeem rejected
    assert client.post("/api/game/giftcodes/redeem", headers=p1_tok, json={"code": "OPEN_S2"}).status_code == 400

    # Batch generation + CSV export
    batch = client.post(
        "/api/liveops/giftcodes/batch",
        headers=hdrs,
        json={"prefix": "VIP", "count": 5, "random_length": 6, "title": "VIP Batch", "rewards_json": '[{"item_id":"diamond","qty":200}]'},
    )
    assert batch.status_code == 201 and batch.json()["created"] == 5
    csv_res = client.get(f"/api/liveops/giftcodes/export.csv?batch_tag={batch.json()['batch_tag']}", headers=hdrs)
    assert csv_res.status_code == 200 and len(csv_res.text.splitlines()) == 6

    # 6. Claim giftcode mail idempotently (credits diamonds & gold ONCE)
    cl1 = client.post(f"/api/game/mail/{mail_id}/claim", headers=p1_tok)
    assert cl1.status_code == 200
    assert cl1.json()["already_claimed"] is False
    assert cl1.json()["diamonds"] == 1000 and cl1.json()["gold"] == 50000
    cl2 = client.post(f"/api/game/mail/{mail_id}/claim", headers=p1_tok)
    assert cl2.status_code == 200
    assert cl2.json()["already_claimed"] is True
    assert cl2.json()["diamonds"] == 1000  # Not double-credited!

    # 7. GM Broadcast mail to all players
    bc = client.post(
        "/api/liveops/mail/send",
        headers=hdrs,
        json={
            "target_mode": "all",
            "title": "Bảo trì xong",
            "content": "Đền bù 300 KC",
            "attachments_json": '[{"item_id":"diamond","qty":300}]',
        },
    )
    assert bc.status_code == 201 and bc.json()["delivered_count"] == 2
    assert len(client.get("/api/game/mail", headers=p2_tok).json()) == 1

    # 8. Events CRUD & active filter
    ev = client.post(
        "/api/liveops/events",
        headers=hdrs,
        json={"event_key": "top_s2", "title": "Đua Top S2", "event_type": "top_power", "server_scope": "S2", "status": "active", "config_json": '{"days":3}'},
    )
    assert ev.status_code == 201
    assert len(client.get("/api/game/events?server_code=S2").json()) == 1
    assert len(client.get("/api/game/events?server_code=S1").json()) == 0

    # 9. Summary counts
    summary = client.get("/api/liveops/summary", headers=hdrs).json()
    assert summary["total_players"] == 2 and summary["total_redemptions"] == 1 and summary["active_events"] == 1

    # 10. Gameplay: catalog, starter pick, gacha summon, gold level-up, team toggle, turn-based battle
    cat = client.get("/api/game/catalog").json()
    assert len(cat["species"]) == 12 and len(cat["stages"]) == 5

    st = client.post("/api/game/monsters/starter", headers=p1_tok, json={"species_id": "ignis_cub"})
    assert st.status_code == 201 and st.json()["is_in_team"] is True
    # Duplicate starter blocked
    assert client.post("/api/game/monsters/starter", headers=p1_tok, json={"species_id": "aqua_fin"}).status_code == 400
    m1_id = st.json()["id"]

    # Level up with gold (player p1 received 50,000 gold from giftcode + starter bonus)
    lu = client.post(f"/api/game/monsters/{m1_id}/levelup", headers=p1_tok)
    assert lu.status_code == 200 and lu.json()["monster"]["level"] == 2

    # Gacha 5x summon (costs 900 diamonds; p1 has 1000+ diamonds)
    sm = client.post("/api/game/monsters/summon", headers=p1_tok, json={"count": 5})
    assert sm.status_code == 200 and len(sm.json()["summoned"]) == 5
    # 5th pull guaranteed SR+
    assert sm.json()["summoned"][4]["rarity"] in ("SR", "SSR", "UR")

    # Arena fight stage 1
    bt = client.post("/api/game/battle/fight", headers=p1_tok, json={"stage": 1})
    assert bt.status_code == 200 and len(bt.json()["turns"]) >= 1
    assert bt.json()["victory"] is True and bt.json()["reward_diamonds"] == 40

    # Roster listing, 3-slot team limit, swap, and cross-player isolation
    roster = client.get("/api/game/monsters", headers=p1_tok).json()
    assert len(roster) == 6
    in_team = [m for m in roster if m["is_in_team"]]
    bench = [m for m in roster if not m["is_in_team"]]
    assert len(in_team) == 3 and len(bench) == 3
    # Adding 4th monster to team rejected
    assert client.patch(f"/api/game/monsters/{bench[0]['id']}/team", headers=p1_tok, json={"is_in_team": True}).status_code == 400
    # Swap out 1 team member and put bench monster in
    assert client.patch(f"/api/game/monsters/{in_team[-1]['id']}/team", headers=p1_tok, json={"is_in_team": False}).status_code == 200
    assert client.patch(f"/api/game/monsters/{bench[0]['id']}/team", headers=p1_tok, json={"is_in_team": True}).json()["is_in_team"] is True
    # Player 2 cannot modify Player 1's monster
    assert client.post(f"/api/game/monsters/{m1_id}/levelup", headers=p2_tok).status_code == 404

    # 11. Built SPA & Game Client (/play) mount verification
    dist_dir = _BACKEND_DIR.parent / "frontend" / "dist"
    if (dist_dir / "play.html").is_file():
        r_admin = client.get("/")
        assert r_admin.status_code == 200 and "PokeMew" in r_admin.text
        r_play = client.get("/play")
        assert r_play.status_code == 200 and "PokeMew Client" in r_play.text
        r_sub = client.get("/play/arena")
        assert r_sub.status_code == 200 and "PokeMew Client" in r_sub.text
