# Candidata integrada Alpaca Paper v1

Esta candidata está en `candidata-paper-v1`, rama `candidate/integrated-paper-v1`. El punto de recuperación y los comandos de pruebas están en [CONTINUAR.md](CONTINUAR.md). La entrega conserva el modelo congelado **NO OPERAR, umbral 1.01**. La validación técnica no demuestra rentabilidad.

## Inicio manual desde computadora

Abra **Abrir-Paper.cmd** con doble clic, o ejecute en CMD:

```bat
cd /d "C:\Users\jmns2\Documents\Codex\2026-11-05\trading-bot-dashboard-8c1cce6\repositorio\candidata-paper-v1"
Abrir-Paper.cmd
```

Abra **http://127.0.0.1:8792** e ingrese su contraseña de dashboard existente. No necesita habilitar scripts de PowerShell. El lanzador reutiliza el Python de investigación instalado; no instala dependencias. No ejecuta main.py ni run_bot.ps1.

El servidor usa, solo para lectura, estos archivos privados existentes:

- Autenticación: `..\config\dashboard-auth.local.json`.
- Credenciales: `C:\Users\jmns2\Documents\Codex\2026-11-04\trading-bot-alpaca-paper-20261104\repositorio\config\alpaca-paper.local.json`.

Puede indicar otros archivos existentes mediante `Abrir-Paper.cmd --auth-file "<archivo.local.json>" --paper-config "<archivo.local.json>"`. Nunca pegue claves en comandos, informes, Git ni CONTINUAR.md.

Arranca con observación y operaciones apagadas. No hay tarea, temporizador ni activación programada para el **16 de noviembre de 2026 a las 09:00, Ciudad de México**. El usuario decide cuándo pulsar los controles.

## Controles y perfil visible

1. **Iniciar observación**: activa un observador independiente de barras cerradas IEX, variables, probabilidades y resultados del modelo congelado. No activa operaciones ni el protocolo original. Espere la primera recepción reciente.
2. **Comprobar requisitos**: verifica endpoint/cuenta, instancia, conciliación, efectivo, reservas, protecciones, mercado/reloj y datos recientes. Puede abrir una sesión contable de consulta; no autoriza entradas ni salidas locales.
3. **Iniciar operaciones PAPER**: muestra el perfil y repite comprobaciones. Solo la solicitud autenticada, con CSRF e identidad durable, habilita la sesión si todas pasan. Puede completar una sesión válida con cero operaciones.
4. **Pausar nuevas entradas**: impide nuevas compras y conserva gestión de salidas propias. Entradas pendientes GTC y protecciones ya alojadas siguen en Alpaca.
5. **Detener operaciones**: termina entradas y gestión local; no vende posiciones ni cancela órdenes o protecciones del proveedor. No equivale a liquidar la cuenta.

Perfil `paper-cash-10-v1`: efectivo virtual disponible, sin margen; USD 10 máximo por entrada; hasta diez símbolos contando posiciones existentes, SPY y entradas pendientes; una posición por símbolo; sin cortos ni piramidación; SPY excluida de compras; disparador de stop del 2%, take-profit del 4%, salida temporal a 60 minutos y deterioro en dos observaciones distintas recientes. No hay corte diario obligatorio. No se aumenta el riesgo para admitir una entrada. [Política exacta y fuentes oficiales](docs/integrated/politica.md).

Cerrar sesión pausa entradas inmediatamente. La ausencia de pulsos del navegador durante más de 90 s se revisa cada 5 s, sujeta al GET que esté terminando. Cerrar la pestaña conserva protecciones nativas. Reiniciar servidor o recuperar Internet exige una nueva habilitación manual; jamás recupera permisos de compra automáticamente.

## Impedimentos reales para operaciones conectadas

- **Libro independiente pendiente de preparación**: no se migró ni inicializó automáticamente una cartera. El panel puede observar sin ese libro. El botón explica el bloqueo.
- **SPY conserva su bloqueo pendiente**: no se vendió, protegió ni modificó. La conciliación exige evidencia íntegra de todas las posiciones y órdenes y protección nativa suficiente. Resolver SPY requiere un procedimiento específico autorizado por el usuario y una nueva captura/migración de evidencia; esta entrega no lo ejecuta ni ofrece un botón para saltarlo.
- **No existe política de compra conectada aprobada**: el modelo congelado sigue NO OPERAR. Ninguna probabilidad alta ni entrenamiento sintético autoriza compras. La política experimental de las pruebas existe exclusivamente en un broker sintético sin credenciales; no es una política conectada promocionable.
- **Fracciones con protección exigida no acreditadas**: se bloquean. La candidata solo tiene una ruta de entrada implementada de una acción entera con bracket nativo, dentro de USD 10. La mayor parte del universo puede quedar descartada por precio. Los parciales carecen de hijos activos hasta completar el bracket; se contabilizan y pausan nuevas entradas, mostrando revisión requerida. No se oculta esa exposición ni se afirma protección garantizada.
- **Comprobación real de cuenta/mercado**: la hará el botón con GET autenticados cuando el usuario lo active. Durante desarrollo no se enviaron órdenes externas ni se verificó una nueva sesión conectada contra Alpaca.
- **Revisión visual pendiente**: el host del navegador no estuvo disponible y la apertura de Edge agotó la aprobación. Hay validación DOM y HTTP, pero no aprobación visual de escritorio o móvil.

## Celular

