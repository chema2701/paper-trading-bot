"""Offline transport for the --demo server: replays saved REAL public responses, no network."""
from pathlib import Path

FIXTURES = Path(__file__).resolve().parents[1] / 'tests' / 'fixtures' / 'mexc'
ROUTES = (('/api/v3/exchangeInfo', 'spot_exchange_info.json'), ('/api/v3/ticker/bookTicker', 'spot_book_btc.json'),
          ('/api/v3/klines', 'spot_klines_btc_1m.json'), ('/contract/detail', 'fut_detail_btc.json'),
          ('/contract/ticker', 'fut_ticker_btc.json'), ('/funding_rate/history', 'fut_funding_hist_btc.json'),
          ('/funding_rate/', 'fut_funding_btc.json'), ('/contract/kline/', 'fut_kline_btc_1m.json'))


def fixture_transport(url, timeout):
    for fragment, name in ROUTES:
        if fragment in url:
            return 200, (FIXTURES / name).read_bytes()
    return 404, b'{}'
