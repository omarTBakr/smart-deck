package dev.nokiadeck.app;

import com.google.zxing.BinaryBitmap;
import com.google.zxing.PlanarYUVLuminanceSource;
import com.google.zxing.ReaderException;
import com.google.zxing.common.HybridBinarizer;
import com.google.zxing.qrcode.QRCodeReader;

/** Finds a QR code in the brightness plane of a camera picture. */
final class QrDecoder {
    private QrDecoder() {}

    static String decode(byte[] luma, int width, int height) {
        PlanarYUVLuminanceSource source =
                new PlanarYUVLuminanceSource(luma, width, height, 0, 0, width, height, false);
        try {
            return new QRCodeReader().decode(new BinaryBitmap(new HybridBinarizer(source))).getText();
        } catch (ReaderException e) {
            return null;
        }
    }
}
