# PokeMew Android — Bộ công cụ mã hóa Asset Client (PMAC v1)

Bộ giải pháp mã hóa asset **không cần source C++ gốc** dành cho client `d:\PokeMew_Android` (`arm64-v8a`), dùng **RFC 8439 ChaCha20 + Poly1305** kèm magic header 40 byte ([SPEC.md](SPEC.md)).

> **Quan trọng:** Toàn bộ mã nguồn & tool được đặt trong thư mục `_asset_crypto/` và **chưa chỉnh sửa** bất kỳ file APK gốc nào của bạn. Khi đóng gói APK, **không** đưa `_asset_crypto/` vào bên trong file `.apk` (script `repack_apk.ps1` đã tự động loại trừ).

---

## Cấu trúc thư mục

| Đường dẫn | Mục đích |
|---|---|
| `SPEC.md` | Đặc tả nhị phân PMAC v1 (header 40 byte, RFC 8439 ChaCha20 + Poly1305) |
| `tools/pmac_crypto.py` | Thư viện Python pure (tự tăng tốc OpenSSL nếu có `pip install cryptography`) |
| `tools/pmac_tool.py` | CLI sinh khóa, mã hóa/giải mã, inspect, cập nhật & kiểm tra `patch_seed.tsv` |
| `tools/test_pmac.py` | Bộ unit test (RFC 8439 vectors, seek ngẫu nhiên, mô phỏng đúng toán học 5×26-bit C, manifest) |
| `native/` | Mã nguồn C11 build `libpm_asset.so` (`arm64-v8a`, chỉ link `libc/liblog/libandroid/libdl`, hỗ trợ trang 4 KB & 16 KB) |
| `java/com/pokemew/crypto/AssetCrypto.java` | Helper Java đọc asset trong APK (`game_tip.txt`, `localize.CHS`, `patch_seed.tsv`) |
| `smali/com/pokemew/crypto/AssetCrypto.smali` | Bản Smali dựng sẵn để chèn trực tiếp vào `classes.dex` / `classes2.dex` |
| `scripts/build_native.ps1` | Build `libpm_asset.so` bằng Android NDK `clang` (không cần cài riêng CMake/Ninja) |
| `scripts/encrypt_all.ps1` | Mã hóa bộ CDN (`DataAndroid/`, `jpg/`), tạo lại `patch_seed.tsv`, stage asset APK |
| `scripts/repack_apk.ps1` | Đóng gói APK (loại trừ `_asset_crypto/`), `zipalign`, ký `apksigner`, đồng bộ `official_cert.hex` |

---

## Yêu cầu cần cài khi bắt đầu build

1. **Python 3.10+** (máy hiện đã có Python 3.14). *(Tùy chọn)* `pip install cryptography` để tăng tốc mã hóa 6.459 file từ vài chục giây xuống vài giây.
2. **Android NDK r26+** (tải từ developer.android.com/ndk/downloads hoặc Android Studio SDK Manager).
3. **Android SDK Build-Tools 34/35** (`zipalign`, `apksigner`) + **JDK** (`keytool`, `JAVA_HOME` hiện là `C:\Tools\jdk-25.0.5.1+2`).
4. **apktool** (hoặc `baksmali`/`smali`) để chèn `AssetCrypto.smali` và gọi `AssetCrypto.init()`.
5. **Keystore ký APK** của bạn + **thư mục asset gốc** (`DataAndroid/` và `jpg/`).

---

## Quy trình thực hiện từng bước

### Bước 1: Sinh khóa bí mật 256-bit riêng của bạn
Mặc định `native/src/pmac_key_gen.h` chứa **DEV SAMPLE key** và sẽ tự báo lỗi biên dịch nếu bạn build release mà chưa đổi key.

```powershell
cd d:\PokeMew_Android\_asset_crypto
python tools\pmac_tool.py gen-key --note "prod-v1"
```

Kết quả:
- Tạo `pmac_key.json` (**SAO LƯU OFFLINE AN TOÀN — TUYỆT ĐỐI KHÔNG đưa vào APK hoặc git public!**).
- Tự sinh `native/src/pmac_key_gen.h` với khóa đã tách thành 3 bảng mask XOR/ADD/ROR + hoán vị ngẫu nhiên (không lưu plaintext key liền kề trong `.rodata`).

*(Sau này muốn **xoay khóa** mà client vẫn đọc được file cũ, chạy `python tools\pmac_tool.py gen-key --rotate --note "prod-v2"` rồi build lại `libpm_asset.so`.)*

---

