package mx.paper.alertas;

import android.app.Activity;
import android.content.Intent;
import android.os.Bundle;
import android.view.Gravity;
import android.widget.Button;
import android.widget.LinearLayout;
import android.widget.TextView;

import org.json.JSONArray;
import org.json.JSONObject;

/** Analysis of one alert: understandable first, technical details on demand. */
public final class DetailActivity extends Activity {
    private boolean technical = false;

    @Override protected void onCreate(Bundle state) {
        super.onCreate(state);
        Ui.blank(this);
    }

    @Override protected void onResume() {
        super.onResume();
        Ui.unlock(this, this::show);
    }

    @Override protected void onPause() {
        super.onPause();
        Ui.paused();
    }

    private void show() {
        Store.Row r = Store.get(this).find(getIntent().getStringExtra("alert_id"));
        LinearLayout col = Ui.screen(this);
        Button back = Ui.button(this, "← Volver", 3);
        back.setGravity(Gravity.START | Gravity.CENTER_VERTICAL);
        back.setOnClickListener(v -> finish());
        col.addView(back);
        if (r == null) {
            col.addView(Ui.title(this, "Aviso no encontrado"));
            col.addView(Ui.body(this, "Puede haberse borrado del historial de este teléfono."));
            return;
        }
        JSONObject a = r.payload;
        String kind = r.kind;
        int accent = Format.accent(a);
        LinearLayout tags = Ui.row(this);
        tags.addView(Ui.pill(this, Format.kindLabel(kind), accent));
        if (!Format.market(a).isEmpty()) { tags.addView(Ui.gap(this, 1), new LinearLayout.LayoutParams(Ui.dp(this, 6), 1)); tags.addView(Ui.pill(this, Format.market(a), Ui.BLUE)); }
        boolean expired = "opportunity".equals(kind) && (r.expiredOnArrival || Format.expired(a));
        if (expired) { tags.addView(Ui.gap(this, 1), new LinearLayout.LayoutParams(Ui.dp(this, 6), 1)); tags.addView(Ui.pill(this, "Caducada", Ui.DANGER)); }
        if (a.optBoolean("test")) { tags.addView(Ui.gap(this, 1), new LinearLayout.LayoutParams(Ui.dp(this, 6), 1)); tags.addView(Ui.pill(this, "Prueba", Ui.AMBER)); }
        col.addView(tags);
        col.addView(Ui.gap(this, 10));
        col.addView(Ui.title(this, Format.title(a)));
        col.addView(Ui.gap(this, 4));
        col.addView(Ui.text(this, Format.summary(a), 15, Ui.TEXT, false));
        col.addView(Ui.gap(this, 12));

        if ("opportunity".equals(kind)) col.addView(Ui.banner(this, "Oportunidad detectada · el bot NO ha ejecutado nada",
                expired ? (r.expiredOnArrival ? "Llegó ya caducada: se guardó sin notificar." : "Ya caducó: el precio y las condiciones pueden haber cambiado.")
                        : "Vigente " + Format.validity(a).toLowerCase(Format.MX) + ". Revisa los datos actuales antes de decidir nada.", expired ? 2 : 0));
        else if ("sim_entry".equals(kind) || "sim_exit".equals(kind)) col.addView(Ui.banner(this, "Operación SIMULADA ejecutada",
                "Ocurrió en el libro local de la simulación MEXC. No es dinero real ni implica que tú hayas operado.", 3));
        else if ("risk".equals(kind)) col.addView(Ui.banner(this, "Aviso importante de riesgo", a.optString("status_text", "Riesgo de la simulación."), 2));

        if (ChartView.available(a)) {
            LinearLayout chart = Ui.card(this);
            chart.addView(Ui.label(this, "Captura del mercado al generar el aviso"));
            chart.addView(new ChartView(this, a), new LinearLayout.LayoutParams(-1, Ui.dp(this, 220)));
            JSONObject c = a.optJSONObject("chart");
            chart.addView(Ui.caption(this, (c == null ? "" : c.optString("label", "")) + ". Es una captura de " + Format.hm(a.optString("generated_at"))
                    + ", no el precio actual."));
            chart.addView(openMarket(a));
            col.addView(chart);
        } else {
            col.addView(Ui.caption(this, a.optBoolean("chart_omitted") ? "La gráfica se omitió para respetar el tamaño de la notificación." : "Este aviso no incluye gráfica (avisos anteriores a la versión 2.0)."));
            if (Format.has(a, "symbol")) col.addView(openMarket(a));
        }

        if (Format.isSignal(kind) && !"risk".equals(kind)) {
            col.addView(Ui.section(this, "Lo esencial"));
            col.addView(Ui.tiles(this,
                    Ui.metric(this, "Precio de referencia", Format.num(a, "price"), "a las " + Format.time(a.optString("data_at")), Ui.TEXT),
                    Ui.metric(this, "sim_exit".equals(kind) ? "Monto cerrado" : "Monto previsto", Format.num(a, "notional_usdt") + " USDT",
                            Format.has(a, "margin_usdt") && "futures".equals(a.optString("market")) ? "margen " + Format.num(a, "margin_usdt") + " USDT" : "simulación", Ui.TEXT),
                    Ui.metric(this, "Stop", Format.num(a, "stop"), "pérdida máxima prevista", Ui.DANGER),
                    Ui.metric(this, "Objetivo", Format.num(a, "take"), "salida con ganancia", Ui.GREEN)));
            if ("sim_exit".equals(kind) && Format.has(a, "realized_pnl_usdt"))
                col.addView(Ui.kv(this, "Resultado simulado", Format.signedMoney(a.optString("realized_pnl_usdt")), Format.signColor(a.optString("realized_pnl_usdt"))));
            if ("opportunity".equals(kind)) col.addView(Ui.kv(this, "Vigencia", Format.validity(a)));
            JSONArray reasons = a.optJSONArray("reasons");
            if (reasons != null && reasons.length() > 0) col.addView(Ui.kv(this, "Motivo principal", reasons.optString(0)));
            if (Format.has(a, "time_exit_text")) col.addView(Ui.kv(this, "Salida por tiempo", a.optString("time_exit_text")));
        }
        if ("risk".equals(kind)) {
            col.addView(Ui.section(this, "Detalle"));
            if (Format.has(a, "move_15m_pct")) col.addView(Ui.kv(this, "Movimiento en 15 min", Format.pct(a.opt("move_15m_pct"))));
            if (Format.has(a, "stop")) col.addView(Ui.kv(this, "Stop de la posición", Format.num(a, "stop")));
            col.addView(Ui.kv(this, "Hora", Format.dateTime(a.optString("generated_at"))));
        }

        JSONObject rel = a.optJSONObject("relevance");
        if (rel != null) analysis(col, rel, a);

        col.addView(Ui.gap(this, 10));
        Button toggle = Ui.button(this, technical ? "Ocultar detalles técnicos" : "Ver detalles técnicos", 1);
        toggle.setOnClickListener(v -> { technical = !technical; show(); });
        col.addView(toggle);
        if (technical) {
            LinearLayout card = Ui.card(this);
            for (String[] row : Format.details(a)) {
                card.addView(Ui.label(this, row[0]));
                TextView value = Ui.text(this, row[1], 13.5f, Ui.TEXT, false);
                value.setTextIsSelectable(true);
                card.addView(value);
                card.addView(Ui.gap(this, 8));
            }
            col.addView(card);
        }
        col.addView(Ui.gap(this, 8));
        col.addView(Ui.caption(this, a.optString("disclaimer", Format.DISCLAIMER) + " " + Format.MANUAL_NOTE));
    }

