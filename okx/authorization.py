"""Per-instrument trading authorization of the OKX DEMO API key, learned ONLY from OKX's own answers.

Why: OKX can refuse an order with sCode 50123 ("This API Key does not have trading permission for the Crypto"); its official
API FAQ explains 50123 as the key lacking permission to trade that crypto. OKX documents NO endpoint that lists the markets
or cryptocurrencies a key may trade: GET /api/v5/account/config only returns the general permissions (perm = read_only,
trade, withdraw) and the bound IPs. So an instrument is:

  autorizado     OKX ACCEPTED an order of this bot for it (sCode 0, or a known OKX order id / fill): evidence, not an assumption
  bloqueado      OKX rejected an order of this bot with a permission code (50123 crypto, 50124 market): no new entries
  recomprobar    the owner asked to check again (after changing the key in OKX): ONE new entry attempt is allowed when the
                 strategy signals it; another permission rejection blocks it again (no retry every cycle)
  sin_verificar  no order answer yet: having a quote, liquidity or fitting the budget does NOT make it tradable

Exits of open positions are never blocked by this registry (position management is preserved). The registry file
(runtime/okx-demo/authorization.json) is derived evidence; on first use it is rebuilt READ-ONLY from the journal history.
"""
import json
import os
import threading
from datetime import datetime, timezone
from pathlib import Path

PERMISSION_CODES = {
    '50123': 'la clave no tiene permiso para operar esta criptomoneda',
    '50124': 'la clave no tiene permiso para operar este mercado',
}
STATES = ('autorizado', 'bloqueado', 'recomprobar', 'sin_verificar')
SOURCE = ('OKX no ofrece una consulta oficial de las criptomonedas o mercados autorizados por clave (GET /account/config solo '
          'devuelve permisos generales e IP). La autorización de cada instrumento se conoce únicamente por la respuesta de OKX a '
          'una orden: aceptada = autorizado; código 50123/50124 = bloqueado; sin órdenes = sin verificar.')


def _now():
    return datetime.now(timezone.utc).isoformat()


def permission_code(reason):
    """'50123: This API Key ...' -> '50123' when it is a permission refusal, else None."""
    code = str(reason or '').split(':', 1)[0].strip()
    return code if code in PERMISSION_CODES else None


class Authorization:
    def __init__(self, path, journal=None, clock=_now):
        self.path, self.clock = Path(path), clock
        self.lock = threading.RLock()
        self.data = self._read()
        if self.data is None:
            self.data = dict(instruments={}, rechecks=[], built_from_journal=None)
            if journal is not None:
                self._bootstrap(journal)
            self._save()

    # ---- persistence ------------------------------------------------------------------------------
    def _read(self):
        try:
            data = json.loads(self.path.read_text(encoding='utf-8'))
            return data if isinstance(data, dict) and isinstance(data.get('instruments'), dict) else None
        except (OSError, ValueError):
            return None

    def _save(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix('.tmp')
        tmp.write_text(json.dumps(self.data, indent=1, ensure_ascii=False), encoding='utf-8')
        os.replace(tmp, self.path)

    def _bootstrap(self, journal):
        """Replay the bot's past entries/exits in time order (read only): the latest OKX answer per instrument wins."""
        rows = journal.db.execute('SELECT cl_ord_id, inst_id, inst_type, status, reason, ord_id, acc_fill_sz, created_at FROM intents '
                                  'ORDER BY created_at').fetchall()
        for cl_ord_id, inst_id, inst_type, status, reason, ord_id, filled, at in rows:
            code = permission_code(reason) if status == 'rejected' else None
            if code:
                self._reject(inst_id, inst_type, code, str(reason).split(':', 1)[-1].strip(), cl_ord_id, at)
            elif ord_id or (filled not in (None, '', '0')):
                self._accept(inst_id, inst_type, cl_ord_id, at, 'orden aceptada por OKX (historial del diario)')
        self.data['built_from_journal'] = dict(at=self.clock(), intents=len(rows))

    # ---- updates (called by the trader with OKX's answer) ----------------------------------------------
    def _entry(self, inst_id, inst_type):
        return self.data['instruments'].setdefault(inst_id, dict(inst_id=inst_id, inst_type=inst_type, state='sin_verificar',
                                                                 rejections=0, first_rejected_at=None))

    def _reject(self, inst_id, inst_type, code, message, cl_ord_id, at):
        e = self._entry(inst_id, inst_type)
        e.update(state='bloqueado', code=code, message=message, meaning=PERMISSION_CODES[code], last_rejected_at=at,
                 last_cl_ord_id=cl_ord_id, rejections=int(e.get('rejections') or 0) + 1)
        e['first_rejected_at'] = e.get('first_rejected_at') or at

    def _accept(self, inst_id, inst_type, cl_ord_id, at, how):
        e = self._entry(inst_id, inst_type)
        e.update(state='autorizado', accepted_at=at, accepted_cl_ord_id=cl_ord_id, evidence=how)

    def record_rejection(self, inst_id, inst_type, code, message, cl_ord_id):
        with self.lock:
            self._reject(inst_id, inst_type, str(code), str(message or ''), cl_ord_id, self.clock())
            self._save()

    def record_accepted(self, inst_id, inst_type, cl_ord_id, how='orden aceptada por OKX (sCode 0)'):
        with self.lock:
            if self.data['instruments'].get(inst_id, {}).get('state') == 'autorizado':
                return
            self._accept(inst_id, inst_type, cl_ord_id, self.clock(), how)
            self._save()

    def recheck(self, inst_ids=None):
        """Owner action after changing the key in OKX: blocked instruments may try ONE entry again. Sends nothing by itself."""
        with self.lock:
            changed = []
            for inst_id, e in self.data['instruments'].items():
                if e.get('state') == 'bloqueado' and (inst_ids is None or inst_id in inst_ids):
                    e.update(state='recomprobar', recheck_requested_at=self.clock())
                    changed.append(inst_id)
            self.data['rechecks'] = (self.data.get('rechecks') or [])[-19:] + [dict(at=self.clock(), instruments=changed)]
            self._save()
            return changed

    # ---- queries ------------------------------------------------------------------------------------------
    def state(self, inst_id):
        return self.data['instruments'].get(inst_id, {}).get('state', 'sin_verificar')

    def blocked(self, inst_id):
        return self.state(inst_id) == 'bloqueado'

    def detail(self, inst_id):
        return dict(self.data['instruments'].get(inst_id) or dict(inst_id=inst_id, state='sin_verificar'))

    def view(self, observed=()):
        with self.lock:
            items = [dict(v) for v in self.data['instruments'].values()]
            observed = list(observed)
            counts = {s: 0 for s in STATES}
            for inst_id in observed:
                counts[self.state(inst_id)] += 1
            return dict(source=SOURCE, observed=len(observed), counts=counts,
                        authorized=sorted(i['inst_id'] for i in items if i['state'] == 'autorizado'),
                        blocked=sorted((i for i in items if i['state'] == 'bloqueado'), key=lambda i: i['inst_id']),
                        rechecking=sorted(i['inst_id'] for i in items if i['state'] == 'recomprobar'),
                        by_instrument={i: self.state(i) for i in observed},
                        last_recheck=(self.data.get('rechecks') or [None])[-1], built_from_journal=self.data.get('built_from_journal'))
