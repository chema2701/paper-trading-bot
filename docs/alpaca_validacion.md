# Validación de Alpaca Paper — 2026-11-04

Base: b649695b0938233a579cfdac226b6ec743f4a4fc.
Rama: feature/alpaca-paper.

Resultados finales en la ubicación permanente:

| Validación | Pruebas | Fallos | Errores |
| --- | ---: | ---: | ---: |
| Suite aislada stdlib (incluye 46 pruebas nuevas Alpaca) | 154 | 0 | 0 |
| Recorrido con pandas/estrategia real y HTTP simulado | 8 | 0 | 0 |
| Compatibilidad pandas del simulador existente | 3 | 0 | 0 |
| Total | 165 | 0 | 0 |

Python 3.13.15 y pandas 3.0.5 ya instalados. Sin instalaciones.
Red bloqueada por auditoría en los tres runners. Escrituras limitadas a carpetas
sintéticas nuevas. main.py y run_bot.ps1 no se ejecutaron. No hubo conexiones
autenticadas, órdenes externas, cambios de tareas ni migración de datos activos.

Evidencia conservada fuera de Git (solo datos sintéticos):

- ../test-output/permanente-stdlib.txt
- ../test-output/permanente-alpaca.txt
- ../test-output/permanente-pandas.txt

Se verificaron 136 archivos del original y candidata con SHA-256 antes/después
al retirar la carpeta de preparación del original: sin diferencias. La candidata
permanece limpia en el commit base. El diff de entrega únicamente agrega archivos;
no cambia estrategia, riesgo, main, launcher ni logs históricos existentes.

Respaldo anterior: ../base-b649695.bundle, verificado y restaurado en
../verificacion-respaldo con HEAD igual a la base. SHA-256 del bundle base:
53E0315DBDE877973D043B2B65C2E96DF02349163F01A85238B1D24A438DC885.

La configuración local real y la base demo no se han creado. La vista previa
incluida usa un UUID sintético expresamente etiquetado. La comprobación real de
credenciales y la primera compra de USD 10 quedan para la revisión posterior del
usuario, con comandos separados en alpaca_paper.md.