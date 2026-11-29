# Entrega · demostración y matriz de evidencia (29/11/2026)

Versión entregada: `RELEASE paper-20261129-viability-v1`, rama `candidate/integrated-paper-v1` (commits locales; el remoto no se
ha actualizado). Todo en simulación MEXC y OKX DEMO; **no hay ruta de dinero real**. No se declara rentabilidad demostrada.

No se encontró una rúbrica oficial dentro del proyecto: la matriz usa los indicadores del encargo (criterios 1–6 de viabilidad
y entregables pedidos). Conviene alinearla con la rúbrica de la materia antes de presentar.

## 1. Matriz de evidencia por indicador

Estado: **Cumplido** (comprobado hoy), **No cumplido** (evaluado, resultado negativo), **En curso** (necesita tiempo futuro).

| # | Indicador | Estado | Evidencia |
|---|---|---|---|
| V1 | Expectativa positiva después de costos | **No cumplido** | `viabilidad/RESULTADOS.md`: ninguna estrategia direccional con IC 95 % > 0 en prueba; carry +0,5 %/año significativo pero 20 operaciones |
| V2 | Evidencia fuera de muestra con incertidumbre y muestra | Cumplido (método) / No cumplido (resultado) | prueba 07/2025–11/2026 examinada una vez (`resultados/test-examined-*.json`), bootstrap por bloques semanales, PSR/DSR |
| V3 | Riesgo y drawdown dentro de límites previos | No cumplido | drawdown de F4 58 % > límite; F1 diaria 25–31 % en prueba; límites en `protocol.json` |
| V4 | Resistencia a costos y ejecución peor | Evaluado | comisiones ×2, deslizamiento ×3 y retraso de 1 h por candidato (`test-*.json`, `stress_costs`, `delayed_1h`) |
| V5 | Validación prospectiva paper con parámetros congelados | **En curso** | `viability/frozen.json` (SHA-256 por estrategia), 8 seguimientos; progreso real al 29/11: **0 de 90 días prospectivos** (el único día registrado es previo a la congelación) |
| V6 | Funcionamiento estable y decisiones auditables | Cumplido | repetición determinista en cada seguimiento, hash de entradas, `tests/test_viability_forward.py`, servidor aislado 13/13 |
| D1 | Diagnóstico de la estrategia actual (señal, costos, frecuencia, salidas, activos) | Cumplido | `viabilidad/INFORME.md` §3: −0,6 pb brutos frente a 14 pb de costo; 72 % salidas por reversión |
| D2 | Alternativas justificadas por hipótesis, mercados por separado | Cumplido | F1–F5 en MEXC spot, MEXC futuros, OKX spot, OKX swap y carry (`RESULTADOS.md`) |
| D3 | Criterios previos, control de variantes, datos nuevos reservados | Cumplido | commits `84055e7`, `896d9af` (enmienda antes de resultados), `e6ef966`; presupuesto de 48 configuraciones; H9 2018–2021 examinada una vez |
| D4 | Siguiente experimento con causa y presupuesto | Cumplido | `protocol-v2.json` (H6–H9, prioridades, duraciones) |
| S1 | Sistema integrado y comprobado | Cumplido | ensayo con servidor real aislado 24/24 PASS (`test-output/e2e-entrega-20261129b/`), viabilidad 13/13 |
| S2 | Operaciones simuladas, PnL y contabilidad | Cumplido | e2e pasos 6–11 y 15–16: presupuesto ≤ 10 USDT, 10 posiciones, PnL realizado/no realizado separado, identidad contable 0,0, libros intactos tras Ctrl+C |
| S3 | Controles de riesgo | Cumplido | e2e 7, 8, 12, 19: presupuesto, límite global, pausa de entradas, límite de pérdida diaria bloquea el inicio |
| S4 | Integridad contable bajo concurrencia | Cumplido | `test_accounting_lock` y `test_transactions` (61 pruebas en su sandbox aislado) dentro de la batería |
| S5 | Dashboard | Cumplido | pruebas DOM en Node; capturas `test-output/viabilidad-20261129/capturas/` (escritorio y 375 px) |
| S6 | App Android | Cumplido (compila hoy) / verificado en dispositivo el 26–27/11 | `test-output/android-entrega-20261129/` (APK de depuración 2.0.3, versionCode 5); hoy no había teléfono conectado |
| S7 | Dinero real bloqueado | Cumplido | `tests/test_deliverable.py` (modos reales rechazados), cliente OKX fijado a demo |
| E1 | Batería completa sin errores, dos ejecuciones | Cumplido | `test-output/bateria-20261129/final-A.json` y `final-B.json` (ver §3) |
| E2 | CI | Preparado | `.github/workflows/pruebas.yml` llama a `tests/run_ci.py`; no se ha ejecutado en GitHub |
| E3 | README, versiones, configuración de ejemplo, dependencias, diagramas | Cumplido | `README.md`, `config/*.example.json` (validados por prueba), `requirements.txt` → lock exacto |
| E4 | Repositorio sin secretos | Cumplido | `tests/test_deliverable.py`: sin `*.local.json`, libros, claves, bundles ni PEM literales versionados |
| E5 | Presentación con resultados reales | Cumplido | `../entregas-paper-v1/viabilidad-20261129/Bot-trading-paper-viabilidad.pptx`, renderizada con PowerPoint (`render/`) |

