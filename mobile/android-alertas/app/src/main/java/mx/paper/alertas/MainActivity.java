package mx.paper.alertas;

import android.Manifest;
import android.app.Activity;
import android.app.AlertDialog;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.os.Bundle;
import android.widget.Button;
import android.widget.LinearLayout;
import android.widget.Switch;
import android.widget.TextView;

import com.google.firebase.messaging.FirebaseMessaging;

import java.text.SimpleDateFormat;
import java.util.Date;
import java.util.List;
import java.util.Locale;

/** History of received alerts. Locked by fingerprint / device credential; re-locks after 60 s in the background. */
public final class MainActivity extends Activity {
    private String openId;

    @Override protected void onCreate(Bundle state) {
        super.onCreate(state);
        openId = getIntent().getStringExtra("alert_id");
        Ui.screen(this);
    }

    @Override protected void onNewIntent(Intent intent) {
        super.onNewIntent(intent);
        openId = intent.getStringExtra("alert_id");
    }

    @Override protected void onResume() {
        super.onResume();
        Ui.unlock(this, this::show);
    }

    @Override protected void onPause() {
        super.onPause();
        if (Ui.unlocked()) App.unlockedAt = System.currentTimeMillis();
    }

    private void show() {
        if (openId != null) {
            String id = openId;
            openId = null;
            startActivity(new Intent(this, DetailActivity.class).putExtra("alert_id", id));
        }
        if (checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED) {
            requestPermissions(new String[]{Manifest.permission.POST_NOTIFICATIONS}, 1);
        }
        Store store = Store.get(this);
        LinearLayout col = Ui.screen(this);
        col.addView(Ui.text(this, "SIMULACIÓN MEXC · SOLO AVISOS", 11, Ui.VIOLET, true));
        col.addView(Ui.text(this, "Alertas Paper", 26, Ui.TEXT, true));
        String status;
        int color;
        if (store.paired()) {
            status = "Vinculado con " + store.serverName() + (store.tokenChanged() ? "\nEl token de notificaciones cambió: conecta el USB y pulsa «Sincronizar por USB»." : "");
            color = store.tokenChanged() ? Ui.AMBER : Ui.CYAN;
        } else if (store.revoked()) {
            status = "La computadora revocó este teléfono. Vincúlalo de nuevo para recibir alertas.";
            color = Ui.DANGER;
        } else {
            status = "Sin vincular. Conecta el teléfono por USB y pulsa «Vincular con la computadora».";
            color = Ui.AMBER;
        }
        col.addView(Ui.text(this, status, 13, color, false));
        col.addView(Ui.text(this, "Avisos de un bot en simulación local: oportunidades no ejecutadas y entradas/salidas de posiciones SIMULADAS. "
                + "No son recomendaciones ni dinero real.", 12, Ui.MUTED, false));
        col.addView(Ui.gap(this, 10));
        if (!store.paired()) {
            Button pair = Ui.button(this, "Vincular con la computadora", true);
            pair.setOnClickListener(v -> startActivity(new Intent(this, PairActivity.class)));
            col.addView(pair);
        } else {
            Button sync = Ui.button(this, "Sincronizar por USB (confirmar recepción)", false);
            TextView syncResult = Ui.text(this, "", 12, Ui.MUTED, false);
            sync.setOnClickListener(v -> new Thread(() -> {
                String msg;
                try {
                    if (store.tokenChanged()) {
                        String token = com.google.android.gms.tasks.Tasks.await(FirebaseMessaging.getInstance().getToken());
                        Net.renewToken(store, token, 4000);
                    }
                    int n = Net.ack(store, 4000);
                    msg = "Computadora alcanzada por USB. Confirmadas " + n + " alerta(s).";
                } catch (Exception e) {
                    msg = "Sin conexión USB con la computadora (" + e.getMessage() + "). No afecta a la recepción por Internet.";
                }
                String text = msg;
                runOnUiThread(() -> { syncResult.setText(text); show(); });
            }).start());
            col.addView(sync);
            col.addView(syncResult);
        }
        Switch lock = new Switch(this);
        lock.setText("Mostrar detalles en la pantalla bloqueada");
        lock.setTextColor(Ui.TEXT);
        lock.setChecked(store.lockscreenDetails());
        lock.setOnCheckedChangeListener((b, on) -> store.setLockscreenDetails(on));
        col.addView(lock);
        col.addView(Ui.text(this, "Desactivado por defecto: en la pantalla bloqueada solo se ve «Alerta del bot». "
                + "El dashboard puede fijarlo para todas las alertas.", 11, Ui.MUTED, false));
        col.addView(Ui.gap(this, 14));
        List<Store.Row> rows = store.list(300);
        col.addView(Ui.text(this, "Historial (" + rows.size() + ")", 16, Ui.TEXT, true));
        col.addView(Ui.gap(this, 6));
        if (rows.isEmpty()) col.addView(Ui.text(this, "Todavía no hay alertas recibidas.", 13, Ui.MUTED, false));
        SimpleDateFormat f = new SimpleDateFormat("dd/MM HH:mm:ss", Locale.ROOT);
        for (Store.Row r : rows) {
            int accent = "opportunity".equals(r.kind) ? Ui.CYAN : Format.isSignal(r.kind) ? Ui.VIOLET : Ui.LINE;
            LinearLayout c = Ui.card(this, accent);
            String flag = r.payload.optBoolean("test") ? "  ·  PRUEBA" : "";
            String exp = "opportunity".equals(r.kind) && (r.expiredOnArrival || Format.expired(r.payload)) ? "  ·  caducada" : "";
            c.addView(Ui.text(this, Format.kindLabel(r.kind) + flag + exp, 11, accent == Ui.LINE ? Ui.MUTED : accent, true));
            c.addView(Ui.text(this, Format.title(r.payload), 15, Ui.TEXT, true));
            c.addView(Ui.text(this, Format.summary(r.payload), 12, Ui.MUTED, false));
            c.addView(Ui.text(this, "Recibida " + f.format(new Date(r.receivedAt)) + (r.acked ? " · confirmada a la computadora" : ""), 11, Ui.MUTED, false));
            c.setOnClickListener(v -> startActivity(new Intent(this, DetailActivity.class).putExtra("alert_id", r.id)));
            col.addView(c);
        }
        if (store.paired()) {
            Button forget = Ui.button(this, "Desvincular este teléfono", false);
            forget.setOnClickListener(v -> new AlertDialog.Builder(this).setTitle("Desvincular")
                    .setMessage("Se borra la clave de este teléfono y deja de descifrar alertas. Revoca también el teléfono en el dashboard.")
                    .setPositiveButton("Desvincular", (d, w) -> {
                        store.forget(false);
                        try { FirebaseMessaging.getInstance().deleteToken(); } catch (Exception ignored) { }
                        show();
                    }).setNegativeButton("Cancelar", null).show());
            col.addView(Ui.gap(this, 10));
            col.addView(forget);
        }
    }
}
