package mx.paper.alertas;

import android.app.Activity;
import android.os.Bundle;
import android.widget.LinearLayout;

public final class DetailActivity extends Activity {
    @Override protected void onCreate(Bundle state) {
        super.onCreate(state);
        Ui.screen(this);
    }

    @Override protected void onResume() {
        super.onResume();
        Ui.unlock(this, this::show);
    }

    private void show() {
        Store.Row r = Store.get(this).find(getIntent().getStringExtra("alert_id"));
        LinearLayout col = Ui.screen(this);
        if (r == null) {
            col.addView(Ui.text(this, "Alerta no encontrada", 20, Ui.TEXT, true));
            return;
        }
        int accent = "opportunity".equals(r.kind) ? Ui.CYAN : Format.isSignal(r.kind) ? Ui.VIOLET : Ui.MUTED;
        col.addView(Ui.text(this, Format.kindLabel(r.kind), 12, accent, true));
        col.addView(Ui.text(this, Format.title(r.payload), 21, Ui.TEXT, true));
        if ("opportunity".equals(r.kind) && (r.expiredOnArrival || Format.expired(r.payload))) {
            col.addView(Ui.text(this, r.expiredOnArrival ? "Llegó ya caducada: no se notificó." : "Caducada: ya no es válida.", 13, Ui.DANGER, true));
        }
        if (r.payload.optBoolean("test")) col.addView(Ui.text(this, "DATOS DE PRUEBA: no es una señal del mercado real.", 13, Ui.AMBER, true));
        col.addView(Ui.gap(this, 10));
        LinearLayout card = Ui.card(this, 0);
        for (String[] row : Format.details(r.payload)) {
            card.addView(Ui.text(this, row[0], 11, Ui.MUTED, false));
            card.addView(Ui.text(this, row[1], 14, Ui.TEXT, false));
            card.addView(Ui.gap(this, 8));
        }
        col.addView(card);
    }
}
