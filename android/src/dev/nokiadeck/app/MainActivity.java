package dev.nokiadeck.app;

import android.annotation.SuppressLint;
import android.app.Activity;
import android.app.AlertDialog;
import android.content.Intent;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.util.Base64;
import android.view.Gravity;
import android.view.View;
import android.view.WindowInsets;
import android.view.WindowInsetsController;
import android.view.WindowManager;
import android.webkit.JavascriptInterface;
import android.webkit.WebResourceRequest;
import android.webkit.WebResourceResponse;
import android.webkit.WebSettings;
import android.webkit.WebStorage;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.Button;
import android.widget.LinearLayout;
import android.widget.TextView;
import android.window.OnBackInvokedDispatcher;
import java.io.ByteArrayInputStream;
import java.io.IOException;
import java.io.InputStream;
import java.util.HashMap;
import java.util.Map;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import org.json.JSONObject;

/** The deck itself: the bundled web page, full screen, or the pairing screen. */
public final class MainActivity extends Activity {
    /** Never looked up: every file for it comes out of the app. https makes it a secure page. */
    private static final String ORIGIN = "https://deck.invalid";
    private static final int SCAN = 1;

    private final ExecutorService network = Executors.newFixedThreadPool(4);
    private DeckClient client;
    private WebView web;
    private AlertDialog dialog;

    @Override
    protected void onCreate(Bundle state) {
        super.onCreate(state);
        client = new DeckClient(this);
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
        if (Build.VERSION.SDK_INT >= 28) {
            WindowManager.LayoutParams p = getWindow().getAttributes();
            p.layoutInDisplayCutoutMode = WindowManager.LayoutParams.LAYOUT_IN_DISPLAY_CUTOUT_MODE_SHORT_EDGES;
            getWindow().setAttributes(p);
        }
        if (Build.VERSION.SDK_INT >= 33) {
            getOnBackInvokedDispatcher().registerOnBackInvokedCallback(
                    OnBackInvokedDispatcher.PRIORITY_DEFAULT, this::back);
        }
        show();
        if (state == null) openLink(getIntent());
    }

    @Override
    protected void onNewIntent(Intent intent) {
        super.onNewIntent(intent);
        openLink(intent);
    }

    @Override
    @SuppressWarnings("deprecation") // before Android 13
    public void onBackPressed() {
        back();
    }

    /** Back closes the app list or edit mode first, and only then leaves the deck. */
    private void back() {
        if (web == null) moveTaskToBack(true);
        else web.evaluateJavascript("deckBack()", handled -> {
            if (!"true".equals(handled)) moveTaskToBack(true);
        });
    }

    @Override
    protected void onDestroy() {
        network.shutdownNow();
        if (dialog != null) dialog.dismiss();
        closeWeb();
        super.onDestroy();
    }

    @Override
    protected void onResume() {
        super.onResume();
        if (web != null) web.onResume();
    }

    @Override
    protected void onPause() {
        if (web != null) web.onPause();
        super.onPause();
    }

    @Override
    public void onWindowFocusChanged(boolean focused) {
        super.onWindowFocusChanged(focused);
        if (focused) fullScreen();
    }

    @SuppressWarnings("deprecation")
    private void fullScreen() {
        if (Build.VERSION.SDK_INT >= 30) {
            getWindow().setDecorFitsSystemWindows(false);
            WindowInsetsController bars = getWindow().getInsetsController();
            if (bars == null) return;
            bars.setSystemBarsBehavior(WindowInsetsController.BEHAVIOR_SHOW_TRANSIENT_BARS_BY_SWIPE);
            bars.hide(WindowInsets.Type.systemBars());
        } else {
            getWindow().getDecorView().setSystemUiVisibility(View.SYSTEM_UI_FLAG_IMMERSIVE_STICKY
                    | View.SYSTEM_UI_FLAG_FULLSCREEN | View.SYSTEM_UI_FLAG_HIDE_NAVIGATION
                    | View.SYSTEM_UI_FLAG_LAYOUT_FULLSCREEN | View.SYSTEM_UI_FLAG_LAYOUT_HIDE_NAVIGATION
                    | View.SYSTEM_UI_FLAG_LAYOUT_STABLE);
        }
    }

    private void closeWeb() {
        if (web == null) return;
        web.destroy();
        web = null;
    }

    private void show() {
        if (client.paired()) showDeck();
        else showStart();
        fullScreen();
    }

    // --- pairing ----------------------------------------------------------

    private void showStart() {
        int unit = (int) (8 * getResources().getDisplayMetrics().density);
        LinearLayout box = new LinearLayout(this);
        box.setOrientation(LinearLayout.VERTICAL);
        box.setGravity(Gravity.CENTER);
        box.setPadding(4 * unit, 4 * unit, 4 * unit, 4 * unit);
        TextView title = new TextView(this);
        title.setText("Pair with your laptop");
        title.setTextSize(24);
        TextView text = new TextView(this);
        text.setText("1. Join the laptop's hotspot or the same Wi-Fi.\n"
                + "2. On the laptop, open Nokia Deck editor and choose Add phone.\n"
                + "3. Scan the code marked 2.");
        text.setTextSize(16);
        text.setLineSpacing(unit / 2f, 1);
        text.setPadding(0, 2 * unit, 0, 4 * unit);
        Button scan = new Button(this);
        scan.setText("Scan code");
        scan.setOnClickListener(v -> startActivityForResult(new Intent(this, ScanActivity.class), SCAN));
        box.addView(title);
        box.addView(text);
        box.addView(scan, new LinearLayout.LayoutParams(-1, 7 * unit));
        setContentView(box);
        closeWeb();
    }

