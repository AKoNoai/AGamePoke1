package com.mygame.pokemew;

import android.os.Build;

import org.json.JSONObject;

import java.io.ByteArrayOutputStream;
import java.io.InputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.security.MessageDigest;

/**
 * Native JNI bridge to libpm_client_crypto.so (RFC 8439 ChaCha20 + Poly1305 PMAC v1).
 */
public final class PmacBridge {
    private static final int MAX_PROBE_BYTES = 4 * 1024 * 1024; // 4 MiB safety cap for interactive probe
    private static volatile boolean sLoaded = false;
    private static volatile String sLoadError = "";

    static {
        try {
            System.loadLibrary("pm_client_crypto");
            sLoaded = true;
        } catch (Throwable t) {
            sLoaded = false;
            sLoadError = t.getClass().getSimpleName() + ": " + t.getMessage();
        }
    }

    private PmacBridge() {}

    public static boolean isLoaded() {
        return sLoaded;
    }

    public static String getLoadError() {
        return sLoadError;
    }

    public static String getPrimaryAbi() {
        if (Build.SUPPORTED_ABIS != null && Build.SUPPORTED_ABIS.length > 0) {
            return Build.SUPPORTED_ABIS[0];
        }
        return "unknown";
    }

    public static int getActiveKeyId() {
        return sLoaded ? nativeGetActiveKeyId() : 0;
    }

    public static boolean isDevKey() {
        return sLoaded && nativeIsDevKey();
    }

    public static String inspectHeader(byte[] data) {
        if (!sLoaded) {
            return "{\"ok\":false,\"error\":\"native_not_loaded\"}";
        }
        return nativeInspectHeader(data);
    }

    public static byte[] decryptBytes(byte[] data) {
        if (!sLoaded) {
            return null;
        }
        return nativeDecryptBytes(data);
    }

    /**
     * Download an encrypted PMAC v1 asset from the user's own CDN, verify Poly1305 header tag
     * and decrypt the full payload inside C11 libpm_client_crypto.so.
     */
    public static String probeAndDecryptUrl(String fullUrl) {
        JSONObject out = new JSONObject();
        long t0 = System.nanoTime();
        HttpURLConnection conn = null;
        try {
            if (!sLoaded) {
                out.put("ok", false);
                out.put("error", "Native libpm_client_crypto.so chưa nạp được: " + sLoadError);
                return out.toString();
            }
            if (fullUrl == null || !(fullUrl.startsWith("http://") || fullUrl.startsWith("https://"))) {
                out.put("ok", false);
                out.put("error", "URL CDN không hợp lệ (chỉ hỗ trợ http/https)");
                return out.toString();
            }

            URL u = new URL(fullUrl);
            conn = (HttpURLConnection) u.openConnection();
            conn.setRequestMethod("GET");
            conn.setConnectTimeout(6000);
            conn.setReadTimeout(10000);
            conn.setInstanceFollowRedirects(true);
            int code = conn.getResponseCode();
            out.put("http_status", code);
            if (code != 200) {
                out.put("ok", false);
                out.put("error", "CDN trả về HTTP " + code);
                return out.toString();
            }

            ByteArrayOutputStream bos = new ByteArrayOutputStream();
            byte[] buf = new byte[16384];
            try (InputStream is = conn.getInputStream()) {
                int n;
                while ((n = is.read(buf)) != -1) {
                    if (bos.size() + n > MAX_PROBE_BYTES) {
                        out.put("ok", false);
                        out.put("error", "File mẫu vượt quá giới hạn 4 MiB cho kiểm thử nhanh");
                        return out.toString();
                    }
                    bos.write(buf, 0, n);
                }
            }
            byte[] encBytes = bos.toByteArray();
            out.put("enc_size", encBytes.length);

            String hdrJson = nativeInspectHeader(encBytes);
            JSONObject hdr = new JSONObject(hdrJson);
            if (!hdr.optBoolean("ok", false)) {
                out.put("ok", false);
                out.put("error", "Xác thực PMAC v1 thất bại (status=" + hdr.optInt("status", -99) + ")");
                return out.toString();
            }

            byte[] plainBytes = nativeDecryptBytes(encBytes);
            if (plainBytes == null) {
                out.put("ok", false);
                out.put("error", "Giải mã ChaCha20+Poly1305 trả về null");
                return out.toString();
            }

            MessageDigest md = MessageDigest.getInstance("SHA-256");
            byte[] digest = md.digest(plainBytes);
            StringBuilder hex = new StringBuilder();
            for (int i = 0; i < 8 && i < digest.length; i++) {
                hex.append(String.format("%02x", digest[i] & 0xff));
            }

            long elapsedMs = Math.max(1L, (System.nanoTime() - t0) / 1_000_000L);
            out.put("ok", true);
            out.put("abi", getPrimaryAbi());
            out.put("version", hdr.optInt("version", 1));
            out.put("key_id", hdr.optInt("key_id", 0));
            out.put("mode", hdr.optString("mode", "full"));
            out.put("plain_size", plainBytes.length);
            out.put("tag_verified", true);
            out.put("decrypted_sha256_prefix", hex.toString());
            out.put("elapsed_ms", elapsedMs);
            return out.toString();
        } catch (Throwable t) {
            try {
                out.put("ok", false);
                out.put("error", t.getClass().getSimpleName() + ": " + t.getMessage());
            } catch (Throwable ignored) {}
            return out.toString();
        } finally {
            if (conn != null) {
                conn.disconnect();
            }
        }
    }

    private static native int nativeGetActiveKeyId();
    private static native boolean nativeIsDevKey();
    private static native String nativeInspectHeader(byte[] data);
    private static native byte[] nativeDecryptBytes(byte[] data);
}
