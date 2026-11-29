package mx.paper.alertas;

import android.app.Activity;
import android.content.Context;
import android.graphics.Insets;
import android.graphics.Typeface;
import android.graphics.drawable.GradientDrawable;
import android.hardware.biometrics.BiometricManager;
import android.hardware.biometrics.BiometricPrompt;
import android.os.CancellationSignal;
import android.text.TextUtils;
import android.util.TypedValue;
import android.view.Gravity;
import android.view.View;
import android.view.ViewGroup;
import android.view.WindowInsets;
import android.view.WindowManager;
import android.widget.Button;
import android.widget.FrameLayout;
import android.widget.HorizontalScrollView;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;

/**
 * Design system of the app (dark, coherent with the Paper dashboard) and the device-credential lock.
 * Screenshots are allowed inside the app (no FLAG_SECURE); the recents thumbnail stays hidden (Android 13+).
 */
public final class Ui {
    public static final int BG = 0xFF0B121C, PANEL = 0xFF121C28, RAISED = 0xFF172332, LINE = 0xFF243244, TEXT = 0xFFE7EEF6,
            MUTED = 0xFF91A2B6, SUBTLE = 0xFF6E8299, GREEN = 0xFF64DFB6, GREEN_DIM = 0xFF153A34, BLUE = 0xFF78ADFF,
            DANGER = 0xFFFF9A91, DANGER_BG = 0xFF41282C, AMBER = 0xFFE9BF74, AMBER_BG = 0xFF3A3021, VIOLET = 0xFFB6A0FF,
            BLUE_BG = 0xFF1A2B45;
    public static final int CYAN = BLUE;                // name kept for older callers
    static final long RELOCK_MS = 60_000;

    static int dp(Context a, float v) {
        return (int) TypedValue.applyDimension(TypedValue.COMPLEX_UNIT_DIP, v, a.getResources().getDisplayMetrics());
    }

    /** Window policy shared by every screen: captures allowed, recents thumbnail private, edge-to-edge insets handled. */
    static void window(Activity a) {
        a.getWindow().clearFlags(WindowManager.LayoutParams.FLAG_SECURE);
        if (android.os.Build.VERSION.SDK_INT >= 33) a.setRecentsScreenshotEnabled(false);
    }

    static void insets(View root) {
        root.setOnApplyWindowInsetsListener((v, in) -> {
            Insets b = in.getInsets(WindowInsets.Type.systemBars() | WindowInsets.Type.ime() | WindowInsets.Type.displayCutout());
            v.setPadding(b.left, b.top, b.right, b.bottom);
            return WindowInsets.CONSUMED;
        });
        root.requestApplyInsets();
    }

    /** Simple scrolling page (detail, pairing, lock). Returns the content column. */
    static LinearLayout screen(Activity a) {
        window(a);
        FrameLayout frame = new FrameLayout(a);
        frame.setBackgroundColor(BG);
        ScrollView scroll = new ScrollView(a);
        scroll.setFillViewport(true);
        LinearLayout col = column(a);
        int p = dp(a, 18);
        col.setPadding(p, dp(a, 14), p, dp(a, 28));
        scroll.addView(col);
        frame.addView(scroll);
        insets(frame);
        a.setContentView(frame);
        return col;
    }

    static LinearLayout column(Context a) {
        LinearLayout col = new LinearLayout(a);
        col.setOrientation(LinearLayout.VERTICAL);
        return col;
    }

    static LinearLayout row(Context a) {
        LinearLayout r = new LinearLayout(a);
        r.setOrientation(LinearLayout.HORIZONTAL);
        r.setGravity(Gravity.CENTER_VERTICAL);
        return r;
    }

    // ---- typography ----------------------------------------------------------------------------------
    static TextView text(Context a, String s, float sp, int color, boolean bold) {
        TextView t = new TextView(a);
        t.setText(s);
        t.setTextSize(TypedValue.COMPLEX_UNIT_SP, sp);
        t.setTextColor(color);
        t.setLineSpacing(0, 1.25f);
        t.setTextIsSelectable(false);
        if (bold) t.setTypeface(Typeface.create("sans-serif-medium", Typeface.NORMAL));
        return t;
    }

