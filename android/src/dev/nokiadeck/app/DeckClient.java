package dev.nokiadeck.app;

import android.content.Context;
import android.content.SharedPreferences;
import android.net.ConnectivityManager;
import android.net.Network;
import android.net.NetworkCapabilities;
import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.List;
import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

/** Talks to the laptop: through the USB tunnel when there is one, otherwise over Wi-Fi. */
final class DeckClient {
    static final String USB = "http://127.0.0.1:";
    private static final int MAX_REPLY = 4_000_000;

    static final class Reply {
        int status;
        String via = "";
        String type = "application/json";
        byte[] body = new byte[0];

        JSONObject json() throws JSONException {
            return new JSONObject(new String(body, StandardCharsets.UTF_8));
        }
    }

    private final Context context;
    private final SharedPreferences saved;
    private volatile long offset; // laptop clock minus this phone's clock

    DeckClient(Context context) {
        this.context = context.getApplicationContext();
        this.saved = this.context.getSharedPreferences("laptop", Context.MODE_PRIVATE);
    }

    boolean paired() {
        return saved.contains("key");
    }

    void save(String id, String key, String laptop, int port, List<String> addresses) {
        saved.edit().clear().putString("id", id).putString("key", key).putString("laptop", laptop)
                .putInt("port", port).putString("bases", new JSONArray(addresses).toString()).commit();
    }

    void forget() {
        saved.edit().clear().commit();
    }

    private List<String> bases() {
        List<String> out = new ArrayList<>();
        out.add(USB + saved.getInt("port", 8770));
        try {
            JSONArray lan = new JSONArray(saved.getString("bases", "[]"));
            for (int i = 0; i < lan.length(); i++) out.add(lan.getString(i));
        } catch (JSONException ignored) {
            // no Wi-Fi addresses known
        }
        return out;
    }

    Reply request(String method, String path, String text) {
        String id = saved.getString("id", null);
        String key = saved.getString("key", null);
        byte[] body = text.getBytes(StandardCharsets.UTF_8);
        if (id == null || key == null) return new Reply();
        for (String base : bases()) {
            try {
                Reply reply = signed(base, id, key, method, path, body);
                reply.via = base.startsWith(USB) ? "usb" : "wifi";
                if (reply.status == 200 && path.equals("/api/state")) learn(reply);
                return reply;
            } catch (IOException ignored) {
                // try the next address
            }
        }
        return new Reply();
    }

    private Reply signed(String base, String id, String key, String method, String path, byte[] body)
            throws IOException {
        Reply reply = null;
        for (int attempt = 0; attempt < 2; attempt++) {
            String stamp = Long.toString(System.currentTimeMillis() + offset);
            String nonce = Signer.randomHex(12);
            reply = send(base + path, method, body,
                    "X-Deck-Client", id, "X-Deck-Time", stamp, "X-Deck-Nonce", nonce,
                    "X-Deck-Sig", Signer.request(Signer.unhex(key), method, path, stamp, nonce, body));
            if (reply.status != 401) break;
            try {
                JSONObject info = reply.json();
                String problem = info.optString("error");
                if (problem.equals("clock")) offset = info.getLong("now") - System.currentTimeMillis();
                else if (!problem.equals("replay")) break;
            } catch (JSONException e) {
                break;
            }
        }
        return reply;
    }

    private void learn(Reply reply) {
        try {
            JSONArray lan = reply.json().getJSONArray("addresses");
            if (lan.length() > 0 && !lan.toString().equals(saved.getString("bases", ""))) {
                saved.edit().putString("bases", lan.toString()).apply();
            }
        } catch (JSONException ignored) {
            // keep the addresses we have
        }
    }

    Reply send(String url, String method, byte[] body, String... headers) throws IOException {
        HttpURLConnection c = (HttpURLConnection) open(new URL(url));
        try {
            c.setConnectTimeout(1500);
            c.setReadTimeout(6000);
            c.setInstanceFollowRedirects(false);
            c.setUseCaches(false);
            c.setRequestMethod(method);
            for (int i = 0; i < headers.length; i += 2) c.setRequestProperty(headers[i], headers[i + 1]);
            if (body.length > 0) {
                c.setDoOutput(true);
                c.setFixedLengthStreamingMode(body.length);
                c.setRequestProperty("Content-Type", "application/json");
                try (OutputStream out = c.getOutputStream()) {
                    out.write(body);
                }
            }
            Reply reply = new Reply();
            reply.status = c.getResponseCode();
            if (c.getContentType() != null) reply.type = c.getContentType();
            InputStream in = reply.status < 400 ? c.getInputStream() : c.getErrorStream();
            if (in != null) {
                try (InputStream stream = in) {
                    reply.body = readAll(stream);
                }
            }
            return reply;
        } catch (RuntimeException e) { // e.g. a malformed address
            throw new IOException(e);
        }
    }

    /**
     * Android sends traffic over mobile data when the Wi-Fi has no internet, which is common on a
     * laptop hotspot, so Wi-Fi is asked for by name.
     */
    private java.net.URLConnection open(URL url) throws IOException {
        if (!url.getHost().equals("127.0.0.1")) {
            ConnectivityManager manager = context.getSystemService(ConnectivityManager.class);
            for (Network network : manager.getAllNetworks()) {
                NetworkCapabilities can = manager.getNetworkCapabilities(network);
                if (can != null && can.hasTransport(NetworkCapabilities.TRANSPORT_WIFI)
                        && !can.hasTransport(NetworkCapabilities.TRANSPORT_VPN)) {
                    return network.openConnection(url);
                }
            }
        }
        return url.openConnection();
    }

    private static byte[] readAll(InputStream in) throws IOException {
        ByteArrayOutputStream out = new ByteArrayOutputStream();
        byte[] buffer = new byte[16384];
        for (int n; (n = in.read(buffer)) > 0; ) {
            out.write(buffer, 0, n);
            if (out.size() > MAX_REPLY) throw new IOException("reply too large");
        }
        return out.toByteArray();
    }
}
