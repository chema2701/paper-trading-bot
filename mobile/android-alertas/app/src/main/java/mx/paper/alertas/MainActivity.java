package mx.paper.alertas;

import android.Manifest;
import android.app.Activity;
import android.app.AlertDialog;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.view.Gravity;
import android.view.View;
import android.widget.Button;
import android.widget.FrameLayout;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.Switch;
import android.widget.TextView;

import com.google.firebase.messaging.FirebaseMessaging;

import org.json.JSONArray;
import org.json.JSONObject;

import java.util.ArrayList;
import java.util.Iterator;
import java.util.List;

/**
 * Home of the app: Inicio · Mercado · Cartera · Alertas · Ajustes.
 * The bot data comes from the encrypted remote copy (Remote); alerts from this phone's own encrypted history.
 * Read-only: no control of the bot exists here.
 */
public final class MainActivity extends Activity {
    static final String[] TABS = {"Inicio", "Mercado", "Cartera", "Alertas", "Ajustes"};
    private int tab = 0, alertFilter = 0, marketFilter = 0;
    private String openId, instrument;
    private Remote.Result remote;
    private boolean loading = false;
    private long loadingSince = 0;
    private int generation = 0;
    private android.net.ConnectivityManager.NetworkCallback netCallback;
    private final Handler handler = new Handler(Looper.getMainLooper());
    private final Runnable tick = new Runnable() {
        @Override public void run() { refresh(false); handler.postDelayed(this, 30_000); }
    };
    private ScrollView scroll;

    @Override protected void onCreate(Bundle state) {
        super.onCreate(state);
        intent(getIntent());
        Ui.blank(this);
    }

    @Override protected void onNewIntent(Intent i) {
        super.onNewIntent(i);
        intent(i);
    }

    private void intent(Intent i) {
        openId = i.getStringExtra("alert_id");
        if (i.hasExtra("tab")) tab = i.getIntExtra("tab", 0);
        if (i.hasExtra("instrument")) instrument = i.getStringExtra("instrument");
    }

    @Override protected void onResume() {
        super.onResume();
        Ui.unlock(this, () -> {
            if (openId != null) { String id = openId; openId = null; startActivity(new Intent(this, DetailActivity.class).putExtra("alert_id", id)); }
            if (checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED)
                requestPermissions(new String[]{Manifest.permission.POST_NOTIFICATIONS}, 1);
            if (remote == null) remote = Remote.cached(Store.get(this), Store.get(this).remoteConfigured() ? Remote.WAITING : Remote.NOT_CONFIGURED, null);
            render();
            handler.removeCallbacks(tick);
            handler.post(tick);
            watchNetwork();
        });
    }

    @Override protected void onPause() {
        super.onPause();
        handler.removeCallbacks(tick);
        if (netCallback != null) { try { getSystemService(android.net.ConnectivityManager.class).unregisterNetworkCallback(netCallback); } catch (Exception ignored) { } netCallback = null; }
        Ui.paused();
    }

    @Override public void onBackPressed() {
        if (instrument != null) { instrument = null; render(); return; }
        if (tab != 0) { tab = 0; render(); return; }
        super.onBackPressed();
    }

    private void refresh(boolean manual) {
        if (!Ui.unlocked()) return;
        if (loading && System.currentTimeMillis() - loadingSince < 45_000) return;   // a stuck request (network change) is abandoned after 45 s
        Store store = Store.get(this);
        loading = true;
        loadingSince = System.currentTimeMillis();
        final int gen = ++generation;
        if (manual) render();
        new Thread(() -> {
            Remote.recoverStored(this);
            Remote.Result r = Remote.fetch(this);
            runOnUiThread(() -> {
                if (gen != generation) return;                                     // superseded by a newer refresh
                loading = false;
                remote = r;
                if (manual) store.note("refresh", Remote.describe(r)[0]);
                if (!isFinishing() && Ui.unlocked()) render();
            });
        }).start();
    }

    /** When Android reports a (new) usable network, refresh at once: recovery after losing the connection. */
    private void watchNetwork() {
        if (netCallback != null) return;
        netCallback = new android.net.ConnectivityManager.NetworkCallback() {
            @Override public void onAvailable(android.net.Network network) {
                handler.postDelayed(() -> { loading = false; refresh(false); }, 1500);
            }
        };
        try { getSystemService(android.net.ConnectivityManager.class).registerDefaultNetworkCallback(netCallback); } catch (Exception e) { netCallback = null; }
    }

    // ---- shell -----------------------------------------------------------------------------------------
    private void render() {
        Ui.window(this);
        int keep = scroll != null ? scroll.getScrollY() : 0;
        LinearLayout root = Ui.column(this);
        root.setBackgroundColor(Ui.BG);
        LinearLayout header = Ui.row(this);
        header.setPadding(Ui.dp(this, 18), Ui.dp(this, 12), Ui.dp(this, 18), Ui.dp(this, 6));
        LinearLayout titles = Ui.column(this);
        titles.addView(Ui.label(this, "Paper · MEXC simulado"));
        titles.addView(Ui.title(this, instrument != null ? Format.base(instrument.substring(instrument.indexOf(':') + 1)) : TABS[tab]));
        header.addView(titles, new LinearLayout.LayoutParams(0, -2, 1));
        header.addView(statusPill());
        root.addView(header);
        scroll = new ScrollView(this);
        LinearLayout col = Ui.column(this);
        col.setPadding(Ui.dp(this, 18), Ui.dp(this, 6), Ui.dp(this, 18), Ui.dp(this, 28));
        scroll.addView(col);
        root.addView(scroll, new LinearLayout.LayoutParams(-1, 0, 1));
        root.addView(Ui.nav(this, TABS, tab, n -> { tab = n; instrument = null; scroll = null; render(); }));
        FrameLayout frame = new FrameLayout(this);
        frame.setBackgroundColor(Ui.BG);
        frame.addView(root);
        Ui.insets(frame);
        setContentView(frame);
        try {
            if (instrument != null) instrumentView(col);
            else if (tab == 0) home(col);
            else if (tab == 1) market(col);
            else if (tab == 2) portfolio(col);
            else if (tab == 3) alerts(col);
            else settings(col);
        } catch (Exception e) {
            col.addView(Ui.banner(this, "No se pudo mostrar esta sección", String.valueOf(e.getMessage()), 2));
        }
        final int y = keep;
        if (y > 0) scroll.post(() -> scroll.scrollTo(0, y));
    }

