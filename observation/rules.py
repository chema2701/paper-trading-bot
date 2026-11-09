"""Original daily indicator score; never a probability or a tradability claim."""
import math
import statistics
from datetime import timedelta

import exchange_calendars as xcals
import pandas as pd

from .common import instant


class Calendar:
    def __init__(self, at):
        at=instant(at)
        self.calendar=xcals.get_calendar('XNYS',start=(at-timedelta(days=750)).date(),end=(at+timedelta(days=10)).date())
        self.schedule=self.calendar.schedule

    def market(self, at):
        at=pd.Timestamp(at)
        opened=self.schedule[(self.schedule.open<=at)&(at<self.schedule.close)]
        completed=self.schedule[self.schedule.close<=at]
        future=self.schedule[self.schedule.open>at]
        return dict(is_open=not opened.empty,last_complete=str(completed.index[-1].date()),
                    next_open=future.open.iloc[0].isoformat() if len(future) else None,
                    next_close=opened.close.iloc[0].isoformat() if len(opened) else None,
                    observed_at=at.isoformat(),clock_source='XNYS calendar / local UTC checked against HTTP Date')

    def regular(self, bars):
        if not bars:
            return pd.DataFrame(columns=['symbol','timestamp','open','high','low','close','volume','trade_count','vwap','session','minute','session_minutes'])
        frame=pd.DataFrame(bars)
        frame['timestamp']=pd.to_datetime(frame.timestamp,utc=True,format='mixed')
        frame['session']=frame.timestamp.dt.tz_convert('America/New_York').dt.strftime('%Y-%m-%d')
        schedule=self.schedule.copy()
        schedule['session']=[str(i.date()) for i in schedule.index]
        frame=frame.merge(schedule[['session','open','close']].rename(columns={'open':'session_open','close':'session_close'}),on='session',how='inner')
        frame=frame[(frame.timestamp>=frame.session_open)&(frame.timestamp<frame.session_close)].copy()
        frame['minute']=((frame.timestamp-frame.session_open).dt.total_seconds()/60).astype(int)
        frame['session_minutes']=((frame.session_close-frame.session_open).dt.total_seconds()/60).astype(int)
        return frame.drop(columns=['session_open','session_close']).sort_values(['symbol','timestamp']).reset_index(drop=True)

    def completed_sessions(self, at):
        return [str(i.date()) for i in self.schedule[self.schedule.close<=pd.Timestamp(at)].index]


def daily_score(observations, rules, expected_sessions):
    needed=rules['slow']+5
    observations=observations[-needed:]
    dates=[b['date'] for b in observations]
    if len(observations)<needed or dates!=expected_sessions[-needed:]:
        return None,{},['Historial diario insuficiente o sesiones faltantes; puntuación no calculada.']
    closes=[b['close'] for b in observations]
    volumes=[b['volume'] for b in observations]
    fast=statistics.mean(closes[-rules['fast']:]); slow=statistics.mean(closes[-rules['slow']:])
    previous=statistics.mean(closes[-rules['fast']-5:-5])
    momentum=closes[-1]/closes[-rules['momentum']-1]-1
    returns=[math.log(closes[i]/closes[i-1]) for i in range(len(closes)-20,len(closes))]
    vol=statistics.stdev(returns)*math.sqrt(252)
    liquidity=statistics.mean([p*v for p,v in zip(closes[-20:],volumes[-20:])])
    trend=closes[-1]>fast>slow and fast>previous
    score=(35 if trend else 0)+35*min(max(momentum/.10,0),1)
    score+=20*max(0,1-vol/rules['max_volatility'])
    score+=10*min(liquidity/(rules['min_dollar_volume']*10),1)
    metrics=dict(sma_fast=fast,sma_slow=slow,momentum=momentum,volatility=vol,dollar_volume=liquidity)
    reasons=[f'Tendencia diaria: {"cumple" if trend else "no cumple"}',
             'Puntuación de indicadores diarios; no es probabilidad.',
             'Solo observación: negociabilidad y spread ejecutable no se verifican para operar.']
    return round(score,2),metrics,reasons