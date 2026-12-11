package com.mygame.pokemew;

import android.annotation.SuppressLint;
import android.app.Activity;
import android.app.AlertDialog;
import android.content.SharedPreferences;
import android.graphics.Color;
import android.net.Uri;
import android.os.Bundle;
import android.text.InputType;
import android.view.Gravity;
import android.view.View;
import android.view.ViewGroup;
import android.webkit.JavascriptInterface;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceError;
import android.webkit.WebResourceRequest;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.Button;
import android.widget.EditText;
import android.widget.FrameLayout;
import android.widget.LinearLayout;
import android.widget.TextView;
import android.widget.Toast;

import org.json.JSONObject;

/**
 * Standalone private-server Android Game Client for PokeMew World (com.mygame.pokemew).
 * Connects directly to the owner's FastAPI Game Server + PMAC v1 CDN and exposes
 * libpm_client_crypto.so native decryption to the game UI via window.PokeMewNative.
 */
public class MainActivity extends Activity {
    private static final String PREFS_NAME = "pokemew_client_cfg";
    private static final String KEY_SERVER_URL = "server_url";
    // Default emulator loopback to host PC (LDPlayer / Android Emulator)
    private static final String DEFAULT_SERVER_URL = "http://10.0.2.2:8000";
    private static final String OFFLINE_BASE_URL = "https://local.pokemew.offline/";

    private WebView webView;
    private String serverUrl;

