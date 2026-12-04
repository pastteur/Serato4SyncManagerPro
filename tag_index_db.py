#!/usr/bin/env python3
"""
Índice SQLite incremental para o Tag Doctor / Smart Fixes.
Armazena metadados de áudio indexados por (path_norm, mtime_ns, file_size)
para evitar releituras repetidas de disco e permitir previews multi-filtro instantâneos.
"""

import argparse
import json
import os
import sqlite3
import sys
import unicodedata
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

try:
    import mutagen
except ImportError:
    mutagen = None


SCHEMA_VERSION = "1"


def get_index_db_path() -> Path:
    """Retorna o caminho do banco SQLite de índice do Tag Doctor."""
    override = os.environ.get("SERATO_TAG_INDEX_DB", "").strip()
    if override:
        return Path(os.path.expanduser(override))
    return Path.home() / ".serato_tag_index.sqlite"


def norm_path(path_str: str) -> str:
    """Normaliza caminho absoluto em Unicode NFC para chave primária consistente no APFS."""
    if not path_str:
        return ""
    try:
        resolved = str(Path(os.path.expanduser(path_str)).resolve())
    except Exception:
        resolved = os.path.abspath(os.path.expanduser(path_str))
    return unicodedata.normalize("NFC", resolved)


def _get_connection(db_path: Optional[Path] = None) -> sqlite3.Connection:
    target = db_path or get_index_db_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(target), timeout=15.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA synchronous=NORMAL;")
    conn.execute("PRAGMA busy_timeout=10000;")
    conn.execute("PRAGMA temp_store=MEMORY;")
    return conn


def init_index_db(db_path: Optional[Path] = None) -> None:
    """Inicializa tabelas e índices do catálogo incremental."""
    with _get_connection(db_path) as conn:
        cur = conn.cursor()
        cur.execute("""
            CREATE TABLE IF NOT EXISTS index_meta (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            );
        """)
        cur.execute("""
            CREATE TABLE IF NOT EXISTS tracks_index (
                path_norm TEXT PRIMARY KEY,
                path_raw TEXT NOT NULL,
                mp3_root TEXT NOT NULL DEFAULT '',
                crate_raiz TEXT NOT NULL DEFAULT '',
                subcrate TEXT NOT NULL DEFAULT '',
                rel_folder TEXT NOT NULL DEFAULT '',
                filename TEXT NOT NULL,
                ext TEXT NOT NULL DEFAULT '',
                mtime_ns INTEGER NOT NULL DEFAULT 0,
                file_size INTEGER NOT NULL DEFAULT 0,
                artista_atual TEXT NOT NULL DEFAULT '',
                titulo_atual TEXT NOT NULL DEFAULT '',
                remixer_atual TEXT NOT NULL DEFAULT '',
                album_atual TEXT NOT NULL DEFAULT '',
                grouping_atual TEXT NOT NULL DEFAULT '',
                genero_atual TEXT NOT NULL DEFAULT '',
                bpm_atual TEXT NOT NULL DEFAULT '',
                key_atual TEXT NOT NULL DEFAULT '',
                stale INTEGER NOT NULL DEFAULT 0,
                updated_at TEXT NOT NULL
            );
        """)
        cur.execute("CREATE INDEX IF NOT EXISTS idx_ti_root_crate ON tracks_index(mp3_root, crate_raiz, subcrate);")
        cur.execute("CREATE INDEX IF NOT EXISTS idx_ti_mtime ON tracks_index(mtime_ns, file_size);")
        cur.execute("CREATE INDEX IF NOT EXISTS idx_ti_stale ON tracks_index(mp3_root, stale);")
        cur.execute("CREATE INDEX IF NOT EXISTS idx_ti_filename ON tracks_index(filename);")
        cur.execute(
            "INSERT OR REPLACE INTO index_meta (key, value) VALUES ('schema_version', ?);",
            (SCHEMA_VERSION,),
        )
        conn.commit()


