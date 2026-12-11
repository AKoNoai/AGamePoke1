package com.pokemew.crypto;

import android.content.res.AssetManager;

import java.io.ByteArrayInputStream;
import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.nio.charset.StandardCharsets;

/**
 * Bridge between Java asset loaders (game_tip.txt, localize.CHS, patch_seed.tsv)
 * and native libpm_asset.so (PMAC v1 ChaCha20 + Poly1305).
 *
 * No encryption key is stored in Java/DEX; all keys stay obfuscated inside libpm_asset.so.
 */
public final class AssetCrypto {
    private static volatile boolean sLoaded = false;

    static {
        try {
            System.loadLibrary("pm_asset");
            sLoaded = true;
        } catch (Throwable t) {
            sLoaded = false;
        }
    }

    private AssetCrypto() {
    }

    /**
     * Call immediately AFTER {@code System.loadLibrary("KRgTbxlWh")} to install
     * PLT/GOT I/O decryption hooks on libKRgTbxlWh.so. Idempotent and thread-safe.
     */
    public static boolean init() {
        if (!sLoaded) {
            try {
                System.loadLibrary("pm_asset");
                sLoaded = true;
            } catch (Throwable t) {
                return false;
            }
        }
        return nativeInit();
    }

    public static boolean initForLib(String libBasename) {
        if (!sLoaded) {
            return false;
        }
        return nativeInitForLib(libBasename);
    }

    public static boolean isHooked() {
        return sLoaded && nativeIsHooked();
    }

    public static boolean isLoaded() {
        return sLoaded;
    }

    public static boolean isEncrypted(byte[] data) {
        return sLoaded && data != null && nativeIsEncrypted(data);
    }

    /**
     * Toggle thread-local raw passthrough for native hooks (useful if a native
     * check computes MD5/size on raw encrypted files on disk).
     */
    public static void setRawBypass(boolean enabled) {
        if (sLoaded) {
            nativeSetRawBypass(enabled);
        }
    }

    public static int getActiveKeyId() {
        return sLoaded ? nativeGetActiveKeyId() : 0;
    }

    public static boolean isDevKey() {
        return sLoaded && nativeIsDevKey();
    }

    /**
     * Drop-in replacement for {@code assetManager.open(path)}.
     * Plaintext assets pass through untouched; PMAC v1 assets are decrypted in memory.
     */
    public static InputStream openAsset(AssetManager assetManager, String path) throws IOException {
        InputStream in = assetManager.open(path);
        byte[] raw;
        try {
            ByteArrayOutputStream baos = new ByteArrayOutputStream();
            byte[] buf = new byte[8192];
            int n;
            while ((n = in.read(buf)) >= 0) {
                baos.write(buf, 0, n);
            }
            raw = baos.toByteArray();
        } finally {
            try {
                in.close();
            } catch (IOException ignored) {
            }
        }

        if (sLoaded) {
            byte[] dec = nativeDecryptBytes(raw);
            if (dec == null) {
                throw new IOException("PMAC decrypt failed (wrong key or corrupt header): " + path);
            }
            return new ByteArrayInputStream(dec);
        }
        return new ByteArrayInputStream(raw);
    }

    public static byte[] decryptBytes(byte[] data) throws IOException {
        if (data == null || !sLoaded) {
            return data;
        }
        byte[] dec = nativeDecryptBytes(data);
        if (dec == null) {
            throw new IOException("PMAC decrypt failed (wrong key or corrupt header)");
        }
        return dec;
    }

    public static String readAssetText(AssetManager assetManager, String path) throws IOException {
        InputStream in = openAsset(assetManager, path);
        try {
            ByteArrayOutputStream baos = new ByteArrayOutputStream();
            byte[] buf = new byte[4096];
            int n;
            while ((n = in.read(buf)) >= 0) {
                baos.write(buf, 0, n);
            }
            return new String(baos.toByteArray(), StandardCharsets.UTF_8);
        } finally {
            try {
                in.close();
            } catch (IOException ignored) {
            }
        }
    }

    private static native boolean nativeInit();
    private static native boolean nativeInitForLib(String libBasename);
    private static native boolean nativeIsHooked();
    private static native boolean nativeIsEncrypted(byte[] data);
    private static native byte[]  nativeDecryptBytes(byte[] data);
    private static native void    nativeSetRawBypass(boolean enabled);
    private static native int     nativeGetActiveKeyId();
    private static native boolean nativeIsDevKey();
}