    static TextView display(Context a, String s) { TextView t = text(a, s, 30, TEXT, true); t.setLetterSpacing(-0.02f); return t; }
    static TextView title(Context a, String s) { TextView t = text(a, s, 22, TEXT, true); t.setLetterSpacing(-0.01f); return t; }
    static TextView h2(Context a, String s) { return text(a, s, 17, TEXT, true); }
    static TextView body(Context a, String s) { return text(a, s, 14, MUTED, false); }
    static TextView caption(Context a, String s) { return text(a, s, 12, SUBTLE, false); }

    static TextView label(Context a, String s) {
        TextView t = text(a, s.toUpperCase(java.util.Locale.ROOT), 10.5f, SUBTLE, true);
        t.setLetterSpacing(0.12f);
        return t;
    }

    static TextView section(Context a, String s) {
        TextView t = h2(a, s);
        t.setPadding(0, dp(a, 22), 0, dp(a, 10));
        return t;
    }

    // ---- surfaces ------------------------------------------------------------------------------------
    static GradientDrawable shape(Context a, int fill, int stroke, float radius) {
        GradientDrawable bg = new GradientDrawable();
        bg.setColor(fill);
        bg.setCornerRadius(dp(a, radius));
        if (stroke != 0) bg.setStroke(dp(a, 1), stroke);
        return bg;
    }

    static LinearLayout card(Context a) { return card(a, 0); }

