# Alertas al teléfono (simulación MEXC)

> **Versión 2.0 (26/11):** modo selectivo de avisos, dashboard remoto cifrado y app rediseñada: ver [app-completa.md](app-completa.md). Lo que sigue describe la base (vinculación, cifrado, entrega).

App Android propia **Alertas Paper** (`mx.paper.alertas`) que recibe avisos del bot mientras la computadora observa datos reales de MEXC y simula operaciones localmente. Sin Google Play, sin Tailscale, sin Telegram ni otra app de notificaciones. Nunca hay dinero real.

## Qué se avisa

| Tipo | Origen | Qué significa |
|---|---|---|
| **Oportunidad** | Misma ruta de decisión que el dashboard (`MexcService._evaluate_entry`) evaluada **sin ejecutar órdenes** durante la observación, con los mismos controles: frescura de datos, órdenes inciertas, pérdida diaria, reglas de MEXC, saldo, presupuesto por entrada, límite global de posiciones y una posición por subyacente | El bot abriría ahora. Nadie ha comprado nada. Caduca en minutos. |
| **Entrada simulada** | Ejecución en el libro local `runtime/mexc/sim-*/ledger.sqlite3` | El bot abrió una posición **simulada**. |
| **Salida simulada** | Ejecución de cierre (tiempo, reversión, horizonte, stop, objetivo, hueco, liquidación simulada) | Salida de una posición **simulada** del bot; no implica que tú hayas comprado. |
| Prueba / vinculación / revocación | Botones del dashboard | No son señales. |

Cada señal lleva: instrumento exacto y mercado (spot o perpetuo USDT-M), acción (comprar, vender, abrir largo/corto, cerrar largo/corto), monto nominal en USDT, margen (distinto de la exposición en futuros), cantidad, contratos y apalancamiento, precio de referencia (ask/bid de MEXC), stop, objetivo, salida por tiempo, motivo literal del bot, política o modelo (`mexc-rules-v1` = reglas sin probabilidades; `neural:<versión>` = probabilidades calibradas del propio modelo), hora de los datos, de generación y caducidad, y la fuente. Toda estrategia figura como **experimental, no validada**. No se inventan precios ni probabilidades; no hay modelo de lenguaje en la decisión.

**No hay seguimiento de operaciones manuales.** Si operas por tu cuenta tras una oportunidad, el bot no te avisará de tu salida. Las salidas avisadas son solo de posiciones simuladas.

Universo: todos los símbolos que el bot observa en ese ciclo (configurados + universo automático + posiciones abiertas). Pares entre activos (p. ej. plata contra oro) no existen en el bot y no se avisan.

## Garantías de funcionamiento

- **Sin repeticiones**: identificador único por señal u orden simulada en `runtime/alerts/alerts.sqlite3`; una misma idea (mercado, símbolo, dirección, política) no se repite durante su tiempo máximo de tenencia; marcas de agua durables de ejecuciones y eventos, así que un reinicio no reenvía nada ni anuncia historia anterior a la instalación.
- **Caducidad**: oportunidad válida hasta el cierre de la barra + 180 s (regla `MAX_BAR_AGE` de la política) o la caducidad del pronóstico neuronal. Antes de enviar se vuelve a comprobar; una caducada queda «caducada (no enviada)». El TTL de FCM termina en la caducidad. El teléfono guarda sin sonar las que lleguen tarde y retira la notificación al caducar.
- **Datos atrasados**: no se generan compras con cotizaciones de más de 15 s ni con los bloqueos del motor activos.
- **Datos de prueba**: si la fuente no es `api.mexc.com` (fixtures, demo) las alertas se registran como prueba y **no se envían**.
- **Aislamiento**: la evaluación y el registro son locales y van dentro de `try`; el envío corre en su propio hilo con reintentos (5 s, 10 s… hasta 5 min). Una caída de FCM, de Internet o un error de alertas no detiene la observación ni la gestión de posiciones simuladas (probado).
- **Activar/desactivar**: Estado → *Alertas al teléfono* (activadas, oportunidades, entradas/salidas simuladas, spot, futuros, detalles en pantalla bloqueada). Funciona solo con «Iniciar observación MEXC»; no hace falta iniciar operaciones simuladas. Con operaciones simuladas activas el bot ejecuta y avisa de la ejecución (no duplica con una oportunidad).

## Seguridad

- **Cifrado extremo a extremo**: cada alerta se cifra con AES-256-GCM con una clave propia del teléfono generada al vincular. Firebase solo transporta texto cifrado (mensajes de datos, prioridad alta, ≤ 4 KB).
- **Credenciales del servidor** (cuenta de servicio de Firebase): se cargan desde el dashboard, se cifran con DPAPI de Windows en `runtime/alerts/` (fuera de Git) y nunca se devuelven. No están en el APK. El APK no lleva `google-services.json`: la app recibe las opciones públicas de Firebase al vincularse.
- **Vinculación solo por cable USB**: `adb reverse tcp:8792 tcp:8792` hace que `127.0.0.1:8792` del teléfono llegue a la computadora por el cable. No se abre nada en la red local ni en Internet; el dashboard conserva su contraseña. Las rutas del teléfono rechazan peticiones de navegador (cabecera `Origin`), exigen el código de 6 dígitos (10 min, 5 intentos) o una firma HMAC con la clave del teléfono.
- **Revocación**: botón «Revocar» del dashboard (envía un último aviso cifrado para que la app borre su clave y deja de enviar). En la app: «Desvincular este teléfono».
- **App**: huella o credencial de bloqueo del teléfono para abrirla (se vuelve a pedir tras 60 s fuera), capturas permitidas dentro de la app y miniatura de recientes oculta (versión 2.0), sin copias de seguridad, clave y alertas cifradas con Android Keystore. En la pantalla bloqueada solo aparece «Alerta del bot (simulación)» salvo que actives los detalles.
- **Entrega real**: «aceptada por FCM» no es entrega. La app confirma la recepción por USB (automática si el cable está conectado; botón «Sincronizar por USB»), y aparece en «Recepción confirmada».

