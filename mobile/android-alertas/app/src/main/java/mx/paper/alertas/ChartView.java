package mx.paper.alertas;

import android.content.Context;
import android.graphics.Bitmap;
import android.graphics.Canvas;
import android.graphics.DashPathEffect;
import android.graphics.LinearGradient;
import android.graphics.Paint;
import android.graphics.Path;
import android.graphics.Shader;
import android.view.View;

import org.json.JSONArray;
import org.json.JSONObject;

import java.text.SimpleDateFormat;
import java.util.ArrayList;
import java.util.Date;
import java.util.List;
import java.util.Locale;

/**
 * Line chart of REAL values received from the computer (MEXC closes or simulated equity). Nothing is generated,
 * smoothed or animated: each vertex is a received point, and gaps in time stay visible on the time axis.
 * Optional reference lines (stop / target / entry) come from the same alert.
 */
public final class ChartView extends View {
    public static final class Line { final double value; final String label; final int color; Line(double v, String l, int c) { value = v; label = l; color = c; } }

    private final double[] t, v;
    private final List<Line> lines;
    private final String caption;
    private final boolean compact;

    public ChartView(Context context, double[] t, double[] v, List<Line> lines, String caption, boolean compact) {
        super(context);
        this.t = t; this.v = v; this.lines = lines == null ? new ArrayList<>() : lines; this.caption = caption; this.compact = compact;
        setContentDescription(caption == null ? "Gráfica de datos reales" : caption);
    }

    /** Chart of an alert: its own snapshot of MEXC closes, with stop/target when present. */
    public ChartView(Context context, JSONObject alert) {
        this(context, times(points(alert)), values(points(alert)), alertLines(alert), "MEXC · cierres reales al generar el aviso", false);
    }

    public static ChartView sparkline(Context context, JSONArray pts, int color) {
        return new ChartView(context, times(pts), values(pts), null, null, true);
    }

    static JSONArray points(JSONObject alert) {
        JSONObject chart = alert == null ? null : alert.optJSONObject("chart");
        return chart == null ? null : chart.optJSONArray("points");
    }

    public static boolean available(JSONObject alert) {
        JSONArray p = points(alert);
        return p != null && p.length() >= 2;
    }

    static double[] times(JSONArray pts) {
        int n = pts == null ? 0 : pts.length();
        double[] out = new double[n];
        for (int i = 0; i < n; i++) {
            Object o = pts.opt(i);
            if (o instanceof JSONArray) {
                Object x = ((JSONArray) o).opt(0);
                out[i] = x instanceof Number ? ((Number) x).doubleValue() : parseTime(String.valueOf(x));
            }
        }
        return out;
    }

    static double[] values(JSONArray pts) {
        int n = pts == null ? 0 : pts.length();
        double[] out = new double[n];
        for (int i = 0; i < n; i++) {
            Object o = pts.opt(i);
            out[i] = o instanceof JSONArray ? parse(((JSONArray) o).opt(1)) : Double.NaN;
        }
        return out;
    }

    static double parse(Object o) {
        try { return o == null || JSONObject.NULL.equals(o) ? Double.NaN : Double.parseDouble(String.valueOf(o)); } catch (Exception e) { return Double.NaN; }
    }

    static double parseTime(String iso) {
        Date d = Format.parse(iso);
        return d == null ? Double.NaN : d.getTime() / 1000.0;
    }

    static List<Line> alertLines(JSONObject a) {
        List<Line> out = new ArrayList<>();
        if (a == null) return out;
        double stop = parse(a.opt("stop")), take = parse(a.opt("take")), entry = parse(a.opt("entry_price"));
        if (Double.isFinite(take)) out.add(new Line(take, "Objetivo", Ui.GREEN));
        if (Double.isFinite(stop)) out.add(new Line(stop, "Stop", Ui.DANGER));
        if (Double.isFinite(entry)) out.add(new Line(entry, "Entrada", Ui.BLUE));
        return out;
    }

    boolean valid() {
        int ok = 0;
        for (int i = 0; i < v.length; i++) if (Double.isFinite(v[i]) && Double.isFinite(t[i])) ok++;
        return ok >= 2 && t[t.length - 1] > t[0];
    }

    @Override protected void onDraw(Canvas canvas) {
        super.onDraw(canvas);
        draw(canvas, getWidth(), getHeight(), getResources().getDisplayMetrics().density);
    }

    /** Bitmap for the expanded notification (BigPictureStyle). */
    public static Bitmap preview(Context context, JSONObject alert) {
        Bitmap bitmap = Bitmap.createBitmap(1040, 440, Bitmap.Config.ARGB_8888);
        ChartView c = new ChartView(context, times(points(alert)), values(points(alert)), alertLines(alert),
                "MEXC · cierres reales al generar el aviso", false);
        c.draw(new Canvas(bitmap), 1040, 440, 2.6f);
        return bitmap;
    }