    private View statusPill() {
        if (loading) return Ui.pill(this, "Actualizando…", Ui.BLUE);
        if (remote == null) return Ui.pill(this, "Sin datos", Ui.MUTED);
        switch (remote.state) {
            case Remote.LIVE: return Ui.pill(this, "● En vivo", Ui.GREEN);
            case Remote.DELAYED: return Ui.pill(this, "Atrasado", Ui.AMBER);
            case Remote.PC_OFFLINE: return Ui.pill(this, "PC desconectada", Ui.DANGER);
            case Remote.NO_INTERNET: return Ui.pill(this, "Sin internet", Ui.AMBER);
            case Remote.REVOKED: return Ui.pill(this, "Revocado", Ui.DANGER);
            case Remote.ERROR: return Ui.pill(this, "Error", Ui.DANGER);
            case Remote.WAITING: return Ui.pill(this, "Esperando", Ui.AMBER);
            default: return Ui.pill(this, "Sin activar", Ui.MUTED);
        }
    }

    private void connection(LinearLayout col) {
        String[] d = Remote.describe(remote);
        LinearLayout b = Ui.banner(this, d[0], d[1], Remote.level(remote));
        if (remote.state != Remote.NOT_CONFIGURED && remote.state != Remote.REVOKED) {
            Button again = Ui.button(this, loading ? "Actualizando…" : "Actualizar ahora", 1);
            again.setEnabled(!loading);
            again.setOnClickListener(v -> refresh(true));
            b.addView(again);
        }
        col.addView(b);
    }

    private JSONObject snap() { return remote == null ? null : remote.snap; }

    private boolean needSnap(LinearLayout col) {
        connection(col);
        if (snap() != null) return true;
        col.addView(Ui.body(this, Store.get(this).paired() ? "Cuando la computadora publique la primera copia verás aquí el estado del bot."
                : "Primero vincula este teléfono con la computadora en Ajustes."));
        return false;
    }

    // ---- Inicio ------------------------------------------------------------------------------------------
    private void home(LinearLayout col) {
        Store store = Store.get(this);
        if (!store.paired()) {
            LinearLayout hero = Ui.card(this, Ui.GREEN);
            hero.addView(Ui.h2(this, "Conecta este teléfono con tu bot"));
            hero.addView(Ui.body(this, store.revoked() ? "La computadora revocó este teléfono. Vincúlalo de nuevo por USB." : "La vinculación se hace una vez por cable USB; después recibes avisos y consultas el bot por internet."));
            Button pair = Ui.button(this, "Vincular con la computadora", 0);
            pair.setOnClickListener(v -> startActivity(new Intent(this, PairActivity.class)));
            hero.addView(pair);
            col.addView(hero);
        }
        connection(col);
        JSONObject s = snap();
        if (s != null) {
            JSONObject total = s.optJSONObject("portfolio").optJSONObject("summary").optJSONObject("total");
            LinearLayout hero = Ui.card(this);
            hero.addView(Ui.label(this, "Patrimonio simulado"));
            hero.addView(Ui.display(this, Format.money(total.optString("equity"))));
            hero.addView(Ui.text(this, Format.pct(total.opt("return_pct")) + " desde el inicio · capital inicial " + Format.money(total.optString("initial")),
                    13, Format.signColor(total.optString("return_pct")), false));
            JSONArray eq = s.optJSONArray("equity");
            if (eq != null && eq.length() >= 2) {
                ChartView c = ChartView.sparkline(this, eq, Ui.GREEN);
                LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(-1, Ui.dp(this, 70));
                lp.topMargin = Ui.dp(this, 10);
                hero.addView(c, lp);
                hero.addView(Ui.caption(this, "Patrimonio de las últimas 24 h (muestras reales del libro simulado)."));
            }
            col.addView(hero);
            col.addView(Ui.tiles(this,
                    Ui.metric(this, "Resultado realizado", Format.signedMoney(total.optString("realized")), "operaciones cerradas", Format.signColor(total.optString("realized"))),
                    Ui.metric(this, "Sin realizar", Format.signedMoney(total.optString("unrealized")), "posiciones abiertas", Format.signColor(total.optString("unrealized"))),
                    Ui.metric(this, "Posiciones abiertas", String.valueOf(s.optJSONObject("portfolio").optJSONArray("positions").length()), "spot y futuros", Ui.TEXT),
                    Ui.metric(this, "Exposición", Format.money(sum(total.optString("invested_capital"), total.optString("margin_used"))), "invertido + margen", Ui.TEXT)));
            col.addView(Ui.section(this, "Estado del bot"));
            LinearLayout st = Ui.card(this);
            st.addView(Ui.kv(this, "Observación MEXC", s.optBoolean("observing") ? "Activa" : "Detenida", s.optBoolean("observing") ? Ui.GREEN : Ui.AMBER));
            JSONObject markets = s.optJSONObject("markets");
            for (String m : new String[]{"spot", "futures"}) {
                JSONObject mk = markets == null ? null : markets.optJSONObject(m);
                if (mk == null) continue;
                String state = mk.optBoolean("entries") ? "Opera (entradas y salidas)" : mk.optBoolean("session") ? "Solo gestiona salidas" : "Detenida";
                st.addView(Ui.kv(this, "Simulación " + ("spot".equals(m) ? "spot" : "futuros"), state, mk.optBoolean("entries") ? Ui.GREEN : Ui.TEXT));
            }
            st.addView(Ui.kv(this, "Fuente de datos", s.optBoolean("real_data") ? "MEXC real (público)" : "Prueba / sin red", s.optBoolean("real_data") ? Ui.TEXT : Ui.AMBER));
            st.addView(Ui.kv(this, "Modo", "Simulación local · sin dinero real"));
            col.addView(st);
        }
        col.addView(Ui.section(this, "Avisos recientes"));
        int shown = 0;
        for (Store.Row r : store.list(40)) {
            if (!Format.isSignal(r.kind)) continue;
            col.addView(alertCard(r));
            if (++shown >= 3) break;
        }
        if (shown == 0) col.addView(Ui.body(this, "Todavía no hay avisos. En modo selectivo solo llegan las oportunidades destacadas, los riesgos importantes y el seguimiento de lo anunciado."));
        Button all = Ui.button(this, "Ver todas las alertas", 1);
        all.setOnClickListener(v -> { tab = 3; render(); });
        col.addView(all);
    }

