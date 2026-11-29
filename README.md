# Bot de trading en paper · candidata integrada

Laboratorio para diseñar, operar y **evaluar con honestidad** estrategias de trading con datos de mercado reales y dinero
**100 % simulado**: simulación local de MEXC (spot y futuros), cuenta externa **OKX DEMO** (fondos virtuales), dashboard web
local y app Android de solo lectura. No existe ninguna ruta de código que opere con dinero real.

> Estado a 29/11/2026 (`RELEASE paper-20261129-viability-v1`): el sistema está integrado y comprobado; **ninguna estrategia
> ha demostrado todavía rentabilidad neta** con los criterios fijados de antemano. La validación prospectiva con parámetros
> congelados está en curso (ver «Terminado frente a evidencia futura»).

## Garantías

- **Sin dinero real**: MEXC solo tiene un venue simulado local (`mode="simulated_local"`; cualquier otro modo se rechaza);
  OKX está fijado a Demo Trading (cabecera de simulación en cada petición y lista blanca de rutas). `tests/test_deliverable.py`
  comprueba que los modos reales se rechazan.
- **Nada arranca solo**: observación, sesiones simuladas y operaciones demo empiezan solo con un clic del propietario y no se
  reanudan tras un reinicio.
- **Libros íntegros**: contabilidad en SQLite (WAL, `synchronous=FULL`), respaldos antes de cada cambio importante
  (`refs/backup/*` + `recovery-*.bundle`), cierre seguro y reinicio verificado con huella SHA-256 del código cargado.
- **Investigación sin sobreajuste**: protocolos preregistrados y commiteados antes de ver resultados, prueba fuera de
  muestra examinada una sola vez (el código se niega a repetirla), seguimientos prospectivos con parámetros congelados por hash.

## Arquitectura

```mermaid
flowchart LR
  subgraph PUB["Datos públicos (solo GET)"]
    MX[MEXC spot/futuros<br/>velas, cotizaciones, financiación]
    OK[OKX<br/>velas, financiación]
  end
  subgraph SRV["Servidor integrado local :8792"]
    L[integrated.launcher<br/>huella SHA-256 del código]
    S[integrated.server<br/>sesión + CSRF + origen]
    ME[mexc/<br/>observación, política, riesgo,<br/>venue simulado, libros]
    OX[okx/<br/>cliente fijado a DEMO,<br/>diario, conciliación]
    AL[alerts/<br/>avisos FCM cifrados]
    VB[viability/<br/>8 seguimientos paper congelados]
  end
  MX --> ME
  OK --> OX
  MX --> VB
  OK --> VB
  L --> S
  S --> ME & OX & AL & VB
  S -->|HTML/JS| UI[Dashboard web]
  AL -->|copia cifrada AES-GCM| APP[App Android<br/>solo lectura]
  OX -->|órdenes demo| OKD[(Cuenta OKX DEMO<br/>fondos virtuales)]
  ME --> LB[(runtime/mexc<br/>libros SQLite)]
  VB --> VL[(runtime/viability<br/>libros de seguimiento)]
```

Flujo de una decisión MEXC (simulada): velas de 1 min cerradas → política `mexc-rules-v1` (EMA 20/50, rango, impulso) →
filtros de spread, reglas del par y presupuesto (≤ 10 USDT nominal + comisión por entrada, 10 posiciones globales, stop/objetivo
por operación, límite diario opcional) → orden al venue simulado con identificador idempotente → ejecución al toque con
comisión → libro → salidas por stop, objetivo, tiempo o reversión.

```mermaid
flowchart TB
  P[protocol.json preregistrado<br/>commit 84055e7] --> T[Entrenamiento 2022-01 → 2024-06<br/>48 configuraciones]
  T --> SEL[Selección 2024-07 → 2025-06<br/>≤ 2 por mercado]
  SEL --> TE[Prueba 2025-07 → 2026-11<br/>examinada UNA vez]
  TE --> V{Criterios 1–4}
  V -->|nadie cumple| F[Congelación SHA-256<br/>viability/frozen.json]
  P2[protocol-v2.json<br/>H6–H9] --> H9[H9: 2018–2021<br/>examinada una vez]
  P2 --> F
  F --> PP[Paper prospectivo diario<br/>90 / 180 / 365 días]
```

## Estructura