### Bước 2: Build `libpm_asset.so` (`arm64-v8a`)

```powershell
.\scripts\build_native.ps1 -NdkPath "C:\Android\ndk\27.2.12479018" -Release -InstallToApk
```

- File đã strip được copy vào `d:\PokeMew_Android\lib\arm64-v8a\libpm_asset.so` (~30–45 KB).
- Bản unstripped giữ lại ở `_asset_crypto\build\symbols\arm64-v8a\libpm_asset.so` để tra cứu crash nếu cần.
- *(Nếu muốn dùng CMake/Android Studio hoặc `ndk-build`, đã có sẵn `native/CMakeLists.txt`, `native/Android.mk`, `native/Application.mk`.)*

---

### Bước 3: Tích hợp vào APK (Smali)

Khi phân tích APK hiện tại, chỉ có **2 class** cần chạm vào:

1. **Copy file smali** `smali\com\pokemew\crypto\AssetCrypto.smali` vào thư mục smali của `classes.dex` (`com/pokemew/crypto/AssetCrypto.smali`).
2. **Nạp `libpm_asset.so` ngay sau `libKRgTbxlWh.so`** trong `Lcom/lomfsqxinjb/KRgTbxlWh/PCJDkVISZlhELOr;` (`classes.dex`):
   Tìm chỗ gọi `const-string vX, "KRgTbxlWh"` + `invoke-static {vX}, Ljava/lang/System;->loadLibrary(Ljava/lang/String;)V` và thêm **ngay bên dưới 1 dòng**:
   ```smali
   invoke-static {}, Lcom/pokemew/crypto/AssetCrypto;->init()Z
   ```
   > Gọi ngay sau `loadLibrary("KRgTbxlWh")` đảm bảo `libKRgTbxlWh.so` đã map xong toàn bộ `.got.plt` và `.rela.dyn` trước khi `Java_EngineInit` / `FFileManagerAndroid::Init` chạy.

3. **Thay lệnh đọc asset plaintext phía Java** (chỉ ở chỗ đọc `game_tip.txt`, `localize.`, và `patch_seed.tsv` nếu bạn mã hóa chúng):
   - Trong `Lcom/lomfsqxinjb/KRgTbxlWh/PCJDkVISZlhELOr;` (`classes.dex`, đọc `game_tip.txt` và `localize.`):
     ```smali
     # Thay dòng gốc:
     # invoke-virtual {vAM, vPath}, Landroid/content/res/AssetManager;->open(Ljava/lang/String;)Ljava/io/InputStream;
     # Thành:
     invoke-static {vAM, vPath}, Lcom/pokemew/crypto/AssetCrypto;->openAsset(Landroid/content/res/AssetManager;Ljava/lang/String;)Ljava/io/InputStream;
     ```
   - *(Nếu mã hóa cả `patch_seed.tsv`)* Trong `Lorg/waxmoon/TeleBootstrap$FastNHelper;` (`classes2.dex`, đọc `patch_seed.tsv`): thay `AssetManager;->open` bằng `AssetCrypto;->openAsset` tương tự.
   - `AssetCrypto.openAsset` **tự nhận diện**: file chưa mã hóa đi qua nguyên vẹn, file PMAC được giải mã bằng native key trong `libpm_asset.so`.

---

### Bước 4: Mã hóa bộ asset & cập nhật `patch_seed.tsv`

Luôn giữ nguyên thư mục asset gốc (`D:\PokeMew_CDN_Original`), xuất file đã mã hóa sang thư mục mới (`D:\PokeMew_CDN_Encrypted`):

```powershell
.\scripts\encrypt_all.ps1 `
    -AssetRoot "D:\PokeMew_CDN_Original" `
    -OutAssetRoot "D:\PokeMew_CDN_Encrypted" `
    -Mode full `
    -Nonce deterministic `
    -EncryptApkAssets
