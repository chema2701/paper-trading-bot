package mx.paper.alertas;

import android.content.Context;
import android.content.pm.PackageInfo;
import android.content.pm.PackageManager;
import android.util.Base64;

import org.json.JSONObject;

import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.net.URLEncoder;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.util.Date;
import java.util.zip.Inflater;

import javax.crypto.Cipher;
import javax.crypto.spec.GCMParameterSpec;

/**
 * Remote, read-only dashboard: the computer writes ONE encrypted document per phone in the owner's Firebase
 * project (Firestore). This class signs in with the custom token received encrypted through FCM, keeps only the
 * Firebase refresh token (Keystore-wrapped), reads the document over HTTPS (Firestore REST + Security Rules) and
 * decrypts it with the device key from pairing. No server credential lives in the app.
 */
public final class Remote {
    public static final int NOT_CONFIGURED = 0, LIVE = 1, DELAYED = 2, PC_OFFLINE = 3, NO_INTERNET = 4, REVOKED = 5, ERROR = 6, WAITING = 7;
    static final long DELAYED_MS = 300_000;     // beyond 5 minutes without a new copy the computer is treated as disconnected

    public static final class Result {
        public JSONObject snap;
        public long updatedAt, generatedAt, fetchedAt, lastPollAt;
        public boolean fromCache;
        public int state = NOT_CONFIGURED;
        public String error;
    }

    private static String idToken;
    private static long idTokenUntil;

    // ---- HTTP -------------------------------------------------------------------------------------------
    private static String cert(Context c) {
        try {
            PackageInfo info = c.getPackageManager().getPackageInfo(c.getPackageName(), PackageManager.GET_SIGNING_CERTIFICATES);
            byte[] der = info.signingInfo.getApkContentsSigners()[0].toByteArray();
            StringBuilder hex = new StringBuilder();
            for (byte b : MessageDigest.getInstance("SHA-1").digest(der)) hex.append(String.format("%02X", b));
            return hex.toString();
        } catch (Exception e) { return ""; }
    }

    static final class Http { int status; String body; }

    private static Http call(Context ctx, String method, String url, String contentType, String body, String bearer) throws IOException {
        android.net.ConnectivityManager cm = ctx.getSystemService(android.net.ConnectivityManager.class);
        android.net.Network active = cm == null ? null : cm.getActiveNetwork();
        // bound to the CURRENT network, so a socket of a Wi-Fi that just disappeared is never reused
        HttpURLConnection c = (HttpURLConnection) (active != null ? active.openConnection(new URL(url)) : new URL(url).openConnection());
        c.setUseCaches(false);
        c.setConnectTimeout(12000);
        c.setReadTimeout(20000);
        c.setRequestMethod(method);
        c.setRequestProperty("X-Android-Package", ctx.getPackageName());   // lets an Android-restricted API key work over REST
        c.setRequestProperty("X-Android-Cert", cert(ctx));
        if (bearer != null) c.setRequestProperty("Authorization", "Bearer " + bearer);
        if (body != null) {
            byte[] data = body.getBytes(StandardCharsets.UTF_8);
            c.setDoOutput(true);
            c.setRequestProperty("Content-Type", contentType);
            c.setFixedLengthStreamingMode(data.length);
            try (OutputStream out = c.getOutputStream()) { out.write(data); }
        }
        Http r = new Http();
        r.status = c.getResponseCode();
        InputStream in = r.status < 400 ? c.getInputStream() : c.getErrorStream();
        ByteArrayOutputStream buf = new ByteArrayOutputStream();
        if (in != null) {
            byte[] chunk = new byte[16384];
            int n;
            while ((n = in.read(chunk)) > 0) buf.write(chunk, 0, n);
            in.close();
        }
        c.disconnect();
        r.body = buf.toString("UTF-8");
        return r;
    }

    private static String apiKey(Store store) throws Exception {
        JSONObject f = store.firebase();
        if (f == null || f.optString("api_key").isEmpty()) throw new Exception("Faltan las opciones de Firebase de la vinculación");
        return URLEncoder.encode(f.optString("api_key"), "UTF-8");
    }

    private static String googleError(Http r) {
        try {
            JSONObject e = new JSONObject(r.body).optJSONObject("error");
            if (e != null) return e.optString("message", e.optString("status", "HTTP " + r.status));
        } catch (Exception ignored) { }
        try { return new JSONObject(r.body).optString("error_description", "HTTP " + r.status); } catch (Exception ignored) { }
        return "HTTP " + r.status;
    }

    // ---- sign-in -------------------------------------------------------------------------------------------
    /** Custom token (1 h) from the computer → Firebase ID token + refresh token. Called from the FCM service thread. */
    public static void signIn(Context ctx, Store store, JSONObject alert) throws Exception {
        String token = alert.optString("custom_token");
        if (token.isEmpty()) throw new Exception("Mensaje de acceso remoto sin token");
        JSONObject body = new JSONObject().put("token", token).put("returnSecureToken", true);
        Http r = call(ctx, "POST", "https://identitytoolkit.googleapis.com/v1/accounts:signInWithCustomToken?key=" + apiKey(store),
                "application/json", body.toString(), null);
        if (r.status != 200) throw new Exception("Firebase Authentication rechazó el acceso: " + googleError(r));
        JSONObject out = new JSONObject(r.body);
        store.saveRemote(alert.optString("project_id"), alert.optString("document"), store.deviceId(), out.getString("refreshToken"),
                alert.optInt("interval_seconds", 30));
        idToken = out.getString("idToken");
        idTokenUntil = System.currentTimeMillis() + Math.max(60, out.optLong("expiresIn", 3600) - 120) * 1000;
    }

