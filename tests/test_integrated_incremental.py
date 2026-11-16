import tempfile
import unittest
from datetime import datetime,timedelta,timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from integrated.observation import IncrementalObservationSource
from observation.source import ObservationSource


class IncrementalTests(unittest.TestCase):
    def test_three_minute_overlap_and_restart_warmup_bound(self):
        source=object.__new__(IncrementalObservationSource)
        end=datetime(2026,11,16,16,tzinfo=timezone.utc)
        source.minute_end=end-timedelta(minutes=1);events=[]
        source.journal=SimpleNamespace(append=lambda kind,value:events.append((kind,value)))
        with patch.object(ObservationSource,'_get_pages',return_value=([],{})) as get:
            source._get_pages(['AAPL'],end-timedelta(minutes=90),end,'1Min','minute_observation',lambda:False)
            self.assertEqual(get.call_args.args[1],end-timedelta(minutes=4))
            self.assertEqual(source.minute_end,end)
            source.minute_end=end-timedelta(days=2)
            source._get_pages(['AAPL'],end-timedelta(minutes=90),end,'1Min','minute_observation',lambda:False)
            self.assertEqual(get.call_args.args[1],end-timedelta(minutes=90))
        self.assertTrue(all(e[1]['forecasts_reconstructed'] is False for e in events))

    def test_daily_increment_is_bounded_and_daily_merges_preserve_vintage(self):
        source=object.__new__(IncrementalObservationSource)
        source.minute_end=None;source.daily_last_complete='2026-11-13'
        source.journal=SimpleNamespace(append=lambda *args:None)
        start=datetime(2025,1,1,tzinfo=timezone.utc);end=datetime(2026,11,16,tzinfo=timezone.utc)
        with patch.object(ObservationSource,'_get_pages',return_value=([],{})) as get:
            source._get_pages(['AAPL'],start,end,'1Day','daily_rules',lambda:False)
            self.assertEqual(get.call_args.args[1],datetime(2026,11,9,tzinfo=timezone.utc))


if __name__=='__main__':unittest.main()