    private static String sum(String a, String b) {
        try { return new java.math.BigDecimal(a.isEmpty() ? "0" : a).add(new java.math.BigDecimal(b.isEmpty() ? "0" : b)).toPlainString(); } catch (Exception e) { return a; }
    }

    // ---- Mercado ----------------------------------------------------------------------------------------
    private void market(LinearLayout col) {
        if (!needSnap(col)) return;
        JSONObject s = snap();
        String[] filters = {"Todos", "Con posición", "Operables", "Spot", "Futuros"};
        col.addView(Ui.chips(this, filters, marketFilter, n -> { marketFilter = n; render(); }));
        JSONArray assets = s.optJSONArray("assets");
        JSONObject charts = s.optJSONObject("charts");
        int shown = 0;
        for (int i = 0; assets != null && i < assets.length(); i++) {
            JSONObject a = assets.optJSONObject(i);
            if (marketFilter == 1 && !a.optBoolean("held")) continue;
            if (marketFilter == 2 && !a.optBoolean("operable")) continue;
            if (marketFilter == 3 && !"spot".equals(a.optString("market"))) continue;
            if (marketFilter == 4 && !"futures".equals(a.optString("market"))) continue;
            if (++shown > 60) break;
            LinearLayout card = Ui.card(this, a.optBoolean("held") ? Ui.VIOLET : 0);
            LinearLayout top = Ui.row(this);
            LinearLayout left = Ui.column(this);
            left.addView(Ui.h2(this, Format.base(a.optString("symbol"))));
            left.addView(Ui.caption(this, ("spot".equals(a.optString("market")) ? "Spot" : "Futuros") + " · " + a.optString("status")));
            top.addView(left, new LinearLayout.LayoutParams(0, -2, 1));
            JSONArray pts = charts == null ? null : charts.optJSONArray(a.optString("market") + ":" + a.optString("symbol"));
            if (pts != null && pts.length() >= 2) top.addView(ChartView.sparkline(this, pts, Ui.GREEN), new LinearLayout.LayoutParams(Ui.dp(this, 90), Ui.dp(this, 36)));
            LinearLayout right = Ui.column(this);
            right.setGravity(Gravity.END);
            right.addView(Ui.text(this, Format.num(mid(a)), 15, Ui.TEXT, true));
            right.addView(Ui.caption(this, a.optString("quote_at").isEmpty() ? "sin cotización" : Format.time(a.optString("quote_at"))));
            LinearLayout.LayoutParams rp = new LinearLayout.LayoutParams(-2, -2);
            rp.leftMargin = Ui.dp(this, 10);
            top.addView(right, rp);
            card.addView(top);
            String decision = a.optString("decision", "");
            if (!decision.isEmpty() && !"null".equals(decision)) {
                JSONArray dr = a.optJSONArray("decision_reasons");
                card.addView(Ui.text(this, "Decisión: " + decision + (dr != null && dr.length() > 0 ? " · " + dr.optString(0) : ""), 12.5f, Ui.MUTED, false));
            }
            final String key = a.optString("market") + ":" + a.optString("symbol");
            card.setOnClickListener(v -> { instrument = key; scroll = null; render(); });
            col.addView(card);
        }
        if (shown == 0) col.addView(Ui.body(this, "Ningún instrumento en este filtro."));
        learning(col, s);
    }

    private static String mid(JSONObject a) {
        try { return new java.math.BigDecimal(a.getString("bid")).add(new java.math.BigDecimal(a.getString("ask"))).divide(new java.math.BigDecimal(2)).toPlainString(); }
        catch (Exception e) { return a.optString("bid", "—"); }
    }