    static LinearLayout card(Context a, int accent) {
        LinearLayout c = column(a);
        int p = dp(a, 16);
        c.setPadding(p, p, p, p);
        c.setBackground(shape(a, PANEL, accent == 0 ? LINE : accent, 14));
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT);
        lp.bottomMargin = dp(a, 12);
        c.setLayoutParams(lp);
        return c;
    }

    static TextView pill(Context a, String s, int color) {
        TextView t = text(a, s, 11, color, true);
        t.setPadding(dp(a, 9), dp(a, 3), dp(a, 9), dp(a, 3));
        t.setBackground(shape(a, (color & 0x00FFFFFF) | 0x26000000, (color & 0x00FFFFFF) | 0x66000000, 20));
        t.setSingleLine(true);
        return t;
    }

    /** level: 0 ok, 1 warn, 2 bad, 3 info. */
    static LinearLayout banner(Context a, String title, String detail, int level) {
        int color = level == 0 ? GREEN : level == 1 ? AMBER : level == 2 ? DANGER : BLUE;
        int fill = level == 0 ? GREEN_DIM : level == 1 ? AMBER_BG : level == 2 ? DANGER_BG : BLUE_BG;
        LinearLayout b = column(a);
        int p = dp(a, 14);
        b.setPadding(p, dp(a, 12), p, dp(a, 12));
        b.setBackground(shape(a, fill, (color & 0x00FFFFFF) | 0x55000000, 12));
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT);
        lp.bottomMargin = dp(a, 12);
        b.setLayoutParams(lp);
        b.addView(text(a, title, 14, color, true));
        if (detail != null && !detail.isEmpty()) b.addView(text(a, detail, 12.5f, TEXT, false));
        return b;
    }

    /** kind: 0 primary, 1 secondary, 2 danger, 3 quiet. */
    static Button button(Context a, String label, int kind) {
        Button b = new Button(a);
        b.setText(label);
        b.setAllCaps(false);
        b.setTextSize(TypedValue.COMPLEX_UNIT_SP, 14.5f);
        b.setTypeface(Typeface.create("sans-serif-medium", Typeface.NORMAL));
        b.setStateListAnimator(null);
        b.setTextColor(kind == 0 ? 0xFF08271E : kind == 2 ? DANGER : TEXT);
        b.setBackground(kind == 0 ? shape(a, GREEN, GREEN, 10) : kind == 2 ? shape(a, 0, (DANGER & 0x00FFFFFF) | 0x77000000, 10)
                : kind == 3 ? shape(a, 0, 0, 10) : shape(a, RAISED, LINE, 10));
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, dp(a, 50));
        lp.topMargin = dp(a, 4);
        lp.bottomMargin = dp(a, 6);
        b.setLayoutParams(lp);
        b.setGravity(Gravity.CENTER);
        return b;
    }

    static Button button(Context a, String label, boolean primary) { return button(a, label, primary ? 0 : 1); }

    static View gap(Context a, int h) {
        View v = new View(a);
        v.setLayoutParams(new LinearLayout.LayoutParams(1, dp(a, h)));
        return v;
    }

    static View divider(Context a) {
        View v = new View(a);
        v.setBackgroundColor(LINE);
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, Math.max(1, dp(a, 1) / 2));
        lp.topMargin = dp(a, 8);
        lp.bottomMargin = dp(a, 8);
        v.setLayoutParams(lp);
        return v;
    }

    /** Label on the left, value on the right; long values wrap under the label. */
    static LinearLayout kv(Context a, String label, String value, int valueColor) {
        LinearLayout r = row(a);
        r.setPadding(0, dp(a, 5), 0, dp(a, 5));
        TextView l = text(a, label, 13, MUTED, false);
        TextView v = text(a, value == null || value.isEmpty() ? "—" : value, 13.5f, valueColor, true);
        v.setGravity(Gravity.END);
        r.addView(l, new LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1));
        r.addView(v, new LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1.3f));
        return r;
    }

    static LinearLayout kv(Context a, String label, String value) { return kv(a, label, value, TEXT); }

    /** Small metric tile: label, big value, optional sub line. */
    static LinearLayout metric(Context a, String label, String value, String sub, int color) {
        LinearLayout m = column(a);
        int p = dp(a, 12);
        m.setPadding(p, p, p, p);
        m.setBackground(shape(a, RAISED, LINE, 12));
        m.addView(label(a, label));
        TextView v = text(a, value, 18, color, true);
        v.setSingleLine(true);
        v.setEllipsize(TextUtils.TruncateAt.END);
        m.addView(v);
        if (sub != null && !sub.isEmpty()) m.addView(caption(a, sub));
        return m;
    }

    /** Two tiles per row. */
    static LinearLayout tiles(Context a, View... views) {
        LinearLayout col = column(a);
        for (int i = 0; i < views.length; i += 2) {
            LinearLayout r = row(a);
            r.setGravity(Gravity.TOP);
            LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.MATCH_PARENT, 1);
            lp.rightMargin = dp(a, 5);
            r.addView(views[i], lp);
            LinearLayout.LayoutParams rp = new LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.MATCH_PARENT, 1);
            rp.leftMargin = dp(a, 5);
            if (i + 1 < views.length) r.addView(views[i + 1], rp);
            else r.addView(new View(a), rp);
            LinearLayout.LayoutParams rowLp = new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT);
            rowLp.bottomMargin = dp(a, 10);
            col.addView(r, rowLp);
        }
        return col;
    }

    interface Pick { void on(int index); }

    /** Horizontal filter chips. */
    static HorizontalScrollView chips(Context a, String[] labels, int selected, Pick pick) {
        HorizontalScrollView h = new HorizontalScrollView(a);
        h.setHorizontalScrollBarEnabled(false);
        LinearLayout r = row(a);
        for (int i = 0; i < labels.length; i++) {
            final int n = i;
            TextView c = text(a, labels[i], 13, i == selected ? 0xFF08271E : TEXT, true);
            c.setPadding(dp(a, 14), dp(a, 8), dp(a, 14), dp(a, 8));
            c.setBackground(i == selected ? shape(a, GREEN, GREEN, 20) : shape(a, RAISED, LINE, 20));
            c.setOnClickListener(v -> pick.on(n));
            LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.WRAP_CONTENT);
            lp.rightMargin = dp(a, 8);
            r.addView(c, lp);
        }
        h.addView(r);
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT);
        lp.bottomMargin = dp(a, 12);
        h.setLayoutParams(lp);
        return h;
    }

    /** Bottom navigation bar (text tabs with an indicator). */
    static LinearLayout nav(Context a, String[] labels, int selected, Pick pick) {
        LinearLayout bar = row(a);
        bar.setBackgroundColor(PANEL);
        bar.setPadding(dp(a, 4), dp(a, 2), dp(a, 4), dp(a, 2));
        for (int i = 0; i < labels.length; i++) {
            final int n = i;
            LinearLayout item = column(a);
            item.setGravity(Gravity.CENTER);
            View mark = new View(a);
            mark.setBackground(shape(a, i == selected ? GREEN : 0x00000000, 0, 2));
            item.addView(mark, new LinearLayout.LayoutParams(dp(a, 28), dp(a, 3)));
            TextView t = text(a, labels[i], 12, i == selected ? GREEN : MUTED, i == selected);
            t.setGravity(Gravity.CENTER);
            t.setPadding(0, dp(a, 8), 0, dp(a, 6));
            t.setSingleLine(true);
            item.addView(t);
            item.setContentDescription(labels[i] + (i == selected ? ", seleccionado" : ""));
            item.setOnClickListener(v -> pick.on(n));
            bar.addView(item, new LinearLayout.LayoutParams(0, dp(a, 58), 1));
        }
        return bar;
    }

    // ---- lock --------------------------------------------------------------------------------------------
    static boolean unlocked() {
        return App.unlockedSession || (App.unlockedAt > 0 && System.currentTimeMillis() - App.unlockedAt < RELOCK_MS);
    }

    /** Called from every onPause: starts the 60 s relock window. */
    static void paused() {
        if (unlocked()) App.unlockedAt = System.currentTimeMillis();
        App.unlockedSession = false;
    }

    private static boolean prompting = false, declined = false;

    /** Fingerprint/face (strong) or the phone's PIN/pattern/password. The content is cleared BEFORE prompting. */
    static void unlock(Activity a, Runnable onSuccess) {
        if (unlocked()) { App.unlockedAt = System.currentTimeMillis(); App.unlockedSession = true; onSuccess.run(); return; }
        blank(a);                        // nothing of the previous content stays visible behind the prompt
        if (prompting) return;
        if (declined) { locked(a, "Pulsa «Desbloquear» para continuar.", onSuccess); return; }
        prompting = true;
        int allowed = BiometricManager.Authenticators.BIOMETRIC_STRONG | BiometricManager.Authenticators.DEVICE_CREDENTIAL;
        BiometricManager bm = a.getSystemService(BiometricManager.class);
        if (bm.canAuthenticate(allowed) != BiometricManager.BIOMETRIC_SUCCESS) {
            prompting = false;
            LinearLayout col = screen(a);
            col.addView(title(a, "Protege el teléfono primero"));
            col.addView(body(a, "Configura una huella o un bloqueo de pantalla (PIN, patrón o contraseña) en Ajustes del teléfono. "
                    + "Sin bloqueo, la app no muestra información."));
            return;
        }
        BiometricPrompt prompt = new BiometricPrompt.Builder(a)
                .setTitle("Alertas Paper")
                .setSubtitle("Desbloquea para ver tu bot")
                .setAllowedAuthenticators(allowed)
                .build();
        prompt.authenticate(new CancellationSignal(), a.getMainExecutor(), new BiometricPrompt.AuthenticationCallback() {
            @Override public void onAuthenticationSucceeded(BiometricPrompt.AuthenticationResult result) {
                prompting = declined = false;
                App.unlockedAt = System.currentTimeMillis();
                App.unlockedSession = true;
                onSuccess.run();
            }

            @Override public void onAuthenticationError(int code, CharSequence message) {
                prompting = false;
                declined = true;
                locked(a, String.valueOf(message), onSuccess);
            }
        });
    }

    static void blank(Activity a) {
        window(a);
        View v = new View(a);
        v.setBackgroundColor(BG);
        a.setContentView(v);
    }

    private static void locked(Activity a, String message, Runnable onSuccess) {
        LinearLayout col = screen(a);
        col.setGravity(Gravity.CENTER_HORIZONTAL);
        col.addView(gap(a, 80));
        col.addView(label(a, "Paper · MEXC simulado"));
        col.addView(title(a, "App bloqueada"));
        col.addView(body(a, message));
        col.addView(gap(a, 16));
        Button retry = button(a, "Desbloquear", 0);
        retry.setOnClickListener(v -> { declined = false; unlock(a, onSuccess); });
        col.addView(retry);
    }
}