    /**
     * Version 1.0 stored remote-access messages without using them. On start: the newest still-valid one is used to sign in
     * (if remote access is not active), and the custom token is removed from EVERY stored message (used, expired or superseded).
     * Returns a human result, or null if there was nothing to do.
     */
    public static String recoverStored(Context ctx) {
        Store store = Store.get(ctx);
        String result = null;
        boolean tried = false;
        for (Store.Row r : store.remoteAccessRows()) {
            JSONObject a = r.payload;
            if (!a.has("custom_token")) continue;
            if (!tried && store.paired() && !store.remoteConfigured() && !Format.expired(a)) {
                tried = true;
                try {
                    signIn(ctx, store, a);
                    result = "Dashboard remoto activado con el acceso recibido a las " + Format.hm(a.optString("generated_at")) + ".";
                } catch (Exception e) {
                    result = "No se pudo activar con el acceso guardado: " + e.getMessage();
                }
            }
            a.remove("custom_token");
            try {
                if (!a.has("consumed_note")) a.put("title", "Acceso remoto recibido").put("text", "Acceso recibido por la versión anterior de la app; ya no contiene el token.").put("consumed_note", true);
            } catch (Exception ignored) { }
            store.updatePayload(r.id, a.toString());
        }
        if (result != null) store.note("remote", result);
        return result;
    }

    private static String token(Context ctx, Store store) throws Exception {
        if (idToken != null && System.currentTimeMillis() < idTokenUntil) return idToken;
        String refresh = store.remoteRefresh();
        if (refresh == null) throw new IllegalStateException("not configured");
        Http r = call(ctx, "POST", "https://securetoken.googleapis.com/v1/token?key=" + apiKey(store), "application/x-www-form-urlencoded",
                "grant_type=refresh_token&refresh_token=" + URLEncoder.encode(refresh, "UTF-8"), null);
        if (r.status != 200) {
            String e = googleError(r);
            if (e.contains("USER_DISABLED") || e.contains("TOKEN_EXPIRED") || e.contains("USER_NOT_FOUND") || e.contains("INVALID_REFRESH_TOKEN")) {
                store.clearRemote("La computadora revocó el acceso remoto de este teléfono (" + e + ").");
                throw new SecurityException(e);
            }
            throw new Exception("No se pudo renovar el acceso: " + e);
        }
        JSONObject out = new JSONObject(r.body);
        if (!out.optString("refresh_token").isEmpty()) store.updateRefresh(out.getString("refresh_token"));
        idToken = out.getString("id_token");
        idTokenUntil = System.currentTimeMillis() + Math.max(60, out.optLong("expires_in", 3600) - 120) * 1000;
        return idToken;
    }

    // ---- read ------------------------------------------------------------------------------------------------
    public static Result fetch(Context ctx) {
        Store store = Store.get(ctx);
        Result res = new Result();
        res.fetchedAt = System.currentTimeMillis();
        if (!store.paired()) { res.state = NOT_CONFIGURED; return res; }
        if (!store.remoteConfigured()) {
            res.state = store.remoteRevoked() != null ? REVOKED : NOT_CONFIGURED;
            res.error = store.remoteRevoked();
            return res;
        }
        try {
            String url = "https://firestore.googleapis.com/v1/projects/" + store.remoteProject() + "/databases/(default)/documents/" + store.remoteDoc();
            Http r = call(ctx, "GET", url, null, null, token(ctx, store));
            if (r.status == 401) { idToken = null; r = call(ctx, "GET", url, null, null, token(ctx, store)); }
            if (r.status == 404) { res.state = WAITING; res.error = "La computadora todavía no ha publicado ninguna copia."; return res; }
            if (r.status == 403) { return cached(store, ERROR, "Permiso denegado por Firestore (" + googleError(r) + "). Comprueba las reglas publicadas o vuelve a activar el acceso desde la computadora."); }
            if (r.status != 200) return cached(store, ERROR, "Firestore respondió: " + googleError(r));
            store.saveCache(r.body);
            Result live = decode(store, r.body);
            live.fetchedAt = res.fetchedAt;
            return live;
        } catch (SecurityException e) {
            res.state = REVOKED;
            res.error = store.remoteRevoked();
            return res;
        } catch (IllegalStateException e) {
            res.state = NOT_CONFIGURED;
            return res;
        } catch (IOException e) {
            return cached(store, NO_INTERNET, "Sin conexión a internet en el teléfono.");
        } catch (Exception e) {
            return cached(store, ERROR, String.valueOf(e.getMessage()));
        }
    }

