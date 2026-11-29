package mx.paper.alertas;

import org.json.JSONArray;
import org.json.JSONObject;

import java.math.BigDecimal;
import java.text.NumberFormat;
import java.text.SimpleDateFormat;
import java.util.ArrayList;
import java.util.Date;
import java.util.List;
import java.util.Locale;

/** Spanish texts. Every value shown comes from the computer; nothing is computed into a forecast or invented here. */
public final class Format {
    public static final Locale MX = new Locale("es", "MX");
    public static final String MANUAL_NOTE = "El bot no sigue operaciones manuales: si operas por tu cuenta a partir de este aviso, "
            + "no recibirás su salida. Las salidas que se avisan son solo de posiciones SIMULADAS del bot.";
    public static final String DISCLAIMER = "Estrategia experimental en simulación local: no está validada ni demostrada rentable. "
            + "No es una recomendación de inversión.";

    public static String kindLabel(String kind) {
        switch (kind) {
            case "opportunity": return "Oportunidad · no ejecutada";
            case "sim_entry": return "Entrada simulada ejecutada";
            case "sim_exit": return "Salida simulada";
            case "risk": return "Aviso de riesgo";
            case "test": return "Prueba · no es una señal";
            case "pairing": return "Vinculación";
            case "revoked": return "Revocación";
            case "remote_access": return "Acceso remoto";
            default: return kind;
        }
    }

    public static boolean isSignal(String kind) {
        return "opportunity".equals(kind) || "sim_entry".equals(kind) || "sim_exit".equals(kind) || "risk".equals(kind);
    }

    /** riesgo | oportunidad | ejecución | sistema (old alerts without the field are classified by kind). */
    public static String importance(JSONObject a) {
        String imp = a.optString("importance", "");
        if (!imp.isEmpty()) return imp;
        String kind = a.optString("kind");
        if ("risk".equals(kind) || "liquidation".equals(a.optString("exit_reason"))) return "riesgo";
        if ("opportunity".equals(kind)) return "oportunidad";
        if ("sim_entry".equals(kind) || "sim_exit".equals(kind)) return "ejecución";
        return "sistema";
    }

    public static int accent(JSONObject a) {
        switch (importance(a)) {
            case "riesgo": return Ui.DANGER;
            case "oportunidad": return Ui.GREEN;
            case "ejecución": return Ui.VIOLET;
            default: return Ui.MUTED;
        }
    }

    public static String market(JSONObject a) {
        return "spot".equals(a.optString("market")) ? "Spot" : "futures".equals(a.optString("market")) ? "Futuros" : "";
    }

    public static String base(String symbol) {
        for (String s : new String[]{"_USDT", "USDT", "_USDC"}) if (symbol.endsWith(s) && symbol.length() > s.length()) return symbol.substring(0, symbol.length() - s.length());
        return symbol;
    }

    /** Natural title. Uses the computer's headline when present (new alerts), else builds it (old alerts). */
    public static String title(JSONObject a) {
        String headline = a.optString("headline", "");
        if (!headline.isEmpty()) return headline;
        String kind = a.optString("kind");
        if (!isSignal(kind)) return a.optString("title", kindLabel(kind));
        String name = base(a.optString("symbol"));
        String t = "opportunity".equals(kind) ? name + ": movimiento " + ("open_short".equals(a.optString("action")) ? "bajista" : "alcista") + " detectado"
                : "sim_entry".equals(kind) ? "La simulación abrió " + name : "sim_exit".equals(kind) ? "La simulación cerró " + name : a.optString("title", "Aviso de riesgo");
        return (a.optBoolean("test") ? "[PRUEBA] " : "") + t;
    }

