# Estado paper ficticio

`paper_portfolio.json` es un estado **inventado** (saldos, posiciones y fechas ficticias) con el mismo esquema que el
`logs/paper_portfolio.json` del bot. La copia pública del repositorio no incluye `logs/` (libro de operaciones,
cartera, equity e intereses del paper trading local), así que `tests/run_isolated_tests.py` comprueba la
compatibilidad de esquema C1/C4 sobre este archivo, en solo lectura.