    @SuppressLint("SetJavaScriptEnabled")
    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);

        serverUrl = normalizeServerUrl(getPrefs().getString(KEY_SERVER_URL, DEFAULT_SERVER_URL));

        FrameLayout root = new FrameLayout(this);
        root.setBackgroundColor(Color.parseColor("#080D1A"));

        webView = new WebView(this);
        webView.setBackgroundColor(Color.parseColor("#080D1A"));
        root.addView(webView, new FrameLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT,
                ViewGroup.LayoutParams.MATCH_PARENT
        ));
        setContentView(root);

        WebSettings ws = webView.getSettings();
        ws.setJavaScriptEnabled(true);
        ws.setDomStorageEnabled(true);
        ws.setDatabaseEnabled(true);
        ws.setAllowFileAccess(false);
        ws.setAllowContentAccess(false);
        ws.setMediaPlaybackRequiresUserGesture(false);
        ws.setMixedContentMode(WebSettings.MIXED_CONTENT_COMPATIBILITY_MODE);
        ws.setCacheMode(WebSettings.LOAD_DEFAULT);

        webView.addJavascriptInterface(new NativeJsBridge(), "PokeMewNative");
        webView.setWebChromeClient(new WebChromeClient());
        webView.setWebViewClient(new WebViewClient() {
            @Override
            public boolean shouldOverrideUrlLoading(WebView view, WebResourceRequest request) {
                Uri uri = request.getUrl();
                if (uri == null) return false;
                String scheme = uri.getScheme();
                return !("http".equalsIgnoreCase(scheme) || "https".equalsIgnoreCase(scheme));
            }

            @Override
            public void onReceivedError(WebView view, WebResourceRequest request, WebResourceError error) {
                if (request != null && request.isForMainFrame()) {
                    String desc = error != null && error.getDescription() != null
                            ? error.getDescription().toString()
                            : "Không thể kết nối máy chủ";
                    showOfflineRecovery(desc);
                }
            }
        });

        loadGameClient();
    }

    private SharedPreferences getPrefs() {
        return getSharedPreferences(PREFS_NAME, MODE_PRIVATE);
    }

    private static String normalizeServerUrl(String raw) {
        if (raw == null) return DEFAULT_SERVER_URL;
        String s = raw.trim();
        while (s.endsWith("/")) {
            s = s.substring(0, s.length() - 1);
        }
        if (s.endsWith("/play")) {
            s = s.substring(0, s.length() - 5);
        }
        if (!(s.startsWith("http://") || s.startsWith("https://"))) {
            s = "http://" + s;
        }
        return s.isEmpty() ? DEFAULT_SERVER_URL : s;
    }

    private void loadGameClient() {
        if (webView != null) {
            webView.loadUrl(serverUrl + "/play");
        }
    }

    private void showOfflineRecovery(String errMsg) {
        String safeUrl = escapeHtml(serverUrl);
        String safeErr = escapeHtml(errMsg);
        String nativeStatus = PmacBridge.isLoaded()
                ? "libpm_client_crypto.so OK (ABI: " + escapeHtml(PmacBridge.getPrimaryAbi())
                  + ", active key #" + PmacBridge.getActiveKeyId() + ")"
                : "Native chưa nạp: " + escapeHtml(PmacBridge.getLoadError());

        String html = "<!doctype html><html lang='vi'><head><meta charset='utf-8'/>"
                + "<meta name='viewport' content='width=device-width,initial-scale=1'/>"
                + "<style>"
                + "body{margin:0;min-height:100vh;display:flex;align-items:center;justify-content:center;"
                + "background:#080d1a;color:#e2e8f0;font-family:sans-serif;padding:20px;box-sizing:border-box;}"
                + ".card{max-width:440px;width:100%;background:#111a2e;border:1px solid #24324d;border-radius:16px;padding:22px;}"
                + "h2{margin:0 0 8px;color:#38bdf8;font-size:20px;}"
                + ".err{color:#fb7185;font-size:13px;margin:8px 0 12px;word-break:break-word;}"
                + ".box{background:#090f1d;border:1px solid #1e293b;border-radius:10px;padding:12px;font-size:12.5px;line-height:1.5;color:#94a3b8;}"
                + "code{color:#fde047;font-family:monospace;}"
                + ".row{display:flex;gap:10px;margin-top:16px;}"
                + "button{flex:1;padding:12px;border-radius:10px;border:none;font-weight:700;font-size:14px;cursor:pointer;}"
                + ".b1{background:#2563eb;color:#fff;}"
                + ".b2{background:#1e293b;color:#e2e8f0;border:1px solid #334155;}"
                + ".ok{margin-top:12px;font-size:11.5px;color:#34d399;font-family:monospace;}"
                + "</style></head><body><div class='card'>"
                + "<h2>Không kết nối được Máy Chủ Riêng</h2>"
                + "<div style='font-size:13px;color:#94a3b8'>Địa chỉ hiện tại: <code>" + safeUrl + "</code></div>"
                + "<div class='err'>Chi tiết: " + safeErr + "</div>"
                + "<div class='box'>"
                + "<b>Kiểm tra nhanh trên máy tính:</b><br/>"
                + "1. Chạy server bằng lệnh:<br/><code>.\\scripts\\run_server.ps1 -BindHost 0.0.0.0</code><br/>"
                + "2. Nếu dùng LDPlayer, địa chỉ thường là <code>http://10.0.2.2:8000</code> hoặc <code>http://127.0.0.1:8000</code> (khi chạy <code>adb reverse tcp:8000 tcp:8000</code>).<br/>"
                + "3. Nếu dùng điện thoại cùng Wi-Fi, bấm <b>Đổi Server</b> và nhập IP LAN (vd <code>http://192.168.1.x:8000</code>)."
                + "</div>"
                + "<div class='row'>"
                + "<button class='b1' onclick='PokeMewNative.retryLoad()'>Thử lại ngay</button>"
                + "<button class='b2' onclick='PokeMewNative.openServerSettings()'>Đổi Server</button>"
                + "</div>"
                + "<div class='ok'>" + nativeStatus + "</div>"
                + "</div></body></html>";

        webView.loadDataWithBaseURL(OFFLINE_BASE_URL, html, "text/html", "UTF-8", null);
    }

    private void showServerSettingsDialog() {
        LinearLayout layout = new LinearLayout(this);
        layout.setOrientation(LinearLayout.VERTICAL);
        int pad = dp(18);
        layout.setPadding(pad, dp(10), pad, dp(4));

        TextView hint = new TextView(this);
        hint.setText("Nhập địa chỉ Server FastAPI của bạn (LAN, LDPlayer hoặc VPS HTTPS):");
        hint.setTextSize(13f);
        layout.addView(hint);

        final EditText input = new EditText(this);
        input.setInputType(InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_URI);
        input.setText(serverUrl);
        input.setSelection(input.getText().length());
        layout.addView(input);

        LinearLayout presets = new LinearLayout(this);
        presets.setOrientation(LinearLayout.HORIZONTAL);
        presets.setGravity(Gravity.CENTER_VERTICAL);
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f);
        lp.setMargins(0, dp(8), dp(6), 0);

        Button btnEmu = new Button(this);
        btnEmu.setText("LDPlayer (10.0.2.2)");
        btnEmu.setTextSize(11.5f);
        btnEmu.setOnClickListener(v -> input.setText("http://10.0.2.2:8000"));
        presets.addView(btnEmu, lp);

        LinearLayout.LayoutParams lp2 = new LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f);
        lp2.setMargins(dp(6), dp(8), 0, 0);
        Button btnAdb = new Button(this);
        btnAdb.setText("ADB Reverse (127.0.0.1)");
        btnAdb.setTextSize(11.5f);
        btnAdb.setOnClickListener(v -> input.setText("http://127.0.0.1:8000"));
        presets.addView(btnAdb, lp2);

        layout.addView(presets);

        new AlertDialog.Builder(this)
                .setTitle("Cấu hình Máy Chủ Riêng")
                .setView(layout)
                .setPositiveButton("Lưu & Kết nối", (d, w) -> {
                    String next = normalizeServerUrl(input.getText().toString());
                    serverUrl = next;
                    getPrefs().edit().putString(KEY_SERVER_URL, serverUrl).apply();
                    Toast.makeText(MainActivity.this, "Đang kết nối: " + serverUrl, Toast.LENGTH_SHORT).show();
                    loadGameClient();
                })
                .setNegativeButton("Hủy", null)
                .show();
    }

    private int dp(int v) {
        return Math.round(v * getResources().getDisplayMetrics().density);
    }

    private static String escapeHtml(String s) {
        if (s == null) return "";
        return s.replace("&", "&amp;")
                .replace("<", "&lt;")
                .replace(">", "&gt;")
                .replace("\"", "&quot;");
    }

    @Override
    public void onBackPressed() {
        if (webView != null && webView.canGoBack()) {
            String cur = webView.getUrl();
            if (cur != null && !cur.startsWith(OFFLINE_BASE_URL)) {
                webView.goBack();
                return;
            }
        }
        super.onBackPressed();
    }

    @Override
    protected void onDestroy() {
        if (webView != null) {
            ViewGroup parent = (ViewGroup) webView.getParent();
            if (parent != null) {
                parent.removeView(webView);
            }
            webView.destroy();
            webView = null;
        }
        super.onDestroy();
    }

    private final class NativeJsBridge {
        @JavascriptInterface
        public String getNativeInfo() {
            JSONObject obj = new JSONObject();
            try {
                obj.put("platform", "android");
                obj.put("package", getPackageName());
                obj.put("app_version", "1.0.0");
                obj.put("abi", PmacBridge.getPrimaryAbi());
                obj.put("server_url", serverUrl);
                obj.put("pmac_loaded", PmacBridge.isLoaded());
                obj.put("active_key_id", PmacBridge.getActiveKeyId());
                obj.put("dev_key", PmacBridge.isDevKey());
            } catch (Throwable ignored) {}
            return obj.toString();
        }

        @JavascriptInterface
        public void openServerSettings() {
            runOnUiThread(MainActivity.this::showServerSettingsDialog);
        }

        @JavascriptInterface
        public void retryLoad() {
            runOnUiThread(MainActivity.this::loadGameClient);
        }

        @JavascriptInterface
        public String probeCdnAsset(String relOrAbsUrl) {
            String target = relOrAbsUrl == null ? "" : relOrAbsUrl.trim();
            if (target.startsWith("/")) {
                target = serverUrl + target;
            }
            return PmacBridge.probeAndDecryptUrl(target);
        }
    }
}
