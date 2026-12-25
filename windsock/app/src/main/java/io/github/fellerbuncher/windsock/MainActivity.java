package io.github.fellerbuncher.windsock;

import android.Manifest;
import android.annotation.SuppressLint;
import android.app.Activity;
import android.content.ActivityNotFoundException;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.graphics.Insets;
import android.hardware.GeomagneticField;
import android.hardware.Sensor;
import android.hardware.SensorEvent;
import android.hardware.SensorEventListener;
import android.hardware.SensorManager;
import android.location.Location;
import android.location.LocationListener;
import android.location.LocationManager;
import android.location.altitude.AltitudeConverter;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.view.WindowInsets;
import android.webkit.JavascriptInterface;
import android.webkit.WebResourceRequest;
import android.webkit.WebResourceResponse;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.FrameLayout;
import android.widget.Toast;

import org.json.JSONObject;

import java.io.IOException;
import java.util.List;
import java.util.Locale;

/** Shows the app's page and gives it what a page cannot do by itself: location, other apps and updates. */
public class MainActivity extends Activity implements LocationListener, SensorEventListener {

    static volatile boolean visible;

    private WebView web;
    private LocationManager locations;
    private Location best;
    private SensorManager sensors;
    private float declination, lastHeading = -1;
    private long lastTurn;
    private boolean rough;
    private boolean wantsLocation;