## Pasos que debes hacer tú (una vez)

### A. Proyecto de Firebase (gratis, plan Spark, sin tarjeta)
1. Abre <https://console.firebase.google.com> con tu cuenta de Google → **Crear un proyecto** → nombre, por ejemplo `alertas-paper` → **desactiva Google Analytics** → Crear.
2. En la página del proyecto pulsa el icono **Android** (Agregar app) → *Nombre del paquete*: `mx.paper.alertas` → apodo `Alertas Paper` → deja vacío el SHA-1 → **Registrar app** → **Descargar google-services.json** → pulsa Siguiente/Continuar hasta terminar (no hace falta tocar Gradle).
3. Engranaje ⚙ → **Configuración del proyecto** → pestaña **Cloud Messaging**: comprueba que «API de Firebase Cloud Messaging (V1)» dice *Habilitada* (en proyectos nuevos lo está).
4. Pestaña **Cuentas de servicio** → **Generar nueva clave privada** → Generar clave. Se descarga un JSON: es un secreto, no lo pegues en ningún chat.
5. Dashboard → **Estado** → *Alertas al teléfono*: en «google-services.json de la app» elige el archivo del paso 2 y pulsa **Cargar configuración**; en «Clave de cuenta de servicio (JSON)» elige el del paso 4 y pulsa **Cargar credencial**. La confirmación o el error aparece junto a cada archivo. Después de confirmar que la credencial se guardó cifrada, borra el JSON de la clave de Descargas (queda cifrado en la computadora).

### B. Teléfono Samsung
1. Ajustes → Acerca del teléfono → Información de software → toca 7 veces **Número de compilación** (pide tu PIN).
2. Ajustes → **Opciones de desarrollador** → activa **Depuración USB**.
3. Conecta el cable USB; en el teléfono acepta **«¿Permitir depuración USB?»** (marca «Permitir siempre desde esta computadora»).
4. Instala el APK desde la computadora (PowerShell):
   ```powershell
   & "C:\Users\jmns2\Documents\Codex\android-toolchain\sdk\platform-tools\adb.exe" install -r "C:\Users\jmns2\Documents\Codex\2026-11-05\trading-bot-dashboard-8c1cce6\repositorio\entregas-paper-v1\alertas-telefono-20261126\AlertasPaper-1.0.apk"
   ```
   Debe responder `Success`. (Alternativa sin cable: copia el APK al teléfono y ábrelo permitiendo «Instalar apps desconocidas» para Mis archivos; Play Protect puede avisar de una app no publicada: «Instalar de todas formas».)
5. Abre **Alertas Paper**, desbloquea con la huella, **permite las notificaciones**.
6. Ajustes → Aplicaciones → Alertas Paper → **Batería → Sin restricciones** (evita que el ahorro de energía de Samsung retrase avisos).

### C. Vincular y verificar
1. Dashboard (servidor ya reiniciado con esta versión) → Estado → *Alertas al teléfono* → marca **Alertas activadas** → **Vincular teléfono (USB)**. El dashboard abre el túnel USB y muestra un código.
2. En la app: **Vincular con la computadora** → escribe el código → *Vinculado*. Debe llegar «Vinculación completada».
3. **Enviar notificación de prueba**. Debe llegar «PRUEBA — no es una señal». Para confirmarlo a la computadora: en la app «Sincronizar por USB»; en el dashboard aparece «recibida».
4. Desconecta el cable y vuelve a enviar una prueba: debe llegar por Internet (datos móviles o Wi-Fi) con la app cerrada.
5. Mercado → **Iniciar observación MEXC**. No hace falta iniciar operaciones simuladas.

## Archivos

- Servidor: `alerts/` (`service.py` registro/envío/vinculación, `signals.py` contenido, `fcm.py` API HTTP v1, `crypto.py` AES-GCM/RS256/DPAPI, `usb.py` adb reverse); enganche en `mexc/service.py` (`_evaluate_entry`, `_dry_signals`, `tick`); rutas en `integrated/server.py` (`/api/alerts/*`, `/api/mobile/*`); arranque en `integrated/__main__.py`; tarjeta `integrated/static/alerts.js`.
- Datos: `runtime/alerts/` (alertas, entregas, teléfonos cifrados, credencial cifrada, ajustes). Fuera de Git.
- App: `mobile/android-alertas/` (Java, solo `firebase-messaging`; minSdk 30). Firma: `C:\Users\jmns2\Documents\Codex\android-toolchain\keystore\alertas-paper.jks` + `mobile/android-alertas/keystore.local.properties` (fuera de Git; consérvalos para poder actualizar la app). Compilar:
  ```powershell
  $T='C:\Users\jmns2\Documents\Codex\android-toolchain'; $env:JAVA_HOME="$T\jdk17"; $env:ANDROID_HOME="$T\sdk"; $env:GRADLE_USER_HOME="$T\gradle-home"; & "$T\gradle\bin\gradle.bat" -p mobile\android-alertas --no-daemon assembleRelease
  ```
- Pruebas: `tests/test_phone_alerts.py` (23); vista previa `tests/phone_alerts_preview.py` (datos inventados, FCM falso).
