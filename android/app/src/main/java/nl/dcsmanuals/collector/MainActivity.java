package nl.dcsmanuals.collector;

import android.Manifest;
import android.annotation.SuppressLint;
import android.app.Activity;
import android.content.ActivityNotFoundException;
import android.content.Intent;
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

import com.chaquo.python.Python;
import com.chaquo.python.android.AndroidPlatform;

/** Shows the collector's local page; the Python engine does the work. */
public class MainActivity extends Activity {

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

        new Thread(() -> {
            if (!Python.isStarted()) {
                Python.start(new AndroidPlatform(getApplicationContext()));
            }
            String url = Python.getInstance().getModule("manual_collector.webapp").callAttr(
                    "start_android", getFilesDir().getPath(), getCacheDir().getPath(),
                    Environment.getExternalStorageDirectory().getPath()).toString();
            runOnUiThread(() -> web.loadUrl(url));
        }).start();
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