```

- `-Nonce deterministic` (mặc định): file không đổi luôn ra **cùng MD5** mỗi lần chạy lại → không làm user tải lại toàn bộ 6.459 file. Đổi nội dung hoặc đường dẫn tự sinh nonce mới.
- `-Mode head`: tùy chọn chỉ mã hóa 16 KiB đầu file nếu muốn tối ưu tốc độ tối đa cho file rất lớn.
- Thêm `-EncryptPatchSeed` **chỉ sau khi** bạn đã thay `openAsset` trong `TeleBootstrap$FastNHelper`.
- Thêm `-ApplyToApkAssets` để copy các file `dist\apk_assets\*` vào `d:\PokeMew_Android\assets\` (tự động backup bản gốc sang `backup_apk_assets_<timestamp>/`).
- **Tách version/thư mục mới trên CDN** để người chơi ở APK cũ không tải nhầm asset đã mã hóa mới gây crash!

> **Lưu ý về kiểm tra `MD5`:**
> - `TeleBootstrap$FastNHelper` chạy bằng **Java** (`FileInputStream`) → đọc bytes **đã mã hóa** trên đĩa → dùng `-ManifestMode encrypted` (mặc định).
> - Nếu server của bạn có manifest riêng được hàm C++ trong `libKRgTbxlWh.so` (như `Util_CheckFileMD5`) kiểm tra, hook `open`/`fopen` sẽ trả plaintext → tạo manifest đó bằng `--mode plaintext`, hoặc gọi `AssetCrypto.setRawBypass(true/false)` quanh hàm kiểm tra MD5.

---

### Bước 5: (Khuyến nghị) Strip debug symbols của `libKRgTbxlWh.so`

Hiện tại `libKRgTbxlWh.so` còn nguyên `.symtab` (~3,2 MB) và `.debug_info` (~1,4 MB). Sau khi **backup bản gốc**, bạn có thể bỏ debug info (giữ nguyên `.dynsym` để không vỡ `dlsym`/JNI/`libtele_trace.so`):

```powershell
Copy-Item "d:\PokeMew_Android\lib\arm64-v8a\libKRgTbxlWh.so" "d:\PokeMew_Android\_asset_crypto\build\symbols\libKRgTbxlWh.orig.so"
& "C:\Android\ndk\27.2.12479018\toolchains\llvm\prebuilt\windows-x86_64\bin\llvm-strip.exe" --strip-debug --strip-unneeded "d:\PokeMew_Android\lib\arm64-v8a\libKRgTbxlWh.so"
```

---

### Bước 6: Đóng gói, zipalign & ký APK

```powershell
.\scripts\repack_apk.ps1 `
    -Keystore "C:\keys\pokemew_release.jks" `
    -Alias "pokemew" `
    -BuildToolsDir "C:\Android\Sdk\build-tools\35.0.0" `
    -SyncOfficialCert
```

- `-SyncOfficialCert`: tự xuất certificate từ keystore **của chính bạn** sang `assets/official_cert.hex` (có backup `official_cert.hex.bak`).
- `-PageSize16K`: bật căn chỉnh 16 KB (`zipalign -P 16`) nếu Build-Tools >= 35.

---

### Bước 7: Kiểm thử trên máy Android ARM64 thật

1. Test trước bản **chưa** mã hóa asset nhưng **đã** tích hợp `libpm_asset.so` → kiểm tra `logcat`:
   ```powershell
   adb logcat -s PokeMewAC
   ```
   Phải thấy dòng: `Installed 11 PLT/GOT hook slot(s) in libKRgTbxlWh.so (active key_id=1)` (số slot thường từ 10–14).
2. Test mã hóa **1 file `.txt` (`game_tip.txt`) + 1 file `.jst` (ảnh) + 1 file `.ast` lớn (~10 MB có `Seek`)** → vào game kiểm tra hiển thị chữ, ảnh, map và log không có `PMAC verify failed`.
3. Mã hóa toàn bộ 6.459 file lên nhánh CDN mới, test cả **cài mới** lẫn **hot-update**.
4. Nếu gặp lỗi `status=-2` (`UNKNOWN_KEY`) hoặc `status=-3` (`BAD_TAG`): kiểm tra lại `libpm_asset.so` đã build bằng đúng `pmac_key_gen.h` xuất từ file `pmac_key.json` vừa dùng để mã hóa chưa.

---

## Lệnh CLI hữu ích khác

```powershell
# Chạy bộ test tự động Python (RFC 8439 + đối chiếu toán học C + round-trip)
python tools\test_pmac.py

# Kiểm tra trạng thái mã hóa của 1 file hoặc cả thư mục (kèm xác thực tag Poly1305)
python tools\pmac_tool.py inspect -i "D:\PokeMew_CDN_Encrypted" -k pmac_key.json

# Giải mã ngược lại để đối chiếu byte-by-byte với bản gốc
python tools\pmac_tool.py decrypt -k pmac_key.json -i "D:\PokeMew_CDN_Encrypted" -o "D:\PokeMew_Verify_Plain"

# Tạo lại mask ngẫu nhiên mới cho pmac_key_gen.h trước mỗi bản release (giữ nguyên key gốc)
python tools\pmac_tool.py export-header -k pmac_key.json
```