def extract_tags_from_disk(full_path: Path) -> Dict[str, str]:
    """Lê tags ID3/áudio diretamente do arquivo no disco usando mutagen."""
    tags = {
        "titulo_atual": "",
        "artista_atual": "",
        "remixer_atual": "",
        "album_atual": "",
        "grouping_atual": "",
        "genero_atual": "",
        "bpm_atual": "",
        "key_atual": "",
    }
    if not mutagen:
        return tags

    try:
        try:
            audio = mutagen.File(str(full_path))
        except Exception:
            audio = None
        if audio is None and full_path.suffix.lower() in (".mp3", ".aiff", ".aif"):
            try:
                from mutagen.id3 import ID3
                audio = ID3(str(full_path))
            except Exception:
                audio = None
        if audio is None:
            return tags

        def _get_first(keys: Iterable[str]) -> str:
            for k in keys:
                if k in audio:
                    val = audio[k]
                    if isinstance(val, (list, tuple)):
                        return str(val[0]) if val else ""
                    return str(val)
            return ""

        tags["titulo_atual"] = _get_first(("TIT2", "title"))
        tags["artista_atual"] = _get_first(("TPE1", "artist"))
        tags["remixer_atual"] = _get_first(("TPE4", "remixer"))
        tags["album_atual"] = _get_first(("TALB", "album"))
        tags["grouping_atual"] = _get_first(("TIT1", "grouping"))
        tags["genero_atual"] = _get_first(("TCON", "genre"))
        tags["bpm_atual"] = _get_first(("TBPM", "bpm"))
        tags["key_atual"] = _get_first(("TKEY", "initialkey"))
    except Exception:
        pass
    return tags


def get_cached_tracks_by_root(mp3_root: str, db_path: Optional[Path] = None) -> Dict[str, Dict[str, Any]]:
    """Carrega em memória todos os registros indexados para uma pasta raiz."""
    init_index_db(db_path)
    root_norm = norm_path(mp3_root) if mp3_root else ""
    result: Dict[str, Dict[str, Any]] = {}
    with _get_connection(db_path) as conn:
        if root_norm:
            rows = conn.execute(
                "SELECT * FROM tracks_index WHERE mp3_root = ?;",
                (root_norm,),
            ).fetchall()
        else:
            rows = conn.execute("SELECT * FROM tracks_index;").fetchall()
        for r in rows:
            result[r["path_norm"]] = dict(r)
    return result


def get_cached_tracks_for_paths(paths: List[str], db_path: Optional[Path] = None) -> Dict[str, Dict[str, Any]]:
    """Consulta em lote os registros indexados para uma lista específica de caminhos."""
    if not paths:
        return {}
    init_index_db(db_path)
    normed = [norm_path(p) for p in paths if p]
    result: Dict[str, Dict[str, Any]] = {}
    chunk_size = 500
    with _get_connection(db_path) as conn:
        for i in range(0, len(normed), chunk_size):
            chunk = normed[i : i + chunk_size]
            placeholders = ",".join("?" for _ in chunk)
            rows = conn.execute(
                f"SELECT * FROM tracks_index WHERE path_norm IN ({placeholders});",
                chunk,
            ).fetchall()
            for r in rows:
                result[r["path_norm"]] = dict(r)
    return result


