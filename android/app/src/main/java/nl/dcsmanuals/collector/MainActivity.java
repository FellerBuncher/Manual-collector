package nl.dcsmanuals.collector;

import android.Manifest;
import android.annotation.SuppressLint;
import android.app.Activity;
import android.app.PendingIntent;
import android.content.ActivityNotFoundException;
import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.content.IntentFilter;
import android.content.pm.PackageInstaller;
import android.content.pm.PackageManager;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.os.Environment;
import android.provider.Settings;
import android.view.WindowManager;
import android.webkit.JavascriptInterface;
import android.webkit.WebResourceRequest;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.Toast;

import com.chaquo.python.Python;
import com.chaquo.python.android.AndroidPlatform;

import java.io.File;
import java.io.FileInputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;

/** Shows the collector's local page; the Python engine does the work. */
public class MainActivity extends Activity {

    private static final String INSTALL_STATUS = "nl.dcsmanuals.collector.INSTALL_STATUS";

    private WebView web;
    private boolean hadStorage;

    @SuppressLint("SetJavaScriptEnabled")
    @Override
    protected void onCreate(Bundle saved) {
        super.onCreate(saved);
        // Android pauses apps when the screen goes off, which would break long downloads.
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);

        web = new WebView(this);
        hadStorage = storageAllowed();
        web.setBackgroundColor(0xFF14181D);
        web.getSettings().setJavaScriptEnabled(true);
        web.setWebViewClient(new WebViewClient() {
            @Override
            public boolean shouldOverrideUrlLoading(WebView view, WebResourceRequest request) {
                return !"127.0.0.1".equals(request.getUrl().getHost()); // only our own page
            }
        });
        web.addJavascriptInterface(new Bridge(), "Android");
        setContentView(web);

        IntentFilter filter = new IntentFilter(INSTALL_STATUS);
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
            registerReceiver(installStatus, filter, Context.RECEIVER_NOT_EXPORTED);
        } else {
            registerReceiver(installStatus, filter);
        }

        new Thread(() -> {
            if (!Python.isStarted()) {
                Python.start(new AndroidPlatform(getApplicationContext()));
            }
            String url = Python.getInstance().getModule("manual_collector.webapp").callAttr(
                    "start_android", getFilesDir().getPath(), getCacheDir().getPath(),
                    Environment.getExternalStorageDirectory().getPath(), sdCards(),
                    storageAllowed()).toString();
            runOnUiThread(() -> web.loadUrl(url));
        }).start();
    }

    /** Roots of the SD cards, one per line. Before Android 11 apps cannot write to them freely. */
    private String sdCards() {
        StringBuilder roots = new StringBuilder();
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
            for (File dir : getExternalFilesDirs(null)) {
                int end = dir == null ? -1 : dir.getPath().indexOf("/Android/");
                if (end > 0 && Environment.isExternalStorageRemovable(dir)
                        && Environment.MEDIA_MOUNTED.equals(Environment.getExternalStorageState(dir))) {
                    roots.append(dir.getPath(), 0, end).append('\n');
                }
            }
        }
        return roots.toString();
    }

    @Override
    protected void onDestroy() {
        unregisterReceiver(installStatus);
        super.onDestroy();
    }

    /** Android reports here: first to have the user confirm, later only when it failed. */
    private final BroadcastReceiver installStatus = new BroadcastReceiver() {
        @Override
        @SuppressWarnings("deprecation")
        @SuppressLint("UnsafeIntentLaunch") // the PendingIntent is private to this app and the system
        public void onReceive(Context context, Intent intent) {
            int status = intent.getIntExtra(
                    PackageInstaller.EXTRA_STATUS, PackageInstaller.STATUS_FAILURE);
            if (status == PackageInstaller.STATUS_PENDING_USER_ACTION) {
                Intent confirm = intent.getParcelableExtra(Intent.EXTRA_INTENT);
                if (confirm != null) {
                    startActivity(confirm);
                }
            } else if (status == PackageInstaller.STATUS_FAILURE_CONFLICT
                    || status == PackageInstaller.STATUS_FAILURE_INCOMPATIBLE) {
                toast("This update has a different signature. Uninstall the app, then install the new "
                        + "version. Your library stays.");
            } else if (status != PackageInstaller.STATUS_SUCCESS) {
                toast("The update was not installed.");
            }
        }
    };

    private void toast(String text) {
        runOnUiThread(() -> Toast.makeText(this, text, Toast.LENGTH_LONG).show());
    }

    private void installApk(File apk) throws IOException {
        PackageInstaller installer = getPackageManager().getPackageInstaller();
        PackageInstaller.SessionParams params = new PackageInstaller.SessionParams(
                PackageInstaller.SessionParams.MODE_FULL_INSTALL);
        params.setAppPackageName(getPackageName());
        int id = installer.createSession(params);
        try (PackageInstaller.Session session = installer.openSession(id)) {
            try (InputStream in = new FileInputStream(apk);
                    OutputStream out = session.openWrite("update", 0, apk.length())) {
                byte[] buffer = new byte[1 << 16];
                int n;
                while ((n = in.read(buffer)) > 0) {
                    out.write(buffer, 0, n);
                }
                session.fsync(out);
            }
            int mutable = Build.VERSION.SDK_INT >= Build.VERSION_CODES.S
                    ? PendingIntent.FLAG_MUTABLE : 0; // Android adds the status to it
            session.commit(PendingIntent.getBroadcast(this, id,
                    new Intent(INSTALL_STATUS).setPackage(getPackageName()),
                    PendingIntent.FLAG_UPDATE_CURRENT | mutable).getIntentSender());
        }
    }

    @Override
    public void onBackPressed() {
        // The page closes its reader or dialog first; otherwise leave, keeping downloads running.
        web.evaluateJavascript("!!(window.goBack && goBack())", used -> {
            if (!"true".equals(used)) {
                moveTaskToBack(true);
            }
        });
    }

    @Override
    protected void onResume() {
        super.onResume();
        if (storageAllowed() != hadStorage) {
            hadStorage = !hadStorage;
            web.evaluateJavascript("window.storageChanged && storageChanged()", null);
        }
    }

    private boolean storageAllowed() {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
            return Environment.isExternalStorageManager();
        }
        return checkSelfPermission(Manifest.permission.WRITE_EXTERNAL_STORAGE)
                == PackageManager.PERMISSION_GRANTED;
    }

    private class Bridge {
        @JavascriptInterface
        public void install(String path) {
            try {
                installApk(new File(path));
            } catch (IOException | RuntimeException e) {
                toast("The update could not be installed: " + e.getMessage());
            }
        }

        @JavascriptInterface
        public boolean hasStorage() {
            return storageAllowed();
        }

        @JavascriptInterface
        public void requestStorage() {
            if (Build.VERSION.SDK_INT < Build.VERSION_CODES.R) {
                runOnUiThread(() -> requestPermissions(
                        new String[] {Manifest.permission.WRITE_EXTERNAL_STORAGE}, 1));
                return;
            }
            try {
                startActivity(new Intent(Settings.ACTION_MANAGE_APP_ALL_FILES_ACCESS_PERMISSION,
                        Uri.parse("package:" + getPackageName())));
            } catch (ActivityNotFoundException e) {
                startActivity(new Intent(Settings.ACTION_MANAGE_ALL_FILES_ACCESS_PERMISSION));
            }
        }
    }
}
