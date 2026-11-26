package mx.paper.alertas;

import android.content.ContentValues;
import android.content.Context;
import android.content.SharedPreferences;
import android.database.Cursor;
import android.database.sqlite.SQLiteDatabase;
import android.database.sqlite.SQLiteOpenHelper;
import android.security.keystore.KeyGenParameterSpec;
import android.security.keystore.KeyProperties;
import android.util.Base64;

import org.json.JSONObject;

import java.nio.charset.StandardCharsets;
import java.security.KeyStore;
import java.util.ArrayList;
import java.util.List;

import javax.crypto.Cipher;
import javax.crypto.KeyGenerator;
import javax.crypto.SecretKey;
import javax.crypto.spec.GCMParameterSpec;
import javax.crypto.spec.SecretKeySpec;

/**
 * Local state of the app, private to it (no backups).
 * - Pairing secrets (device key from the computer, FCM token) are wrapped with a non-exportable Android Keystore key.
 * - Alerts are stored in a private SQLite database, also encrypted with the Keystore key.
 */
public final class Store extends SQLiteOpenHelper {
    private static final String MASTER = "paper_alertas_master";
    private static Store instance;
    private final SharedPreferences prefs;

    public static synchronized Store get(Context context) {
        if (instance == null) instance = new Store(context.getApplicationContext());
        return instance;
    }

    private Store(Context context) {
        super(context, "alerts.db", null, 1);
        prefs = context.getSharedPreferences("paired", Context.MODE_PRIVATE);
    }

    @Override public void onCreate(SQLiteDatabase db) {
        db.execSQL("CREATE TABLE alerts(id TEXT PRIMARY KEY, kind TEXT NOT NULL, received_at INTEGER NOT NULL, payload TEXT NOT NULL, "
                + "acked INTEGER NOT NULL DEFAULT 0, expired_on_arrival INTEGER NOT NULL DEFAULT 0)");
    }

    @Override public void onUpgrade(SQLiteDatabase db, int oldVersion, int newVersion) { }