El panel tiene CSS adaptable y las siete secciones integradas. **No hay un enlace móvil operativo nuevo en esta entrega**: el servidor escucha exclusivamente en loopback. El enlace existente `https://chemaslap.tail76df7f.ts.net` sigue destinado al servidor original; no se redirigió ni se presenta como acceso a esta candidata.

Para usar la candidata desde el celular hace falta una ruta HTTPS privada independiente hacia `127.0.0.1:8792`, autorizada y configurada por separado. Una vez exista, inicie `Abrir-Paper.cmd --origin "https://<origen-privado-independiente>"` y abra exactamente ese origen desde su red privada. Este parámetro valida Host/Origin y cookies Secure; no configura proxy, firewall ni acceso público. No reutilice la ruta del protocolo activo.

## Preparar libro por copia, después de autorizar el procedimiento pendiente

Estas instrucciones son para una preparación futura explícita. No las ejecute para saltar el bloqueo de SPY. Primero debe existir evidencia contable íntegra y un procedimiento autorizado que resuelva las protecciones heredadas, con el escritor de trading de esa cuenta detenido por su responsable. El observador del protocolo puede permanecer independiente.

Desde PowerShell en esta candidata:

```powershell
$PaperPython = 'C:\Users\jmns2\Documents\Codex\2026-11-08\trading-bot-predictive-research-v1\.venv-research\Scripts\python.exe'
& $PaperPython -B -X utf8 -m integrated prepare-account --source '<libro-Alpaca-v1-o-v2-consistente.sqlite3>'
```

El comando lee origen en modo ro, valida UUID/modalidad/endpoint y crea `runtime/multiasset-paper/<UUID>/account.sqlite3` únicamente si no existe. Conserva saldos, FILL y bloqueos; cambia solo metadatos de ruta y deja sesión apagada. No consulta ni envía órdenes al proveedor. Si el destino ya existe, se rechaza: **no borre la base para volver a inicializarla**. Un bloqueo no se elimina automáticamente.

## Ensayo completo sin Alpaca

La demostración persistente de entrega está en `..\entregas-paper-v1\demostracion-final\demonstration.json`, junto con sus respaldos/restauración sintéticos. Incluye activación manual simulada, doble clic, datos/decisión, reserva, parcial, FILL, protección completa, desconexión, salida temporal con respuesta perdida, reinicio apagado y restauración contable exacta.

Para repetir voluntariamente en un destino nuevo, sin credenciales ni conexiones externas:

```powershell
& $PaperPython -B -X utf8 -m integrated simulate --output '.\test-output\mi-ensayo-nuevo'
```

Para explorar la UI con un broker simulado separado: `Abrir-Paper.cmd --demo`. Cada inicio crea un directorio sintético nuevo y sigue exigiendo login y clic manual. El indicador muestra SIMULACIÓN OFFLINE. No mezcle sus resultados con las diez sesiones prospectivas.

## Parada, respaldo y recuperación conservando movimientos nuevos

1. Pulse **Pausar** o **Detener** según la gestión que desee conservar; consulte órdenes pendientes en Alpaca. Detener no liquida.
2. Cierre solo la consola de esta candidata con Ctrl+C. Deje finalizar los GET y el cierre del diario; no termine servidores del protocolo.
3. Respalde los datos actuales en una carpeta nueva:

```powershell
& $PaperPython -B -X utf8 -m integrated backup --output '..\entregas-paper-v1\respaldo-datos-nuevo'
& $PaperPython -B -X utf8 -m integrated restore-data --source '..\entregas-paper-v1\respaldo-datos-nuevo' --output '..\entregas-paper-v1\restauracion-datos-nueva'
```

El respaldo exige servidor/sesión detenidos, usa la API SQLite y registra hashes. No incluye claves ni archivos de autenticación. La restauración solo admite destino inexistente y conserva saldos y FILL; ajusta metadatos de ruta y desactiva la sesión. No trunca diarios dañados.

**Nunca copie un respaldo antiguo sobre runtime, logs o cartera que tenga movimientos posteriores.** Conserve ambos conjuntos; restaure en otra carpeta, compare FILL/identidades, y concilie por GET con Alpaca antes de cualquier nueva habilitación. Órdenes que se ejecuten en Alpaca mientras el servidor esté cerrado deben recuperarse por identidad y actividades; no se deducen de diferencias de saldo. Una discrepancia o evidencia incompleta bloquea entradas.

Código: `..\entregas-paper-v1\candidata-final.bundle`; restauración de comprobación: `..\entregas-paper-v1\restauracion-codigo`. El recibo externo `entrega-final.json` identifica commit y SHA256. Los datos originales tienen respaldo separado en `..\entregas-paper-v1\datos-originales-20261115`, con una copia de cuenta ya restaurada y comprobada. Los originales y sus respaldos anteriores se conservan.

## Aprendizaje por lotes, sin tareas recurrentes

[Contrato y comandos del flujo](docs/integrated/aprendizaje.md). El comando exige un manifiesto de datos elegibles y cuatro particiones temporales purgadas. No consume el test consultado ni la ventana prospectiva. Conserva modelo candidato, hashes, calibración y comparación con referencia constante y MLP congelado. La promoción manual cambia únicamente el modelo de análisis de la candidata; no altera el original ni autoriza compras. Promoción, reversión y entrenamiento se bloquean mientras haya una sesión contable/operativa de esta candidata. No cambian pesos durante operaciones.

Resultados técnicos y límites: [validación](docs/integrated/validacion.md).
