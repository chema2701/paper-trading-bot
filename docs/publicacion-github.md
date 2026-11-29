# Publicación en GitHub: correspondencia de commits

La rama `candidate/integrated-paper-v1` de <https://github.com/chema2701/paper-trading-bot> es una **copia revisada** de
la rama local del mismo nombre (último commit original `b00130b`). El proyecto local no se modificó.

## Qué cambió respecto al historial original

1. **Sin registros del paper trading.** Se quitó `logs/` de todos los commits: `paper_portfolio.json` (cartera),
   `paper_trades.csv` (libro de operaciones), `equity_history.csv`, `cash_interest.csv` y `runtime.log`. Siguen en el
   equipo del propietario y `/logs/` queda en `.gitignore`.
2. **Correo de autor.** El correo personal de los commits se sustituyó por `chema2701@users.noreply.github.com`. Nombres,
   fechas, mensajes y el resto de los archivos son idénticos.
3. **Commit final de publicación** (después de los 69 reescritos): la comprobación de compatibilidad de esquema de
   `tests/run_isolated_tests.py` lee un estado **ficticio** (`tests/fixtures/paper_state/paper_portfolio.json`) en lugar
   del libro real. No se omite ninguna prueba. Se añaden este documento y una nota en el README.

4. **Segundo commit de publicación** (correcciones para GitHub Actions, que no se reproducían en el equipo local):
   `integrated/__main__.py` ya no falla al importarse en un clon con pocas carpetas padre (antes `ROOT.parents[3]`
   lanzaba `IndexError`; en el equipo del propietario la ruta resultante es la misma), y
   `tests/test_c23_regressions.py` compara rutas reales, porque el runner usa nombres cortos 8.3 (`RUNNER~1`).
   Estos dos cambios **no están en el proyecto local**.

Revisión previa (los 69 commits, 933 objetos): sin claves de API, tokens, claves de firma, `google-services.json`,
cuentas de servicio, bases `.sqlite3` ni configuraciones `*.local.json`. Las únicas coincidencias son material de prueba:
una clave RSA generada en tiempo de ejecución en `tests/test_phone_alerts.py`, tokens `ya29.test`/`ya29.remote` falsos y
la contraseña de un fixture de ensayo en `integrated/recovery.py`.

**Los hashes citados en la documentación** (por ejemplo `46f5c77` en `docs/correccion_46f5c77.md`) son los originales.
Usa esta tabla para encontrar el commit publicado equivalente.

## Tabla (del más antiguo al más reciente)