    // ---- Keystore wrapping ---------------------------------------------------------------------------
    private static SecretKey master() throws Exception {
        KeyStore ks = KeyStore.getInstance("AndroidKeyStore");
        ks.load(null);
        if (ks.containsAlias(MASTER)) return (SecretKey) ks.getKey(MASTER, null);
        KeyGenerator gen = KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES, "AndroidKeyStore");
        gen.init(new KeyGenParameterSpec.Builder(MASTER, KeyProperties.PURPOSE_ENCRYPT | KeyProperties.PURPOSE_DECRYPT)
                .setBlockModes(KeyProperties.BLOCK_MODE_GCM).setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE)
                .setKeySize(256).build());
        return gen.generateKey();
    }

    static String wrap(String plain) {
        try {
            Cipher c = Cipher.getInstance("AES/GCM/NoPadding");
            c.init(Cipher.ENCRYPT_MODE, master());
            byte[] iv = c.getIV();
            byte[] ct = c.doFinal(plain.getBytes(StandardCharsets.UTF_8));
            return Base64.encodeToString(iv, Base64.NO_WRAP) + ":" + Base64.encodeToString(ct, Base64.NO_WRAP);
        } catch (Exception e) {
            throw new IllegalStateException("Keystore no disponible", e);
        }
    }

    static String unwrap(String text) {
        try {
            String[] parts = text.split(":", 2);
            Cipher c = Cipher.getInstance("AES/GCM/NoPadding");
            c.init(Cipher.DECRYPT_MODE, master(), new GCMParameterSpec(128, Base64.decode(parts[0], Base64.NO_WRAP)));
            return new String(c.doFinal(Base64.decode(parts[1], Base64.NO_WRAP)), StandardCharsets.UTF_8);
        } catch (Exception e) {
            throw new IllegalStateException("No se pudo descifrar el dato local", e);
        }
    }

    // ---- pairing ---------------------------------------------------------------------------------------
    public boolean paired() { return prefs.contains("device_id") && prefs.contains("key"); }
    public String deviceId() { return prefs.getString("device_id", null); }
    public String serverName() { return prefs.getString("server", ""); }
    public boolean revoked() { return prefs.getBoolean("revoked", false); }
    public boolean lockscreenDetails() { return prefs.getBoolean("lockscreen_details", false); }
    public void setLockscreenDetails(boolean value) { prefs.edit().putBoolean("lockscreen_details", value).apply(); }

    public byte[] deviceKey() {
        String k = prefs.getString("key", null);
        return k == null ? null : Base64.decode(unwrap(k), Base64.NO_WRAP);
    }

    public JSONObject firebase() {
        try {
            String f = prefs.getString("firebase", null);
            return f == null ? null : new JSONObject(f);
        } catch (Exception e) { return null; }
    }

    public void savePairingStart(String deviceId, String keyB64, JSONObject firebase, String server, boolean lockscreen) {
        prefs.edit().putString("pending_device_id", deviceId).putString("pending_key", wrap(keyB64))
                .putString("firebase", firebase.toString()).putString("pending_server", server)
                .putBoolean("lockscreen_details", lockscreen).apply();
    }

    public byte[] pendingKey() {
        String k = prefs.getString("pending_key", null);
        return k == null ? null : Base64.decode(unwrap(k), Base64.NO_WRAP);
    }

    public void commitPairing() {
        prefs.edit().putString("device_id", prefs.getString("pending_device_id", null)).putString("key", prefs.getString("pending_key", null))
                .putString("server", prefs.getString("pending_server", "")).putBoolean("revoked", false)
                .remove("pending_device_id").remove("pending_key").remove("pending_server").putLong("paired_at", System.currentTimeMillis()).apply();
    }

    public void forget(boolean revokedByServer) {
        prefs.edit().remove("device_id").remove("key").remove("pending_key").remove("pending_device_id")
                .putBoolean("revoked", revokedByServer).apply();
    }

    public void setTokenChanged(boolean changed) { prefs.edit().putBoolean("token_changed", changed).apply(); }
    public boolean tokenChanged() { return prefs.getBoolean("token_changed", false); }

    // ---- alerts ----------------------------------------------------------------------------------------
    public synchronized boolean insert(String id, String kind, String json, boolean expired) {
        ContentValues v = new ContentValues();
        v.put("id", id);
        v.put("kind", kind);
        v.put("received_at", System.currentTimeMillis());
        v.put("payload", wrap(json));
        v.put("expired_on_arrival", expired ? 1 : 0);
        return getWritableDatabase().insertWithOnConflict("alerts", null, v, SQLiteDatabase.CONFLICT_IGNORE) != -1;
    }

    public static final class Row {
        public String id, kind;
        public long receivedAt;
        public JSONObject payload;
        public boolean acked, expiredOnArrival;
    }

    public synchronized List<Row> list(int limit) {
        List<Row> out = new ArrayList<>();
        try (Cursor c = getReadableDatabase().rawQuery("SELECT id,kind,received_at,payload,acked,expired_on_arrival FROM alerts "
                + "ORDER BY received_at DESC LIMIT " + limit, null)) {
            while (c.moveToNext()) out.add(row(c));
        }
        return out;
    }

    public synchronized Row find(String id) {
        try (Cursor c = getReadableDatabase().rawQuery("SELECT id,kind,received_at,payload,acked,expired_on_arrival FROM alerts WHERE id=?",
                new String[]{id})) {
            return c.moveToNext() ? row(c) : null;
        }
    }

    private static Row row(Cursor c) {
        Row r = new Row();
        r.id = c.getString(0);
        r.kind = c.getString(1);
        r.receivedAt = c.getLong(2);
        try { r.payload = new JSONObject(unwrap(c.getString(3))); } catch (Exception e) { r.payload = new JSONObject(); }
        r.acked = c.getInt(4) == 1;
        r.expiredOnArrival = c.getInt(5) == 1;
        return r;
    }

    public synchronized List<String> unacked() {
        List<String> out = new ArrayList<>();
        try (Cursor c = getReadableDatabase().rawQuery("SELECT id FROM alerts WHERE acked=0 ORDER BY received_at LIMIT 200", null)) {
            while (c.moveToNext()) out.add(c.getString(0));
        }
        return out;
    }

    public synchronized void markAcked(List<String> ids) {
        SQLiteDatabase db = getWritableDatabase();
        for (String id : ids) db.execSQL("UPDATE alerts SET acked=1 WHERE id=?", new Object[]{id});
    }

    public synchronized void clearAlerts() { getWritableDatabase().execSQL("DELETE FROM alerts"); }

    static SecretKeySpec aes(byte[] key) { return new SecretKeySpec(key, "AES"); }
}