    @Override
    protected void onActivityResult(int request, int result, Intent data) {
        super.onActivityResult(request, result, data);
        if (request == SCAN && result == RESULT_OK && data != null) confirm(data.getStringExtra("code"));
    }

    private void openLink(Intent intent) {
        if (!Intent.ACTION_VIEW.equals(intent.getAction()) || intent.getData() == null) return;
        confirm(intent.getDataString());
        setIntent(new Intent(this, MainActivity.class)); // do not ask again later
    }

    /** Always asks: any web page or app could open a pairing link. */
    private void confirm(String code) {
        Pairing pairing = Pairing.parse(code);
        if (pairing == null) {
            tell("This is not a valid pairing code.");
            return;
        }
        String where = pairing.hosts.isEmpty() ? "over USB" : "at " + String.join(" or ", pairing.hosts);
        ask(new AlertDialog.Builder(this).setTitle("Pair with this laptop?")
                .setMessage("Laptop " + where + "."
                        + (client.paired() ? "\n\nThis replaces the current pairing." : ""))
                .setPositiveButton("Pair", (d, w) -> pair(pairing))
                .setNegativeButton("Cancel", null));
    }

    private void pair(Pairing pairing) {
        network.execute(() -> {
            String problem = null;
            try {
                pairing.finish(client);
            } catch (Pairing.Refused e) {
                problem = e.getMessage();
            }
            String message = problem;
            runOnUiThread(() -> {
                if (isDestroyed()) return;
                if (message != null) {
                    tell(message);
                    return;
                }
                WebStorage.getInstance().deleteAllData(); // buttons of the previous laptop
                closeWeb();
                show();
            });
        });
    }

    private void tell(String message) {
        ask(new AlertDialog.Builder(this).setMessage(message).setPositiveButton("OK", null));
    }

    private void ask(AlertDialog.Builder builder) {
        if (dialog != null) dialog.dismiss();
        dialog = builder.show();
    }

    // --- the deck ---------------------------------------------------------

    @SuppressLint({"SetJavaScriptEnabled", "AddJavascriptInterface"}) // only bundled pages ever load
    private void showDeck() {
        web = new WebView(this);
        web.setBackgroundColor(0xFF0E1116);
        web.setOverScrollMode(View.OVER_SCROLL_NEVER);
        WebSettings settings = web.getSettings();
        settings.setJavaScriptEnabled(true);
        settings.setDomStorageEnabled(true);
        settings.setAllowFileAccess(false);
        settings.setAllowContentAccess(false);
        settings.setTextZoom(100);
        web.setWebViewClient(new Bundled());
        web.addJavascriptInterface(new Bridge(web), "DeckNative");
        setContentView(web);
        web.loadUrl(ORIGIN + "/deck.html");
    }

    /** Serves the page from the app and refuses everything else. */
    private final class Bundled extends WebViewClient {
        @Override
        public boolean shouldOverrideUrlLoading(WebView view, WebResourceRequest request) {
            return true;
        }

        @Override
        public WebResourceResponse shouldInterceptRequest(WebView view, WebResourceRequest request) {
            Uri url = request.getUrl();
            if ("blob".equals(url.getScheme())) return null; // icons the page made itself
            String path = String.valueOf(url.getPath());
            Map<String, String> headers = new HashMap<>();
            headers.put("Cache-Control", "no-store");
            if (url.toString().startsWith(ORIGIN + "/") && path.matches("/[a-z]+\\.[a-z]+")) {
                try {
                    InputStream file = getAssets().open("web" + path);
                    headers.put("Content-Security-Policy", "default-src 'self'; img-src 'self' blob:; "
                            + "style-src 'self' 'unsafe-inline'; connect-src 'none'; base-uri 'none'");
                    return new WebResourceResponse(type(path), "utf-8", 200, "OK", headers, file);
                } catch (IOException ignored) {
                    // not bundled
                }
            }
            return new WebResourceResponse("text/plain", "utf-8", 404, "Not Found", headers,
                    new ByteArrayInputStream(new byte[0]));
        }

        @Override
        public boolean onRenderProcessGone(WebView view, android.webkit.RenderProcessGoneDetail detail) {
            if (view == web) {
                closeWeb();
                show();
            }
            return true;
        }
    }

    private static String type(String path) {
        if (path.endsWith(".html")) return "text/html";
        if (path.endsWith(".js")) return "text/javascript";
        if (path.endsWith(".css")) return "text/css";
        return "image/svg+xml";
    }

    /** What the page may ask for. */
    private final class Bridge {
        private final WebView page;

        Bridge(WebView page) {
            this.page = page;
        }

        @JavascriptInterface
        public void request(String id, String method, String path, String body) {
            if (!path.startsWith("/api/") || network.isShutdown()) return;
            network.execute(() -> {
                DeckClient.Reply r = client.request(method, path, body);
                String script = "nativeReply(" + JSONObject.quote(id) + "," + r.status + ","
                        + JSONObject.quote(r.via) + "," + JSONObject.quote(r.type) + ",'"
                        + Base64.encodeToString(r.body, Base64.NO_WRAP) + "')";
                runOnUiThread(() -> {
                    if (page == web) page.evaluateJavascript(script, null);
                });
            });
        }

        @JavascriptInterface
        public void forget() {
            runOnUiThread(() -> ask(new AlertDialog.Builder(MainActivity.this)
                    .setTitle("Unpair from the laptop?")
                    .setMessage("To use the deck again, scan a new code. Your buttons stay on the laptop.")
                    .setPositiveButton("Unpair", (d, w) -> {
                        client.forget();
                        WebStorage.getInstance().deleteAllData();
                        show();
                    })
                    .setNegativeButton("Cancel", null)));
        }
    }
}
