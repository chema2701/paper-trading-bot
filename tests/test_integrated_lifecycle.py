"""Shutdown must disarm and retain the server lease until workers close."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock,patch

from broker.alpaca_paper import PaperError
from integrated.__main__ import main
from integrated.audit import Audit
from integrated.lease import Lease
from integrated.service import IntegratedService


class LifecycleTests(unittest.TestCase):
    def test_closing_rejects_controls(self):
        with tempfile.TemporaryDirectory() as td:
            service=IntegratedService(Audit(Path(td)/'controls.sqlite3'))
            service.close()
            with self.assertRaises(PaperError):service.control('start','owner','closing-1234567890123')

    def test_cli_closes_inside_server_lease(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);server=MagicMock();server.origin='http://127.0.0.1:8792'
            server.serve_forever.side_effect=KeyboardInterrupt
            service=MagicMock();lease_was_held=[]
            def close():
                try:
                    with Lease(root/'runtime/integrated-server-owner'):pass
                except PaperError:lease_was_held.append(True)
            service.close.side_effect=close
            with patch('integrated.__main__.ROOT',root),patch('integrated.__main__.ConsultationService'),\
                    patch('integrated.__main__.Inspector'),patch('integrated.__main__.SessionAuth'),\
                    patch('integrated.__main__.IntegratedServer',return_value=server),\
                    patch('integrated.__main__.IntegratedService',return_value=service):
                result=main(['serve','--capture',str(root/'no-capture'),'--paper-config',str(root/'missing.local.json')])
            self.assertEqual(result,0);self.assertEqual(lease_was_held,[True]);service.close.assert_called_once()


if __name__=='__main__':unittest.main()
