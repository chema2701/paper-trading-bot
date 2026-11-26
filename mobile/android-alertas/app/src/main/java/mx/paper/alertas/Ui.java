package mx.paper.alertas;

import android.app.Activity;
import android.graphics.Typeface;
import android.graphics.drawable.GradientDrawable;
import android.hardware.biometrics.BiometricManager;
import android.hardware.biometrics.BiometricPrompt;
import android.os.CancellationSignal;
import android.util.TypedValue;
import android.view.Gravity;
import android.view.View;
import android.view.WindowManager;
import android.widget.Button;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;

/** Small view helpers (dark theme coherent with the dashboard) and the device-credential lock. */
public final class Ui {
    public static final int BG = 0xFF070B16, PANEL = 0xFF0E1526, RAISED = 0xFF141F35, LINE = 0xFF22304A, TEXT = 0xFFE9EFFA,
            MUTED = 0xFFA1AEC5, CYAN = 0xFF67D9FF, VIOLET = 0xFFB6A0FF, DANGER = 0xFFFF8195, AMBER = 0xFFEFC983;
    static final long RELOCK_MS = 60_000;

    static int dp(Activity a, float v) {
        return (int) TypedValue.applyDimension(TypedValue.COMPLEX_UNIT_DIP, v, a.getResources().getDisplayMetrics());
    }

    /** Screen root: secure window (no screenshots, hidden in recent apps) and a vertical scroll column. */
    static LinearLayout screen(Activity a) {
        a.getWindow().addFlags(WindowManager.LayoutParams.FLAG_SECURE);
        ScrollView scroll = new ScrollView(a);
        scroll.setBackgroundColor(BG);
        scroll.setFillViewport(true);
        LinearLayout col = new LinearLayout(a);
        col.setOrientation(LinearLayout.VERTICAL);
        int p = dp(a, 16);
        col.setPadding(p, dp(a, 28), p, p);
        scroll.addView(col);
        a.setContentView(scroll);
        return col;
    }

    static TextView text(Activity a, String s, float sp, int color, boolean bold) {
        TextView t = new TextView(a);
        t.setText(s);
        t.setTextSize(TypedValue.COMPLEX_UNIT_SP, sp);
        t.setTextColor(color);
        t.setLineSpacing(0, 1.2f);
        if (bold) t.setTypeface(Typeface.DEFAULT, Typeface.BOLD);
        return t;
    }

    static LinearLayout card(Activity a, int accent) {
        LinearLayout c = new LinearLayout(a);
        c.setOrientation(LinearLayout.VERTICAL);
        int p = dp(a, 14);
        c.setPadding(p, p, p, p);
        GradientDrawable bg = new GradientDrawable();
        bg.setColor(PANEL);
        bg.setCornerRadius(dp(a, 12));
        bg.setStroke(dp(a, 1), accent == 0 ? LINE : accent);
        c.setBackground(bg);
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT);
        lp.bottomMargin = dp(a, 10);
        c.setLayoutParams(lp);
        return c;
    }

    static Button button(Activity a, String label, boolean primary) {
        Button b = new Button(a);
        b.setText(label);
        b.setAllCaps(false);
        b.setTextColor(primary ? 0xFF07182D : TEXT);
        GradientDrawable bg = new GradientDrawable();
        bg.setColor(primary ? CYAN : RAISED);
        bg.setCornerRadius(dp(a, 8));
        bg.setStroke(dp(a, 1), primary ? CYAN : LINE);
        b.setBackground(bg);
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, dp(a, 48));
        lp.bottomMargin = dp(a, 8);
        b.setLayoutParams(lp);
        b.setGravity(Gravity.CENTER);
        return b;
    }

    static View gap(Activity a, int h) {
        View v = new View(a);
        v.setLayoutParams(new LinearLayout.LayoutParams(1, dp(a, h)));
        return v;
    }

    static boolean unlocked() {
        return App.unlockedAt > 0 && System.currentTimeMillis() - App.unlockedAt < RELOCK_MS;
    }

    /** Fingerprint/face (strong) or the phone's PIN/pattern/password. Nothing is shown before success. */
    private static boolean prompting = false, declined = false;

    static void unlock(Activity a, Runnable onSuccess) {
        if (unlocked()) { App.unlockedAt = System.currentTimeMillis(); onSuccess.run(); return; }
        if (prompting) return;
        if (declined) { locked(a, "Pulsa «Desbloquear» para continuar.", onSuccess); return; }
        prompting = true;
        int allowed = BiometricManager.Authenticators.BIOMETRIC_STRONG | BiometricManager.Authenticators.DEVICE_CREDENTIAL;
        BiometricManager bm = a.getSystemService(BiometricManager.class);
        if (bm.canAuthenticate(allowed) != BiometricManager.BIOMETRIC_SUCCESS) {
            prompting = false;
            LinearLayout col = screen(a);
            col.addView(text(a, "Protege el teléfono primero", 22, TEXT, true));
            col.addView(text(a, "Configura una huella o un bloqueo de pantalla (PIN, patrón o contraseña) en Ajustes del teléfono. "
                    + "Sin bloqueo, la app no muestra alertas.", 15, MUTED, false));
            return;
        }
        BiometricPrompt prompt = new BiometricPrompt.Builder(a)
                .setTitle("Alertas Paper")
                .setSubtitle("Desbloquea para ver las alertas")
                .setAllowedAuthenticators(allowed)
                .build();
        prompt.authenticate(new CancellationSignal(), a.getMainExecutor(), new BiometricPrompt.AuthenticationCallback() {
            @Override public void onAuthenticationSucceeded(BiometricPrompt.AuthenticationResult result) {
                prompting = declined = false;
                App.unlockedAt = System.currentTimeMillis();
                onSuccess.run();
            }

            @Override public void onAuthenticationError(int code, CharSequence message) {
                prompting = false;
                declined = true;
                locked(a, String.valueOf(message), onSuccess);
            }
        });
    }

    private static void locked(Activity a, String message, Runnable onSuccess) {
        LinearLayout col = screen(a);
        col.addView(text(a, "Bloqueada", 22, TEXT, true));
        col.addView(text(a, message, 14, MUTED, false));
        Button retry = button(a, "Desbloquear", true);
        retry.setOnClickListener(v -> { declined = false; unlock(a, onSuccess); });
        col.addView(gap(a, 12));
        col.addView(retry);
    }
}
