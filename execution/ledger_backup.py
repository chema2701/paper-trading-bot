"""Backup consistente mediante la API SQLite; restauración explícita a un destino nuevo."""
import hashlib
import json
import os
import sqlite3
import time
from contextlib import closing
from pathlib import Path

from execution.accounting_lock import contexto_datos
from execution.ledger import Libro, DB_NAME, MARKER_NAME, AutoridadError, _atomic_bytes


def respaldar(directorio, destino):
    directorio, destino = Path(directorio).resolve(), Path(destino).resolve()
    if destino.exists(): raise ValueError("Backup requiere un directorio nuevo")
    with contexto_datos(directorio):
        libro = Libro(directorio)
        with closing(libro._connect()) as source:
            destino.mkdir(parents=True)
            with closing(sqlite3.connect(destino/DB_NAME)) as target:
                deadline = time.monotonic()+10
                def progress(status, remaining, total):
                    if time.monotonic() > deadline: raise TimeoutError("Respaldo SQLite excedió 10 segundos")
                source.backup(target, pages=128, progress=progress, sleep=.05)
                if target.execute("PRAGMA integrity_check").fetchone()[0]!="ok": raise AutoridadError("Backup inválido")
        # La API incluye páginas comprometidas aun si había journal; no se copia una BD viva a mano.
        with (destino/DB_NAME).open("r+b") as file: os.fsync(file.fileno())
        _atomic_bytes(destino/MARKER_NAME,(directorio/MARKER_NAME).read_bytes())
        manifest = {name: hashlib.sha256((destino/name).read_bytes()).hexdigest() for name in (DB_NAME,MARKER_NAME)}
        _atomic_bytes(destino/"backup-manifest.json",json.dumps(manifest,sort_keys=True).encode())
        return manifest


def restaurar_a_nuevo(backup, destino):
    backup, destino = Path(backup).resolve(), Path(destino).resolve()
    if destino.exists(): raise ValueError("Restauración solo a un directorio nuevo; nunca sobre saldos actuales")
    manifest = json.loads((backup/"backup-manifest.json").read_text())
    if set(manifest)!={DB_NAME,MARKER_NAME}: raise AutoridadError("Manifiesto de backup incompleto")
    contents = {n:(backup/n).read_bytes() for n in manifest}
    if any(hashlib.sha256(b).hexdigest()!=manifest[n] for n,b in contents.items()): raise AutoridadError("Hash de backup incompatible")
    destino.mkdir(parents=True)
    with contexto_datos(destino):
        for n,b in contents.items(): _atomic_bytes(destino/n,b)
        result = Libro(destino).inspeccionar()
        Libro(destino).asegurar_proyecciones()
        return result