    private void instrumentView(LinearLayout col) {
        Button back = Ui.button(this, "← Volver a Mercado", 3);
        back.setGravity(Gravity.START | Gravity.CENTER_VERTICAL);
        back.setOnClickListener(v -> { instrument = null; render(); });
        col.addView(back);
        if (!needSnap(col)) return;
        JSONObject s = snap();
        JSONObject a = null;
        JSONArray assets = s.optJSONArray("assets");
        for (int i = 0; assets != null && i < assets.length(); i++) {
            JSONObject x = assets.optJSONObject(i);
            if (instrument.equals(x.optString("market") + ":" + x.optString("symbol"))) a = x;
        }
        if (a == null) { col.addView(Ui.body(this, "Este instrumento no está en la copia actual del bot (puede haber salido del universo observado).")); return; }
        LinearLayout hero = Ui.card(this);
        hero.addView(Ui.label(this, ("spot".equals(a.optString("market")) ? "MEXC spot · " : "MEXC futuros perpetuos · ") + a.optString("symbol")));
        hero.addView(Ui.display(this, Format.num(mid(a))));
        hero.addView(Ui.caption(this, "Compra " + Format.num(a.optString("ask")) + " · venta " + Format.num(a.optString("bid")) + " · cotización " + Format.time(a.optString("quote_at"))));
        JSONObject charts = s.optJSONObject("charts");
        JSONArray pts = charts == null ? null : charts.optJSONArray(instrument);
        if (pts != null && pts.length() >= 2) {
            hero.addView(new ChartView(this, ChartView.times(pts), ChartView.values(pts), null, "Cierres reales de 1 min · últimas 2 h", false), new LinearLayout.LayoutParams(-1, Ui.dp(this, 220)));
            hero.addView(Ui.caption(this, "Datos de la copia de las " + Format.clock(remote.updatedAt) + (remote.state == Remote.LIVE ? " (en vivo)." : " — no es en vivo.")));
        } else hero.addView(Ui.caption(this, "Sin gráfica en esta copia (solo se incluyen las posiciones y los instrumentos principales)."));
        col.addView(hero);
        LinearLayout d = Ui.card(this);
        d.addView(Ui.label(this, "Decisión del bot"));
        d.addView(Ui.h2(this, a.optString("decision", "—").replace("null", "—")));
        JSONArray dr = a.optJSONArray("decision_reasons");
        for (int i = 0; dr != null && i < dr.length(); i++) d.addView(Ui.body(this, "• " + dr.optString(i)));
        d.addView(Ui.kv(this, "Política", a.optString("decision_policy", "—")));
        d.addView(Ui.kv(this, "Hora de la decisión", Format.time(a.optString("decision_at"))));
        d.addView(Ui.kv(this, "Estado", a.optString("status")));
        JSONArray rs = a.optJSONArray("reasons");
        if (rs != null && rs.length() > 0) d.addView(Ui.kv(this, "Notas", rs.optString(0)));
        JSONObject p = a.optJSONObject("probabilities");
        if (p != null && p.length() > 0) {
            StringBuilder sb = new StringBuilder();
            for (Iterator<String> it = p.keys(); it.hasNext(); ) { String k = it.next(); sb.append(k).append(": ").append(String.format(Format.MX, "%.1f %%", p.optDouble(k) * 100)).append("  "); }
            d.addView(Ui.kv(this, "Probabilidades del modelo", sb.toString().trim()));
            d.addView(Ui.caption(this, "Probabilidad calibrada de superar costos a 15 min según el modelo candidato (no validado)."));
        } else d.addView(Ui.kv(this, "Probabilidades", "No aplica: la política activa no las produce"));
        if (a.has("volume24") && !a.isNull("volume24")) d.addView(Ui.kv(this, "Volumen 24 h", Format.money(a.optString("volume24"))));
        if (a.has("spread_bps") && !a.isNull("spread_bps")) d.addView(Ui.kv(this, "Spread", Format.num(a.optString("spread_bps")) + " bps"));
        col.addView(d);
    }

    private void learning(LinearLayout col, JSONObject s) {
        col.addView(Ui.section(this, "Aprendizaje y modelo"));
        LinearLayout c = Ui.card(this);
        JSONObject markets = s.optJSONObject("markets");
        for (String m : new String[]{"spot", "futures"}) {
            JSONObject mk = markets == null ? null : markets.optJSONObject(m);
            JSONObject dec = mk == null ? null : mk.optJSONObject("decider");
            c.addView(Ui.kv(this, "Decide en " + ("spot".equals(m) ? "spot" : "futuros"), dec != null ? dec.optString("label", dec.optString("id")) : mk == null ? "—" : mk.optString("policy")));
        }
        JSONObject l = s.optJSONObject("learning");
        if (l != null) {
            c.addView(Ui.divider(this));
            c.addView(Ui.kv(this, "Fase del aprendizaje", l.optString("phase", "—")));
            if (l.has("runs")) c.addView(Ui.kv(this, "Ciclos ejecutados", l.optString("runs")));
            if (Format.has(l, "last_cycle_at")) c.addView(Ui.kv(this, "Último ciclo", Format.dateTime(l.optString("last_cycle_at"))));
            if (Format.has(l, "next_cycle_at")) c.addView(Ui.kv(this, "Próximo ciclo", Format.dateTime(l.optString("next_cycle_at"))));
            if (Format.has(l, "wait_reason")) c.addView(Ui.caption(this, l.optString("wait_reason")));
            if (Format.has(l, "error")) c.addView(Ui.text(this, l.optString("error"), 12, Ui.DANGER, false));
        }
        c.addView(Ui.caption(this, "Ningún modelo está validado científicamente; todo opera en simulación."));
        col.addView(c);
    }