| Carpeta | Contenido |
|---|---|
| `integrated/` | servidor web local, lanzador con huella del código, dashboard (`static/`) |
| `mexc/` | observación pública, universo, política, riesgo, venue simulado, cartera, aprendizaje (modelo en sombra) |
| `okx/` | cuenta OKX DEMO: cliente, credenciales cifradas con DPAPI, diario, conciliación, permisos |
| `alerts/`, `mobile/android-alertas/` | avisos al teléfono y app Android 2.0.3 (versionCode 5) de solo lectura |
| `viability/` | seguimiento prospectivo paper de las estrategias congeladas (`python -m viability`) |
| `backtests/viabilidad_v1/` | investigación de viabilidad: protocolo, descarga, motor, informe, H9 |
| `docs/integrated/` | guías por módulo; `viabilidad/INFORME.md` y `RESULTADOS.md`; `ENTREGA.md` (demostración y rúbrica) |
| `tests/` | batería completa (`tests/run_ci.py`), ensayos de servidor real aislado |
| `config/*.example.json` | perfiles de ejemplo validados (los `*.local.json` reales no se versionan) |

## Instalación

Requisitos: Windows 10/11, Python 3.13 y Node.js ≥ 24 (solo para las pruebas de interfaz).

```powershell
python -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements.txt
Copy-Item config\mexc-sim.example.json config\mexc-sim.local.json   # ajustar y revisar; nunca se versiona
```

En el equipo del propietario, `Abrir-Paper.cmd` usa el entorno ya existente y abre el dashboard en `http://127.0.0.1:8792`
(contraseña local; la primera vez se crea con el lanzador). OKX DEMO se configura desde el dashboard con una clave de
**Demo Trading** (Read + Trade), que se guarda cifrada con DPAPI.

## Pruebas

```powershell
python -X utf8 tests/run_ci.py test-output/ci-report.json
```

Ejecuta toda la batería de Python (incluidas las pruebas contables, que corren en su propio proceso aislado con un *audit
hook* que prohíbe escribir fuera de un sandbox sintético), las pruebas DOM en Node y comprueba que no queden procesos ni
sandboxes residuales. El mismo script corre en GitHub Actions (`.github/workflows/pruebas.yml`). Ensayos con el servidor real
en una copia aislada (otro puerto, sin tocar libros ni sesiones): `tests/viability_isolated_server.py`,
`tests/e2e_isolated_instance.py`.

## Reproducir la investigación

```powershell
python backtests/viabilidad_v1/fetch.py <datos> okx_spot          # y okx_swap, mexc_futures, mexc_funding, binance_funding, manifest
python backtests/viabilidad_v1/research.py <datos> <resultados-nuevos> train    # luego selection; test solo una vez
python backtests/viabilidad_v1/report.py <resultados> docs/integrated/viabilidad/RESULTADOS.md
python -m viability --status
```

## Terminado frente a evidencia futura

| Terminado y comprobado | Requiere evidencia futura |
|---|---|
| Simulación MEXC spot/futuros con contabilidad, riesgo y cierre seguro | Rentabilidad neta: ninguna estrategia cumple todavía los criterios |
| OKX DEMO con conciliación y bloqueo de permisos | Seguimientos paper: 90 días (F4, F5), 180 (carry), 365 (tendencia diaria H6) |
| Dashboard, alertas y app Android 2.0.3 (instalada y verificada el 26/11) | Costos reales en OKX DEMO (H7, requiere el clic del propietario) |
| Diagnóstico de costos, búsqueda preregistrada, prueba única, H9 | Revisión de los seguimientos con sus criterios ya escritos, sin reajustar |
| Batería completa sin errores (dos ejecuciones) y CI | Ejecución del CI en GitHub (el repositorio remoto no se ha actualizado) |

Detalle: `docs/integrated/ENTREGA.md`, `docs/integrated/viabilidad/INFORME.md`, `CONTINUAR.md`.

## Versiones

| Release | Contenido |
|---|---|
| `paper-20261129-viability-v1` | investigación de viabilidad, seguimiento prospectivo, batería contable integrada, entrega |
| `paper-20261126-phone-alerts-v1` | alertas al teléfono, app Android, dashboard remoto cifrado |
| `paper-20261120-okx-permissions-v1` / `-okx-portfolio-v1` / `-okx-demo-v1` | cuenta OKX DEMO, cartera, permisos |
| `paper-20261120-terminal-v1` | centro de operaciones MEXC |
| `paper-20261119-codehash-v1` | huella del código cargado |
| `paper-20261118-workspace-v1` | panel unificado |
