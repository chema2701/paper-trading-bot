"""Incremental candidate source. Original protocol/source code stays unchanged."""
import copy
import gzip
import json
from datetime import timedelta

from observation.source import ObservationSource
from observation.journal import read_records
from observation.common import instant,stamp,sha,ObservationError
from .learning import save


class IncrementalObservationSource(ObservationSource):
    def __init__(self,*args,**kwargs):
        super().__init__(*args,**kwargs)
        self.minute_end=None

    def _initialize(self):
        initialized=self.journal is not None
        super()._initialize()
        if initialized:return
        cached=None
        for record in read_records(self.journal.root/'journal.jsonl'):
            if record['kind']=='incremental_window_committed':self.minute_end=instant(record['payload']['end'])
            if record['kind']=='daily_cache_published':cached=record['payload']
        if cached:
            path=self.journal.root/'daily-cache.json'
            if not path.is_file() or sha(path)!=cached['sha256']:raise ObservationError('daily_cache_changed')
            data=json.loads(path.read_text(encoding='utf-8'))
            self.daily,self.daily_last_complete=data['daily'],data['last_complete']

    def _get_pages(self,symbols,start,end,timeframe,phase,cancelled):
        if phase=='minute_observation' and self.minute_end:
            # At most 90 minutes to rewarm after long downtime; normal cycles
            # overlap three minutes to retain evidence of late corrections.
            start=max(start,self.minute_end-timedelta(minutes=3))
        if phase=='daily_rules' and self.daily_last_complete:
            start=max(start,instant(self.daily_last_complete+'T00:00:00Z')-timedelta(days=4))
        rows,meta=super()._get_pages(symbols,start,end,timeframe,phase,cancelled)
        if phase=='minute_observation':
            self.journal.append('incremental_window_committed',dict(start=stamp(start),end=stamp(end),
                overlap_minutes=3,backfill_max_windows=3,forecasts_reconstructed=False))
            self.minute_end=end
        return rows,meta

    def _daily_rules(self,cancelled):
        previous=copy.deepcopy(self.daily);last=self.daily_last_complete
        super()._daily_rules(cancelled)
        if last==self.daily_last_complete:return
        for symbol,new in self.daily.items():
            old={r['date']:r for r in previous.get(symbol,[])}
            for row in new:
                if row['date'] in old and row!=old[row['date']]:
                    self.journal.append('daily_bar_revision',dict(symbol=symbol,date=row['date'],
                        before=old[row['date']],after=row,received_at=stamp(self.clock()),forecasts_rewritten=False))
                old[row['date']]=row
            self.daily[symbol]=[old[key] for key in sorted(old)][-550:]
        path=self.journal.root/'daily-cache.json'
        save(path,dict(last_complete=self.daily_last_complete,daily=self.daily))
        self.journal.append('daily_cache_published',dict(sha256=sha(path),last_complete=self.daily_last_complete))