    // ---- Cartera ----------------------------------------------------------------------------------------
    private void portfolio(LinearLayout col) {
        if (!needSnap(col)) return;
        JSONObject s = snap();
        JSONObject summary = s.optJSONObject("portfolio").optJSONObject("summary");
        JSONObject total = summary.optJSONObject("total");
        LinearLayout hero = Ui.card(this);
        hero.addView(Ui.label(this, "Patrimonio simulado total"));
        hero.addView(Ui.display(this, Format.money(total.optString("equity"))));
        hero.addView(Ui.text(this, Format.dec(total.optString("return_pct"), 3, true) + " % · realizado " + Format.usdt4(total.optString("realized"), true) + " · sin realizar "
                + Format.usdt4(total.optString("unrealized"), true), 13, Format.signColor(total.optString("return_pct")), false));
        JSONArray eq = s.optJSONArray("equity");
        if (eq != null && eq.length() >= 2) hero.addView(new ChartView(this, ChartView.times(eq), ChartView.values(eq), null, "Patrimonio · últimas 24 h", false), new LinearLayout.LayoutParams(-1, Ui.dp(this, 200)));
        if (!summary.optBoolean("valuation_complete", true)) hero.addView(Ui.text(this, summary.optInt("stale_positions") + " posición(es) sin cotización vigente: su valoración no es actual.", 12, Ui.AMBER, false));
        col.addView(hero);
        col.addView(Ui.tiles(this,
                Ui.metric(this, "Efectivo disponible", Format.money(total.optString("cash_available")), null, Ui.TEXT),
                Ui.metric(this, "Capital invertido", Format.money(total.optString("invested_capital")), "spot", Ui.TEXT),
                Ui.metric(this, "Margen usado", Format.money(total.optString("margin_used")), "futuros", Ui.TEXT),
                Ui.metric(this, "Capital inicial", Format.money(total.optString("initial")), null, Ui.TEXT)));
        JSONObject per = summary.optJSONObject("markets");
        for (String m : new String[]{"spot", "futures"}) {
            JSONObject x = per == null ? null : per.optJSONObject(m);
            if (x == null) continue;
            LinearLayout c = Ui.card(this);
            c.addView(Ui.label(this, "spot".equals(m) ? "Cuenta spot simulada" : "Cuenta de futuros simulada"));
            c.addView(Ui.kv(this, "Patrimonio", Format.money(x.optString("equity"))));
            c.addView(Ui.kv(this, "Efectivo / disponible", Format.money(x.optString("cash")) + " / " + Format.money(x.optString("available"))));
            if ("spot".equals(m)) c.addView(Ui.kv(this, "Invertido", Format.usdt4(x.optString("invested"), false)));
            else c.addView(Ui.kv(this, "Margen usado", Format.usdt4(x.optString("margin_used"), false)));
            c.addView(Ui.kv(this, "Realizado", Format.usdt4(x.optString("realized"), true), Format.signColor(x.optString("realized"))));
            c.addView(Ui.kv(this, "Sin realizar", Format.usdt4(x.optString("unrealized"), true), Format.signColor(x.optString("unrealized"))));
            c.addView(Ui.kv(this, "Comisiones pagadas", Format.usdt4(x.optString("fees_paid"), false)));
            if ("futures".equals(m)) {
                c.addView(Ui.kv(this, "Funding", Format.usdt4(x.optString("funding"), true)));
                c.addView(Ui.kv(this, "Liquidaciones", Format.usdt4(x.optString("liquidations"), true)));
            }
            c.addView(Ui.kv(this, "Posiciones (valoradas)", x.optInt("positions") + " (" + x.optInt("valued") + ")"));
            c.addView(Ui.kv(this, "Contabilidad", x.optBoolean("accounting_ok") ? "Cuadra" : "Revisar en la computadora", x.optBoolean("accounting_ok") ? Ui.GREEN : Ui.DANGER));
            col.addView(c);
        }
        col.addView(Ui.section(this, "Posiciones abiertas"));
        JSONArray raw = s.optJSONObject("portfolio").optJSONArray("positions");
        List<JSONObject> pos = new ArrayList<>();
        for (int i = 0; raw != null && i < raw.length(); i++) pos.add(raw.optJSONObject(i));
        // same order as the PC dashboard: market, then opening time
        pos.sort((a, b) -> { int m = a.optString("market").compareTo(b.optString("market")); return m != 0 ? m : a.optString("opened_at").compareTo(b.optString("opened_at")); });
        if (pos.isEmpty()) col.addView(Ui.body(this, "Sin posiciones simuladas abiertas."));
        else col.addView(Ui.caption(this, pos.size() + " posición(es). Mismos datos y orden que la tabla de posiciones MEXC del dashboard (Mercado). Gris = sin valoración vigente."));
        JSONObject charts = s.optJSONObject("charts");
        for (JSONObject p : pos) {
            LinearLayout c = Ui.card(this, Ui.VIOLET);
            LinearLayout top = Ui.row(this);
            LinearLayout l = Ui.column(this);
            l.addView(Ui.h2(this, Format.base(p.optString("symbol")) + " · " + ("short".equals(p.optString("direction")) ? "corto" : "largo")));
            l.addView(Ui.caption(this, ("spot".equals(p.optString("market")) ? "Spot" : "Futuros " + p.optString("leverage") + "x") + " · abierta " + Format.shortDateIso(p.optString("opened_at"))));
            top.addView(l, new LinearLayout.LayoutParams(0, -2, 1));
            LinearLayout r = Ui.column(this);
            r.setGravity(Gravity.END);
            boolean reliable = p.optBoolean("reliable");
            r.addView(Ui.text(this, Format.has(p, "unrealized") ? Format.usdt4(p.optString("unrealized"), true) : "—", 15, reliable ? Format.signColor(p.optString("unrealized")) : Ui.MUTED, true));
            r.addView(Ui.caption(this, Format.has(p, "pct") ? Format.dec(p.optString("pct"), 2, true) + " %" : "—"));
            top.addView(r);
            c.addView(top);
            JSONArray pts = charts == null ? null : charts.optJSONArray(p.optString("market") + ":" + p.optString("symbol"));
            if (pts != null && pts.length() >= 2) {
                List<ChartView.Line> lines = new ArrayList<>();
                double stop = ChartView.parse(p.opt("stop")), take = ChartView.parse(p.opt("take")), entry = ChartView.parse(p.opt("entry_price"));
                if (Double.isFinite(take)) lines.add(new ChartView.Line(take, "Objetivo", Ui.GREEN));
                if (Double.isFinite(stop)) lines.add(new ChartView.Line(stop, "Stop", Ui.DANGER));
                if (Double.isFinite(entry)) lines.add(new ChartView.Line(entry, "Entrada", Ui.BLUE));
                c.addView(new ChartView(this, ChartView.times(pts), ChartView.values(pts), lines, "MEXC · últimas 2 h", false), new LinearLayout.LayoutParams(-1, Ui.dp(this, 170)));
            }
            c.addView(Ui.kv(this, "Cantidad", p.optString("qty") + (p.optBoolean("dust") ? " · residuo no vendible" : ""), p.optBoolean("dust") ? Ui.MUTED : Ui.TEXT));
            if (p.optBoolean("dust")) c.addView(Ui.caption(this, "Por debajo del mínimo de venta de MEXC: sigue en el libro y en el patrimonio, no genera órdenes."));
            c.addView(Ui.kv(this, "Entrada", Format.dec(p.optString("entry_price"), 6, false)));
            c.addView(Ui.kv(this, "Valoración (salida)", Format.has(p, "valuation_price") ? Format.dec(p.optString("valuation_price"), 6, false) + (reliable ? "" : " · antigua") : "sin precio", reliable ? Ui.TEXT : Ui.MUTED));
            c.addView(Ui.kv(this, "Stop / objetivo", Format.num(p.optString("stop")) + " / " + Format.num(p.optString("take"))));
            c.addView(Ui.kv(this, "Nominal", Format.usdt4(p.optString("nominal"), false)));
            if (Format.has(p, "margin")) c.addView(Ui.kv(this, "Margen", Format.money(p.optString("margin"))));
            if (Format.has(p, "liquidation_estimate")) c.addView(Ui.kv(this, "Liquidación estimada", Format.num(p.optString("liquidation_estimate"))));
            c.addView(Ui.kv(this, "Comisiones pagadas", Format.dec(p.optString("fees_paid"), 6, false) + " USDT"));
            c.addView(Ui.kv(this, "Comisión de cierre estimada", Format.has(p, "close_fee_estimated") ? Format.dec(p.optString("close_fee_estimated"), 6, false) + " USDT" : "—"));
            if ("futures".equals(p.optString("market"))) c.addView(Ui.kv(this, "Financiación", Format.has(p, "funding_paid") ? Format.dec(p.optString("funding_paid"), 6, true) + " USDT" : "n/a"));
            col.addView(c);
        }
        col.addView(Ui.section(this, "Órdenes, ejecuciones y costos"));
        JSONObject markets = s.optJSONObject("markets");
        int shown = 0;
        for (String m : new String[]{"spot", "futures"}) {
            JSONObject mk = markets == null ? null : markets.optJSONObject(m);
            JSONArray fills = mk == null ? null : mk.optJSONArray("fills");
            for (int i = 0; fills != null && i < fills.length() && i < 15; i++) {
                JSONObject f = fills.optJSONObject(i);
                LinearLayout c = Ui.card(this);
                LinearLayout top = Ui.row(this);
                top.addView(Ui.text(this, Format.base(f.optString("symbol")) + " · " + Format.side(f.optString("direction")) + " · " + ("spot".equals(m) ? "spot" : "futuros"), 14, Ui.TEXT, true), new LinearLayout.LayoutParams(0, -2, 1));
                top.addView(Ui.caption(this, Format.dateTime(f.optString("at"))));
                c.addView(top);
                c.addView(Ui.kv(this, "Cantidad × precio", Format.num(f.optString("qty")) + " × " + Format.num(f.optString("price"))));
                c.addView(Ui.kv(this, "Comisión", Format.dec(f.optString("fee"), 8, false) + " USDT (" + f.optString("liquidity") + ")"));
                if (Format.has(f, "realized") && !"0".equals(f.optString("realized"))) c.addView(Ui.kv(this, "Realizado", Format.usdt4(f.optString("realized"), true), Format.signColor(f.optString("realized"))));
                col.addView(c);
                shown++;
            }
        }
        if (shown == 0) col.addView(Ui.body(this, "Sin ejecuciones simuladas recientes."));
        int orders = 0;
        LinearLayout oc = Ui.card(this);
        oc.addView(Ui.label(this, "Últimas órdenes simuladas"));
        for (String m : new String[]{"spot", "futures"}) {
            JSONObject mk = markets == null ? null : markets.optJSONObject(m);
            JSONArray os = mk == null ? null : mk.optJSONArray("orders");
            for (int i = 0; os != null && i < os.length() && i < 10; i++) {
                JSONObject o = os.optJSONObject(i);
                oc.addView(Ui.kv(this, Format.base(o.optString("symbol")) + " · " + o.optString("origin"), o.optString("status") + " · " + Format.hm(o.optString("created_at"))));
                orders++;
            }
        }
        if (orders > 0) col.addView(oc);
    }

