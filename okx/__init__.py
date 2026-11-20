"""OKX DEMO Trading (external demo account with OKX virtual funds).

This package talks ONLY to OKX Demo Trading. There is no production mode, no flag to
enable one, and no fallback to production or to the local MEXC simulator. Books, data,
models and credentials live in their own folders (runtime/okx-demo, observation-data/okx-demo).
"""
PLATFORM = 'okx'
ENVIRONMENT = 'demo'
LABEL = 'OKX DEMO (cuenta externa con fondos virtuales de OKX)'
