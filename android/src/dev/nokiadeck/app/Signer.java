package dev.nokiadeck.app;

import java.nio.charset.StandardCharsets;
import java.security.GeneralSecurityException;
import java.security.MessageDigest;
import java.security.SecureRandom;
import javax.crypto.Mac;
import javax.crypto.spec.SecretKeySpec;

/** The same signatures as deck/auth.py and deck/phones.py. No Android classes, so it is tested on the laptop. */
final class Signer {
    private static final SecureRandom RANDOM = new SecureRandom();

    private Signer() {}

    static String hex(byte[] bytes) {
        StringBuilder out = new StringBuilder(bytes.length * 2);
        for (byte b : bytes) {
            out.append(Character.forDigit((b >> 4) & 15, 16)).append(Character.forDigit(b & 15, 16));
        }
        return out.toString();
    }

    static byte[] unhex(String text) {
        byte[] out = new byte[text.length() / 2];
        for (int i = 0; i < out.length; i++) {
            out[i] = (byte) Integer.parseInt(text.substring(2 * i, 2 * i + 2), 16);
        }
        return out;
    }

    static String randomHex(int bytes) {
        byte[] out = new byte[bytes];
        RANDOM.nextBytes(out);
        return hex(out);
    }

    /** HMAC-SHA256 over the parts, joined by line breaks. */
    static String mac(byte[] key, String... parts) {
        try {
            Mac mac = Mac.getInstance("HmacSHA256");
            mac.init(new SecretKeySpec(key, "HmacSHA256"));
            return hex(mac.doFinal(String.join("\n", parts).getBytes(StandardCharsets.UTF_8)));
        } catch (GeneralSecurityException e) {
            throw new IllegalStateException(e);
        }
    }

    static String request(byte[] key, String method, String path, String stamp, String nonce, byte[] body) {
        try {
            String digest = hex(MessageDigest.getInstance("SHA-256").digest(body));
            return mac(key, method, path, stamp, nonce, digest);
        } catch (GeneralSecurityException e) {
            throw new IllegalStateException(e);
        }
    }
}
