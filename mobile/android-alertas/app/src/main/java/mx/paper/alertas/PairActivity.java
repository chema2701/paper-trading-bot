package mx.paper.alertas;

import android.app.Activity;
import android.os.Build;
import android.os.Bundle;
import android.text.InputType;
import android.widget.Button;
import android.widget.EditText;
import android.widget.LinearLayout;
import android.widget.TextView;

import com.google.android.gms.tasks.Tasks;
import com.google.firebase.messaging.FirebaseMessaging;

import org.json.JSONObject;

/**
 * Pairing over the USB cable: the computer runs `adb reverse tcp:8792 tcp:8792` and shows a one-time code.
 * 1) code -> computer returns a per-phone AES key and the Firebase client options (no secret of the server);
 * 2) Firebase gives this phone an FCM token, sent back with an HMAC proving possession of the key.
 */
public final class PairActivity extends Activity {
    private TextView result;
    private Button home;

    @Override protected void onCreate(Bundle state) {
        super.onCreate(state);
        Ui.blank(this);
    }

    @Override protected void onPause() {
        super.onPause();
        Ui.paused();
    }

    @Override protected void onResume() {
        super.onResume();
        Ui.unlock(this, this::show);
    }

    private void show() {
        LinearLayout col = Ui.screen(this);
        Button back = Ui.button(this, "← Volver al inicio", 3);
        back.setGravity(android.view.Gravity.START | android.view.Gravity.CENTER_VERTICAL);
        back.setOnClickListener(v -> finish());
        col.addView(back);
        col.addView(Ui.title(this, "Vincular con la computadora"));
        col.addView(Ui.text(this, "1. Conecta este teléfono a la computadora por USB (depuración USB autorizada).\n"
                + "2. En el dashboard: Estado → Alertas al teléfono → «Vincular teléfono (USB)».\n"
                + "3. Escribe aquí el código de 6 dígitos que aparece.", 14, Ui.MUTED, false));
        col.addView(Ui.gap(this, 12));
        EditText code = new EditText(this);
        code.setInputType(InputType.TYPE_CLASS_NUMBER | InputType.TYPE_NUMBER_VARIATION_PASSWORD);
        code.setHint("Código de 6 dígitos");
        code.setTextColor(Ui.TEXT);
        code.setHintTextColor(Ui.MUTED);
        code.setTextSize(24);
        col.addView(code);
        Button go = Ui.button(this, "Vincular", true);
        result = Ui.text(this, "", 14, Ui.AMBER, false);
        home = Ui.button(this, "Ir al inicio", 0);
        home.setVisibility(android.view.View.GONE);
        home.setOnClickListener(v -> finish());
        go.setOnClickListener(v -> {
            go.setEnabled(false);
            String value = code.getText().toString().trim();
            result.setText("Conectando por USB…");
            new Thread(() -> pair(value, go)).start();
        });
        col.addView(go);
        col.addView(result);
        col.addView(home);
    }

    private void pair(String code, Button go) {
        Store store = Store.get(this);
        try {
            JSONObject start = Net.post("/api/mobile/pair/start", new JSONObject().put("code", code)
                    .put("name", "Samsung " + Build.MODEL).put("model", Build.MANUFACTURER + " " + Build.MODEL).put("app_version", "2.0"), 8000);
            store.savePairingStart(start.getString("device_id"), start.getString("key"), start.getJSONObject("firebase"),
                    start.optString("server"), start.optBoolean("lockscreen_details", false));
            App.initFirebase(getApplicationContext());
            String token = Tasks.await(FirebaseMessaging.getInstance().getToken());
            String pairId = start.getString("pair_id");
            String mac = Net.hmac(store.pendingKey(), pairId + "|" + token);
            Net.post("/api/mobile/pair/finish", new JSONObject().put("pair_id", pairId).put("token", token).put("mac", mac), 8000);
            store.commitPairing();
            store.setTokenChanged(false);
            runOnUiThread(() -> {
                result.setTextColor(Ui.GREEN);
                result.setText("Vinculado correctamente. En unos segundos debería llegar la notificación «Vinculación completada». "
                        + "Para consultar el bot por internet, activa el dashboard remoto desde la computadora.");
                go.setVisibility(android.view.View.GONE);
                home.setVisibility(android.view.View.VISIBLE);
                store.note("pair", "Vinculación completada");
            });
        } catch (Exception e) {
            String msg = e.getMessage();
            runOnUiThread(() -> {
                result.setTextColor(Ui.DANGER);
                result.setText("No se pudo vincular: " + msg + "\n¿Está el cable conectado y la vinculación abierta en el dashboard?");
                go.setEnabled(true);
            });
        }
    }
}
