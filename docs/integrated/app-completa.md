# Alertas Paper 2.0: avisos selectivos, dashboard remoto y app completa (26/11/2026)

Everything stays in **simulation** (paper trading): MEXC public data, simulated orders in the local book. The app is **read-only**: it does not start, stop or send anything to the bot.

## 1. Selective notifications (`alerts/quality.py`, `alerts/service.py`)

The filter **only decides what reaches the phone**. It does not change the engine's decisions, orders, limits, balances, or probabilities (test `test_filter_never_changes_the_engine`: same orders with the filter on, off, or with extreme thresholds). Everything is still recorded in the alerts journal and in the dashboard.

### What is computed for each signal (closed 1-min MEXC candles + current quote)

| Check | How it is computed | Proposed threshold |
|---|---|---|
| Data quality | 60 consecutive closed candles, last one under 3 min old, quote under 15 s | required |
| Move in favor | change over the last 15 min in the direction of the signal | ≥ 0.4 % |
| Versus its usual variation | move ÷ (std. dev. of 1-min returns over the previous 45 min × √15) | ≥ 2 σ |
| Not extreme | if it exceeds this multiple → «conviene evitar» (risk of a sharp reversal) | ≤ 8 σ |
| No sharp drop against | drop (longs) or rise (shorts) from the 30-min extreme, in σ | ≤ 3 σ |
| Volume | average of the last 15 min ÷ average of the previous 45 | ≥ 1.3× |
| 24 h liquidity | 24 h MEXC volume (universe); if unavailable it is reported and not used | ≥ 1,000,000 USDT |
| Spread and costs | current spread; round trip = 2 × taker + spread | ≤ 5 bps |
| Net potential / risk | (target − entry − fees − spread) ÷ (entry − stop + fees + spread) | ≥ 1.5× |
| Strategy | direction and conditions of the bot's policy (same decision path) | required |

Classification: **destacada** (passes everything → notified), **normal** (fails movement/volume/R-R → dashboard only), **conviene evitar** (extreme move, sharp drop against the signal, expensive spread or low liquidity → never notified as an opportunity), **sin datos**. A drop like NVIDIA's is not a buy: a long after a collapse is marked «conviene evitar» (test `test_crash_is_not_a_buy_opportunity`).

Four separate quantities (never merged into a "success rate"):
- **Technical relevance 0–100**: 40·min(1, σ/(2·σmín)) + 30·min(1, vol/(2·volmín)) + 30·min(1, R/(2·Rmín)). Used only for ranking. It is not a probability.
- **Net potential if the target is reached** and **estimated risk if the stop is hit**: scenarios with fees and spread; they do not include funding or slippage.
- **Statistical expectation**: only if the active policy produces probabilities (neural candidate). Its probability is "15-min return above costs", so the expectation of the target/stop pair is shown as **not computable**. With `mexc-rules-v1` it reads "No disponible".