    /** Natural body; old alerts get a factual summary. */
    public static String summary(JSONObject a) {
        String body = a.optString("body", "");
        if (!body.isEmpty()) return body;
        String kind = a.optString("kind");
        if (!isSignal(kind)) return a.optString("text", "");
        StringBuilder s = new StringBuilder();
        s.append(market(a)).append(" · ").append(num(a, "notional_usdt")).append(" USDT · referencia ").append(num(a, "price"));
        if ("sim_exit".equals(kind)) {
            s.append(". ").append(a.optString("exit_text"));
            if (has(a, "realized_pnl_usdt")) s.append(" · resultado ").append(a.optString("realized_pnl_usdt")).append(" USDT");
        } else {
            if (has(a, "stop")) s.append(". Stop ").append(num(a, "stop"));
            if (has(a, "take")) s.append(" · objetivo ").append(num(a, "take"));
        }
        return s.toString();
    }

    /** One short line for the collapsed notification. */
    public static String line(JSONObject a) {
        String kind = a.optString("kind");
        if (!isSignal(kind) || "risk".equals(kind)) return summary(a);
        StringBuilder s = new StringBuilder();
        s.append(market(a)).append(" · ").append(num(a, "price"));
        if (has(a, "stop") && !"sim_exit".equals(kind)) s.append(" · stop ").append(num(a, "stop"));
        if (has(a, "take") && !"sim_exit".equals(kind)) s.append(" · objetivo ").append(num(a, "take"));
        if ("sim_exit".equals(kind) && has(a, "realized_pnl_usdt")) s.append(" · ").append(a.optString("realized_pnl_usdt")).append(" USDT");
        if ("opportunity".equals(kind)) s.append(" · vigente hasta ").append(hm(a.optString("expires_at")));
        return s.toString();
    }

    static boolean has(JSONObject a, String key) { return a.has(key) && !a.isNull(key) && !a.optString(key).isEmpty(); }

    // ---- numbers & times ----------------------------------------------------------------------------------
    static String num(JSONObject a, String key) {
        if (!has(a, key)) return "—";
        return num(a.optString(key));
    }

    static String num(String text) {
        try {
            BigDecimal value = new BigDecimal(text);
            NumberFormat f = NumberFormat.getNumberInstance(MX);
            BigDecimal abs = value.abs();
            f.setMaximumFractionDigits(abs.compareTo(BigDecimal.ONE) < 0 ? 8 : abs.compareTo(new BigDecimal(1000)) < 0 ? 4 : 2);
            return f.format(value);
        } catch (Exception e) { return text == null || text.isEmpty() || "null".equals(text) ? "—" : text; }
    }

    static String money(String text) {
        try {
            NumberFormat f = NumberFormat.getNumberInstance(MX);
            f.setMinimumFractionDigits(2);
            f.setMaximumFractionDigits(2);
            return f.format(new BigDecimal(text)) + " USDT";
        } catch (Exception e) { return "—"; }
    }

    static String signedMoney(String text) {
        try {
            BigDecimal v = new BigDecimal(text);
            return (v.signum() > 0 ? "+" : "") + money(text);
        } catch (Exception e) { return "—"; }
    }

    /** Fixed decimals like the PC dashboard (num(x, n)); signed adds + for positives. Never rounds small amounts to "0.00". */
    static String dec(String text, int places, boolean signed) {
        try {
            BigDecimal v = new BigDecimal(text);
            NumberFormat f = NumberFormat.getNumberInstance(MX);
            f.setMinimumFractionDigits(places);
            f.setMaximumFractionDigits(places);
            return (signed && v.signum() > 0 ? "+" : "") + f.format(v);
        } catch (Exception e) { return "—"; }
    }

    static String usdt4(String text, boolean signed) { String d = dec(text, 4, signed); return "—".equals(d) ? d : d + " USDT"; }

    static String side(String direction) {
        return "buy".equals(direction) ? "compra" : "sell".equals(direction) ? "venta" : direction;
    }

    static String pct(Object v) {
        try {
            double d = Double.parseDouble(String.valueOf(v));
            return (d > 0 ? "+" : "") + String.format(MX, "%.2f %%", d);
        } catch (Exception e) { return "—"; }
    }