    // ---- Alertas ------------------------------------------------------------------------------------------
    private LinearLayout alertCard(Store.Row r) {
        JSONObject p = r.payload;
        boolean expired = "opportunity".equals(r.kind) && (r.expiredOnArrival || Format.expired(p));
        int accent = expired ? Ui.MUTED : Format.accent(p);
        LinearLayout card = Ui.card(this, (accent & 0x00FFFFFF) | 0x66000000);
        LinearLayout tags = Ui.row(this);
        tags.addView(Ui.pill(this, Format.kindLabel(r.kind) + (expired ? " · caducada" : ""), accent));
        TextView when = Ui.caption(this, Format.shortDate(r.receivedAt));
        when.setGravity(Gravity.END);
        tags.addView(when, new LinearLayout.LayoutParams(0, -2, 1));
        card.addView(tags);
        card.addView(Ui.gap(this, 6));
        card.addView(Ui.text(this, Format.title(p), 16.5f, Ui.TEXT, true));
        TextView body = Ui.text(this, Format.summary(p), 13.5f, Ui.MUTED, false);
        body.setMaxLines(3);
        body.setEllipsize(android.text.TextUtils.TruncateAt.END);
        card.addView(body);
        if (ChartView.available(p)) {
            LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(-1, Ui.dp(this, 54));
            lp.topMargin = Ui.dp(this, 8);
            card.addView(ChartView.sparkline(this, ChartView.points(p), accent), lp);
        }
        card.addView(Ui.text(this, Format.isSignal(r.kind) ? "Ver análisis →" : "Ver detalle →", 12.5f, Ui.BLUE, true));
        card.setOnClickListener(v -> startActivity(new Intent(this, DetailActivity.class).putExtra("alert_id", r.id)));
        return card;
    }