    private void draw(Canvas c, float w, float h, float density) {
        Paint p = new Paint(Paint.ANTI_ALIAS_FLAG);
        if (!compact) c.drawColor(Ui.PANEL);
        if (!valid()) {
            if (!compact) { p.setColor(Ui.MUTED); p.setTextSize(12 * density); c.drawText("Sin datos suficientes para la gráfica", 12 * density, h / 2, p); }
            return;
        }
        double min = Double.POSITIVE_INFINITY, max = Double.NEGATIVE_INFINITY;
        for (double x : v) if (Double.isFinite(x)) { min = Math.min(min, x); max = Math.max(max, x); }
        double dataMin = min, dataMax = max;
        if (!compact) for (Line l : lines) {           // reference lines are shown only if they stay reasonably close
            if (l.value >= dataMin - (dataMax - dataMin) * 3 && l.value <= dataMax + (dataMax - dataMin) * 3) { min = Math.min(min, l.value); max = Math.max(max, l.value); }
        }
        double pad = Math.max((max - min) * 0.08, Math.max(Math.abs(max) * 0.00005, 1e-9));
        min -= pad; max += pad;
        float text = 11 * density;
        float left = compact ? 0 : 8 * density, right = compact ? w : w - 58 * density;
        float top = compact ? 2 : 26 * density, bottom = compact ? h - 2 : h - 24 * density;
        double t0 = t[0], t1 = t[t.length - 1];
        if (!compact) {
            p.setTextSize(text);
            p.setColor(Ui.SUBTLE);
            if (caption != null) c.drawText(caption, left, 16 * density, p);
            p.setStrokeWidth(1);
            for (int i = 0; i <= 3; i++) {
                float y = top + (bottom - top) * i / 3f;
                p.setColor(Ui.LINE);
                c.drawLine(left, y, right, y, p);
                p.setColor(Ui.SUBTLE);
                c.drawText(Format.short4(max - (max - min) * i / 3.0), right + 6 * density, y + text / 3, p);
            }
            SimpleDateFormat f = new SimpleDateFormat("HH:mm", Locale.ROOT);
            c.drawText(f.format(new Date((long) (t0 * 1000))), left, h - 6 * density, p);
            p.setTextAlign(Paint.Align.RIGHT);
            c.drawText(f.format(new Date((long) (t1 * 1000))), right, h - 6 * density, p);
            p.setTextAlign(Paint.Align.LEFT);
        }
        Path path = new Path(), fill = new Path();
        float ex = 0, ey = 0, sx = -1;
        boolean started = false;
        for (int i = 0; i < v.length; i++) {
            if (!Double.isFinite(v[i]) || !Double.isFinite(t[i])) continue;
            float x = left + (float) ((t[i] - t0) / (t1 - t0)) * (right - left);
            float y = bottom - (float) ((v[i] - min) / (max - min)) * (bottom - top);
            if (!started) { path.moveTo(x, y); fill.moveTo(x, bottom); fill.lineTo(x, y); sx = x; started = true; }
            else { path.lineTo(x, y); fill.lineTo(x, y); }
            ex = x; ey = y;
        }
        boolean rising = lastFinite() >= firstFinite();
        int color = rising ? Ui.GREEN : Ui.DANGER;
        fill.lineTo(ex, bottom); fill.lineTo(sx, bottom); fill.close();
        p.setStyle(Paint.Style.FILL);
        p.setShader(new LinearGradient(0, top, 0, bottom, (color & 0x00FFFFFF) | 0x40000000, color & 0x00FFFFFF, Shader.TileMode.CLAMP));
        c.drawPath(fill, p);
        p.setShader(null);
        if (!compact) for (Line l : lines) {
            if (l.value < min || l.value > max) continue;
            float y = bottom - (float) ((l.value - min) / (max - min)) * (bottom - top);
            Paint d = new Paint(Paint.ANTI_ALIAS_FLAG);
            d.setColor(l.color);
            d.setStrokeWidth(1.2f * density);
            d.setStyle(Paint.Style.STROKE);
            d.setPathEffect(new DashPathEffect(new float[]{6 * density, 5 * density}, 0));
            c.drawLine(left, y, right, y, d);
            d.setStyle(Paint.Style.FILL);
            d.setPathEffect(null);
            d.setTextSize(text);
            c.drawText(l.label, left + 4 * density, y - 4 * density, d);
        }
        p.setStyle(Paint.Style.STROKE);
        p.setColor(color);
        p.setStrokeWidth((compact ? 1.6f : 2.2f) * density);
        p.setStrokeJoin(Paint.Join.ROUND);
        c.drawPath(path, p);
        p.setStyle(Paint.Style.FILL);
        c.drawCircle(ex, ey, (compact ? 2.2f : 3.5f) * density, p);
    }

    private double firstFinite() { for (double x : v) if (Double.isFinite(x)) return x; return 0; }
    private double lastFinite() { for (int i = v.length - 1; i >= 0; i--) if (Double.isFinite(v[i])) return v[i]; return 0; }
}
