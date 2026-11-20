"""What exists, what was verified and what is pending. Shown verbatim in the dashboard.

status: real_data       real public MEXC data (GET, no keys)
        simulated       implemented against the local simulated venue only
        pending         not implemented
        not_in_api      not offered by the official API (documentation read 2026-11-19)
"""
DOCS_CHECKED = '2026-11-19'

CAPABILITIES = [
    # area, function, official endpoint, status, verification
    ('spot', 'Reglas de símbolo (mínimos, paso, precisión, comisiones, tipos)', 'GET /api/v3/exchangeInfo', 'real_data', 'test_mexc.RulesTests'),
    ('spot', 'Cotización bid/ask con tamaño', 'GET /api/v3/ticker/bookTicker', 'real_data', 'test_mexc.CollectorTests'),
    ('spot', 'Barras cerradas 1m en diario propio', 'GET /api/v3/klines', 'real_data', 'test_mexc.CollectorTests'),
    ('spot', 'Órdenes LIMIT / MARKET / LIMIT_MAKER', 'POST /api/v3/order (no usado)', 'simulated', 'test_mexc.SpotTests'),
    ('spot', 'Saldos, tenencias y coste medio', 'GET /api/v3/account (no usado)', 'simulated', 'test_mexc.SpotTests'),
    ('spot', 'Ejecuciones y comisiones', 'GET /api/v3/myTrades (no usado)', 'simulated', 'test_mexc.SpotTests'),
    ('spot', 'Consulta por id de cliente tras respuesta perdida', 'GET /api/v3/order origClientOrderId (no usado)', 'simulated', 'test_mexc.UncertaintyTests'),
    ('spot', 'Stop-loss / take-profit', 'Sin endpoint: STOP_MARKET_ORDER es solo de consulta; sin OCO', 'not_in_api', 'Protección local simulada: test_mexc.SpotTests'),
    ('spot', 'IOC / FOK en BTCUSDT, ETHUSDT, SOLUSDT', 'orderTypes de exchangeInfo solo lista LIMIT, MARKET, LIMIT_MAKER', 'not_in_api', 'test_mexc.RulesTests'),
    ('futures', 'Reglas de contrato (contractSize, priceUnit, volUnit, min/maxVol, apalancamiento, márgenes, apiAllowed)', 'GET /api/v1/contract/detail', 'real_data', 'test_mexc.RulesTests'),
    ('futures', 'Bid/ask, precio justo e índice', 'GET /api/v1/contract/ticker', 'real_data', 'test_mexc.CollectorTests'),
    ('futures', 'Tasa de financiación vigente e histórico', 'GET /api/v1/contract/funding_rate/{s}, /funding_rate/history', 'real_data', 'test_mexc.CollectorTests'),
    ('futures', 'Barras cerradas Min1 en diario propio', 'GET /api/v1/contract/kline/{s}', 'real_data', 'test_mexc.CollectorTests'),
    ('futures', 'Abrir/cerrar largo y corto (modo hedge), margen aislado', 'POST /api/v1/private/order/create (no usado)', 'simulated', 'test_mexc.FuturesTests'),
    ('futures', 'Apalancamiento dentro del contrato y del límite configurado', 'POST /api/v1/private/position/change_leverage (no usado)', 'simulated', 'test_mexc.FuturesTests'),
    ('futures', 'Financiación aplicada a posiciones', 'Evento de MEXC; simulado con la tasa real observada', 'simulated', 'test_mexc.FuturesTests'),
    ('futures', 'Precio de liquidación y liquidación', 'liquidatePrice en open_positions (no usado); fórmula aislada aproximada', 'simulated', 'test_mexc.FuturesTests'),
    ('futures', 'TP/SL por posición', 'POST /api/v1/private/stoporder/place (no usado); disparo local por precio justo', 'simulated', 'test_mexc.FuturesTests'),
    ('futures', 'Consulta/cancelación por externalOid', 'GET /order/external/{s}/{id}, POST cancel_with_external (no usados)', 'simulated', 'test_mexc.UncertaintyTests'),
    ('futures', 'Margen cruzado', 'openType=2 documentado', 'pending', None),
    ('futures', 'Modo one-way / cambio de modo de posición', 'position_mode documentado', 'pending', None),
    ('futures', 'Cambio de apalancamiento con posición abierta', 'change_leverage documentado', 'pending', None),
    ('futures', 'Niveles de riesgo (riskLimitCustom) en margen de mantenimiento', 'contract/detail', 'pending', 'Se usa el nivel 1'),
    ('futures', 'Profundidad del libro para ejecución', 'Ticker sin tamaños; depth documentado', 'pending', 'Ejecución completa al mejor precio'),
    ('both', 'Envío de órdenes reales', 'Requiere KYC, permisos de trading y autorización expresa', 'pending', 'No implementado: no existe ruta de envío real'),
    ('both', 'Entorno de pruebas (testnet / sandbox) de API', 'No documentado; solo POST /api/v3/order/test en spot', 'not_in_api', None),
    ('both', 'Modelo neuronal cripto (datos, objetivos con costos, particiones, referencias, registro)', 'mexc.neural; no decide órdenes', 'simulated', 'test_mexc_neural.NeuralTests'),
    ('futures', 'Candidato neuronal calibrado como política seleccionable (experimental)', 'mexc.candidate + mexc.forecast; pronóstico registrado antes de decidir', 'simulated', 'test_mexc_neural_live, test_mexc_candidate'),
    ('spot', 'Candidato neuronal spot', 'Sin historia spot suficiente; nunca se usa el modelo de futuros', 'pending', 'Spot decide con mexc-rules-v1'),
    ('futures', 'Histórico público de 30 días (Min1) y financiación', 'GET /api/v1/contract/kline/{s} start/end; funding_rate/history', 'real_data', 'test_mexc_neural.BackfillTests'),
    ('spot', 'Histórico de 1m más allá de 500 barras', 'startTime/endTime ignorados en 1m/5m (comprobado 19/11/2026)', 'not_in_api', 'Solo la observación en vivo acumula historia'),
    ('both', 'Presupuesto por entrada = exposición nominal + costos (apalancamiento solo fija el margen)', 'Reglas del contrato', 'simulated', 'test_mexc_budget.BudgetTests'),
    ('both', 'Pérdida diaria global opcional; control por operación con stop', 'Configuración v3', 'simulated', 'test_mexc_budget.DailyLimitTests'),
    ('both', 'Decisiones automáticas (entradas, mantenimiento, salidas)', 'Política de reglas experimental mexc-rules-v1; sin probabilidades', 'simulated', 'test_mexc_auto.AutomaticTests'),
    ('both', 'Iniciar simulación automáticamente al conectar', 'Opción persistente; respeta la pausa/parada del propietario', 'simulated', 'test_mexc_auto.AutomaticTests'),
    ('both', 'Reconstrucción de huecos de conexión con barras reales', 'Stops, take-profit y liquidación tocados durante el hueco', 'simulated', 'test_mexc_auto.AutomaticTests'),
    ('both', 'Capital virtual único y límites globales', 'Configuración desde el dashboard', 'simulated', 'test_mexc_auto.DashboardRoutesTests'),
    ('both', 'Lectura de una cuenta MEXC propia', 'Requiere clave de solo lectura; nunca financia la simulación', 'pending', 'No implementado; la simulación no necesita cuenta'),
]


def table():
    keys = ('area', 'function', 'api', 'status', 'verification')
    return [dict(zip(keys, row)) for row in CAPABILITIES]
