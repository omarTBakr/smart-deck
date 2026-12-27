package dev.nokiadeck.app;

import java.awt.image.BufferedImage;
import java.io.File;
import java.nio.charset.StandardCharsets;
import javax.imageio.ImageIO;

/** Run by tests/test_android.py: "sign key method path stamp nonce body", "mac key part..." or "qr file". */
public final class Check {
    public static void main(String[] a) throws Exception {
        switch (a[0]) {
            case "sign":
                System.out.println(Signer.request(Signer.unhex(a[1]), a[2], a[3], a[4], a[5],
                        a[6].getBytes(StandardCharsets.UTF_8)));
                break;
            case "mac":
                System.out.println(Signer.mac(Signer.unhex(a[1]), java.util.Arrays.copyOfRange(a, 2, a.length)));
                break;
            default:
                BufferedImage image = ImageIO.read(new File(a[1]));
                int w = image.getWidth(), h = image.getHeight();
                byte[] luma = new byte[w * h];
                for (int y = 0; y < h; y++) {
                    for (int x = 0; x < w; x++) luma[y * w + x] = (byte) (image.getRGB(x, y) >> 8);
                }
                System.out.println(QrDecoder.decode(luma, w, h));
        }
    }
}
