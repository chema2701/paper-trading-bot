package mx.paper.alertas;

import org.json.JSONArray;
import org.json.JSONObject;

import java.text.SimpleDateFormat;
import java.util.ArrayList;
import java.util.Date;
import java.util.List;
import java.util.Locale;

/** Spanish texts. Every value shown comes from the computer's alert; nothing is computed or invented here. */
public final class Format {
    public static final String MANUAL_NOTE = "El bot no sigue operaciones manuales: si operas por tu cuenta a partir de este aviso, "
            + "no recibirás su salida. Las salidas que se avisan son solo de posiciones SIMULADAS del bot.";
    public static final String DISCLAIMER = "Estrategia experimental en simulación local: no está validada ni demostrada rentable. "
            + "No es una recomendación de inversión.";

    public static String kindLabel(String kind) {
        switch (kind) {
            case "opportunity": return "Oportunidad (no ejecutada)";
            case "sim_entry": return "Entrada SIMULADA ejecutada";
            case "sim_exit": return "Salida de posición SIMULADA";
            case "test": return "PRUEBA — no es una señal";
            case "pairing": return "Vinculación";
            case "revoked": return "Revocación";
            default: return kind;
        }
    }

    public static boolean isSignal(String kind) {
        return "opportunity".equals(kind) || "sim_entry".equals(kind) || "sim_exit".equals(kind);
    }

    public static String market(JSONObject a) {
        return "spot".equals(a.optString("market")) ? "Spot" : "futures".equals(a.optString("market")) ? "Futuros" : "";
    }

    public static String title(JSONObject a) {
        String kind = a.optString("kind");
        if (!isSignal(kind)) return a.optString("title", kindLabel(kind));
        String prefix = "opportunity".equals(kind) ? "Oportunidad" : "sim_entry".equals(kind) ? "Simulada" : "Salida simulada";
        return (a.optBoolean("test") ? "[PRUEBA] " : "") + prefix + " · " + a.optString("action_text") + " " + a.optString("symbol") + " " + market(a).toLowerCase(Locale.ROOT);
    }

    public static String summary(JSONObject a) {
        String kind = a.optString("kind");
        if (!isSignal(kind)) return a.optString("text", "");
        StringBuilder s = new StringBuilder();
        s.append(num(a, "notional_usdt")).append(" USDT");
        if (!a.isNull("leverage") && a.has("leverage")) s.append(" · ").append(a.opt("leverage")).append("x");
        s.append(" @ ").append(a.optString("price", "—"));
        if ("sim_exit".equals(kind)) {
            s.append(" · ").append(a.optString("exit_text"));
            if (a.has("realized_pnl_usdt") && !a.isNull("realized_pnl_usdt")) s.append(" · resultado ").append(a.optString("realized_pnl_usdt")).append(" USDT");
        } else {
            if (!a.isNull("stop") && a.has("stop")) s.append(" · stop ").append(a.optString("stop"));
            if (!a.isNull("take") && a.has("take")) s.append(" · objetivo ").append(a.optString("take"));
        }
        if ("opportunity".equals(kind)) s.append(" · caduca ").append(time(a.optString("expires_at")));
        return s.toString();
    }

    static String num(JSONObject a, String key) {
        return a.isNull(key) ? "—" : a.optString(key, "—");
    }

    public static String time(String iso) {
        Date d = parse(iso);
        return d == null ? "—" : new SimpleDateFormat("HH:mm:ss", Locale.ROOT).format(d);
    }

    public static String dateTime(String iso) {
        Date d = parse(iso);
        return d == null ? "—" : new SimpleDateFormat("dd/MM/yyyy HH:mm:ss", Locale.ROOT).format(d);
    }

    public static Date parse(String iso) {
        if (iso == null || iso.isEmpty() || "null".equals(iso)) return null;
        try {
            return Date.from(java.time.OffsetDateTime.parse(iso).toInstant());
        } catch (Exception e) {
            return null;
        }
    }

    public static boolean expired(JSONObject a) {
        Date d = parse(a.optString("expires_at"));
        return d != null && d.getTime() <= System.currentTimeMillis();
    }

    /** Label/value rows of the detail screen, in a fixed order. */
    public static List<String[]> details(JSONObject a) {
        List<String[]> rows = new ArrayList<>();
        String kind = a.optString("kind");
        add(rows, "Tipo", kindLabel(kind) + (a.optBoolean("test") ? " · DATOS DE PRUEBA" : ""));
        add(rows, "Estado", a.optString("status_text", null));
        add(rows, "Instrumento", a.optString("instrument", null));
        add(rows, "Mercado", market(a));
        add(rows, "Acción", a.optString("action_text", null));
        add(rows, "Precio de referencia", join(a.optString("price", null), a.optString("price_kind", null)));
        add(rows, "Monto nominal (exposición)", unit(a, "notional_usdt", "USDT"));
        add(rows, "Margen", unit(a, "margin_usdt", "USDT"));
        add(rows, "Cantidad", join(a.isNull("quantity") ? null : a.optString("quantity", null), a.optString("quantity_unit", null)));
        add(rows, "Contratos", a.isNull("contracts") ? null : a.optString("contracts", null));
        add(rows, "Apalancamiento", a.isNull("leverage") || !a.has("leverage") ? ("spot".equals(a.optString("market")) ? "No aplica (spot)" : null) : a.opt("leverage") + "x");
        add(rows, "Exposición frente a margen", a.optString("exposure_note", null));
        add(rows, "Stop", a.isNull("stop") ? null : a.optString("stop", null));
        add(rows, "Objetivo", a.isNull("take") ? null : a.optString("take", null));
        add(rows, "Salida por tiempo", a.isNull("time_exit_text") ? null : a.optString("time_exit_text", null));
        add(rows, "Motivo de salida", a.optString("exit_text", null));
        add(rows, "Precio de entrada", a.optString("entry_price", null));
        add(rows, "Resultado simulado", unit(a, "realized_pnl_usdt", "USDT"));
        add(rows, "Comisión simulada", unit(a, "fee_usdt", "USDT"));
        JSONArray reasons = a.optJSONArray("reasons");
        if (reasons != null && reasons.length() > 0) {
            StringBuilder r = new StringBuilder();
            for (int i = 0; i < reasons.length(); i++) r.append(i > 0 ? "\n• " : "• ").append(reasons.optString(i));
            if (a.optBoolean("reasons_truncated")) r.append("\n(motivo recortado para caber en la notificación; completo en el dashboard)");
            add(rows, "Motivo", r.toString());
        }
        JSONObject policy = a.optJSONObject("policy");
        if (policy != null) add(rows, "Política / modelo", policy.optString("id") + "\n" + policy.optString("kind")
                + (policy.optBoolean("validated") ? "" : "\nNo validada"));
        JSONObject p = a.optJSONObject("probabilities");
        if (p != null) add(rows, "Probabilidades del modelo", p.optJSONObject("values") + (p.has("thresholds") ? "\nUmbrales: " + p.opt("thresholds") : "")
                + "\n" + p.optString("note", ""));
        else if (isSignal(kind)) add(rows, "Probabilidades", "No aplica: la política no produce probabilidades");
        add(rows, "Hora de los datos", dateTime(a.optString("data_at")));
        if (a.has("bar_close")) add(rows, "Cierre de la barra", dateTime(a.optString("bar_close")));
        add(rows, "Generada", dateTime(a.optString("generated_at")));
        add(rows, "Caduca", dateTime(a.optString("expires_at")) + (expired(a) ? " (CADUCADA)" : ""));
        add(rows, "Fuente", a.optString("source", null));
        add(rows, "Identificador", a.optString("id"));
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
}
