package mx.paper.alertas;

import android.app.Application;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.content.Context;

import com.google.firebase.FirebaseApp;
import com.google.firebase.FirebaseOptions;

import org.json.JSONObject;

public final class App extends Application {
    public static final String CH_SIGNALS = "oportunidades";
    public static final String CH_SIM = "simulacion";
    public static final String CH_SYSTEM = "sistema";
    public static final String CH_RISK = "riesgo";
    public static long unlockedAt = 0;
    /** True while an unlocked screen of the app is in the foreground (the 60 s relock counts only after leaving). */
    public static boolean unlockedSession = false;

    @Override public void onCreate() {
        super.onCreate();
        channels(this);
        initFirebase(this);
    }

    /** Firebase is configured at runtime with the client options received when pairing (no google-services.json in the APK). */
    public static synchronized boolean initFirebase(Context context) {
        if (!FirebaseApp.getApps(context).isEmpty()) return true;
        JSONObject f = Store.get(context).firebase();
        if (f == null) return false;
        FirebaseOptions options = new FirebaseOptions.Builder()
                .setProjectId(f.optString("project_id"))
                .setApplicationId(f.optString("app_id"))
                .setApiKey(f.optString("api_key"))
                .setGcmSenderId(f.optString("sender_id"))
                .build();
        FirebaseApp.initializeApp(context, options);
        return true;
    }

    static void channels(Context context) {
        NotificationManager nm = context.getSystemService(NotificationManager.class);
        NotificationChannel signals = new NotificationChannel(CH_SIGNALS, "Oportunidades del bot", NotificationManager.IMPORTANCE_HIGH);
        signals.setDescription("Oportunidades destacadas detectadas por el bot (no ejecutadas). Caducan en minutos.");
        signals.setLockscreenVisibility(android.app.Notification.VISIBILITY_PRIVATE);
        NotificationChannel sim = new NotificationChannel(CH_SIM, "Operaciones simuladas", NotificationManager.IMPORTANCE_DEFAULT);
        sim.setDescription("Entradas y salidas de posiciones SIMULADAS del libro local MEXC.");
        sim.setLockscreenVisibility(android.app.Notification.VISIBILITY_PRIVATE);
        NotificationChannel system = new NotificationChannel(CH_SYSTEM, "Pruebas y vinculación", NotificationManager.IMPORTANCE_DEFAULT);
        system.setDescription("Notificaciones de prueba, vinculación y revocación. No son señales.");
        NotificationChannel risk = new NotificationChannel(CH_RISK, "Avisos de riesgo", NotificationManager.IMPORTANCE_HIGH);
        risk.setDescription("Riesgos importantes de la simulación: liquidación, pérdida diaria, datos atrasados con posiciones abiertas.");
        risk.setLockscreenVisibility(android.app.Notification.VISIBILITY_PRIVATE);
        nm.createNotificationChannel(risk);
        nm.createNotificationChannel(signals);
        nm.createNotificationChannel(sim);
        nm.createNotificationChannel(system);
    }
}
