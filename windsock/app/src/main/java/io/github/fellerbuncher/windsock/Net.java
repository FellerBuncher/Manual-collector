package io.github.fellerbuncher.windsock;

import android.content.Context;
import android.net.Uri;
import android.webkit.WebResourceResponse;

import java.io.ByteArrayInputStream;
import java.io.ByteArrayOutputStream;
import java.io.File;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.util.HashMap;
import java.util.Map;
import java.util.Set;

/** Serves the page from the app, and fetches from the few services it uses, with a copy for places without reception. */
final class Net {

    static final String ORIGIN = "https://appassets.androidplatform.net";
    static final String AGENT = "Windsock/" + BuildConfig.VERSION_NAME + " (Android; +https://github.com/" + BuildConfig.REPO + ")";
    private static final int LIMIT = 40 << 20;
    private static final long KEEP = 30L * 86400_000, MAX_CACHE = 120L << 20;
    private static final Set<String> HOSTS = Set.of("tile.openstreetmap.org", "nominatim.openstreetmap.org",
            "overpass-api.de", "overpass.private.coffee", "api.open-meteo.com", "services.swpc.noaa.gov",
            "services6.arcgis.com", "www.luchtvaartindetoekomst.nl", "www.nieuwsienw.nl");

    private final Context context;
    private final File cache;

    Net(Context context) {
        this.context = context;
        cache = new File(context.getCacheDir(), "net");
        cache.mkdirs();
        new Thread(this::tidy).start();
    }

    /** Called by the WebView for every request, on its own threads. Nothing else reaches the internet. */
    WebResourceResponse answer(Uri uri) {
        if (!ORIGIN.equals(uri.getScheme() + "://" + uri.getHost())) {
            return reply(403, "text/plain", new byte[0], 0);
        }
        String path = uri.getPath() == null ? "/" : uri.getPath();
        if (path.equals("/net")) {
            return service(uri.getQueryParameter("u"), uri.getQueryParameter("ttl"));
        }
        try {
            InputStream in = context.getAssets().open(path.equals("/") ? "index.html" : path.substring(1));
            String type = path.endsWith(".js") ? "text/javascript" : path.endsWith(".css") ? "text/css"
                    : path.endsWith(".png") ? "image/png" : "text/html";
            return new WebResourceResponse(type, "utf-8", in);
        } catch (IOException e) {
            return reply(404, "text/plain", new byte[0], 0);
        }
    }

    private WebResourceResponse service(String address, String ttl) {
        try {
            URL url = new URL(address);
            if (!allowed(url)) {
                return reply(403, "text/plain", new byte[0], 0);
            }
            String type = url.getHost().startsWith("tile.") ? "image/png" : "text/plain";
            File file = new File(cache, hash(address));
            long age = System.currentTimeMillis() - file.lastModified();
            if (file.exists() && age >= 0 && age < Long.parseLong(ttl) * 1000) {
                return reply(200, type, read(new FileInputStream(file)), 0);
            }
            int status = 599; // no connection
            try {
                HttpURLConnection c = open(url);
                try {
                    status = c.getResponseCode();
                    if (status == 200) {
                        byte[] body = read(c.getInputStream());
                        // Overpass reports a time-out inside a normal answer; such an answer is not worth keeping.
                        if (!broken(body)) {
                            save(file, body);
                        }
                        return reply(200, type, body, 0);
                    }
                } finally {
                    c.disconnect();
                }
            } catch (IOException e) {
                status = 599;
            }
            if (file.exists()) {
                return reply(200, type, read(new FileInputStream(file)), file.lastModified());
            }
            return reply(status >= 400 ? status : 502, "text/plain", new byte[0], 0);
        } catch (Exception e) {
            return reply(500, "text/plain", new byte[0], 0);
        }
    }

    private static boolean allowed(URL url) {
        return "https".equals(url.getProtocol()) && HOSTS.contains(url.getHost()) && url.getUserInfo() == null
                && (url.getPort() == -1 || url.getPort() == 443);
    }

    /** Follows redirects itself, so that they cannot leave the list of services either. */
    private static HttpURLConnection open(URL url) throws IOException {
        for (int hop = 0; hop < 5; hop++) {
            HttpURLConnection c = (HttpURLConnection) url.openConnection();
            c.setInstanceFollowRedirects(false);
            c.setConnectTimeout(12_000);
            c.setReadTimeout(40_000);
            c.setRequestProperty("User-Agent", AGENT);
            int status = c.getResponseCode();
            if (status < 300 || status > 399 || status == 304) {
                return c;
            }
            url = new URL(url, c.getHeaderField("Location"));
            c.disconnect();
            if (!allowed(url)) {
                throw new IOException("Redirected to another site");
            }
        }
        throw new IOException("Too many redirects");
    }

    private static boolean broken(byte[] body) {
        return body.length < 5000 && new String(body, StandardCharsets.UTF_8).contains("\"remark\"");
    }

    private static void save(File file, byte[] body) throws IOException {
        File part = File.createTempFile("part", null, file.getParentFile());
        try (FileOutputStream out = new FileOutputStream(part)) {
            out.write(body);
        }
        if (!part.renameTo(file)) {
            part.delete();
        }
    }

    static byte[] read(InputStream stream) throws IOException {
        try (InputStream in = stream; ByteArrayOutputStream out = new ByteArrayOutputStream()) {
            byte[] buffer = new byte[1 << 16];
            int n;
            while ((n = in.read(buffer)) > 0) {
                out.write(buffer, 0, n);
                if (out.size() > LIMIT) {
                    throw new IOException("The answer is too large");
                }
            }
            return out.toByteArray();
        }
    }

    private static String hash(String text) throws Exception {
        return hex(MessageDigest.getInstance("SHA-256").digest(text.getBytes(StandardCharsets.UTF_8)));
    }

    static String hex(byte[] bytes) {
        StringBuilder s = new StringBuilder();
        for (byte b : bytes) {
            s.append(String.format("%02x", b));
        }
        return s.toString();
    }

    private static WebResourceResponse reply(int status, String type, byte[] body, long savedAt) {
        Map<String, String> headers = new HashMap<>();
        headers.put("Cache-Control", "no-store"); // this class keeps the copies
        if (savedAt > 0) {
            headers.put("X-Saved-At", String.valueOf(savedAt));
        }
        return new WebResourceResponse(type, "utf-8", status, status == 200 ? "OK" : "Failed", headers, new ByteArrayInputStream(body));
    }

    private void tidy() {
        File[] files = cache.listFiles();
        if (files == null) {
            return;
        }
        java.util.Arrays.sort(files, (a, b) -> Long.compare(b.lastModified(), a.lastModified()));
        long total = 0;
        for (File f : files) {
            total += f.length();
            if (total > MAX_CACHE || System.currentTimeMillis() - f.lastModified() > KEEP) {
                f.delete();
            }
        }
    }
}
