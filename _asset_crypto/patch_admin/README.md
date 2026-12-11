# PokeMew Patch / CDN Server & PMAC v1 Asset Admin

Hệ thống quản lý phiên bản patch, **tự động mã hóa asset (RFC 8439 ChaCha20 + Poly1305)**, xoay khóa (`key_id`), sinh manifest (`manifest.json` / `patch_seed.tsv` / `patch_seed.pmac.tsv`), delta diff, **rollback 1 chạm** và phân phối CDN (hỗ trợ HTTP `Range` resume & `ETag`).

Tái sử dụng trực tiếp [pmac\_crypto.py](../tools/pmac_crypto.py) và [pmac\_tool.py](../tools/pmac_tool.py) — **chỉ 1 nguồn thuật toán duy nhất** khớp 100% với `libpm_asset.so`.

## Kiến trúc
- **Backend:** FastAPI + SQLAlchemy 2.0
  - **Local dev:** SQLite WAL (`./data/patch_admin.db`) — chạy ngay không cần cài DB.
  - **Production:** PostgreSQL 16 + Nginx CDN reverse proxy (`docker-compose.yml`).
- **Storage chống trùng lặp (Content-Addressed Blobs):** mọi file mã hóa lưu tại `storage/blobs/<sha256[:2]>/<sha256>`. Clone release 6.653 file diễn ra tức thì và **không nhân đôi dung lượng đĩa**.
- **Web Admin:** React 19 + Vite 6 + TypeScript (`frontend/`).
- **Bảo mật:**
  - Đăng nhập `scrypt` + JWT `HS256`, phân quyền RBAC 3 cấp (`admin`, `operator`, `viewer`).
  - Khóa bí mật 256-bit (`key_hex`) **không lưu vào DB** và **không bao giờ trả qua HTTP API**; chỉ cho `admin` tải `pmac_key_gen.h` đã tách mask XOR/ADD/ROR ngẫu nhiên.
  - Release đã `publish` bị khóa **immutable** để đảm bảo rollback an toàn; draft preview trên `/cdn/?allow_draft=true` bắt buộc có JWT.
  - Chặn path traversal (`..`, zip-slip, ký tự điều khiển) và giới hạn thư mục import server bằng `IMPORT_ALLOWED_ROOTS`.

---

## 1. Chạy nhanh trên Windows (Local Dev)

```powershell
cd d:\PokeMew_Android\_asset_crypto\patch_admin

# (1) Cài môi trường Python backend
.\scripts\setup_backend.ps1 -WithDev

# (2) Build giao diện React Web Admin (để FastAPI phục vụ luôn trên 1 cổng :8000)
Push-Location frontend
npm install
npm run build
Pop-Location

# (3) Chạy server tại http://127.0.0.1:8000
.\scripts\run_server.ps1
```

- Lần đầu khởi động (khi chưa đặt `ADMIN_PASSWORD` trong `.env`), server tự tạo user `admin` và lưu mật khẩu ngẫu nhiên vào **`data\initial_admin_password.txt`** (hãy đổi mật khẩu ngay sau khi đăng nhập!).
- Lần đầu khởi động cũng tự copy `../pmac_key.json` sang `data\pmac_key.json` (bản tách biệt để bạn thử xoay khóa mà không làm thay đổi file gốc của APK; khi lên production hãy đồng bộ 1 file `pmac_key.json` duy nhất).
- **Web Admin (GM & Patch Panel):** `http://127.0.0.1:8000/`
- **Playable Game Client (cho người chơi):** `http://127.0.0.1:8000/play` (đăng nhập bằng tài khoản người chơi tạo trên Web Admin hoặc tự đăng ký mới, kiểm tra PMAC v1 CDN, xem thông báo/sự kiện, nhập giftcode, nhận thư GM, triệu hồi & đấu trường).
- **Swagger API Docs:** `http://127.0.0.1:8000/docs`.

---

## 2. Import nhanh 6.653 file đã có (`D:\PokeMew_Assets_Encrypted` hoặc `Original`)

```powershell
cd d:\PokeMew_Android\_asset_crypto\patch_admin
.\.venv\Scripts\python.exe scripts\import_existing.py `
    --version 73.0.274 `
    --src "D:\PokeMew_Assets_Encrypted" `
    --notes "Initial release v73.0.274" `
    --publish prod
```
*(Thêm `--include-obb` nếu muốn lưu luôn file `.obb` 1,17 GiB vào CDN. File đã mã hóa PMAC hợp lệ sẽ được verify tag Poly1305 và nạp thẳng không mã hóa đè 2 lần; file plaintext sẽ tự động mã hóa.)*

---

## 3. Deploy lên VPS bằng Docker (PostgreSQL 16 + Nginx CDN)

```bash
cp .env.example .env
# Sửa .env: đặt POSTGRES_PASSWORD, JWT_SECRET (>=32 ký tự ngẫu nhiên), ADMIN_PASSWORD, CDN_BASE_URL
docker compose up -d --build
```
Web Admin + API + CDN sẽ chạy tại `http://<VPS-IP>:8080` (đặt thêm Cloudflare / Nginx SSL HTTPS phía trước cho production).

---

## 4. Public CDN Endpoints (cho Game Client)

| Endpoint | Mô tả |
|---|---|
| `GET /cdn/channels/{channel}/latest.json` | Lấy version đang active trên `prod` / `staging` và các URL manifest |
| `GET /cdn/releases/{version}/manifest.json` | Danh sách đầy đủ file kèm `enc_size`, `enc_md5`, `plain_size`, `plain_md5`, `key_id`, `mode` |
| `GET /cdn/releases/{version}/patch_seed.tsv?mode=encrypted` | TSV chuẩn (`rel_path\tsize\tmd5`) — hỗ trợ `mode=plaintext` và `wrap_pmac=true` (tải file đã mã hóa PMAC sẵn cho APK `assets/`) |
| `GET /cdn/releases/{to}/diff/{from}.json` | Danh sách delta (`added` / `modified` / `removed`) để client tải vá gọn nhẹ |
| `GET /cdn/releases/{version}/files/{rel_path}` | Tải blob mã hóa (hỗ trợ HTTP `Range` resume, `ETag` `304`, `Cache-Control: immutable`) |

---

## 5. Chạy test tự động

```powershell
cd d:\PokeMew_Android\_asset_crypto\patch_admin\backend
..\.venv\Scripts\pytest.exe -v
```
