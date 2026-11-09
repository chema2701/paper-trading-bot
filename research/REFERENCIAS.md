# Revisión de referencias utilizada para v1

Se leyeron ambos documentos de especificación, las 15 páginas del PDF y las celdas de
los tres notebooks como JSON, sin ejecutar sus celdas. Los originales permanecen intactos.
`reports/educational-references.json` registra rutas, SHA256, errores de sintaxis y errores
guardados. Las imágenes de los notebooks no se utilizaron como evidencia financiera.

- `LAR_P05_03Sep26 (1).ipynb`: se aprovechan retornos simples/logarítmicos y volatilidad
  como conceptos. No se copia `dropna()` global entre mercados con calendarios distintos,
  anualización diaria para minutos, `MFD_ALLOW_SEALING` ni el mapa con zmin=zmax=1.
- `Untitled1.ipynb`: entrada artificial f entre -2 y 2 y niveles mensuales centrados
  describen ajuste de curva, no un objetivo futuro. Sus métricas in-sample y escaladores
  sobre toda la muestra no acreditan pronóstico. Se rechazó expresamente su fallback
  sintético y la selección arbitraria de columna. Se confirmó la coma faltante en celda 22.
- `Untitled3_3.ipynb`: variables fuera de orden, descarga EUR/USD fallida, vacíos y errores
  de formas/entrenamiento; las salidas lineales/MSE y una red mayor no son probabilidades.
  Se reconstruyó un MLP binario pequeño con log-loss, en lugar de copiar esas celdas.
- PDF: se aplicaron trazabilidad, objetivos futuros, purga temporal, transformaciones
  ajustadas solo en TR, ventanas expansivas, referencias sencillas y ejecución posterior
  con costos. La contradicción entre exigir +20% y no exigir ganancias no se usó para
  manipular resultados. T4, LSTM, React/Ollama/MEXC y 1500 observaciones DIARIAS pertenecen
  al trabajo educativo y no reemplazan la especificación actual de investigación en Alpaca.

Fuentes primarias técnicas consultadas para implementar este experimento:

- [Barras históricas Alpaca](https://docs.alpaca.markets/us/reference/stockbars): endpoint,
  timeframe, límite total por página, paginación obligatoria, feed, raw y mapeo asof.
- [FAQ de datos Alpaca](https://docs.alpaca.markets/us/docs/market-data-faq): diferencia de
  cobertura IEX/SIP y fallos de permisos. No se cambia de feed ni se contrata un plan.
- [Calibración scikit-learn](https://scikit-learn.org/stable/modules/calibration.html):
  evaluación de fiabilidad y distinción entre calibración y discriminación de Brier/log-loss.
- [MLPClassifier](https://scikit-learn.org/stable/modules/generated/sklearn.neural_network.MLPClassifier.html):
  clasificador de red pequeña y desactivación de validación interna aleatoria.

No se asumieron tarifas, spreads observados ni compatibilidad de órdenes fraccionarias
por estas referencias. Los costos del replay son supuestos declarados y la ejecución
paper/fraccionaria sigue pendiente de validación y autorización separadas.