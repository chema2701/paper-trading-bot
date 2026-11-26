package mx.paper.alertas;

import org.json.JSONArray;
import org.json.JSONObject;

import java.io.ByteArrayOutputStream;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import java.util.List;

import javax.crypto.Mac;
import javax.crypto.spec.SecretKeySpec;

/**
 * Talks to the computer ONLY through http://127.0.0.1:8792 on the phone, which exists only while the
 * computer runs `adb reverse tcp:8792 tcp:8792` with the USB cable connected. Used for pairing,
 * receipt confirmations and token renewal; alerts themselves arrive by Firebase Cloud Messaging.
 */
public final class Net {
    public static final String BASE = "http://127.0.0.1:8792";

    public static JSONObject post(String path, JSONObject body, int timeoutMs) throws Exception {
        HttpURLConnection c = (HttpURLConnection) new URL(BASE + path).openConnection();
        c.setConnectTimeout(timeoutMs);
        c.setReadTimeout(timeoutMs);
        c.setRequestMethod("POST");
        c.setDoOutput(true);
        c.setRequestProperty("Content-Type", "application/json");
        byte[] data = body.toString().getBytes(StandardCharsets.UTF_8);
        c.setFixedLengthStreamingMode(data.length);
        try (OutputStream out = c.getOutputStream()) { out.write(data); }
        int status = c.getResponseCode();
        InputStream in = status < 400 ? c.getInputStream() : c.getErrorStream();
        ByteArrayOutputStream buf = new ByteArrayOutputStream();
        if (in != null) {
            byte[] chunk = new byte[4096];
            int n;
            while ((n = in.read(chunk)) > 0) buf.write(chunk, 0, n);
            in.close();
        }
        c.disconnect();
        JSONObject result = buf.size() > 0 ? new JSONObject(buf.toString("UTF-8")) : new JSONObject();
        if (status >= 400) throw new Exception(result.optString("error", "HTTP " + status));
        return result;
    }

    public static String hmac(byte[] key, String message) throws Exception {
        Mac mac = Mac.getInstance("HmacSHA256");
        mac.init(new SecretKeySpec(key, "HmacSHA256"));
        byte[] out = mac.doFinal(message.getBytes(StandardCharsets.UTF_8));
        StringBuilder hex = new StringBuilder();
        for (byte b : out) hex.append(String.format("%02x", b));
        return hex.toString();
    }

    /** Confirms to the computer which alerts this phone really received (only works while connected by USB). */
    public static int ack(Store store, int timeoutMs) throws Exception {
        List<String> ids = store.unacked();
        byte[] key = store.deviceKey();
        if (ids.isEmpty() || key == null) return 0;
        StringBuilder msg = new StringBuilder(store.deviceId());
        JSONArray arr = new JSONArray();
        for (String id : ids) { msg.append('|').append(id); arr.put(id); }
        JSONObject body = new JSONObject().put("device_id", store.deviceId()).put("ids", arr).put("mac", hmac(key, msg.toString()));
        post("/api/mobile/ack", body, timeoutMs);
        store.markAcked(ids);
        return ids.size();
    }

    /** Sends a renewed FCM token to the computer (USB only), signed with the device key. */
    public static void renewToken(Store store, String token, int timeoutMs) throws Exception {
        byte[] key = store.deviceKey();
        if (key == null) return;
        JSONObject body = new JSONObject().put("device_id", store.deviceId()).put("token", token)
                .put("mac", hmac(key, store.deviceId() + "|" + token));
        post("/api/mobile/token", body, timeoutMs);
        store.setTokenChanged(false);
    }
}
