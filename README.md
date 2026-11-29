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
  MX -->|"REST GET · sondeo por minuto"| ME
  OK -->|"REST GET"| OX
  MX -->|"REST GET"| VB
  OK -->|"REST GET"| VB
  L --> S
  S --> ME & OX & AL & VB
  UI[Dashboard web] <-->|"REST JSON · sondeo 10 s · cookie + CSRF"| S
  AL -->|"copia cifrada AES-GCM"| APP[App Android<br/>solo lectura]
  OX <-->|"WebSocket DEMO público y privado · reconexión + respaldo REST"| OKD[(Cuenta OKX DEMO<br/>fondos virtuales)]
  OX -->|"REST · órdenes demo"| OKD
  ME --> LB[(runtime/mexc<br/>libros SQLite)]
  VB --> VL[(runtime/viability<br/>libros de seguimiento)]
```

El navegador nunca llama a un broker: solo habla con el servidor local. Rutas, validación y errores:
[`docs/integrated/API.md`](docs/integrated/API.md).

### Flujo de una decisión (simulación MEXC)

```mermaid
flowchart TB
  A[Vela de 1 min cerrada<br/>diario append-only] --> B[Política mexc-rules-v1<br/>EMA 20/50 · rango 30 min · retorno 15 min]
  B -->|"sin tendencia, spread alto,<br/>rango alto o enfriamiento"| W[Decisión registrada:<br/>esperar + motivos]
  B -->|"largo · o corto solo en futuros"| R{Riesgo determinista<br/>≤ 10 USDT por entrada · 10 posiciones<br/>límite diario · datos ≤ edad máx.<br/>entradas habilitadas}
  R -->|veto| V[Rechazo con motivo<br/>sin intención registrada]
  R -->|ok| N[Stop y objetivo calculados ANTES de entrar<br/>redondeados al tick hacia la entrada]
  N --> I[Intención durable<br/>id idempotente]
  I --> X[Venue simulado<br/>ejecución al toque + comisión taker]
  X --> L[(Libro SQLite)]
  L --> E{Salidas}
  E -->|"stop u objetivo · con cada cotización"| C[Cierre]
  E -->|"tiempo máximo · o reversión tras 5 min · al cierre de vela"| C
  M[Modelo neuronal en sombra] -.->|"solo pronostica · no puede ordenar"| F[(Diario de pronósticos)]
```

La IA (modelo neuronal calibrado) **no decide órdenes**: pronostica en sombra y el riesgo determinista tiene veto
vinculante. Una política neuronal solo podría seleccionarse si supera la prueba sellada y el propietario la elige.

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
| `docs/integrated/` | guías por módulo; `API.md` (rutas); `viabilidad/INFORME.md` y `RESULTADOS.md`; `ENTREGA.md` (matriz de la rúbrica oficial y demostración de 10 min) |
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
sandboxes residuales. El mismo script corre en GitHub Actions (`.github/workflows/pruebas.yml`), precedido de una
revisión de tipos: `python -m pip install mypy==1.13.0` y `python -m mypy` (configuración en `mypy.ini`). Ensayos con el servidor real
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
| Batería completa sin errores: 663 pruebas dos veces y 671 en la ejecución final-3 con el código definitivo; tipos revisados con mypy (0 errores) | Resultado del CI en GitHub Actions (pestaña *Actions* del repositorio publicado) |
| Acierto con intervalo de Wilson y acierto de equilibrio publicados (`viabilidad/RESULTADOS.md`) | Exportación y hash encadenado de la bitácora; LLM/agentes (criterio 4 de la rúbrica) |

Detalle: `docs/integrated/ENTREGA.md`, `docs/integrated/viabilidad/INFORME.md`, `CONTINUAR.md`.

Copia pública: sin los registros locales del paper trading (`logs/`) y con el correo de autor anonimizado. La
correspondencia entre los commits originales citados en la documentación y los publicados está en
`docs/publicacion-github.md`.

## Versiones

| Release | Contenido |
|---|---|
| `paper-20261129-viability-v1` | investigación de viabilidad, seguimiento prospectivo, batería contable integrada, entrega |
| `paper-20261126-phone-alerts-v1` | alertas al teléfono, app Android, dashboard remoto cifrado |
| `paper-20261120-okx-permissions-v1` / `-okx-portfolio-v1` / `-okx-demo-v1` | cuenta OKX DEMO, cartera, permisos |
| `paper-20261120-terminal-v1` | centro de operaciones MEXC |
| `paper-20261119-codehash-v1` | huella del código cargado |
| `paper-20261118-workspace-v1` | panel unificado |
