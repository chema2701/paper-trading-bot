package mx.paper.alertas;

import android.app.Notification;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.content.Context;
import android.content.Intent;
import android.util.Base64;
import android.util.Log;

import com.google.firebase.messaging.FirebaseMessaging;
import com.google.firebase.messaging.FirebaseMessagingService;
import com.google.firebase.messaging.RemoteMessage;

import org.json.JSONObject;

import java.nio.charset.StandardCharsets;
import java.util.Map;

import javax.crypto.Cipher;
import javax.crypto.spec.GCMParameterSpec;

/**
 * Receives FCM data messages even with the app closed. Each one is AES-256-GCM ciphertext for this phone:
 * Firebase only sees ciphertext. Messages for another device id or that fail authentication are dropped.
 */
public final class AlertMessagingService extends FirebaseMessagingService {
    private static final String TAG = "AlertasPaper";

    @Override public void onMessageReceived(RemoteMessage message) {
        Store store = Store.get(this);
        Map<String, String> data = message.getData();
        if (!store.paired() || !"1".equals(data.get("v")) || !String.valueOf(store.deviceId()).equals(data.get("d"))) {
            Log.w(TAG, "mensaje descartado: no vinculado o de otro dispositivo");
            return;
        }
        JSONObject alert;
        try {
            Cipher c = Cipher.getInstance("AES/GCM/NoPadding");
            c.init(Cipher.DECRYPT_MODE, Store.aes(store.deviceKey()), new GCMParameterSpec(128, Base64.decode(data.get("n"), Base64.NO_WRAP)));
            c.updateAAD(("paper-alerts/v1|" + store.deviceId()).getBytes(StandardCharsets.UTF_8));
            alert = new JSONObject(new String(c.doFinal(Base64.decode(data.get("c"), Base64.NO_WRAP)), StandardCharsets.UTF_8));
        } catch (Exception e) {
            Log.w(TAG, "mensaje descartado: no se pudo autenticar/descifrar");
            return;
        }
        String id = alert.optString("id"), kind = alert.optString("kind");
        if ("remote_access".equals(kind)) {               // custom token: used once to sign in, never stored nor logged
            String result;
            try {
                if (Format.expired(alert)) throw new Exception("el acceso caducó antes de llegar; reenvíalo desde el dashboard");
                Remote.signIn(this, store, alert);
                result = "Ya puedes consultar el bot por internet desde la app (solo lectura).";
            } catch (Exception e) {
                result = "No se pudo activar: " + e.getMessage();
            }
            alert.remove("custom_token");
            try { alert.put("consumed_note", true); } catch (Exception ignored) { }
            store.note("remote", "Acceso remoto: " + result);
            try { alert.put("title", "Dashboard remoto").put("text", result); } catch (Exception ignored) { }
        }
        boolean expired = Format.expired(alert);
        boolean isNew = store.insert(id, kind, alert.toString(), expired);
        Log.i(TAG, "alerta recibida " + id + " (" + kind + ")" + (isNew ? "" : " repetida") + (expired ? " caducada al llegar" : ""));
        if ("revoked".equals(kind)) {
            store.forget(true);
            try { FirebaseMessaging.getInstance().deleteToken(); } catch (Exception ignored) { }
        }
        if (isNew && !(expired && "opportunity".equals(kind))) notify(this, id, alert);   // an expired opportunity is kept, never announced
        if (isNew) new Thread(() -> {                   // best effort: confirms receipt if the USB tunnel happens to be open
            try { Net.ack(store, 1500); } catch (Exception ignored) { }
        }).start();
    }

    @Override public void onNewToken(String token) {
        Store store = Store.get(this);
        if (!store.paired()) return;
        store.setTokenChanged(true);       // the computer must learn it: sent signed over USB from the app (Main screen)
        new Thread(() -> {
            try { Net.renewToken(store, token, 1500); } catch (Exception ignored) { }
        }).start();
    }

    static void notify(Context context, String id, JSONObject alert) {
        String kind = alert.optString("kind");
        String importance = Format.importance(alert);
        String channel = "riesgo".equals(importance) ? App.CH_RISK : "opportunity".equals(kind) ? App.CH_SIGNALS : Format.isSignal(kind) ? App.CH_SIM : App.CH_SYSTEM;
        Intent open = new Intent(context, MainActivity.class).putExtra("alert_id", id).addFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP);
        PendingIntent pending = PendingIntent.getActivity(context, id.hashCode(), open, PendingIntent.FLAG_IMMUTABLE | PendingIntent.FLAG_UPDATE_CURRENT);
        boolean details = alert.optBoolean("lockscreen_details", Store.get(context).lockscreenDetails());
        Notification publicVersion = new Notification.Builder(context, channel)
                .setSmallIcon(R.drawable.ic_notify)
                .setContentTitle("riesgo".equals(importance) ? "Aviso de riesgo del bot (simulación)" : Format.isSignal(kind) ? "Alerta del bot (simulación)" : "Alertas Paper")
                .setContentText("Desbloquea el teléfono para ver los detalles")
                .build();
        Notification.Builder b = new Notification.Builder(context, channel)
                .setSmallIcon(R.drawable.ic_notify)
                .setColor(Format.accent(alert))
                .setContentTitle(Format.title(alert))
                .setContentText(Format.line(alert))
                .setSubText(Format.kindLabel(kind))
                .setStyle(new Notification.BigTextStyle().bigText(Format.summary(alert) + "\n" + Format.line(alert)))
                .setContentIntent(pending)
                .setAutoCancel(true)
                .setCategory(Format.isSignal(kind) ? Notification.CATEGORY_MESSAGE : Notification.CATEGORY_STATUS)
                .setVisibility(details ? Notification.VISIBILITY_PUBLIC : Notification.VISIBILITY_PRIVATE);
        if (!details) b.setPublicVersion(publicVersion);
        if (ChartView.available(alert)) {
            try {   // expanded notification: real MEXC closes captured when the alert was generated
                b.setStyle(new Notification.BigPictureStyle().bigPicture(ChartView.preview(context, alert))
                        .setBigContentTitle(Format.title(alert)).setSummaryText(Format.line(alert)));
            } catch (Exception ignored) { }
        }
        b.addAction(new Notification.Action.Builder(null, "Ver análisis", pending).build());
        if ("opportunity".equals(kind)) {
            java.util.Date exp = Format.parse(alert.optString("expires_at"));
            if (exp != null) b.setTimeoutAfter(Math.max(1000, exp.getTime() - System.currentTimeMillis()));
        }
        context.getSystemService(NotificationManager.class).notify(id.hashCode(), b.build());
    }
}