def upsert_tracks_batch(records: List[Dict[str, Any]], db_path: Optional[Path] = None) -> int:
    """Insere ou atualiza em lote os registros no índice SQLite."""
    if not records:
        return 0
    init_index_db(db_path)
    now_str = datetime.now().isoformat()
    rows_to_write = []
    for rec in records:
        p_raw = str(rec.get("path_raw") or rec.get("caminho") or "")
        p_norm = rec.get("path_norm") or norm_path(p_raw)
        if not p_norm:
            continue
        rows_to_write.append((
            p_norm,
            p_raw or p_norm,
            norm_path(rec.get("mp3_root", "")) if rec.get("mp3_root") else "",
            str(rec.get("crate_raiz") or ""),
            str(rec.get("subcrate") or ""),
            str(rec.get("rel_folder") or ""),
            str(rec.get("filename") or Path(p_norm).name),
            str(rec.get("ext") or Path(p_norm).suffix.lower()),
            int(rec.get("mtime_ns") or 0),
            int(rec.get("file_size") or 0),
            str(rec.get("artista_atual") or ""),
            str(rec.get("titulo_atual") or ""),
            str(rec.get("remixer_atual") or ""),
            str(rec.get("album_atual") or ""),
            str(rec.get("grouping_atual") or ""),
            str(rec.get("genero_atual") or ""),
            str(rec.get("bpm_atual") or ""),
            str(rec.get("key_atual") or ""),
            int(rec.get("stale") or 0),
            str(rec.get("updated_at") or now_str),
        ))

    if not rows_to_write:
        return 0

    with _get_connection(db_path) as conn:
        conn.executemany("""
            INSERT INTO tracks_index (
                path_norm, path_raw, mp3_root, crate_raiz, subcrate, rel_folder,
                filename, ext, mtime_ns, file_size,
                artista_atual, titulo_atual, remixer_atual, album_atual, grouping_atual,
                genero_atual, bpm_atual, key_atual, stale, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(path_norm) DO UPDATE SET
                path_raw = excluded.path_raw,
                mp3_root = CASE WHEN excluded.mp3_root != '' THEN excluded.mp3_root ELSE tracks_index.mp3_root END,
                crate_raiz = CASE WHEN excluded.crate_raiz != '' THEN excluded.crate_raiz ELSE tracks_index.crate_raiz END,
                subcrate = CASE WHEN excluded.subcrate != '' THEN excluded.subcrate ELSE tracks_index.subcrate END,
                rel_folder = CASE WHEN excluded.rel_folder != '' THEN excluded.rel_folder ELSE tracks_index.rel_folder END,
                filename = excluded.filename,
                ext = excluded.ext,
                mtime_ns = excluded.mtime_ns,
                file_size = excluded.file_size,
                artista_atual = excluded.artista_atual,
                titulo_atual = excluded.titulo_atual,
                remixer_atual = excluded.remixer_atual,
                album_atual = excluded.album_atual,
                grouping_atual = excluded.grouping_atual,
                genero_atual = excluded.genero_atual,
                bpm_atual = CASE WHEN excluded.bpm_atual != '' THEN excluded.bpm_atual ELSE tracks_index.bpm_atual END,
                key_atual = CASE WHEN excluded.key_atual != '' THEN excluded.key_atual ELSE tracks_index.key_atual END,
                stale = excluded.stale,
                updated_at = excluded.updated_at;
        """, rows_to_write)
        conn.commit()
    return len(rows_to_write)


def remove_paths(paths: List[str], db_path: Optional[Path] = None) -> int:
    """Remove caminhos que não existem mais no disco."""
    if not paths:
        return 0
    init_index_db(db_path)
    normed = [norm_path(p) for p in paths if p]
    deleted = 0
    chunk_size = 500
    with _get_connection(db_path) as conn:
        for i in range(0, len(normed), chunk_size):
            chunk = normed[i : i + chunk_size]
            placeholders = ",".join("?" for _ in chunk)
            cur = conn.execute(
                f"DELETE FROM tracks_index WHERE path_norm IN ({placeholders});",
                chunk,
            )
            deleted += cur.rowcount
        conn.commit()
    return deleted