    public static Result cached(Store store, int state, String error) {
        Result r = null;
        String doc = store.loadCache();
        if (doc != null) {
            try { r = decode(store, doc); r.fromCache = true; } catch (Exception ignored) { r = null; }
        }
        if (r == null) r = new Result();
        r.state = state;
        r.error = error;
        r.fetchedAt = System.currentTimeMillis();
        return r;
    }

    static Result decode(Store store, String docJson) throws Exception {
        JSONObject doc = new JSONObject(docJson);
        JSONObject f = doc.getJSONObject("fields");
        String seq = f.getJSONObject("seq").getString("integerValue");
        byte[] nonce = Base64.decode(f.getJSONObject("n").getString("stringValue"), Base64.NO_WRAP);
        byte[] sealed = Base64.decode(f.getJSONObject("c").getString("stringValue"), Base64.NO_WRAP);
        Cipher c = Cipher.getInstance("AES/GCM/NoPadding");
        c.init(Cipher.DECRYPT_MODE, Store.aes(store.deviceKey()), new GCMParameterSpec(128, nonce));
        c.updateAAD(("paper-dashboard/v1|" + store.deviceId() + "|" + seq).getBytes(StandardCharsets.UTF_8));
        byte[] packed = c.doFinal(sealed);
        Inflater inflater = new Inflater();
        inflater.setInput(packed);
        ByteArrayOutputStream out = new ByteArrayOutputStream(packed.length * 6);
        byte[] buf = new byte[65536];
        while (!inflater.finished()) {
            int n = inflater.inflate(buf);
            if (n == 0 && (inflater.needsInput() || inflater.needsDictionary())) break;
            out.write(buf, 0, n);
        }
        inflater.end();
        Result r = new Result();
        r.snap = new JSONObject(out.toString("UTF-8"));
        Date updated = Format.parse(doc.optString("updateTime"));
        Date generated = Format.parse(r.snap.optString("generated_at"));
        Date poll = Format.parse(r.snap.optString("last_poll"));
        r.updatedAt = updated != null ? updated.getTime() : generated != null ? generated.getTime() : 0;
        r.generatedAt = generated != null ? generated.getTime() : r.updatedAt;
        r.lastPollAt = poll != null ? poll.getTime() : 0;
        long age = System.currentTimeMillis() - r.updatedAt;
        int interval = r.snap.optInt("interval_seconds", store.remoteInterval());
        r.state = age <= Math.max(90_000, interval * 3_000L) ? LIVE : age <= DELAYED_MS ? DELAYED : PC_OFFLINE;
        return r;
    }

    /** Main line and detail of the connection banner; never presents an old copy as live. */
    public static String[] describe(Result r) {
        String copy = r.updatedAt > 0 ? Format.clock(r.updatedAt) + " (" + Format.ago(r.updatedAt) + ")" : "—";
        String market = "";
        if (r.snap != null) {
            if (!r.snap.optBoolean("observing")) market = "La observación MEXC está detenida en la computadora: los precios no se actualizan.";
            else if (r.lastPollAt > 0 && System.currentTimeMillis() - r.lastPollAt > 120_000) market = "Datos de MEXC atrasados: último dato " + Format.clock(r.lastPollAt) + ".";
            else if (r.lastPollAt > 0) market = "Último dato de MEXC " + Format.clock(r.lastPollAt) + ".";
            if (!r.snap.optBoolean("real_data", true)) market += " Fuente de prueba: no son datos reales.";
        }
        switch (r.state) {
            case LIVE: return new String[]{"En vivo · copia de las " + copy, market};
            case DELAYED: return new String[]{"Datos atrasados · última copia " + copy, "La computadora tarda en publicar. " + market};
            case PC_OFFLINE: return new String[]{"Computadora desconectada · última copia " + copy,
                    "No llegan copias nuevas: ¿la computadora está apagada, suspendida o sin internet? Lo que ves NO es información en vivo."};
            case NO_INTERNET: return new String[]{"Sin conexión del teléfono",
                    r.snap != null ? "Mostrando la copia guardada de las " + copy + ". No es información en vivo." : "Conéctate a internet para consultar el bot."};
            case REVOKED: return new String[]{"Acceso remoto revocado", r.error == null ? "Actívalo de nuevo desde el dashboard de la computadora." : r.error};
            case WAITING: return new String[]{"Esperando la primera copia", "Comprueba en la computadora que la publicación esté activada y sin errores."};
            case ERROR: return new String[]{"No se pudo actualizar", r.error + (r.snap != null ? " Mostrando la copia de las " + copy + " (no es en vivo)." : "")};
            default: return new String[]{"Dashboard remoto sin activar",
                    "En la computadora: Estado → Alertas al teléfono → Dashboard remoto → «Activar en el teléfono». Llega cifrado por notificación."};
        }
    }

    public static int level(Result r) {
        switch (r.state) {
            case LIVE: return 0;
            case DELAYED: case NO_INTERNET: case WAITING: return 1;
            case NOT_CONFIGURED: return 3;
            default: return 2;
        }
    }
}