    static String short4(double v) {
        double a = Math.abs(v);
        return a >= 1000 ? String.format(MX, "%,.0f", v) : a >= 1 ? String.format(MX, "%.2f", v) : String.format(MX, "%.5f", v);
    }

    static int signColor(String text) {
        try { int s = new BigDecimal(text).signum(); return s > 0 ? Ui.GREEN : s < 0 ? Ui.DANGER : Ui.TEXT; } catch (Exception e) { return Ui.TEXT; }
    }

    public static String time(String iso) {
        Date d = parse(iso);
        return d == null ? "—" : new SimpleDateFormat("HH:mm:ss", Locale.ROOT).format(d);
    }

    public static String hm(String iso) {
        Date d = parse(iso);
        return d == null ? "—" : new SimpleDateFormat("HH:mm", Locale.ROOT).format(d);
    }

    public static String clock(long ms) { return new SimpleDateFormat("HH:mm:ss", Locale.ROOT).format(new Date(ms)); }

    public static String dateTime(String iso) {
        Date d = parse(iso);
        return d == null ? "—" : new SimpleDateFormat("dd/MM/yyyy HH:mm:ss", Locale.ROOT).format(d);
    }

    public static String shortDateIso(String iso) {
        Date d = parse(iso);
        return d == null ? "—" : new SimpleDateFormat("dd/MM HH:mm", Locale.ROOT).format(d);
    }

    public static String shortDate(long ms) { return new SimpleDateFormat("dd/MM HH:mm", Locale.ROOT).format(new Date(ms)); }

    public static String ago(long ms) {
        long s = Math.max(0, (System.currentTimeMillis() - ms) / 1000);
        if (s < 60) return "hace " + s + " s";
        if (s < 3600) return "hace " + (s / 60) + " min";
        if (s < 86400) return "hace " + (s / 3600) + " h " + (s % 3600 / 60) + " min";
        return "hace " + (s / 86400) + " d";
    }

    public static Date parse(String iso) {
        if (iso == null || iso.isEmpty() || "null".equals(iso)) return null;
        try { return Date.from(java.time.OffsetDateTime.parse(iso).toInstant()); } catch (Exception e) { return null; }
    }

    public static boolean expired(JSONObject a) {
        Date d = parse(a.optString("expires_at"));
        return d != null && d.getTime() <= System.currentTimeMillis();
    }

    public static String validity(JSONObject a) {
        Date d = parse(a.optString("expires_at"));
        if (d == null) return "—";
        long left = (d.getTime() - System.currentTimeMillis()) / 1000;
        return left <= 0 ? "Caducada a las " + hm(a.optString("expires_at")) : "Hasta las " + time(a.optString("expires_at")) + " (quedan " + (left / 60) + " min " + (left % 60) + " s)";
    }

    public static String category(String c) {
        switch (c == null ? "" : c) {
            case "destacada": return "Destacada";
            case "normal": return "Normal (solo dashboard)";
            case "evitar": return "Conviene evitar";
            case "sin datos": return "Sin datos suficientes";
            default: return c == null || c.isEmpty() ? "—" : c;
        }
    }

    static final String[][] CHECK_LABELS = {{"data", "Calidad y frescura de datos"}, {"move", "Movimiento a favor (15 min)"},
            {"sigma", "Frente a su variación habitual"}, {"extreme", "Movimiento no extremo"}, {"shock", "Sin caída/subida brusca en contra"},
            {"volume", "Volumen frente al habitual"}, {"liquidity", "Liquidez 24 h"}, {"spread", "Spread y costos"},
            {"rr", "Potencial neto frente a riesgo"}, {"strategy", "Dirección y condiciones de la estrategia"}};

    static String checkLabel(String id) {
        for (String[] c : CHECK_LABELS) if (c[0].equals(id)) return c[1];
        return id;
    }

