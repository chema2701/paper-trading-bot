"""Clearly identified synthetic observation for UI/E2E; no fabricated live ticks."""
from types import SimpleNamespace


class FixtureObserver:
    def __init__(self, provider):
        self.provider=provider;self.enabled=False;self.error=None
        self.source=SimpleNamespace(journal=None)

    def start_worker(self):pass
    def start(self):self.enabled=True
    def pause(self):self.enabled=False
    def close(self):self.enabled=False

    def state(self):
        return dict(model_observation=dict(mode='software_test_fixture',enabled=self.enabled,
            metadata=dict(last_received_at=self.provider.now.isoformat() if self.enabled else None,last_error=None),
            rows=[],model_sha256='software-test-fixture',policy='no_operar'),market=None,
            refresh=dict(enabled=self.enabled),risk=dict(policy='no_operar'))

    def history(self,symbol):
        return dict(symbol=symbol,bars=[],reason='Simulación identificada; no se presenta como histórico de mercado')
