# Validación y preservación del protocolo

Registro final: [xnys-20261110-20261123-v1-r2.json](xnys-20261110-20261123-v1-r2.json).
Guía y comandos exactos: [../PROTOCOLO.md](../PROTOCOLO.md).

Estado real de entrega: **registrado y sin activar**. No se inició un servidor nuevo ni se
sustituyó el activo. No existen observations o reports reales en la carpeta de la nueva
entrega. Los recibos de activación de los ensayos pertenecen a temporales de software,
con reloj simulado y clientes sin red; no son activaciones de la ventana financiera.

## Inscripción antes de las sesiones futuras

Registro final UTC: **2026-11-09T23:17:54.998586+00:00**.
SHA256 semántico: a8569580ac9a6d607f30ce52d6801e2e504f61ecff4c1c7377ead0032c508897.
SHA256 del JSON: 39d1e02591802dc5ab375299bea9ebafdac4cec2945a90403a64fa52b11fa087.

Fechas: 10, 11, 12, 13, 16, 17, 18, 19, 20 y 23 de noviembre de 2026.
El 9 de noviembre no se puntúa como evidencia de esta ventana.
No hay datos predictivos reales nuevos de estas diez sesiones durante la implementación.

La primera inscripción de las 23:13:54 UTC se conserva en el JSON v1 y REGISTRO.md.
La revisión r2 corrige únicamente la indentación del informe Markdown y su hash de código.
Se verificó igualdad completa del diseño, exceptuando fecha de registro y hashes de
implementación: fechas, criterios, objetivos, modelo, contrato, costos, umbrales y prior
son idénticos. La primera inscripción no se sobrescribió ni se activó.
El código actual valida los hashes del registro final r2; el inicial es un antecedente.

## Pruebas de software

| Evidencia en observation/reports/ | Casos distintos aprobados |
| --- | ---: |
| protocol-tests-final.txt | 37 |
| observation-regression-protocol.txt | 48 |
| legacy-dashboard-protocol.txt | 25 |
| legacy-http-protocol.txt | 9 |
| protocol-dom-tests.txt | 10 |
| Total distinto de esta entrega | 129 |

protocol-markdown-regression.txt conserva tres casos afectados repetidos después de la
corrección de presentación, todos aprobados; no se vuelven a contar.
protocol-validation-final.json conserva los hashes de todos los registros y el estado final.
La sintaxis JavaScript fue comprobada. Los diez casos DOM son software simulado, sin
navegador/red ni aprobación visual de escritorio o celular.

Cobertura del protocolo: diez sesiones XNYS, Veterans Day abierto, fin de semana, Thanksgiving
y cierre anticipado; rejilla de variables/horizonte congelados; inscripción previa;
rechazo de desplazamiento de la ventana, cambios del prior o hashes; criterios de calidad
en sus fronteras; corte antes/después de cierre+15 min; ausencia de datos sin métricas cero;
captura con apéndice concurrente parcial, reintento íntegro y cola corrupta sin reparación;
deduplicación y reinicio; generación al siguiente inicio; sesiones incompletas; preservación
de cortes anteriores; resoluciones tardías; comparación por exactamente los mismos IDs;
prior constante intacto; exclusión del 9 de noviembre; bloqueo de otra instancia; puerto
ocupado sin activación; trabajador pausado que genera sin llamar al proveedor;
reproducción de tablas sin nueva evidencia.

Las 129 pruebas no son 129 aciertos o resultados independientes. No se repitieron los 282
tests de la entrega de investigación ni su test histórico; no se calcularon métricas
financieras reales de la ventana futura. Los modelos no se reentrenaron o recalibraron.

## Incidencias conservadas

- El primer comando PowerShell usó HOME, variable reservada de solo lectura. Se detuvo
  antes de crear archivos; se sustituyó por una variable específica de la tarea.
- El ensayo inicial usó una ruta temporal demasiado anidada y devolvió FileNotFoundError:
  [Errno 2] al superar el límite de longitud de Windows. Se acortaron las rutas runtime
  independientes y los temporales; el caso sin datos pasó después.
- protocol-tests-first.txt conserva 30 casos con una expectativa fallida: el ensayo suponía
  que todos los ausentes se resolverían en el primer backfill. El observador existente deja
  un caso recién declarado ausente durante su espera de una hora. Se corrigió solo la
  expectativa, sin forzar etiquetas o cambiar esa lógica. La suite final pasó 37/37.
- La revisión de presentación encontró cuatro espacios delante de párrafos Markdown,
  introducidos al publicar solo sesiones cambiadas. Se normalizó el formato y se probaron
  el caso vacío, la reproducción y una resolución tardía. No cambió ninguna métrica.
  La nueva inscripción conserva como antecedente inmutable la anterior.
- Un intento de orquestación tuvo un error de sintaxis antes de ejecutar el comando; se
  volvió a emitir de forma válida. No modificó el repositorio original ni el diario.

No quedan errores de implementación conocidos que bloqueen el protocolo.
Los límites de cobertura, datos, potencia y validación visual permanecen explícitos;
no son pruebas aprobadas de calidad predictiva.

## Respaldos verificados antes de modificar

Código base b90f9de: bundle observation-final-20261109.bundle, restaurado por Git en esta
copia y verificado mediante fsck. El bundle original tiene SHA256:
679827e7149a75951c879f14505dfd69ee5fbfd49bed089fb0e661ce369efb5d.

Respaldo independiente de datos de entrada:
C:\Users\jmns2\Documents\Codex\2026-11-09\trading-bot-protocol-input-backup-20261109-224729.

Contiene una captura coherente del diario activo al cursor del 9 de noviembre 22:47:05 UTC:
4867 eventos, 22011575 bytes y 470 respuestas originales con hashes verificados; conserva
también los 81 archivos y manifiesto del informe/analizador previo. No contiene claves,
autenticación o writer.lock copiado. Los originales permanecen intactos y pueden continuar
recibiendo apéndices del servidor que ya estaba activo.

También se revalidaron los 280 archivos /111133260 bytes del respaldo independiente
trading-bot-research-data-backup-47f3f93. No se restauraron sobre sus originales.
[Recibo de preparación](../observation/reports/protocol-base-backup.json).

El bundle final de esta etapa, la restauración probada y su manifiesto quedan en la carpeta
hermana respaldo. El manifiesto externo identifica el commit final y verifica que el
registro, código fijado, modelos y corrección SVG sobreviven al checkout sin cambios.
Los atributos Git mantienen bytes exactos en los archivos sujetos a hashes.

## Archivos y límites

Se añaden protocolo, captura y coordinador de informes en observation/, junto al adaptador
del analizador anterior y sus pruebas. dashboard/__main__.py agrega la opción explícita;
ObservationService conserva su trabajador, y source.py incorpora solamente una barrera
de calendario para ese perfil. app.js/index.html muestran el avance. Se conserva el arreglo
del atributo hidden del gráfico. No se modifica research/predictive o el modelo congelado.

No se instalaron dependencias. No se ejecutaron main.py, run_bot.ps1, el motor o un ejecutor.
No se enviaron órdenes, consultaron cuentas o modificaron cartera, SPY, credenciales,
históricos activos, tareas, firewall o Tailscale. El acceso privado y la autenticación
existente se conservan para el futuro inicio manual.

Los informes usan etiquetas ya persistidas y costos/aperturas supuestos; no sustituyen
cotizaciones bid/ask, fills o PnL real. No hay intervalos o p-valores, no se presupone
independencia de pronósticos y diez sesiones no garantizan potencia.
La conclusión admite evidencia insuficiente. **NO OPERAR**.