| # | Original | Publicado | Asunto |
|---:|---|---|---|
| 1 | `9748d50fd6ed` | `c0794b2a2c13` | Respaldo previo a mantenimiento; originales sin modificar |
| 2 | `f96376131f65` | `79c08602713c` | Record verified code baseline before C1/C4 maintenance |
| 3 | `63ecd41c4a92` | `5f1690a22ce8` | Validate paper state strictly and persist JSON with atomic replacement |
| 4 | `cfb35272be8c` | `fd3de7424a70` | Protect complete accounting cycles with a shared reentrant data lock |
| 5 | `a5cd0abe0b07` | `5ef56c46a28f` | Confirm paper orders and interest atomically with idempotent SQLite receipts |
| 6 | `f48835ba6112` | `9cbc64ff2085` | Fix bounded legacy rate compatibility and long-path recovery; rehearse copied migration |
| 7 | `20e8194863c1` | `6e1105d8fb86` | Prepare data-free cumulative candidate, fail-closed launcher and authorized cutover procedure |
| 8 | `b649695b0938` | `b5ca88682df5` | Preserve validated bytes when exporting historical CRLF Git blobs |
| 9 | `26afbcd74925` | `60881744d6c3` | Integrate SPY Alpaca paper execution with durable intents and confirmed-fill ledger |
| 10 | `46f5c775b2f3` | `a009d9f52cf0` | Add autonomous multiasset Alpaca Paper engine with guarded execution |
| 11 | `8c1cce65ce24` | `dc080c0a694f` | Recover coherent paper evidence and evaluate quotes on receipt |
| 12 | `043e400a4564` | `3f7aea2bd12d` | Preserve initial authenticated read-only dashboard and tests |
| 13 | `4603aa02092f` | `35a773653b11` | Finish local dashboard handoff and isolated QA; document blocked visual review |
| 14 | `7ce1c8ab67a1` | `a8aba8bf0335` | Preserve local dashboard chart correction in permanent research copy |
| 15 | `b40dea9eb619` | `387e2a891ab8` | Implement isolated minute probability research and freeze real-data models before final test |
| 16 | `44ade5b1d263` | `9cd7827d2b3c` | Report untouched real-data final test and preserve exact audited research artifact bytes |
| 17 | `8e039c1af6d1` | `1304af11e67a` | Record verified recovery and final research integrity evidence |
| 18 | `47f3f93fe3ea` | `ce981552aecf` | Finalize research delivery documentation and verify saved experiment evidence |
| 19 | `dc4252f5c5f2` | `cd2d53447aac` | Checkpoint connected observation, paused dashboard and saved prospective evidence |
| 20 | `b90f9de9a62d` | `fac06830ce3e` | Finalize read-only model observation, prospective evidence and recovery guides |
| 21 | `2a3401249286` | `1496ca533191` | Register fixed prospective window and immutable automatic session reports |
| 22 | `43d9747377aa` | `87dc4f997e08` | Add isolated read-only explorer for the frozen independent MLP classifiers |
| 23 | `b2b21e81e00f` | `ab74b003c2d5` | Preserve verification report bytes and normalize explorer recovery format |
| 24 | `a900f3390a9e` | `4ae036792d72` | Checkpoint independent integrated paper candidate and recovery instructions |
| 25 | `723f29e7d0be` | `686efda4566f` | Integrate manually armed paper controls, guarded engine, neural cache and batch workflow |
| 26 | `b1fcdd543093` | `a91f58a6ce3f` | Verify durable paper recovery, incremental observation, secure HTTP controls and isolated end-to-end rehearsal |
| 27 | `d5dc50ad2e6a` | `236f9a4b4669` | Deliver integrated paper candidate with launcher, verified recovery and explicit operating blockers |
| 28 | `48986159e60f` | `2237be8e72bd` | Record final restored-code verification and exact manual recovery handoff |
| 29 | `943ec5802d57` | `53e30a4fbde4` | Implement conditional paper experiment, durable DAY fractions and distinct authenticated controls |
| 30 | `9fdec261bd89` | `21c1f2350980` | Verify paper account copy, authorized precision repair and authenticated fractional recovery; preserve operating blockers |
| 31 | `7b82361fd491` | `0195e4911868` | Replay frozen strategy on separate IEX data and add reviewed single-use PAPER legacy exit |
| 32 | `cf739b381ac9` | `0da26b82fdcc` | Close PAPER evaluation with insufficient evidence and verify recovery and Windows startup |
| 33 | `fd1ac06209cd` | `45033a356bc4` | Add explicitly authorized unvalidated PAPER trial with SPY as reference only |
| 34 | `28917f289caf` | `53f2e52455dc` | Redesign Paper dashboard with Tabler-inspired terminal and cache-only charts |
| 35 | `25fd513d6ade` | `64c9b8b1a541` | Add midnight dashboard and digital brain inspector with verified records |
| 36 | `f5e9a9901039` | `5d4ac4e04dbf` | Unify dashboard reports, financial activity and guarded manual analysis workflow |
| 37 | `8390dd718963` | `e36c0a9a15c3` | Detect stale server code by fingerprint, not only RELEASE string |
| 38 | `1e119d0b029c` | `23186078e6e7` | Verify manual PAPER activation readiness and fix mobile activity overflow |
| 39 | `428c815b3a80` | `7a39f13479ce` | Add MEXC spot and futures with real public data and local simulated execution |
| 40 | `5d417936eee7` | `3f80f8a75269` | Make MEXC simulated spot/futures the automatic operating platform; Alpaca read-only |
| 41 | `acd501b7fce4` | `9b84cddb30f8` | Per-trade loss control, leverage-independent entry budget and crypto neural pipeline |
| 42 | `a5b0b26025f4` | `b5a18b65c278` | Select crypto neural candidate per market in the MEXC simulator; journal forecasts before decisions |
| 43 | `db7f7e862cec` | `93d7a5f6c2dd` | Operations center backend: universe discovery, valuation accounting, equity history, chart data, learning loop, safe shutdown |
| 44 | `017f2fabd39a` | `41d4f92a3bdd` | Operations center UI: MEXC as main Mercado view with terminal, assets, universe, learning and crypto brain |
| 45 | `47eaa3d388d1` | `c443eb653876` | Terminal polish from real-data runs: funding cache, stablecoin filter, brain layout, forecast diary; docs and handoff |
| 46 | `134a9868ead6` | `4c4b7817f580` | Fix unsellable spot residue retries and audit-event spam, EOL-insensitive code fingerprint, learning status/gate/recovery and ledger seeding |
| 47 | `a464175c6db6` | `cd841148972c` | Show open positions from the books after restart, learning reacts at once when observation starts, e2e isolated-instance check |
| 48 | `33d7b6b8b2ce` | `e57b8099f17a` | Terminal UI tests: animation only on received changes, offline positions |
| 49 | `1f751daeb454` | `0a918f48d06a` | Safe restart tool: include launcher stub and wrapper in the process family |
| 50 | `033255beb5f2` | `573e8ea037d0` | Docs and handoff: safe restart, residue handling, learning status, recovery |
| 51 | `60e690a56abd` | `f58cbc8a4281` | Dashboard redesign: black/gold/crimson palette and purposeful motion |
| 52 | `3c27cb829db3` | `00fa9dacb33e` | Cerebro: holographic 3D brain over real forecasts and neurons |
| 53 | `0794f5af7db4` | `6a7a3b60d1da` | OKX DEMO: external demo account pinned to Demo Trading, 24/7 observation, owner-started demo trading |
| 54 | `96c0476c6f9c` | `23d9c95c73a7` | Cartera OKX DEMO, live refresh and 60+60 universe with eligibility |
| 55 | `9d9aaeac97e1` | `77c2a5fcc26a` | OKX DEMO: key permissions (50123), per-market requirements, verifiable universe, environment-scoped views, read-only contrast |
| 56 | `e5f378db206e` | `f7bf8a69e84b` | CONTINUAR: OKX permissions delivery state |
| 57 | `1f71a783ae9f` | `3712613c446d` | CONTINUAR: restart preparation and MEXC lot classification |
| 58 | `ad6c311d012f` | `83dd0ad0659e` | Alertas al teléfono: señales del bot sin ejecutar, avisos de la simulación MEXC, app Android propia con FCM cifrado |
| 59 | `0f7a94cb19e2` | `c31388411d69` | CONTINUAR: alertas al teléfono, reinicio seguro hecho |
| 60 | `84055e76f255` | `9fcda6b2593b` | viabilidad-v1: protocolo preregistrado (criterios antes de ver resultados) |
| 61 | `896d9afce7ee` | `fec7303c70ca` | viabilidad-v1: enmienda A1 (financiación Binance como aproximación) antes de resultados |
| 62 | `e6ef9666805f` | `0dd340cd77ab` | viabilidad-v2: protocolo preregistrado (H6-H9) antes de datos prospectivos |
| 63 | `335fd19cd6dd` | `16c7336983f8` | Trabajo previo pendiente (26–27/11): app 2.0 y dashboard remoto, precisión MEXC, indicadores v1, panel Análisis del bot |
| 64 | `58cedc77a3d5` | `60a4892b439d` | viabilidad-v1/v2: diagnóstico, búsqueda preregistrada, seguimiento prospectivo paper |
| 65 | `d7a24ad0ceb4` | `7c6412594f72` | Batería completa sin errores: pruebas contables en su sandbox aislado, prueba OKX determinista, versión única |
| 66 | `674fc580fed8` | `95ab5273cb76` | Entrega: README con diagramas, ejemplos de configuración validados, dependencias, CI, matriz de evidencia |
| 67 | `4585ef343328` | `009c79b4c59b` | Entrega alineada con la rúbrica oficial: matriz por indicador, guion de 10 min, tabla de API, diagramas verificados |
| 68 | `99b54467caad` | `8b9795a1800e` | Rúbrica: intervalo de Wilson y acierto de equilibrio, revisión de tipos en CI, prueba OKX sin dependencia del reloj |
| 69 | `b00130b8431f` | `a117108b05a8` | Cierre de la entrega: estado real en README y CONTINUAR (final-3, mypy, Wilson, residuos, entregables) |
