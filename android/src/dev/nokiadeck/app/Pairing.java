package dev.nokiadeck.app;

import android.net.Uri;
import android.os.Build;
import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.List;
import org.json.JSONException;
import org.json.JSONObject;

/** One pairing code from the laptop, and the exchange that turns it into this phone's key. */
final class Pairing {
    static final class Refused extends Exception {
        Refused(String message) {
            super(message);
        }
    }

    final List<String> hosts = new ArrayList<>();
    private int port;
    private byte[] secret;

    /** Null when the text is not a pairing code. */
    static Pairing parse(String text) {
        if (text == null) return null;
        Uri uri = Uri.parse(text);
        if (!"nokiadeck".equals(uri.getScheme()) || !"pair".equals(uri.getHost()) || uri.isOpaque()) return null;
        try {
            Pairing out = new Pairing();
            String secret = String.valueOf(uri.getQueryParameter("s"));
            if (!"1".equals(uri.getQueryParameter("v")) || !secret.matches("[0-9a-f]{32}")) return null;
            out.secret = Signer.unhex(secret);
            out.port = Integer.parseInt(String.valueOf(uri.getQueryParameter("p")));
            if (out.port < 1 || out.port > 65535) return null;
            for (String host : String.valueOf(uri.getQueryParameter("h")).split(",")) {
                if (host.matches("\\d{1,3}(\\.\\d{1,3}){3}") && out.hosts.size() < 8) out.hosts.add(host);
            }
            return out;
        } catch (NumberFormatException e) {
            return null;
        }
    }

    /** Runs off the main thread. Saves the key and returns the laptop's name. */
    String finish(DeckClient client) throws Refused {
        String nonce = Signer.randomHex(16);
        String name = (Build.MANUFACTURER + " " + Build.MODEL).replaceAll("[\\x00-\\x1f\\x7f]", "").trim();
        if (Build.MODEL.toLowerCase().startsWith(Build.MANUFACTURER.toLowerCase())) name = Build.MODEL;
        List<String> lan = new ArrayList<>();
        for (String host : hosts) lan.add("http://" + host + ":" + port);
        List<String> bases = new ArrayList<>(lan);
        bases.add(0, DeckClient.USB + port);
        try {
            byte[] body = new JSONObject()
                    .put("code", Signer.mac(secret, "id").substring(0, 16))
                    .put("nonce", nonce).put("name", name)
                    .put("proof", Signer.mac(secret, "pair", nonce, name))
                    .toString().getBytes(StandardCharsets.UTF_8);
            String problem = "The laptop was not reachable. Is this phone on its hotspot or the same Wi-Fi?";
            for (String base : bases) {
                DeckClient.Reply reply;
                JSONObject got;
                try {
                    reply = client.send(base + "/api/pair", "POST", body);
                    got = reply.json();
                } catch (IOException | JSONException e) {
                    continue;
                }
                if (reply.status != 200) {
                    problem = got.optString("error", "The laptop refused");
                    continue;
                }
                String id = got.getString("id");
                String theirs = got.getString("nonce");
                // Only the laptop that made the code can answer this.
                if (!Signer.mac(secret, "paired", nonce, theirs, id).equals(got.getString("proof"))) continue;
                String laptop = got.optString("laptop", "laptop");
                client.save(id, Signer.mac(secret, "key", nonce, theirs), laptop, port, lan);
                return laptop;
            }
            throw new Refused(problem);
        } catch (JSONException e) {
            throw new Refused("The laptop sent an unexpected answer");
        }
    }
}
