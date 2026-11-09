"""Paused dashboard service with minute-aligned, single-worker observation."""
from datetime import timedelta

from dashboard.service import AnalysisService


class ObservationService(AnalysisService):
    def __init__(self, source, settings):
        super().__init__(source,settings,clock=source.clock,interval=60)
        self.event('info','Modelo congelado: no operar. La observación requiere activación manual.')

    def state(self):
        result=super().state()
        result['model_observation']=self.source.snapshot(result['refresh']['enabled'],result['error'] is not None)
        if result['market'] is None:
            result['market']=result['model_observation']['metadata']['market']
        result['risk'].update(policy='no_operar',executor_connected=False)
        return result

    def _loop(self):
        while not self.stopping.is_set():
            if self.enabled:
                self.refresh_once()
            if not self.enabled:
                self.wake.wait()
            else:
                at=self.clock()
                # Leave two seconds for the minute to close; no forecasts per second.
                offset=self.source.meta.get('clock_offset_seconds') or 0
                # Invalid provider clock offsets must not terminate the scheduler.
                # Source.fetch still blocks predictions when abs(offset)>5.
                seconds=3+int(min(5,max(0,-offset)))
                next_time=at.replace(second=seconds,microsecond=0)
                if next_time<=at:
                    next_time+=timedelta(minutes=1)
                self.wake.wait(max(.1,(next_time-at).total_seconds()))
            self.wake.clear()

    def close(self):
        self.stopping.set(); self.pause(); self.wake.set()
        if self.thread:
            self.thread.join(timeout=12)
        self.source.close()