    @SuppressLint("SetJavaScriptEnabled")
    @Override
    protected void onCreate(Bundle saved) {
        super.onCreate(saved);
        locations = getSystemService(LocationManager.class);
        sensors = getSystemService(SensorManager.class);
        Net net = new Net(getApplicationContext());
        web = new WebView(this);
        web.setBackgroundColor(getColor(R.color.background));
        WebSettings s = web.getSettings();
        s.setJavaScriptEnabled(true);
        s.setDomStorageEnabled(true);
        s.setAllowFileAccess(false);
        s.setAllowContentAccess(false);
        web.setWebViewClient(new WebViewClient() {
            @Override
            public WebResourceResponse shouldInterceptRequest(WebView view, WebResourceRequest request) {
                return net.answer(request.getUrl());
            }

            @Override
            public boolean shouldOverrideUrlLoading(WebView view, WebResourceRequest request) {
                return true; // the page never leaves itself; links go through Bridge.open
            }
        });
        web.addJavascriptInterface(new Bridge(), "Native");
        FrameLayout root = new FrameLayout(this);
        root.setBackgroundColor(getColor(R.color.background));
        root.addView(web);
        // Android 15 draws apps behind the system bars; keep the page between them and above the keyboard.
        root.setOnApplyWindowInsetsListener((v, insets) -> {
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
                Insets i = insets.getInsets(WindowInsets.Type.systemBars() | WindowInsets.Type.displayCutout() | WindowInsets.Type.ime());
                v.setPadding(i.left, i.top, i.right, i.bottom);
                return WindowInsets.CONSUMED;
            }
            return v.onApplyWindowInsets(insets);
        });
        setContentView(root);
        web.loadUrl(Net.ORIGIN + "/");
        UpdateJob.schedule(this);
    }

    private void call(String function, Object... args) {
        StringBuilder js = new StringBuilder("window.windsock&&windsock.").append(function).append('(');
        for (int i = 0; i < args.length; i++) {
            js.append(i > 0 ? "," : "").append(args[i] instanceof String ? JSONObject.quote((String) args[i]) : String.valueOf(args[i]));
        }
        runOnUiThread(() -> web.evaluateJavascript(js + ")", null));
    }

    // ---- location

    private boolean allowed(String permission) {
        return checkSelfPermission(permission) == PackageManager.PERMISSION_GRANTED;
    }

    private void locate() {
        wantsLocation = true;
        if (!allowed(Manifest.permission.ACCESS_COARSE_LOCATION)) {
            requestPermissions(new String[] {Manifest.permission.ACCESS_FINE_LOCATION, Manifest.permission.ACCESS_COARSE_LOCATION}, 1);
        } else {
            listen();
        }
    }

    @SuppressLint("MissingPermission") // locate() checked it
    private void listen() {
        locations.removeUpdates(this);
        List<String> providers = locations.getProviders(true);
        boolean any = false;
        for (String p : new String[] {"fused", LocationManager.GPS_PROVIDER, LocationManager.NETWORK_PROVIDER}) {
            if (!providers.contains(p)) {
                continue;
            }
            any = true;
            Location last = locations.getLastKnownLocation(p);
            if (last != null && System.currentTimeMillis() - last.getTime() < 5 * 60_000) {
                onLocationChanged(last);
            }
            locations.requestLocationUpdates(p, 5000, 10, this);
        }
        if (!any) {
            call("onLocationProblem", "Location is off. Turn it on, or tap the map.");
        }
    }

    @Override
    public void onRequestPermissionsResult(int code, String[] permissions, int[] results) {
        if (allowed(Manifest.permission.ACCESS_COARSE_LOCATION)) {
            listen();
        } else {
            wantsLocation = false;
            call("onLocationProblem", "No permission. Allow it in Android's settings, or tap the map.");
        }
    }

    @Override
    public void onLocationChanged(Location l) {
        // Several sources report at once: a rough one does not replace a recent precise one.
        if (best != null && l.getAccuracy() > best.getAccuracy() * 2 && l.getTime() - best.getTime() < 30_000) {
            return;
        }
        best = l;
        declination = new GeomagneticField((float) l.getLatitude(), (float) l.getLongitude(),
                (float) l.getAltitude(), System.currentTimeMillis()).getDeclination();
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.UPSIDE_DOWN_CAKE && l.hasAltitude()) {
            new Thread(() -> { // reads a height model from storage
                Location sea = new Location(l);
                try {
                    new AltitudeConverter().addMslAltitudeToLocation(getApplicationContext(), sea);
                } catch (IOException | RuntimeException e) {
                    // Then without a height.
                }
                report(l, sea.hasMslAltitude() ? sea.getMslAltitudeMeters() : null);
            }).start();
        } else {
            report(l, null); // plain GPS height is off by tens of metres from sea level, so it is left out
        }
    }

    private void report(Location l, Double seaLevel) {
        call("onLocation", l.getLatitude(), l.getLongitude(), l.hasAccuracy() ? l.getAccuracy() : 1000f, seaLevel);
    }

    // ---- compass

    private void startCompass() {
        Sensor sensor = sensors.getDefaultSensor(Sensor.TYPE_ROTATION_VECTOR);
        if (sensor != null) {
            sensors.registerListener(this, sensor, SensorManager.SENSOR_DELAY_UI);
        }
    }

    @Override
    @SuppressWarnings("deprecation")
    public void onSensorChanged(SensorEvent event) {
        long now = System.currentTimeMillis();
        if (now - lastTurn < 120) {
            return;
        }
        float[] r = new float[9];
        SensorManager.getRotationMatrixFromVector(r, event.values);
        float heading = Compass.heading(r, getWindowManager().getDefaultDisplay().getRotation()) + declination;
        heading = (heading % 360 + 360) % 360;
        float change = Math.abs((heading - lastHeading + 540) % 360 - 180);
        if (lastHeading >= 0 && change < 1.5f) {
            return;
        }
        lastTurn = now;
        lastHeading = heading;
        call("onHeading", heading, rough);
    }

    @Override
    public void onAccuracyChanged(Sensor sensor, int accuracy) {
        rough = accuracy <= SensorManager.SENSOR_STATUS_ACCURACY_LOW;
    }

    @Override
    public void onProviderEnabled(String provider) {
        if (wantsLocation && allowed(Manifest.permission.ACCESS_COARSE_LOCATION)) {
            listen();
        }
    }

    @Override
    public void onProviderDisabled(String provider) { }

    @Override
    @SuppressWarnings("deprecation")
    public void onStatusChanged(String provider, int status, Bundle extras) { } // Android 10 and older call it

    // ---- life cycle

    @Override
    protected void onStart() {
        super.onStart();
        visible = true;
        startCompass();
        if (wantsLocation && allowed(Manifest.permission.ACCESS_COARSE_LOCATION)) {
            listen();
        }
        call("onResume");
        checkUpdate(false);
    }

    @Override
    protected void onStop() {
        super.onStop();
        visible = false;
        locations.removeUpdates(this);
        sensors.unregisterListener(this);
        // Nobody is looking now: the best moment to put a downloaded update in place.
        if (!isChangingConfigurations() && Updater.silent(this)) {
            new Thread(() -> {
                try {
                    if (!visible) {
                        Updater.install(getApplicationContext(), false);
                    }
                } catch (IOException | RuntimeException e) {
                    // The next time, or the daily job, tries again.
                }
            }).start();
        }
    }

    private void checkUpdate(boolean asked) {
        new Thread(() -> Updater.check(getApplicationContext(), asked, (state, version) -> {
            if (asked || state.equals("ready")) {
                call("onUpdate", state, version == null ? "" : version);
            }
        })).start();
    }

    @Override
    @SuppressWarnings("deprecation")
    public void onBackPressed() {
        web.evaluateJavascript("!!(window.windsock && windsock.back())", used -> {
            if (!"true".equals(used)) {
                moveTaskToBack(true);
            }
        });
    }

    private final class Bridge {
        @JavascriptInterface
        public String info() {
            return String.format(Locale.ROOT, "{\"version\":\"%s\"}", BuildConfig.VERSION_NAME);
        }

        /** The page has started: tell it about an update that arrived before it was there. */
        @JavascriptInterface
        public void ready() {
            lastHeading = -1; // send the next direction, however small the turn
            MainActivity.this.checkUpdate(false);
        }

        @JavascriptInterface
        public void locate() {
            runOnUiThread(MainActivity.this::locate);
        }

        @JavascriptInterface
        public void open(String url) {
            Uri uri = Uri.parse(url);
            if (!"https".equals(uri.getScheme()) && !"geo".equals(uri.getScheme())) {
                return;
            }
            try {
                startActivity(new Intent(Intent.ACTION_VIEW, uri));
            } catch (ActivityNotFoundException e) {
                runOnUiThread(() -> Toast.makeText(MainActivity.this, "No app can open this.", Toast.LENGTH_LONG).show());
            }
        }

        @JavascriptInterface
        public void share(String text) {
            startActivity(Intent.createChooser(new Intent(Intent.ACTION_SEND).setType("text/plain").putExtra(Intent.EXTRA_TEXT, text), null));
        }

        @JavascriptInterface
        public void checkUpdate() {
            MainActivity.this.checkUpdate(true);
        }

        @JavascriptInterface
        public void installUpdate() {
            new Thread(() -> {
                try {
                    Updater.install(getApplicationContext(), true);
                } catch (IOException | RuntimeException e) {
                    runOnUiThread(() -> Toast.makeText(MainActivity.this, "The update could not be installed: " + e.getMessage(), Toast.LENGTH_LONG).show());
                }
            }).start();
        }
    }
}