## 2. Guion de la demostración (≈ 12 minutos)

Preparación (la víspera): `Abrir-Paper.cmd`, iniciar sesión, «Iniciar observación MEXC» unos minutos antes para tener datos.
Si no hay red o el servidor no arranca, usar el plan B.

| Min | Qué mostrar | Dónde | Mensaje |
|---|---|---|---|
| 0–1 | Garantías | Estado → versión y huella del código | todo es simulado o demo; el código cargado = disco |
| 1–3 | Decisión explicada | Mercado → decisiones y «Análisis del bot» | EMA 20/50 en 1 min, filtros y motivos de no entrar |
| 3–5 | PnL y riesgo | Mercado → cartera, curva de patrimonio; botón «Pausar entradas» | presupuesto 10 USDT, 10 posiciones, stop por operación |
| 5–6 | OKX DEMO | Mercado → Entorno OKX DEMO → conciliación (solo lectura) | cuenta externa con fondos virtuales; nada se opera solo |
| 6–9 | Viabilidad | Modelo → «Viabilidad económica» y la presentación (diap. 13–17) | por qué la estrategia de 1 min pierde, qué se probó y por qué nada se aprueba |
| 9–10 | Validación en curso | Modelo → seguimientos: «0 días prospectivos», repetición OK | qué falta y cuándo se revisa (90/180/365 días) |
| 10–11 | Teléfono | app Alertas Paper (solo lectura) | copia cifrada; no puede operar |
| 11–12 | Calidad | `test-output/bateria-20261129/final-A.json` | batería completa sin errores, dos veces |

Plan B sin red: `python tests/viability_preview.py <carpeta-nueva>` (vista previa aislada con los libros de seguimiento
copiados) y las capturas de `test-output/`; la presentación contiene todas las cifras.

## 3. Resultados de las ejecuciones completas

Resumen versionado: `docs/integrated/reports/bateria-20261129.json` (registros completos en `test-output/bateria-20261129/`).

| Ejecución (`tests/run_ci.py`) | Python | Node (DOM) | Residuos | Resultado |
|---|---|---|---|---|
| final-1 · 29/11 03:56–04:06 UTC | 663 pruebas, 0 fallos, 0 errores, 0 omitidas | 3/3 | ninguno | APROBADA |
| final-2 · 29/11 04:06–04:17 UTC | 663 pruebas, 0 fallos, 0 errores, 0 omitidas | 3/3 | ninguno | APROBADA |

Antes de esta entrega la batería daba 654 pruebas con 47 errores (`test_accounting_lock`, `test_transactions`). Causas y
correcciones: ver CONTINUAR.md. Los intentos intermedios fallidos se conservan (`intento-A/B/C-*`). Servidor real aislado
(`tests/e2e_isolated_instance.py`, puerto 8794): 24/24 PASS. Huellas de libros, estado y seguimientos idénticas antes y después.

## 4. Qué es evidencia futura (no terminado a propósito)

- Seguimientos prospectivos: revisión a 90 días (F4, F5: no antes del 28/02/2027), 180 días (carry) y 365 días (H6,
  ~29/11/2027), con los criterios ya escritos; parámetros congelados, sin acortar ni reajustar.
- H7 costos reales en OKX DEMO: ≤ 50 órdenes de ≤ 10 USDT; requiere que el propietario inicie las operaciones demo.
- Ejecución del CI en GitHub y revisión de la app en el teléfono el día de la demostración.
