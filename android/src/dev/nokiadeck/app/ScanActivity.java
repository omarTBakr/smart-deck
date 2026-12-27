package dev.nokiadeck.app;

import android.Manifest;
import android.app.Activity;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.hardware.Camera;
import android.os.Bundle;
import android.view.Gravity;
import android.view.SurfaceHolder;
import android.view.SurfaceView;
import android.view.WindowManager;
import android.widget.FrameLayout;
import android.widget.TextView;
import java.io.IOException;
import java.util.List;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

/** Shows the camera until it sees a pairing code. Pictures never leave this class. */
@SuppressWarnings("deprecation") // the old camera API is far smaller and still works everywhere
public final class ScanActivity extends Activity implements SurfaceHolder.Callback, Camera.PreviewCallback {
    private final ExecutorService worker = Executors.newSingleThreadExecutor();
    private SurfaceView preview;
    private FrameLayout frame;
    private TextView hint;
    private Camera camera;
    private boolean surfaceReady;

    @Override
    protected void onCreate(Bundle state) {
        super.onCreate(state);
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
        frame = new FrameLayout(this);
        preview = new SurfaceView(this);
        preview.getHolder().addCallback(this);
        frame.addView(preview, new FrameLayout.LayoutParams(-1, -1, Gravity.CENTER));
        hint = new TextView(this);
        hint.setText("Point the camera at the pairing code on your laptop");
        hint.setTextSize(16);
        hint.setGravity(Gravity.CENTER);
        hint.setBackgroundColor(0xCC0E1116);
        int pad = (int) (24 * getResources().getDisplayMetrics().density);
        hint.setPadding(pad, pad, pad, 2 * pad);
        frame.addView(hint, new FrameLayout.LayoutParams(-1, -2, Gravity.BOTTOM));
        setContentView(frame);
        if (!allowed()) requestPermissions(new String[] {Manifest.permission.CAMERA}, 1);
    }

    private boolean allowed() {
        return checkSelfPermission(Manifest.permission.CAMERA) == PackageManager.PERMISSION_GRANTED;
    }

    @Override
    public void onRequestPermissionsResult(int code, String[] names, int[] results) {
        if (allowed()) start();
        else hint.setText("Without the camera, open the laptop's code with another QR scanner app, "
                + "or allow the camera in Android's app settings.");
    }

    @Override
    protected void onResume() {
        super.onResume();
        start();
    }

    @Override
    protected void onPause() {
        stop();
        super.onPause();
    }

    @Override
    protected void onDestroy() {
        worker.shutdownNow();
        super.onDestroy();
    }

    @Override
    public void surfaceCreated(SurfaceHolder holder) {
        surfaceReady = true;
        start();
    }

    @Override
    public void surfaceChanged(SurfaceHolder holder, int format, int width, int height) {}

    @Override
    public void surfaceDestroyed(SurfaceHolder holder) {
        surfaceReady = false;
        stop();
    }

    private void start() {
        if (camera != null || !surfaceReady || !allowed()) return;
        try {
            int id = 0;
            Camera.CameraInfo info = new Camera.CameraInfo();
            for (int i = 0; i < Camera.getNumberOfCameras(); i++) {
                Camera.getCameraInfo(i, info);
                id = i;
                if (info.facing == Camera.CameraInfo.CAMERA_FACING_BACK) break;
            }
            camera = Camera.open(id);
            Camera.Parameters p = camera.getParameters();
            Camera.Size best = null;
            for (Camera.Size s : p.getSupportedPreviewSizes()) {
                if (s.width <= 1280 && (best == null || s.width * s.height > best.width * best.height)) best = s;
            }
            if (best != null) p.setPreviewSize(best.width, best.height);
            List<String> focus = p.getSupportedFocusModes();
            if (focus.contains(Camera.Parameters.FOCUS_MODE_CONTINUOUS_PICTURE)) {
                p.setFocusMode(Camera.Parameters.FOCUS_MODE_CONTINUOUS_PICTURE);
            }
            camera.setParameters(p);
            boolean front = info.facing == Camera.CameraInfo.CAMERA_FACING_FRONT;
            camera.setDisplayOrientation(front ? (360 - info.orientation) % 360 : info.orientation);
            Camera.Size size = p.getPreviewSize(); // landscape; the screen is portrait
            int width = frame.getWidth();
            preview.setLayoutParams(new FrameLayout.LayoutParams(
                    width, width * size.width / size.height, Gravity.CENTER));
            camera.setPreviewDisplay(preview.getHolder());
            camera.setOneShotPreviewCallback(this);
            camera.startPreview();
        } catch (IOException | RuntimeException e) {
            stop();
            hint.setText("The camera could not be opened. Close other camera apps and try again.");
        }
    }

    private void stop() {
        if (camera == null) return;
        camera.setOneShotPreviewCallback(null);
        camera.stopPreview();
        camera.release();
        camera = null;
    }

    @Override
    public void onPreviewFrame(byte[] data, Camera from) {
        Camera.Size size = from.getParameters().getPreviewSize();
        worker.execute(() -> {
            String text = QrDecoder.decode(data, size.width, size.height);
            runOnUiThread(() -> seen(text));
        });
    }

    private void seen(String text) {
        if (camera == null || isFinishing()) return;
        if (Pairing.parse(text) != null) {
            setResult(RESULT_OK, new Intent().putExtra("code", text));
            finish();
            return;
        }
        if (text != null) hint.setText("That is a different QR code. Scan the one marked 2 on your laptop.");
        camera.setOneShotPreviewCallback(this);
    }
}