def mark_paths_stale(paths: List[str], db_path: Optional[Path] = None) -> Dict[str, int]:
    """Marca caminhos alterados como stale=1 e remove caminhos apagados do disco."""
    init_index_db(db_path)
    to_stale: List[str] = []
    to_remove: List[str] = []

    for p in paths:
        if not p:
            continue
        np = norm_path(p)
        if os.path.exists(np):
            to_stale.append(np)
        else:
            to_remove.append(np)

    marked = 0
    if to_stale:
        chunk_size = 500
        with _get_connection(db_path) as conn:
            for i in range(0, len(to_stale), chunk_size):
                chunk = to_stale[i : i + chunk_size]
                placeholders = ",".join("?" for _ in chunk)
                cur = conn.execute(
                    f"UPDATE tracks_index SET stale = 1 WHERE path_norm IN ({placeholders});",
                    chunk,
                )
                marked += cur.rowcount
            conn.commit()

    removed = remove_paths(to_remove, db_path=db_path)
    return {"marked_stale": marked, "removed": removed}


def sync_rename_in_index(
    old_path: str,
    new_path: str,
    updated_fields: Optional[Dict[str, Any]] = None,
    db_path: Optional[Path] = None,
) -> None:
    """Atualiza o índice pontualmente após renomeação ou edição de tags sem re-escanear a biblioteca."""
    init_index_db(db_path)
    old_norm = norm_path(old_path)
    new_norm = norm_path(new_path)
    new_p = Path(new_norm)

    if old_norm and old_norm != new_norm:
        remove_paths([old_norm], db_path=db_path)

    if not new_p.is_file():
        return

    st = new_p.stat()
    rec: Dict[str, Any] = {
        "path_norm": new_norm,
        "path_raw": str(new_p),
        "filename": new_p.name,
        "ext": new_p.suffix.lower(),
        "mtime_ns": int(getattr(st, "st_mtime_ns", int(st.st_mtime * 1e9))),
        "file_size": int(st.st_size),
        "stale": 0,
    }
    if updated_fields:
        rec.update(updated_fields)
    else:
        rec.update(extract_tags_from_disk(new_p))

    upsert_tracks_batch([rec], db_path=db_path)


def get_index_stats(mp3_root: str = "", db_path: Optional[Path] = None) -> Dict[str, Any]:
    """Retorna estatísticas do índice SQLite."""
    init_index_db(db_path)
    root_norm = norm_path(mp3_root) if mp3_root else ""
    with _get_connection(db_path) as conn:
        if root_norm:
            row = conn.execute(
                "SELECT COUNT(*) AS total, SUM(CASE WHEN stale = 1 THEN 1 ELSE 0 END) AS stale_count FROM tracks_index WHERE mp3_root = ?;",
                (root_norm,),
            ).fetchone()
        else:
            row = conn.execute(
                "SELECT COUNT(*) AS total, SUM(CASE WHEN stale = 1 THEN 1 ELSE 0 END) AS stale_count FROM tracks_index;"
            ).fetchone()
        return {
            "sucesso": True,
            "total_indexados": int(row["total"] or 0),
            "pendentes_reconciliacao": int(row["stale_count"] or 0),
            "db_path": str(db_path or get_index_db_path()),
        }


def main():
    parser = argparse.ArgumentParser(description="Tag Doctor SQLite Incremental Index")
    parser.add_argument("--mark-stale", type=str, default="", help="Arquivo JSON com lista de caminhos alterados")
    parser.add_argument("--stats", action="store_true", help="Exibe estatísticas do índice")
    parser.add_argument("--mp3", type=str, default="", help="Pasta raiz MP3")
    args = parser.parse_args()

    if args.mark_stale:
        fp = Path(args.mark_stale)
        paths = []
        if fp.is_file():
            with open(fp, "r", encoding="utf-8") as f:
                data = json.load(f)
                if isinstance(data, list):
                    paths = [str(x) for x in data]
        res = mark_paths_stale(paths)
        print(json.dumps({"sucesso": True, **res}, ensure_ascii=False))
        return

    if args.stats:
        print(json.dumps(get_index_stats(args.mp3), ensure_ascii=False))
        return

    parser.print_help()


if __name__ == "__main__":
    main()