    private void alerts(LinearLayout col) {
        Store store = Store.get(this);
        String[] filters = {"Todas", "Oportunidades", "Simuladas", "Riesgo", "Sistema"};
        String[] keys = {null, "oportunidad", "ejecución", "riesgo", "sistema"};
        col.addView(Ui.chips(this, filters, alertFilter, n -> { alertFilter = n; render(); }));
        col.addView(Ui.caption(this, "Recibidas en este teléfono (historial cifrado local). Las oportunidades no son operaciones: el bot no ejecutó nada."));
        col.addView(Ui.gap(this, 8));
        int shown = 0;
        for (Store.Row r : store.list(300)) {
            if (keys[alertFilter] != null && !keys[alertFilter].equals(Format.importance(r.payload))) continue;
            col.addView(alertCard(r));
            if (++shown >= 120) break;
        }
        if (shown == 0) col.addView(Ui.body(this, "Sin avisos en este filtro."));
        JSONObject s = snap();
        if (s == null || s.optJSONObject("alerts") == null) return;
        JSONObject al = s.optJSONObject("alerts");
        col.addView(Ui.section(this, "Registro del bot (incluye lo no notificado)"));
        JSONObject counts = al.optJSONObject("counts");
        if (counts != null) col.addView(Ui.caption(this, "Últimas 24 h: " + counts.optInt("notified_24h") + " enviadas al teléfono · " + counts.optInt("dashboard_only_24h")
                + " solo en el dashboard. Copia de las " + Format.clock(remote.updatedAt) + "."));
        JSONArray recent = al.optJSONArray("recent");
        LinearLayout c = Ui.card(this);
        for (int i = 0; recent != null && i < recent.length() && i < 25; i++) {
            JSONObject a = recent.optJSONObject(i);
            String head = a.optString("headline", a.optString("title", a.optString("instrument", "")));
            c.addView(Ui.text(this, Format.hm(a.optString("created_at")) + " · " + Format.kindLabel(a.optString("kind")), 11.5f, Ui.SUBTLE, true));
            c.addView(Ui.text(this, head.isEmpty() || "null".equals(head) ? a.optString("symbol") : head, 13.5f, Ui.TEXT, false));
            c.addView(Ui.text(this, a.optString("status"), 12, a.optString("status").startsWith("solo dashboard") ? Ui.MUTED : Ui.GREEN, false));
            c.addView(Ui.divider(this));
        }
        col.addView(c);
        JSONArray ev = al.optJSONArray("evaluations");
        if (ev != null && ev.length() > 0) {
            col.addView(Ui.section(this, "Motivos de selección y descarte"));
            LinearLayout e = Ui.card(this);
            for (int i = 0; i < ev.length() && i < 25; i++) {
                JSONObject x = ev.optJSONObject(i);
                String decision = x.optString("decision");
                int color = "notificada".equals(decision) ? Ui.GREEN : "conviene evitar".equals(decision) ? Ui.DANGER : Ui.AMBER;
                e.addView(Ui.text(this, Format.base(x.optString("symbol")) + " · " + decision + (x.has("score") && !x.isNull("score") ? " · relevancia " + x.optString("score") : ""), 13.5f, color, true));
                JSONArray rs = x.optJSONArray("reasons");
                String why = Format.has(x, "reason") ? x.optString("reason") : rs != null && rs.length() > 0 ? rs.optString(0) : "";
                if (!why.isEmpty()) e.addView(Ui.text(this, why, 12, Ui.MUTED, false));
                e.addView(Ui.divider(this));
            }
            col.addView(e);
        }
    }

