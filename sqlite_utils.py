#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Utilitários centralizados para conexões SQLite com WAL, busy_timeout e fechamento seguro.
"""

import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator, Optional, Union


@contextmanager
def open_db(
    db_path: Union[str, Path],
    timeout: float = 15.0,
    wal: bool = True,
    row_factory: Optional[object] = None,
) -> Iterator[sqlite3.Connection]:
    """Abre conexão SQLite com PRAGMAs unificados e garante fechamento no finally."""
    p = Path(db_path)
    p.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(p), timeout=timeout)
    try:
        if row_factory is not None:
            conn.row_factory = row_factory
        conn.execute(f"PRAGMA busy_timeout={int(timeout * 1000)}")
        if wal:
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA synchronous=NORMAL")
        yield conn
    finally:
        conn.close()
