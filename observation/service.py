"""Paused dashboard service; optional protocol reports run in this same worker."""
from datetime import timedelta
from dashboard.service import AnalysisService
from .common import ObservationError

class ObservationService(AnalysisService):
    def __init__(self,source,settings,protocol=None):
        super().__init__(source,settings,clock=source.clock,interval=60)
        self.protocol=protocol
        self.event('info','Modelo congelado: no operar. La observación requiere activación manual.')
    def state(self):
        result=super().state()
        result['model_observation']=self.source.snapshot(result['refresh']['enabled'],result['error'] is not None)
        if result['market'] is None:result['market']=result['model_observation']['metadata']['market']
        result['risk'].update(policy='no_operar',executor_connected=False)
        if self.protocol:result['prospective_protocol']=self.protocol.progress()
        return result
    def _loop(self):
        try:
            while not self.stopping.is_set():
                if self.protocol:self.protocol.tick(self.source)
                allowed=True
                if self.protocol:
                    try:allowed=self.protocol.allows_observation(self.clock())
                    except ObservationError as e:
                        allowed=False
                        with self.protocol.mutex:self.protocol.last_error=e.code
                if self.enabled and allowed:self.refresh_once()
                if self.protocol:self.protocol.tick(self.source)
                if not self.enabled:self.wake.wait(60 if self.protocol else None)
                else:
                    at=self.clock();offset=self.source.meta.get('clock_offset_seconds') or 0
                    seconds=3+int(min(5,max(0,-offset)))
                    next_time=at.replace(second=seconds,microsecond=0)
                    if next_time<=at:next_time+=timedelta(minutes=1)
                    self.wake.wait(max(.1,(next_time-at).total_seconds()))
                self.wake.clear()
        finally:
            if self.protocol:self.protocol.close()
    def close(self):
        self.stopping.set();self.pause();self.wake.set()
        if self.thread:self.thread.join(timeout=12)
        self.source.close()
        if self.protocol:self.protocol.close()
