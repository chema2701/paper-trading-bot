# Candidata integrada Alpaca Paper v1

Actualización: 2026-11-15, Ciudad de México. Rama `candidate/integrated-paper-v1`.

## Autorización y límites permanentes

Implementar y probar autónomamente la solicitud adjunta completa. Nunca enviar órdenes externas durante el desarrollo, ejecutar main.py/run_bot.ps1, modificar SPY/cartera original, reiniciar procesos existentes ni cambiar tareas, proxy o firewall. No hay activación programada: el usuario iniciará manualmente, previsto el 16-11-2026 a las 09:00 de Ciudad de México.

## Guardado y comprobado

- Candidata permanente independiente: este directorio, clon sin hardlinks de `../red-neuronal-v1/consulta` en b2b21e8. Incluye contabilidad, ejecución, investigación, observación, protocolo y vista neuronal.
- Base neuronal limpia y `git fsck --full` sin corrupción (solo blobs colgantes). Bundle completo verificado: `../entregas-paper-v1/base-neuronal.bundle`.
- Cambio previo ajeno en dashboard/static/app.js del repositorio padre conservado; parche en `../entregas-paper-v1/dashboard-original-sin-commit.patch`. No tocarlo.
- Python reutilizable: `C:\Users\jmns2\Documents\Codex\2026-11-08\trading-bot-predictive-research-v1\.venv-research\Scripts\python.exe`. No instalar dependencias.
- Modelo congelado umbral 1.01 / NO OPERAR: conservar byte por byte. No entrenar con test consultado ni ventana prospectiva actual.

## Pendientes

1. Implementar paquete integrado, controles autenticados con CSRF e idempotencia durable y perfil experimental separado.
2. Conectar observación independiente y vista neuronal usando caché; mantener protocolo original intacto.
3. Integrar motor y recuperación: efectivo sin margen, USD 10, diez posiciones incluyendo SPY, sin nuevas compras SPY; mantener bloqueo de protección legado.
4. Política de salidas por protección, tiempo y deterioro; flujo candidato por lotes sin promoción automática.
5. Pruebas dirigidas y E2E con broker simulado y fallos; QA visual si disponible.
6. Lanzador .cmd, entrega, commits y bundle final restaurado/verificado.

## Evidencia y fallos encontrados

- Motor heredado exige límites diarios y brackets enteros: el perfil nuevo debe ser separado; nunca flexibilizar el modelo congelado.
- Alpaca documenta órdenes fraccionarias DAY; brackets activan hijos al llenado completo. No asumir fracciones GTC/bracket ni protección inmediata de parciales.
- Git del protocolo externo requiere `git -c safe.directory=<ruta> ...` por propietario distinto. No cambiar configuración global.
- `python` no está en PATH: usar el ejecutable existente anterior.
- No se han ejecutado entrenamientos ni pruebas costosas en esta tarea.

## Comandos y siguiente acción exacta

Desde este directorio, usar el Python anterior con `-B -X utf8`. Siguiente: implementar `integrated/` y sus pruebas offline reutilizando Engine/Ledger/ObservationSource/Inspector; después ejecutar solo la nueva suite y registrar sus resultados aquí. Todos los datos de prueba en directorios temporales, originales solo lectura.