    /** Technical label/value rows (detail screen, collapsed by default). */
    public static List<String[]> details(JSONObject a) {
        List<String[]> rows = new ArrayList<>();
        String kind = a.optString("kind");
        add(rows, "Tipo", kindLabel(kind) + (a.optBoolean("test") ? " · DATOS DE PRUEBA" : ""));
        add(rows, "Estado", a.optString("status_text", null));
        add(rows, "Instrumento", a.optString("instrument", null));
        add(rows, "Acción del bot", a.optString("action_text", null));
        add(rows, "Precio de referencia", join(a.optString("price", null), a.optString("price_kind", null)));
        add(rows, "Monto nominal (exposición)", unit(a, "notional_usdt", "USDT"));
        add(rows, "Margen", unit(a, "margin_usdt", "USDT"));
        add(rows, "Cantidad", join(a.isNull("quantity") ? null : a.optString("quantity", null), a.optString("quantity_unit", null)));
        add(rows, "Contratos", a.isNull("contracts") ? null : a.optString("contracts", null));
        add(rows, "Apalancamiento", a.isNull("leverage") || !a.has("leverage") ? ("spot".equals(a.optString("market")) ? "No aplica (spot)" : null) : a.opt("leverage") + "x");
        add(rows, "Exposición frente a margen", a.optString("exposure_note", null));
        add(rows, "Salida por tiempo", a.isNull("time_exit_text") ? null : a.optString("time_exit_text", null));
        add(rows, "Motivo de salida", a.optString("exit_text", null));
        add(rows, "Precio de entrada", a.optString("entry_price", null));
        add(rows, "Comisión simulada", unit(a, "fee_usdt", "USDT"));
        JSONArray reasons = a.optJSONArray("reasons");
        if (reasons != null && reasons.length() > 0) {
            StringBuilder r = new StringBuilder();
            for (int i = 0; i < reasons.length(); i++) r.append(i > 0 ? "\n• " : "• ").append(reasons.optString(i));
            if (a.optBoolean("reasons_truncated")) r.append("\n(recortado para caber en la notificación; completo en el dashboard)");
            add(rows, "Motivo literal del bot", r.toString());
        }
        JSONObject policy = a.optJSONObject("policy");
        if (policy != null) add(rows, "Política / modelo", policy.optString("id") + "\n" + policy.optString("kind") + (policy.optBoolean("validated") ? "" : "\nNo validada"));
        JSONObject notify = a.optJSONObject("notify");
        if (notify != null) add(rows, "Por qué se notificó", notify.optString("reason"));
        add(rows, "Hora de los datos", dateTime(a.optString("data_at")));
        if (a.has("bar_close")) add(rows, "Cierre de la barra", dateTime(a.optString("bar_close")));
        add(rows, "Generada", dateTime(a.optString("generated_at")));
        add(rows, "Caduca", dateTime(a.optString("expires_at")) + (expired(a) ? " (CADUCADA)" : ""));
        add(rows, "Fuente", a.optString("source", null));
        add(rows, "Identificador", a.optString("id"));
        if (a.optBoolean("details_in_dashboard") || a.optBoolean("chart_omitted"))
            add(rows, "Tamaño del aviso", "Algunos detalles se recortaron para respetar el límite de FCM; están completos en el dashboard.");
        if (isSignal(kind)) {
            add(rows, "Operaciones manuales", a.optString("manual_note", MANUAL_NOTE));
            add(rows, "Aviso", a.optString("disclaimer", DISCLAIMER));
        }
        return rows;
    }

    private static String unit(JSONObject a, String key, String unit) {
        return !a.has(key) || a.isNull(key) ? null : a.optString(key) + " " + unit;
    }

    private static String join(String a, String b) {
        if (a == null || a.isEmpty() || "null".equals(a)) return null;
        return b == null || b.isEmpty() ? a : a + " (" + b + ")";
    }

    private static void add(List<String[]> rows, String label, String value) {
        if (value != null && !value.isEmpty() && !"null".equals(value)) rows.add(new String[]{label, value});
    }

    public static String humanKey(String k) {
        return k.replace('_', ' ');
    }
}
