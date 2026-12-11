# PMAC v1 (PokeMew Asset Container) Specification

Tài liệu mô tả định dạng container mã hóa asset dùng chung giữa tool Python offline (`tools/pmac_tool.py`) và thư viện giải mã native Android `arm64-v8a` (`libpm_asset.so`).

## 1. Mục tiêu thiết kế
- **Hỗ trợ `Seek` ngẫu nhiên (random-access):** giải mã trực tiếp tại bất kỳ byte offset nào mà không phải nạp toàn bộ file (`.ast` có file ~10 MB) vào RAM.
- **Tự nhận diện an toàn:** file chưa mã hóa (plaintext, `.ttf`, `.zip`, file save, `crypto++` cũ...) đi qua nguyên vẹn (`passthrough`).
- **Xác thực header bằng khóa (keyed authentication):** ngăn false positive và phát hiện ngay sai khóa / hỏng header.
- **Hỗ trợ xoay khóa (key rotation):** lưu `key_id` 16-bit trong header để client có thể giữ song song khóa cũ và khóa mới trong giai đoạn chuyển đổi.
- **Hỗ trợ mã hóa tái lập cho CDN:** tùy chọn `--nonce deterministic` giúp file không đổi giữ nguyên `MD5` sau mỗi lần chạy lại pipeline, tránh bắt người chơi tải lại toàn bộ 6.459 file.

## 2. Cấu trúc Header cố định (40 bytes, Little-Endian)

| Offset | Kích thước | Kiểu | Tên trường | Ý nghĩa |
|---:|---:|---|---|---|
| `0` | 4 | `uint8[4]` | `magic` | Chuỗi cố định `'P','M','A','C'` (`0x50 0x4D 0x41 0x43`) |
| `4` | 1 | `uint8` | `version` | Phiên bản định dạng, hiện tại = `1` (`0x01`) |
| `5` | 1 | `uint8` | `flags` | Cờ chế độ mã hóa (`0x00` = Full, `0x01` = Head 16 KiB) |
| `6` | 2 | `uint16 LE` | `key_id` | Mã định danh khóa 256-bit (mặc định `1`, `1..65535`) |
| `8` | 8 | `uint64 LE` | `plain_size` | Kích thước dữ liệu gốc trước khi mã hóa (bytes) |
| `16` | 12 | `uint8[12]` | `nonce` | Nonce 96-bit cho RFC 8439 ChaCha20 |
| `28` | 12 | `uint8[12]` | `hdr_tag` | 12 byte đầu (96-bit) của Poly1305 MAC trên `header[0..27]` |
| `40` | `plain_size` | `uint8[]` | `payload` | Dữ liệu mã hóa (kích thước bằng đúng `plain_size`) |

Tổng kích thước file sau mã hóa:

```
encrypted_size = 40 + plain_size
```

## 3. Thuật toán mật mã (RFC 8439)

Cho khóa 256-bit `K` (tra theo `key_id`) và `nonce` 96-bit `N`:

1. **Tạo khóa Poly1305 dùng một lần (`otk`, block counter = `0`):**
   ```
   otk = ChaCha20_Block(K, counter = 0, N)[0..31]
   ```
   Block `counter = 0` **chỉ** dùng để sinh `otk`, tuyệt đối không dùng để XOR payload.

2. **Tính tag xác thực header (`hdr_tag`):**
   ```
   full_tag = Poly1305(otk, header[0..27])   // 16 bytes
   hdr_tag  = full_tag[0..11]                // 12 bytes (96-bit)
   ```
   Kiểm tra tag phải dùng so sánh constant-time (`pmac_ct_memeq` / `hmac.compare_digest`).

3. **Mã hóa / giải mã payload (block counter bắt đầu từ `1`):**
   - Với `flags == 0x00` (**Full mode**, mặc định):
     Mỗi byte tại vị trí logic `offset` (`0 <= offset < plain_size`) được XOR với keystream:
     ```
     block_index = offset // 64
     block_off   = offset % 64
     counter     = 1 + block_index
     out[i]      = in[i] ^ ChaCha20_Block(K, counter, N)[block_off]
     ```
   - Với `flags == 0x01` (**Head-only mode**, tùy chọn):
     Chỉ mã hóa vùng `0 <= offset < min(plain_size, 16384)` (16 KiB đầu tiên) theo công thức trên; các byte `offset >= 16384` giữ nguyên.
   - Giới hạn kích thước file lý thuyết: `(2^32 - 1) * 64` bytes (~256 GiB).

4. **Quy tắc sinh `nonce`:**
   - `--nonce random` (mặc định): 12 byte ngẫu nhiên từ CSPRNG (`os.urandom(12)`).
   - `--nonce deterministic`:
     ```
     nonce = SHA256(K || "pmac-nonce-v1" || 0x00 || rel_path_utf8 || 0x00 || SHA256(plaintext))[0..11]
     ```
     Đảm bảo mọi thay đổi ở **nội dung** hoặc **đường dẫn** đều tạo nonce khác nhau (không tái sử dụng cặp `(K, N)` cho hai plaintext khác nhau).

## 4. Quy tắc nhận diện & xử lý lỗi khi đọc
1. Nếu `file_size < 40` hoặc `header[0..3] != "PMAC"` → coi là **plaintext** (`passthrough`).
2. Nếu `version != 1` hoặc `(flags & ~0x01) != 0` → coi là không khớp (`passthrough`, ghi log cảnh báo).
3. Nếu `file_size != 40 + plain_size` → coi là không khớp / file bị cắt cụt (ghi log cảnh báo; trong tool CLI báo lỗi, trong runtime không giải mã sai lệch).
4. Tra `key_id` trong bảng khóa nhúng; tính lại `hdr_tag`:
   - Khớp → giải mã minh bạch và trả kích thước logic = `plain_size`.
   - Không khớp → ghi log `PMAC_LOGW` (sai key hoặc hỏng header) và **không** giải mã mù.

## 5. Lưu ý với `patch_seed.tsv` và `MD5`
- Trong APK này, `Lorg/waxmoon/TeleBootstrap$FastNHelper;` đọc [patch_seed.tsv](file:///d:/PokeMew_Android/assets/patch_seed.tsv) ở tầng **Java** (hash trực tiếp file trên đĩa → thấy bytes **đã mã hóa**). Vì vậy mặc định `update-manifest` dùng `--mode encrypted` (`size = 40 + plain_size`, `md5 = md5(encrypted_file)`).
- Nếu một manifest riêng khác được kiểm tra bằng hàm C++ bên trong `libKRgTbxlWh.so` (như `Util_CheckFileMD5`), hook `open`/`fopen` sẽ trả plaintext → dùng `--mode plaintext` cho manifest đó, **hoặc** bật `AssetCrypto.setRawBypass(true)` quanh bước kiểm tra MD5.