    private Button openMarket(JSONObject a) {
        Button b = Ui.button(this, "Ver datos actuales en Mercado", 1);
        b.setOnClickListener(v -> startActivity(new Intent(this, MainActivity.class).putExtra("tab", 1)
                .putExtra("instrument", a.optString("market") + ":" + a.optString("symbol")).addFlags(Intent.FLAG_ACTIVITY_CLEAR_TOP | Intent.FLAG_ACTIVITY_SINGLE_TOP)));
        return b;
    }

    /** The four quantities are shown separately and never merged into a "success rate". */
    private void analysis(LinearLayout col, JSONObject rel, JSONObject a) {
        col.addView(Ui.section(this, "Análisis del aviso"));
        LinearLayout c1 = Ui.card(this);
        LinearLayout head = Ui.row(this);
        head.addView(Ui.label(this, "Relevancia técnica"), new LinearLayout.LayoutParams(0, -2, 1));
        String cat = rel.optString("category", "");
        head.addView(Ui.pill(this, Format.category(cat), "destacada".equals(cat) ? Ui.GREEN : "evitar".equals(cat) ? Ui.DANGER : Ui.AMBER));
        c1.addView(head);
        c1.addView(Ui.display(this, rel.has("score") ? (int) Math.round(rel.optDouble("score")) + " / 100" : "—"));
        c1.addView(Ui.caption(this, "Ordena qué tan destacado es el movimiento. No es una probabilidad de éxito ni una rentabilidad esperada."));
        if (rel.has("move_15m_pct")) c1.addView(Ui.kv(this, "Movimiento en 15 min", Format.pct(rel.opt("move_15m_pct"))));
        if (rel.has("move_sigma")) c1.addView(Ui.kv(this, "Frente a su variación habitual", String.format(Format.MX, "%.1f veces", rel.optDouble("move_sigma"))));
        if (rel.has("volume_ratio") && !rel.isNull("volume_ratio")) c1.addView(Ui.kv(this, "Volumen frente al habitual", String.format(Format.MX, "%.1f veces", rel.optDouble("volume_ratio"))));
        if (rel.has("spread_bps") && !rel.isNull("spread_bps")) c1.addView(Ui.kv(this, "Spread", String.format(Format.MX, "%.2f bps", rel.optDouble("spread_bps"))));
        JSONArray checks = rel.optJSONArray("checks");
        if (checks != null && checks.length() > 0) {
            c1.addView(Ui.divider(this));
            for (int i = 0; i < checks.length(); i++) {
                Object o = checks.opt(i);
                String id, text = null;
                Object ok;
                if (o instanceof JSONObject) { id = ((JSONObject) o).optString("id"); ok = ((JSONObject) o).opt("ok"); text = ((JSONObject) o).optString("text", null); }
                else if (o instanceof JSONArray) { id = ((JSONArray) o).optString(0); ok = ((JSONArray) o).opt(1); }
                else continue;
                boolean pass = Boolean.TRUE.equals(ok), unknown = ok == null || JSONObject.NULL.equals(ok);
                TextView t = Ui.text(this, (unknown ? "○  " : pass ? "✓  " : "✕  ") + Format.checkLabel(id) + (text != null && !text.isEmpty() ? "\n     " + text : ""),
                        13, unknown ? Ui.MUTED : pass ? Ui.GREEN : Ui.DANGER, false);
                t.setPadding(0, Ui.dp(this, 3), 0, Ui.dp(this, 3));
                c1.addView(t);
            }
        }
        col.addView(c1);
        col.addView(Ui.tiles(this,
                Ui.metric(this, "Si alcanza el objetivo", rel.has("target_net_usdt") ? Format.signedMoney(rel.optString("target_net_usdt")) : "—",
                        rel.has("target_net_pct") ? Format.pct(rel.opt("target_net_pct")) + " neto de costos" : "neto de costos", Ui.GREEN),
                Ui.metric(this, "Si toca el stop", rel.has("stop_risk_usdt") ? "−" + Format.money(rel.optString("stop_risk_usdt")) : "—",
                        rel.has("net_rr") && !rel.isNull("net_rr") ? String.format(Format.MX, "potencial/riesgo %.2f×", rel.optDouble("net_rr")) : "riesgo estimado", Ui.DANGER)));
        col.addView(Ui.caption(this, rel.optString("costs_note", "Escenarios con comisiones y spread; no incluyen funding ni deslizamiento adicional.")
                + " Son escenarios, no resultados asegurados."));
        LinearLayout c3 = Ui.card(this);
        c3.addView(Ui.label(this, "Expectativa estadística"));
        JSONObject model = rel.optJSONObject("model");
        if (model != null && model.optBoolean("available")) {
            c3.addView(Ui.h2(this, "Probabilidad del modelo: " + (model.has("probability") ? String.format(Format.MX, "%.1f %%", model.optDouble("probability") * 100) : "—")
                    + (model.has("threshold") && !model.isNull("threshold") ? String.format(Format.MX, " (umbral %.1f %%)", model.optDouble("threshold") * 100) : "")));
            c3.addView(Ui.body(this, model.optString("note", "Probabilidad calibrada del modelo candidato (no validado) de superar costos a 15 min.")));
            c3.addView(Ui.body(this, model.optString("expectation", "La expectativa del par objetivo/stop no es calculable con este modelo.")));
        } else {
            c3.addView(Ui.h2(this, "No disponible"));
            c3.addView(Ui.body(this, model != null ? model.optString("note", "La política activa no produce probabilidades.")
                    : "La política activa (reglas) no produce probabilidades: no se muestra ninguna estimación."));
        }
        col.addView(c3);
        JSONArray why = rel.optJSONArray("reasons");
        if (why != null && why.length() > 0) {
            LinearLayout c4 = Ui.card(this);
            c4.addView(Ui.label(this, "Puntos débiles detectados"));
            for (int i = 0; i < why.length(); i++) c4.addView(Ui.text(this, "• " + why.optString(i), 13, Ui.AMBER, false));
            col.addView(c4);
        }
    }
}