    // ---- Ajustes ------------------------------------------------------------------------------------------
    private void settings(LinearLayout col) {
        Store store = Store.get(this);
        LinearLayout pair = Ui.card(this);
        pair.addView(Ui.label(this, "Vinculación"));
        if (store.paired()) {
            pair.addView(Ui.h2(this, "Teléfono vinculado"));
            pair.addView(Ui.kv(this, "Identificador", store.deviceId()));
            pair.addView(Ui.kv(this, "Computadora", store.serverName()));
            if (store.tokenChanged()) pair.addView(Ui.text(this, "Firebase renovó el token de notificaciones: sincroniza por USB para que la computadora lo conozca.", 12.5f, Ui.AMBER, false));
        } else {
            pair.addView(Ui.h2(this, store.revoked() ? "Revocado por la computadora" : "Sin vincular"));
            Button b = Ui.button(this, "Vincular con la computadora", 0);
            b.setOnClickListener(v -> startActivity(new Intent(this, PairActivity.class)));
            pair.addView(b);
        }
        col.addView(pair);

        LinearLayout rem = Ui.card(this);
        rem.addView(Ui.label(this, "Dashboard remoto (por internet, solo lectura)"));
        if (remote != null) { String[] d = Remote.describe(remote); rem.addView(Ui.h2(this, d[0])); if (!d[1].isEmpty()) rem.addView(Ui.body(this, d[1])); }
        if (store.remoteConfigured()) {
            rem.addView(Ui.kv(this, "Activo desde", Format.shortDate(store.remoteSince())));
            rem.addView(Ui.kv(this, "Proyecto", store.remoteProject()));
            Button now = Ui.button(this, "Actualizar ahora", 1);
            now.setOnClickListener(v -> refresh(true));
            rem.addView(now);
            Button off = Ui.button(this, "Quitar el acceso remoto de este teléfono", 2);
            off.setOnClickListener(v -> new AlertDialog.Builder(this).setTitle("Quitar acceso remoto")
                    .setMessage("Se borrará la sesión de Firebase y la copia guardada en este teléfono. Para revocarlo también en la nube usa «Revocar acceso remoto» en el dashboard.")
                    .setPositiveButton("Quitar", (dd, w) -> { store.clearRemote("Quitado en este teléfono."); store.note("remote", "Acceso remoto quitado en el teléfono"); remote = Remote.fetch(this); render(); })
                    .setNegativeButton("Cancelar", null).show());
            rem.addView(off);
        }
        String n = store.note("refresh");
        if (n != null) rem.addView(Ui.caption(this, "Última actualización manual: " + n));
        n = store.note("remote");
        if (n != null) rem.addView(Ui.caption(this, n));
        col.addView(rem);

        LinearLayout priv = Ui.card(this);
        priv.addView(Ui.label(this, "Privacidad"));
        priv.addView(Ui.body(this, "La app pide huella o el bloqueo del teléfono al abrirse y tras 60 s fuera. Puedes tomar capturas de pantalla dentro de la app; "
                + "la miniatura de aplicaciones recientes permanece oculta."));
        Switch lock = new Switch(this);
        lock.setText("Mostrar detalles en la pantalla bloqueada");
        lock.setTextColor(Ui.TEXT);
        lock.setChecked(store.lockscreenDetails());
        lock.setOnCheckedChangeListener((b, on) -> store.setLockscreenDetails(on));
        priv.addView(lock);
        priv.addView(Ui.caption(this, "Si está desactivado, en la pantalla bloqueada solo aparece «Alerta del bot (simulación)». El dashboard de la computadora también envía esta preferencia con cada aviso."));
        Button notif = Ui.button(this, "Ajustes de notificaciones de Android", 1);
        notif.setOnClickListener(v -> startActivity(new Intent(android.provider.Settings.ACTION_APP_NOTIFICATION_SETTINGS).putExtra(android.provider.Settings.EXTRA_APP_PACKAGE, getPackageName())));
        priv.addView(notif);
        col.addView(priv);

        JSONObject s = snap();
        JSONObject rel = s == null || s.optJSONObject("alerts") == null ? null : s.optJSONObject("alerts").optJSONObject("relevance");
        if (rel != null) {
            LinearLayout f = Ui.card(this);
            f.addView(Ui.label(this, "Filtro de avisos (se ajusta en el dashboard)"));
            f.addView(Ui.body(this, rel.optString("note")));
            JSONArray ex = rel.optJSONArray("explained");
            for (int i = 0; ex != null && i < ex.length(); i++) {
                JSONObject x = ex.optJSONObject(i);
                f.addView(Ui.kv(this, x.optString("key").replace('_', ' '), x.optString("value")));
                f.addView(Ui.caption(this, x.optString("text")));
            }
            col.addView(f);
        }

        if (store.paired()) {
            LinearLayout usb = Ui.card(this);
            usb.addView(Ui.label(this, "Cable USB (opcional)"));
            TextView note = Ui.body(this, store.note("usb") == null ? "Confirma a la computadora qué avisos llegaron y renueva el token si Firebase lo cambió." : store.note("usb"));
            Button sync = Ui.button(this, "Sincronizar por USB", 1);
            sync.setOnClickListener(v -> {
                sync.setEnabled(false);
                note.setText("Sincronizando…");
                new Thread(() -> {
                    String text;
                    try {
                        if (store.tokenChanged()) {
                            String token = com.google.android.gms.tasks.Tasks.await(FirebaseMessaging.getInstance().getToken(), 20, java.util.concurrent.TimeUnit.SECONDS);
                            Net.renewToken(store, token, 4000);
                        }
                        text = "Confirmadas " + Net.ack(store, 4000) + " alerta(s) a la computadora.";
                    } catch (Exception e) { text = "No se pudo sincronizar por USB. Comprueba el cable y «Reabrir túnel USB» en el dashboard."; }
                    store.note("usb", text);
                    runOnUiThread(() -> { note.setText(store.note("usb")); sync.setEnabled(true); });
                }).start();
            });
            usb.addView(sync);
            usb.addView(note);
            Button web = Ui.button(this, "Panel completo por USB (avanzado)", 3);
            web.setOnClickListener(v -> startActivity(new Intent(this, DashboardActivity.class)));
            usb.addView(web);
            col.addView(usb);
            Button forget = Ui.button(this, "Desvincular este teléfono", 2);
            forget.setOnClickListener(v -> new AlertDialog.Builder(this).setTitle("Desvincular")
                    .setMessage("Dejarás de recibir avisos y se quitará el acceso remoto en este teléfono. Revoca también este teléfono en el dashboard.")
                    .setPositiveButton("Desvincular", (d, w) -> {
                        store.clearRemote("Teléfono desvinculado.");
                        store.forget(false);
                        try { FirebaseMessaging.getInstance().deleteToken(); } catch (Exception ignored) { }
                        remote = Remote.fetch(this);
                        render();
                    }).setNegativeButton("Cancelar", null).show());
            col.addView(Ui.gap(this, 6));
            col.addView(forget);
        }
        col.addView(Ui.gap(this, 10));
        String version = "";
        try { version = getPackageManager().getPackageInfo(getPackageName(), 0).versionName; } catch (Exception ignored) { }
        col.addView(Ui.caption(this, "Alertas Paper " + version + " · simulación local, sin dinero real · sin control remoto del bot."));
    }
}
