package io.github.fellerbuncher.windsock;

import android.app.PendingIntent;
import android.content.Context;
import android.content.Intent;
import android.content.pm.PackageInfo;
import android.content.pm.PackageInstaller;
import android.content.pm.PackageManager;
import android.os.Build;

import org.json.JSONArray;
import org.json.JSONObject;

import java.io.File;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;

/**
 * Updates the app from its GitHub releases. Android only accepts an update that is signed with the same key.
 * The first update asks the user; after that this app is its own installer, and Android 12+ needs no question.
 */
final class Updater {

    interface Listener {
        void onState(String state, String version);
    }

    private static final long PAUSE = 6 * 3600_000L;

    private Updater() { }

    static File file(Context context) {
        return new File(context.getFilesDir(), "update.apk");
    }

    /** The version of a downloaded update that is newer than this app, or null. */
    static String ready(Context context) {
        File apk = file(context);
        if (!apk.exists()) {
            return null;
        }
        PackageInfo info = context.getPackageManager().getPackageArchiveInfo(apk.getPath(), 0);
        if (info != null && info.packageName.equals(context.getPackageName())
                && code(info) > BuildConfig.VERSION_CODE) {
            return info.versionName;
        }
        apk.delete();
        return null;
    }

    @SuppressWarnings("deprecation")
    private static long code(PackageInfo info) {
        return Build.VERSION.SDK_INT >= 28 ? info.getLongVersionCode() : info.versionCode;
    }

    /** Looks for a new release and downloads it. Not for the main thread. */
    static synchronized void check(Context context, boolean asked, Listener listener) {
        var memory = context.getSharedPreferences("update", Context.MODE_PRIVATE);
        long now = System.currentTimeMillis(), last = memory.getLong("checked", 0);
        String waiting = ready(context);
        if (!asked && last <= now && now - last < PAUSE) {
            if (waiting != null) {
                listener.onState("ready", waiting);
            }
            return;
        }
        try {
            JSONObject release = new JSONObject(new String(
                    Net.read(connect("https://api.github.com/repos/" + BuildConfig.REPO + "/releases/latest").getInputStream()),
                    StandardCharsets.UTF_8));
            memory.edit().putLong("checked", now).apply();
            String version = release.getString("tag_name").replaceFirst("^v", "");
            if (!newer(version, BuildConfig.VERSION_NAME)) {
                listener.onState("none", version);
                return;
            }
            if (!version.equals(waiting)) {
                JSONObject asset = apk(release.getJSONArray("assets"));
                if (asset == null) { // the release is still being filled
                    listener.onState("none", version);
                    return;
                }
                listener.onState("downloading", version);
                download(context, asset);
            }
            String done = ready(context);
            listener.onState(done == null ? "failed" : "ready", done);
        } catch (Exception e) {
            if (waiting != null) {
                listener.onState("ready", waiting);
            } else {
                listener.onState("failed", null);
            }
        }
    }

    private static HttpURLConnection connect(String address) throws IOException {
        HttpURLConnection c = (HttpURLConnection) new URL(address).openConnection();
        c.setConnectTimeout(15_000);
        c.setReadTimeout(30_000);
        c.setRequestProperty("User-Agent", Net.AGENT);
        if (c.getResponseCode() != 200) {
            throw new IOException("GitHub answered " + c.getResponseCode());
        }
        return c;
    }

    private static JSONObject apk(JSONArray assets) throws Exception {
        for (int i = 0; i < assets.length(); i++) {
            if (assets.getJSONObject(i).getString("name").endsWith(".apk")) {
                return assets.getJSONObject(i);
            }
        }
        return null;
    }

    private static void download(Context context, JSONObject asset) throws Exception {
        File part = new File(context.getFilesDir(), "update.part");
        MessageDigest digest = MessageDigest.getInstance("SHA-256");
        try (InputStream in = connect(asset.getString("browser_download_url")).getInputStream();
                OutputStream out = new FileOutputStream(part)) {
            copy(in, out, digest);
        }
        String expected = asset.optString("digest", "");
        if (part.length() != asset.getLong("size")
                || expected.startsWith("sha256:") && !expected.equals("sha256:" + Net.hex(digest.digest()))
                || !part.renameTo(file(context))) {
            part.delete();
            throw new IOException("The download is incomplete");
        }
    }

    private static void copy(InputStream in, OutputStream out, MessageDigest digest) throws IOException {
        byte[] buffer = new byte[1 << 16];
        int n;
        while ((n = in.read(buffer)) > 0) {
            out.write(buffer, 0, n);
            if (digest != null) {
                digest.update(buffer, 0, n);
            }
        }
    }

    static boolean newer(String a, String b) {
        String[] x = a.split("\\."), y = b.split("\\.");
        for (int i = 0; i < Math.max(x.length, y.length); i++) {
            int p = i < x.length ? number(x[i]) : 0, q = i < y.length ? number(y[i]) : 0;
            if (p != q) {
                return p > q;
            }
        }
        return false;
    }

    private static int number(String s) {
        try {
            return Integer.parseInt(s);
        } catch (NumberFormatException e) {
            return 0;
        }
    }

    /** True when Android will install without asking: this app installed its current version itself. */
    static boolean silent(Context context) {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.S) {
            return false;
        }
        try {
            return context.getPackageName().equals(context.getPackageManager()
                    .getInstallSourceInfo(context.getPackageName()).getInstallingPackageName());
        } catch (PackageManager.NameNotFoundException e) {
            return false;
        }
    }

    /** Installs the downloaded update; the outcome goes to InstallReceiver. */
    static synchronized void install(Context context, boolean asked) throws IOException {
        if (ready(context) == null) {
            return;
        }
        File apk = file(context);
        PackageInstaller installer = context.getPackageManager().getPackageInstaller();
        for (PackageInstaller.SessionInfo old : installer.getMySessions()) {
            installer.abandonSession(old.getSessionId());
        }
        PackageInstaller.SessionParams params = new PackageInstaller.SessionParams(
                PackageInstaller.SessionParams.MODE_FULL_INSTALL);
        params.setAppPackageName(context.getPackageName());
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) {
            params.setRequireUserAction(PackageInstaller.SessionParams.USER_ACTION_NOT_REQUIRED);
        }
        int id = installer.createSession(params);
        try (PackageInstaller.Session session = installer.openSession(id)) {
            try (InputStream in = new FileInputStream(apk);
                    OutputStream out = session.openWrite("update", 0, apk.length())) {
                copy(in, out, null);
                session.fsync(out);
            }
            int mutable = Build.VERSION.SDK_INT >= Build.VERSION_CODES.S ? PendingIntent.FLAG_MUTABLE : 0; // Android adds the status
            session.commit(PendingIntent.getBroadcast(context, id,
                    new Intent(context, InstallReceiver.class).putExtra("asked", asked),
                    PendingIntent.FLAG_UPDATE_CURRENT | mutable).getIntentSender());
        }
    }
}