### Frequency
- Cooldown for the same opportunity (market, instrument, direction, policy): `cooldown_minutes` (45), never shorter than the maximum holding time. It uses the SQLite journal → **persists across cycles and restarts**.
- Global limit `max_notifications_per_hour` (4) for opportunities and simulated entries; when it is reached, the next ones stay «solo dashboard: límite global». The most relevant ones are notified first (across both markets).
- Expiry: candle close + 180 s (or the neural forecast's expiry); re-checked before sending; FCM TTL = expiry.
- Routine simulated operations: recorded as «solo dashboard: entrada/salida rutinaria». Notified only if the entry was destacada; **the exit of an announced entry is always notified** (follow-up). `routine_simulated=true` notifies everything again.
- **Risk notices** (own channel, own limit of 6/h, 60 min cooldown): simulated liquidation, daily loss limit, MEXC data more than 3 min old with open positions, and a sharp move (≥ 1 % and ≥ 3 σ) against an **announced** simulated position.

### How to adjust it
Dashboard → **Estado** → *Alertas al teléfono* → **Filtro de relevancia**: each value has its explanation and the proposed value; «Guardar filtro» applies from the next cycle; «Volver a los valores propuestos» restores them. «Selección y descarte recientes» shows, per signal, the decision and its reasons. **They are preliminary technical proposals, not validated parameters.** Saved in `runtime/alerts/settings.json` (`relevance`).

Before: ~70 notifications/hour (26/11, 17–21 h UTC: 118 opportunities, 94 entries, 96 exits). With the defaults, the expectation is at most 4/h for opportunities + entries, plus the follow-up of what was announced and the risk notices.

## 2. Remote dashboard (`alerts/remote.py`)

- The computer **only makes outgoing HTTPS requests** to Google: every 30 s it builds a copy of the same `MexcService.state()` (status, instruments and prices, positions, equity, orders, fills and costs, real 2 h charts, equity over 24 h, decisions and reasons, learning and selected model, alerts and discard reasons), compresses it, **encrypts it with AES-256-GCM using the phone's key** (the one from pairing, which Firebase never sees) and writes it to `paper_devices/{phone_id}/snapshot/current` in Firestore.
- The phone signs in to **Firebase Authentication** with a *custom token* signed on the computer (uid = phone id, claim `paper_dashboard`). The token arrives encrypted through FCM; the app keeps only the refresh token (Android Keystore). There is no credential in the APK.
- Firestore rules: each phone can read **only its own document**; nobody can write from the app. Even with misconfigured rules the content is encrypted.
- **Revocation**: «Revocar acceso remoto» (or revoking the phone) deletes the document and disables the phone's Firebase user (its refresh token stops working); retried until it is confirmed.
- Time: the app uses the document's `updateTime` (Google's clock) and `generated_at`; **live** if the copy is ≤ max(90 s, 3 × interval) old, **atrasado** up to 5 min, **computadora desconectada** after that. Without internet on the phone it shows the saved copy labeled "no es información en vivo". Separately: "observación detenida" and "datos de MEXC atrasados".
- Cost: 1 write every 30 s ≈ 2,880/day (free quota of the Spark plan: 20,000 writes/day). No billing.
- No remote control in this version (read-only priority).

Exact rules (also in the dashboard, «Copiar reglas»): see `FIRESTORE_RULES` in `alerts/remote.py`.

## 3. App 2.0 (`mobile/android-alertas`, versionCode 2)

- Sections: **Inicio** (connection with the real time, simulated equity and its 24 h chart, bot status, recent notices), **Mercado** (filters, instruments with price, real mini-chart and decision; detail with a 2 h chart, decision, reasons and probabilities only if they exist; learning and model), **Cartera** (equity, cash, invested, margin, per-account results, positions with stop/target/entry over a real chart, fills with fees, orders), **Alertas** (filters Opportunities/Simulated/Risk/System; the bot's journal including what was not notified; selection and discard reasons), **Ajustes** (pairing, remote access, privacy, read-only filter, USB, unpair).
- Alert detail: what matters first (opportunity vs. simulated operation), the chart **captured when the alert was generated** with stop/target lines, key numbers, separated analysis (relevance, net potential, risk, expectation), weak points; technical details collapsible.
- Notification: natural title and text from the computer (`headline`/`body`), short line with market, price, stop, target and validity; expanded with the real chart (BigPictureStyle). Channels: Opportunities, Simulated operations, **Risk notices**, Tests.
- Screenshots allowed (no `FLAG_SECURE`); recents thumbnail hidden (`setRecentsScreenshotEnabled(false)`, Android 13+); lock with fingerprint/credential when opening and after 60 s away; **the content is cleared before the prompt is shown** (nothing stays visible behind it); private lock-screen notification.
- After pairing: «Ir al inicio» button; action results (USB sync, remote access, manual refresh) stay saved with their time.
- Compatible with old alerts (without `headline`, `relevance` or `chart`).

## 4. Updating without losing the pairing
Same key (`alertas-paper.jks`, SHA-256 certificate `ea18dfcf…515d`, identical to 1.0's) and versionCode 2 > 1: `adb install -r` keeps data, pairing and history. **Never uninstall.**
