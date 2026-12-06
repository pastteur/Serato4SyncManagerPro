#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
================================================================================
SERATO 5 SYNC MANAGER PRO - FERRAMENTAS DE BIBLIOTECA (library_tools.py)
================================================================================
- Verificação de referências quebradas nas crates (faixas que sumiram do disco)
- Exportação de crate para M3U e importação de M3U como nova crate
- Relatório de saúde da biblioteca (BPM, tom, bitrate, cues)
- Crates inteligentes: filtros salvos que regeneram a crate a partir da biblioteca
- Detecção de novas faixas desde a última verificação (sem daemon)

Todas as gravações de crate passam pelo mesmo escritor já usado pelo Track
Matcher. Nenhuma tag é alterada aqui.
================================================================================
"""

import os
import re
import sys

sys.dont_write_bytecode = True
import json
import uuid
import hashlib
import sqlite3
import argparse
import threading
import unicodedata
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from datetime import datetime

_VENDOR_DIR = Path(__file__).resolve().parent / "vendor"
if _VENDOR_DIR.is_dir() and str(_VENDOR_DIR) not in sys.path:
    sys.path.insert(0, str(_VENDOR_DIR))

_THIS_DIR = str(Path(__file__).resolve().parent)
if _THIS_DIR not in sys.path:
    sys.path.insert(0, _THIS_DIR)

try:
    import mutagen
    from mutagen.id3 import ID3
except ImportError:
    mutagen = None
    ID3 = None

from music_analysis import CAMELOT_MAJOR, CAMELOT_MINOR, PITCH_NAMES
from serato_macos_app import ler_faixas_crate_binaria
from track_matcher import export_matched_to_serato_crate
from crate_ops import library_root_for

try:
    from auto_cue import extract_cues_from_raw_tag as _extract_cues_from_raw_tag
except Exception:
    _extract_cues_from_raw_tag = None

_WATCH_STATE_LOCK = threading.Lock()

AUDIO_EXTENSIONS = ('.mp3', '.flac', '.wav', '.aif', '.aiff', '.m4a', '.mp4', '.aac', '.ogg')
LOW_BITRATE_KBPS = 192
SMART_RULES_PATH = Path.home() / ".serato_sync_smart_crates.json"
WATCH_STATE_PATH = Path.home() / ".serato_sync_watch_state.json"
HEALTH_CACHE_PATH = Path.home() / ".serato_health_cache.sqlite"
EXPORTS_DIR = Path.home() / "SeratoSync" / "exports"

_SKIP_DIR_NAMES = frozenset({
    "_Serato_", "_Serato_Backup", "System Volume Information", "$RECYCLE.BIN",
})


def _iter_audio(folder):
    root = Path(os.path.expanduser(str(folder)))
    for dirpath, dirnames, filenames in os.walk(str(root)):
        dirnames[:] = [
            d for d in dirnames
            if not d.startswith('.') and d not in _SKIP_DIR_NAMES
        ]
        for f in filenames:
            if f.startswith('.') or Path(f).suffix.lower() not in AUDIO_EXTENSIONS:
                continue
            yield Path(dirpath) / f


def _crate_files(serato_dir):
    subs = Path(os.path.expanduser(str(serato_dir))) / "Subcrates"
    if not subs.is_dir():
        return []
    return sorted(p for p in subs.iterdir() if p.suffix == ".crate")


def _crate_display_name(crate_path):
    return crate_path.stem.replace('%%', ' > ')


# ------------------------------------------------------------------------------
# Referências quebradas em crates
# ------------------------------------------------------------------------------
def check_crate_references(serato_dir, max_missing_listed=50, known_rel_paths=None):
    root = library_root_for(serato_dir)
    crates = []
    total_missing = 0
    for crate in _crate_files(serato_dir):
        _, faixas, _, _ = ler_faixas_crate_binaria(crate)
        faltando = []
        for rel in faixas:
            if known_rel_paths is not None and unicodedata.normalize("NFC", rel) in known_rel_paths:
                continue
            if not (root / rel).exists():
                faltando.append(rel)
        total_missing += len(faltando)
        crates.append({
            "crate": crate.name,
            "nome": _crate_display_name(crate),
            "total": len(faixas),
            "faltando": len(faltando),
            "exemplos": faltando[:max_missing_listed],
        })
    crates.sort(key=lambda c: (-c["faltando"], c["nome"]))
    return {
        "sucesso": True,
        "raiz": str(root),
        "crates_verificadas": len(crates),
        "referencias_quebradas": total_missing,
        "crates": crates,
    }


# ------------------------------------------------------------------------------
# Exportar / importar M3U
# ------------------------------------------------------------------------------
def export_crate_m3u(serato_dir, crate_name, out_path=None):
    crate = Path(os.path.expanduser(str(serato_dir))) / "Subcrates" / crate_name
    if not crate.exists():
        return {"sucesso": False, "erro": "Crate não encontrada: %s" % crate_name}
    root = library_root_for(serato_dir)
    _, faixas, _, _ = ler_faixas_crate_binaria(crate)
    if out_path is None:
        EXPORTS_DIR.mkdir(parents=True, exist_ok=True)
        out_path = EXPORTS_DIR / (Path(crate_name).stem + ".m3u")
    out = Path(os.path.expanduser(str(out_path)))
    out.parent.mkdir(parents=True, exist_ok=True)
    linhas = ["#EXTM3U"]
    ausentes = 0
    for rel in faixas:
        abs_p = root / rel
        if not abs_p.exists():
            ausentes += 1
        linhas.append(str(abs_p))
    out.write_text("\n".join(linhas) + "\n", encoding="utf-8")
    return {"sucesso": True, "arquivo": str(out), "total": len(faixas), "ausentes": ausentes,
            "mensagem": "Crate exportada para M3U (%d faixas)." % len(faixas)}


def import_m3u_as_crate(serato_dir, m3u_path, crate_name):
    m3u = Path(os.path.expanduser(str(m3u_path)))
    if not m3u.exists():
        return {"sucesso": False, "erro": "Arquivo M3U não encontrado"}
    root = library_root_for(serato_dir)
    itens = []
    ignorados = []
    for linha in m3u.read_text(encoding="utf-8", errors="ignore").splitlines():
        linha = linha.strip()
        if not linha or linha.startswith('#'):
            continue
        abs_p = Path(os.path.expanduser(linha))
        try:
            rel = unicodedata.normalize("NFC", str(abs_p.resolve().relative_to(root.resolve())))
        except ValueError:
            ignorados.append(linha)
            continue
        if not abs_p.exists():
            ignorados.append(linha)
            continue
        itens.append({"caminho_rel": rel})
    if not itens:
        return {"sucesso": False, "erro": "Nenhuma faixa válida dentro da raiz da biblioteca", "ignoradas": len(ignorados)}
    res = export_matched_to_serato_crate(crate_name, itens, str(serato_dir))
    res["ignoradas"] = len(ignorados)
    res["exemplos_ignoradas"] = ignorados[:20]
    return res


# ------------------------------------------------------------------------------
# Leitura de metadados (para saúde e crates inteligentes)
# ------------------------------------------------------------------------------
def read_track_meta(filepath):
    """Lê BPM, tom (em Camelot), bitrate, duração, gênero, ano e presença de cues."""
    meta = {"bpm": None, "camelot": "", "bitrate_kbps": 0, "duracao": 0.0, "tem_cues": False, "genre": "", "year": None}
    if mutagen is None:
        return meta
    try:
        audio = mutagen.File(str(filepath))
    except Exception:
        return meta
    if audio is None:
        return meta

    info = getattr(audio, "info", None)
    if info is not None:
        meta["bitrate_kbps"] = int(round((getattr(info, "bitrate", 0) or 0) / 1000.0))
        meta["duracao"] = float(getattr(info, "length", 0.0) or 0.0)

    tags = audio.tags
    if tags is not None:
        try:
            bpm_raw = None
            if "TBPM" in tags:
                bpm_raw = str(tags["TBPM"])
            elif hasattr(tags, "get") and tags.get("BPM"):
                v = tags.get("BPM")
                bpm_raw = str(v[0] if isinstance(v, (list, tuple)) else v)
            elif hasattr(tags, "get") and tags.get("tmpo"):
                v = tags.get("tmpo")
                bpm_raw = str(v[0] if isinstance(v, (list, tuple)) else v)
            if bpm_raw:
                bpm_clean = bpm_raw.replace(",", ".").strip()
                bpm_num = float(bpm_clean)
                if bpm_num > 0:
                    meta["bpm"] = int(round(bpm_num))
        except Exception:
            pass
        try:
            key_raw = None
            if "TKEY" in tags:
                key_raw = str(tags["TKEY"])
            elif hasattr(tags, "get"):
                for k_field in ("INITIALKEY", "KEY", "initialkey", "key"):
                    if tags.get(k_field):
                        v = tags.get(k_field)
                        key_raw = str(v[0] if isinstance(v, (list, tuple)) else v)
                        break
            if key_raw:
                meta["camelot"] = _normalize_key_to_camelot(key_raw)
        except Exception:
            pass
        try:
            m2 = tags.get("GEOB:Serato Markers2")
            if m2 is not None and hasattr(m2, "data") and _extract_cues_from_raw_tag is not None:
                meta["tem_cues"] = bool(_extract_cues_from_raw_tag(m2.data))
        except Exception:
            pass
        try:
            g_raw = None
            if "TCON" in tags:
                g_raw = str(tags["TCON"])
            elif hasattr(tags, "get"):
                for g_field in ("GENRE", "genre", "©gen"):
                    if tags.get(g_field):
                        v = tags.get(g_field)
                        g_raw = str(v[0] if isinstance(v, (list, tuple)) else v)
                        break
            if g_raw:
                meta["genre"] = g_raw.strip()
        except Exception:
            pass
        try:
            y_raw = None
            for y_field in ("TDRC", "TYER", "DATE", "date", "©day"):
                if y_field in tags:
                    v = tags[y_field]
                    y_raw = str(v[0] if isinstance(v, (list, tuple)) else v)
                    break
            if y_raw:
                m_yr = re.search(r"(19\d{2}|20\d{2})", y_raw)
                if m_yr:
                    meta["year"] = int(m_yr.group(1))
        except Exception:
            pass
    return meta


def _normalize_key_to_camelot(text):
    t = (text or "").strip()
    if not t:
        return ""
    u = t.upper().strip()
    # Camelot: 1A..12B ou 01A..09B
    m_cam = re.fullmatch(r"0?(\d{1,2}[AB])", u)
    if m_cam:
        code = m_cam.group(1)
        num = int(code[:-1])
        if 1 <= num <= 12:
            return code
    # OpenKey: 1d..12d (major = B) / 1m..12m (minor = A)
    m_ok = re.fullmatch(r"0?(\d{1,2})([DM])", u)
    if m_ok:
        num = int(m_ok.group(1))
        mode_ok = m_ok.group(2)
        if 1 <= num <= 12:
            # OpenKey 1d = Camelot 8B (offset +7 mod 12)
            cam_num = ((num + 6) % 12) + 1
            return f"{cam_num}{'B' if mode_ok == 'D' else 'A'}"
    # Notação musical padrão (ex: C, Am, C#m, Db, F#m, Bb, Eb, etc.)
    if t.lower() in _NAME_TO_CAMELOT_CODE:
        return _NAME_TO_CAMELOT_CODE[t.lower()]
    return ""


_NAME_TO_CAMELOT_CODE = {}
_ENHARMONICS_MAJOR = {
    0: ["c", "c major", "cmaj", "b#"],
    1: ["c#", "db", "c# major", "db major", "c#maj", "dbmaj"],
    2: ["d", "d major", "dmaj"],
    3: ["d#", "eb", "d# major", "eb major", "d#maj", "ebmaj"],
    4: ["e", "e major", "emaj", "fb"],
    5: ["f", "f major", "fmaj", "e#"],
    6: ["f#", "gb", "f# major", "gb major", "f#maj", "gbmaj"],
    7: ["g", "g major", "gmaj"],
    8: ["g#", "ab", "g# major", "ab major", "g#maj", "abmaj"],
    9: ["a", "a major", "amaj"],
    10: ["a#", "bb", "a# major", "bb major", "a#maj", "bbmaj"],
    11: ["b", "b major", "bmaj", "cb"],
}
_ENHARMONICS_MINOR = {
    0: ["cm", "c minor", "cmin", "b#m"],
    1: ["c#m", "dbm", "c# minor", "db minor", "c#min", "dbmin"],
    2: ["dm", "d minor", "dmin"],
    3: ["d#m", "ebm", "d# minor", "eb minor", "d#min", "ebmin"],
    4: ["em", "e minor", "emin", "fbm"],
    5: ["fm", "f minor", "fmin", "e#m"],
    6: ["f#m", "gbm", "f# minor", "gb minor", "f#min", "gbmin"],
    7: ["gm", "g minor", "gmin"],
    8: ["g#m", "abm", "g# minor", "ab minor", "g#min", "abmin"],
    9: ["am", "a minor", "amin"],
    10: ["a#m", "bbm", "a# minor", "bb minor", "a#min", "bbmin"],
    11: ["bm", "b minor", "bmin", "cbm"],
}
for _t, _c in CAMELOT_MAJOR.items():
    _NAME_TO_CAMELOT_CODE["%s major" % PITCH_NAMES[_t].lower()] = _c
    for _alias in _ENHARMONICS_MAJOR.get(_t, []):
        _NAME_TO_CAMELOT_CODE[_alias] = _c
for _t, _c in CAMELOT_MINOR.items():
    _NAME_TO_CAMELOT_CODE["%s minor" % PITCH_NAMES[_t].lower()] = _c
    for _alias in _ENHARMONICS_MINOR.get(_t, []):
        _NAME_TO_CAMELOT_CODE[_alias] = _c


# ------------------------------------------------------------------------------
# Saúde da biblioteca
# ------------------------------------------------------------------------------
def _inspect_health_track(p):
    """Lê tamanho em disco e metadados de uma faixa para o relatório de saúde."""
    try:
        st = p.stat()
        sz = st.st_size
        mtime_ns = getattr(st, "st_mtime_ns", int(st.st_mtime * 1_000_000_000))
    except OSError:
        sz = 0
        mtime_ns = 0
    return sz, mtime_ns, read_track_meta(p)


def _get_health_cache_path() -> Path:
    override = os.environ.get("SERATO_HEALTH_CACHE_DB", "").strip()
    if override:
        return Path(os.path.expanduser(override))
    return HEALTH_CACHE_PATH


def _open_health_cache():
    """Abre o cache SQLite incremental de metadados de saúde."""
    try:
        db_path = _get_health_cache_path()
        db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(db_path), timeout=10.0)
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA synchronous=NORMAL;")
        conn.execute("""
            CREATE TABLE IF NOT EXISTS health_cache (
                path_norm TEXT PRIMARY KEY,
                mtime_ns INTEGER NOT NULL,
                file_size INTEGER NOT NULL,
                bpm INTEGER,
                camelot TEXT NOT NULL DEFAULT '',
                bitrate_kbps INTEGER NOT NULL DEFAULT 0,
                duracao REAL NOT NULL DEFAULT 0.0,
                tem_cues INTEGER NOT NULL DEFAULT 0,
                genre TEXT NOT NULL DEFAULT '',
                year INTEGER
            );
        """)
        conn.commit()
        return conn
    except Exception:
        return None


def _load_health_cache_map(conn) -> dict:
    if conn is None:
        return {}
    try:
        cur = conn.execute(
            "SELECT path_norm, mtime_ns, file_size, bpm, camelot, bitrate_kbps, duracao, tem_cues, genre, year FROM health_cache;"
        )
        return {
            row[0]: (
                row[1],
                row[2],
                {
                    "bpm": row[3],
                    "camelot": row[4] or "",
                    "bitrate_kbps": int(row[5] or 0),
                    "duracao": float(row[6] or 0.0),
                    "tem_cues": bool(row[7]),
                    "genre": row[8] or "",
                    "year": row[9],
                },
            )
            for row in cur.fetchall()
        }
    except Exception:
        return {}


def _upsert_health_cache_batch(conn, rows) -> None:
    if conn is None or not rows:
        return
    try:
        conn.executemany(
            """
            INSERT OR REPLACE INTO health_cache
            (path_norm, mtime_ns, file_size, bpm, camelot, bitrate_kbps, duracao, tem_cues, genre, year)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
            """,
            rows,
        )
        conn.commit()
    except Exception:
        pass


def _collect_journal_stats():
    """Coleta estatísticas de execuções e performance do app no journal SQLite."""
    stats = {
        "total_syncs": 0,
        "syncs_sucesso": 0,
        "syncs_dry_run": 0,
        "total_tag_ops": 0,
        "total_crate_ops": 0,
        "recent_syncs": [],
    }
    try:
        from journal import get_journal_db
        conn = get_journal_db()
        cur = conn.cursor()
        cur.execute("SELECT COUNT(*), SUM(CASE WHEN sucesso = 1 THEN 1 ELSE 0 END), SUM(CASE WHEN dry_run = 1 THEN 1 ELSE 0 END) FROM sync_operacoes;")
        row = cur.fetchone()
        if row:
            stats["total_syncs"] = int(row[0] or 0)
            stats["syncs_sucesso"] = int(row[1] or 0)
            stats["syncs_dry_run"] = int(row[2] or 0)

        cur.execute("SELECT COUNT(*) FROM operacoes;")
        r_ops = cur.fetchone()
        stats["total_tag_ops"] = int(r_ops[0] or 0) if r_ops else 0

        cur.execute("SELECT COUNT(*) FROM crate_operacoes;")
        r_cops = cur.fetchone()
        stats["total_crate_ops"] = int(r_cops[0] or 0) if r_cops else 0

        cur.execute("""
            SELECT id, iniciado_em, finalizado_em, dry_run, estado, sucesso
            FROM sync_operacoes
            ORDER BY id DESC
            LIMIT 10;
        """)
        for s_id, ini, fim, dry, estado, suc in cur.fetchall():
            dur_seg = None
            if ini and fim:
                try:
                    t0 = datetime.fromisoformat(ini)
                    t1 = datetime.fromisoformat(fim)
                    dur_seg = round(max(0.0, (t1 - t0).total_seconds()), 1)
                except Exception:
                    pass
            stats["recent_syncs"].append({
                "id": s_id,
                "iniciado_em": ini,
                "dry_run": bool(dry),
                "estado": estado,
                "sucesso": bool(suc) if suc is not None else None,
                "duracao_seg": dur_seg,
            })
        conn.close()
    except Exception:
        pass
    return stats


def library_health(mp3_folder, serato_dir=None):
    paths = list(_iter_audio(mp3_folder))
    total = len(paths)
    sem_bpm = sem_tom = baixa_qualidade = sem_cues = 0
    bytes_total = 0
    low_quality_bytes = 0
    total_duracao_seg = 0.0

    bpm_ranges = {
        "< 90": 0,
        "90–109": 0,
        "110–119": 0,
        "120–125": 0,
        "126–132": 0,
        "133+": 0,
        "Sem BPM": 0,
    }
    duration_ranges = {
        "< 2:30": 0,
        "2:30–4:00": 0,
        "4:00–6:00": 0,
        "6:00+": 0,
    }
    key_counts: dict[str, int] = {}
    format_counts: dict[str, int] = {}
    genre_counts: dict[str, int] = {}
    decade_counts: dict[str, int] = {}
    bpm_key_matrix: dict[str, dict[str, int]] = {}
    bitrate_ranges = {
        "320+ kbps": 0,
        "256–319 kbps": 0,
        "192–255 kbps": 0,
        "< 192 kbps": 0,
        "Outro / Sem info": 0,
    }

    def _accumulate(ext, sz, m):
        nonlocal bytes_total, low_quality_bytes, sem_bpm, sem_tom, baixa_qualidade, sem_cues, total_duracao_seg
        bytes_total += sz
        dur = float(m.get("duracao") or 0.0)
        total_duracao_seg += dur
        if dur > 0:
            if dur < 150:
                duration_ranges["< 2:30"] += 1
            elif dur <= 240:
                duration_ranges["2:30–4:00"] += 1
            elif dur <= 360:
                duration_ranges["4:00–6:00"] += 1
            else:
                duration_ranges["6:00+"] += 1

        ext_label = (ext or "").upper().lstrip(".") or "OUTRO"
        format_counts[ext_label] = format_counts.get(ext_label, 0) + 1

        gen = (m.get("genre") or "").strip() or "Sem Gênero"
        genre_counts[gen] = genre_counts.get(gen, 0) + 1

        yr = m.get("year")
        if yr and isinstance(yr, int):
            dec = f"{(yr // 10) * 10}s"
        else:
            dec = "Sem Ano"
        decade_counts[dec] = decade_counts.get(dec, 0) + 1

        bpm = m["bpm"]
        bpm_bucket = "Sem BPM"
        if bpm is None:
            sem_bpm += 1
            bpm_ranges["Sem BPM"] += 1
        elif bpm < 90:
            bpm_bucket = "< 90"
            bpm_ranges[bpm_bucket] += 1
        elif bpm <= 109:
            bpm_bucket = "90–109"
            bpm_ranges[bpm_bucket] += 1
        elif bpm <= 119:
            bpm_bucket = "110–119"
            bpm_ranges[bpm_bucket] += 1
        elif bpm <= 125:
            bpm_bucket = "120–125"
            bpm_ranges[bpm_bucket] += 1
        elif bpm <= 132:
            bpm_bucket = "126–132"
            bpm_ranges[bpm_bucket] += 1
        else:
            bpm_bucket = "133+"
            bpm_ranges[bpm_bucket] += 1

        cam = m["camelot"]
        if not cam:
            sem_tom += 1
            key_counts["Sem Tom"] = key_counts.get("Sem Tom", 0) + 1
        else:
            key_counts[cam] = key_counts.get(cam, 0) + 1
            if bpm_bucket != "Sem BPM":
                row_map = bpm_key_matrix.setdefault(bpm_bucket, {})
                row_map[cam] = row_map.get(cam, 0) + 1

        kbps = m["bitrate_kbps"]
        if 0 < kbps < LOW_BITRATE_KBPS:
            baixa_qualidade += 1
            low_quality_bytes += sz
        if kbps >= 320:
            bitrate_ranges["320+ kbps"] += 1
        elif kbps >= 256:
            bitrate_ranges["256–319 kbps"] += 1
        elif kbps >= 192:
            bitrate_ranges["192–255 kbps"] += 1
        elif kbps > 0:
            bitrate_ranges["< 192 kbps"] += 1
        else:
            bitrate_ranges["Outro / Sem info"] += 1

        if not m["tem_cues"]:
            sem_cues += 1

    cache_conn = _open_health_cache()
    cache_map = _load_health_cache_map(cache_conn)
    to_inspect = []
    cached_hits = []

    for p in paths:
        p_norm = unicodedata.normalize("NFC", str(p))
        try:
            st = p.stat()
            sz = st.st_size
            mtime_ns = getattr(st, "st_mtime_ns", int(st.st_mtime * 1_000_000_000))
        except OSError:
            sz = 0
            mtime_ns = 0
        hit = cache_map.get(p_norm)
        if hit is not None and hit[0] == mtime_ns and hit[1] == sz:
            cached_hits.append((p.suffix, sz, hit[2]))
        else:
            to_inspect.append((p, p_norm))

    for ext, sz, m in cached_hits:
        _accumulate(ext, sz, m)

    pending_cache_rows = []
    is_external_vol = str(mp3_folder).startswith("/Volumes/")
    if len(to_inspect) > 32:
        max_workers = 4 if is_external_vol else min(8, max(2, os.cpu_count() or 4))
        with ThreadPoolExecutor(max_workers=max_workers) as pool:
            results = pool.map(lambda item: _inspect_health_track(item[0]), to_inspect, chunksize=16)
            for (p, p_norm), (sz, mtime_ns, m) in zip(to_inspect, results):
                _accumulate(p.suffix, sz, m)
                pending_cache_rows.append((
                    p_norm, mtime_ns, sz, m["bpm"], m["camelot"],
                    m["bitrate_kbps"], m["duracao"], 1 if m["tem_cues"] else 0,
                    m["genre"], m["year"],
                ))
                if len(pending_cache_rows) >= 250:
                    _upsert_health_cache_batch(cache_conn, pending_cache_rows)
                    pending_cache_rows.clear()
    else:
        for p, p_norm in to_inspect:
            sz, mtime_ns, m = _inspect_health_track(p)
            _accumulate(p.suffix, sz, m)
            pending_cache_rows.append((
                p_norm, mtime_ns, sz, m["bpm"], m["camelot"],
                m["bitrate_kbps"], m["duracao"], 1 if m["tem_cues"] else 0,
                m["genre"], m["year"],
            ))

    if pending_cache_rows:
        _upsert_health_cache_batch(cache_conn, pending_cache_rows)
    if cache_conn is not None:
        try:
            cache_conn.close()
        except Exception:
            pass

    # Ordena Camelot de 1A..12B e deixa "Sem Tom" no fim
    def _camelot_sort_key(item):
        k = item[0]
        if k == "Sem Tom":
            return (99, "Z")
        try:
            return (int(k[:-1]), k[-1])
        except Exception:
            return (98, k)

    key_distribution = dict(sorted(key_counts.items(), key=_camelot_sort_key))

    # Top 10 gêneros + Outros
    sorted_genres = sorted(genre_counts.items(), key=lambda x: -x[1])
    top_genres = dict(sorted_genres[:10])
    if len(sorted_genres) > 10:
        top_genres["Outros"] = sum(v for _, v in sorted_genres[10:])

    # Décadas ordenadas
    sorted_decades = dict(sorted(decade_counts.items(), key=lambda x: ("9999" if x[0] == "Sem Ano" else x[0])))

    serato_playback = {"available": False}
    try:
        from serato_v4_engine import SeratoV4Engine
        serato_playback = SeratoV4Engine(serato_dir or None).collect_playback_analytics()
    except Exception:
        pass

    resultado = {
        "sucesso": True,
        "total_faixas": total,
        "tamanho_gb": round(bytes_total / (1024 ** 3), 2),
        "low_quality_gb": round(low_quality_bytes / (1024 ** 3), 2),
        "total_duration_hours": round(total_duracao_seg / 3600.0, 1),
        "sem_bpm": sem_bpm,
        "sem_tom": sem_tom,
        "baixa_qualidade": baixa_qualidade,
        "limiar_kbps": LOW_BITRATE_KBPS,
        "sem_cues": sem_cues,
        "bpm_ranges": bpm_ranges,
        "duration_ranges": duration_ranges,
        "key_distribution": key_distribution,
        "genre_distribution": top_genres,
        "decade_distribution": sorted_decades,
        "bpm_key_matrix": bpm_key_matrix,
        "format_distribution": dict(sorted(format_counts.items(), key=lambda x: -x[1])),
        "bitrate_distribution": bitrate_ranges,
        "journal_stats": _collect_journal_stats(),
        "serato_playback": serato_playback,
    }
    if serato_dir:
        known_rel_paths = None
        try:
            root_resolved = library_root_for(serato_dir).resolve()
            known_rel_paths = set()
            for p in paths:
                try:
                    rel = p.resolve().relative_to(root_resolved).as_posix()
                    known_rel_paths.add(unicodedata.normalize("NFC", rel))
                except ValueError:
                    pass
        except Exception:
            known_rel_paths = None
        refs = check_crate_references(serato_dir, max_missing_listed=0, known_rel_paths=known_rel_paths)
        crates_list = refs.get("crates", [])
        top_crates = sorted(crates_list, key=lambda c: -c.get("total", 0))[:12]
        resultado["crates"] = refs["crates_verificadas"]
        resultado["referencias_quebradas"] = refs["referencias_quebradas"]
        resultado["total_crate_tracks"] = sum(c.get("total", 0) for c in crates_list)
        resultado["top_crates"] = [
            {"nome": c["nome"], "total": c["total"], "faltando": c["faltando"]}
            for c in top_crates
        ]
    return resultado


def _render_bar_rows_html(entries, color="#00e5ff", limit=12):
    if not entries:
        return '<div style="color:#64748b;font-size:12px;">Sem dados disponíveis.</div>'
    items = list(entries)[:limit]
    max_val = max((v for _, v in items), default=1) or 1
    rows = []
    for label, count in items:
        pct_bar = round((count / max_val) * 100, 1)
        safe_label = str(label).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
        rows.append(
            f'<div class="progress-item" style="margin-bottom:10px;">'
            f'<div class="progress-label"><span>{safe_label}</span>'
            f'<span style="font-weight:700;color:{color};">{count:,}</span></div>'
            f'<div class="bar-bg"><div class="bar-fill" style="width:{pct_bar}%;background:{color};"></div></div>'
            f'</div>'
        )
    return "\n".join(rows)


def generate_html_report(mp3_folder, serato_dir=None, out_html_path=None, health_data=None):
    """Gera um relatório HTML executivo fiel aos dados exibidos no painel Gráficos & Resumo."""
    health = health_data if isinstance(health_data, dict) and health_data.get("sucesso") else library_health(mp3_folder, serato_dir)
    data_hora = datetime.now().strftime("%d/%m/%Y às %H:%M:%S")

    total = health.get("total_faixas", 0)
    sem_bpm = health.get("sem_bpm", 0)
    sem_tom = health.get("sem_tom", 0)
    baixa_qual = health.get("baixa_qualidade", 0)
    sem_cues = health.get("sem_cues", 0)
    tamanho = health.get("tamanho_gb", 0)
    total_hours = health.get("total_duration_hours", 0)
    crates_count = health.get("crates", 0)
    total_allocs = health.get("total_crate_tracks", 0)
    quebradas = health.get("referencias_quebradas", 0)
    limiar_kbps = health.get("limiar_kbps", 192)

    com_bpm = max(0, total - sem_bpm)
    com_tom = max(0, total - sem_tom)
    com_cues = max(0, total - sem_cues)
    alta_qual = max(0, total - baixa_qual)

    pct_bpm = round((com_bpm / total) * 100) if total > 0 else 0
    pct_tom = round((com_tom / total) * 100) if total > 0 else 0
    pct_cues = round((com_cues / total) * 100) if total > 0 else 0
    pct_alta = round((alta_qual / total) * 100) if total > 0 else 0
    health_score = round((pct_bpm + pct_tom + pct_cues + pct_alta) / 4) if total > 0 else 0

    bpm_html = _render_bar_rows_html(list((health.get("bpm_ranges") or {}).items()), color="#00e5ff", limit=10)
    key_entries = sorted((health.get("key_distribution") or {}).items(), key=lambda kv: kv[1], reverse=True)
    keys_html = _render_bar_rows_html(key_entries, color="#ffd700", limit=12)
    genre_entries = sorted((health.get("genre_distribution") or {}).items(), key=lambda kv: kv[1], reverse=True)
    genres_html = _render_bar_rows_html(genre_entries, color="#10b981", limit=12)
    bitrate_html = _render_bar_rows_html(list((health.get("bitrate_distribution") or {}).items()), color="#a855f7", limit=8)
    format_html = _render_bar_rows_html(list((health.get("format_distribution") or {}).items()), color="#38bdf8", limit=8)
    top_crates = [(c.get("nome", ""), c.get("faixas", 0)) for c in (health.get("top_crates") or [])]
    crates_html = _render_bar_rows_html(top_crates, color="#f59e0b", limit=12)

    pb = health.get("serato_playback") or {}
    top_played = pb.get("top_played_tracks") or []
    played_rows = ""
    if top_played:
        items_li = []
        for idx, t in enumerate(top_played[:10], 1):
            t_name = str(t.get("name") or t.get("title") or t.get("path") or "").replace("&", "&amp;").replace("<", "&lt;")
            t_plays = t.get("plays", 0)
            items_li.append(f'<div class="progress-label" style="border-bottom:1px solid #1e293b;padding:4px 0;"><span>{idx}. {t_name}</span><span style="color:#00e5ff;font-weight:700;">{t_plays}x</span></div>')
        played_rows = f'<div class="section"><div class="section-title">Faixas Mais Tocadas no Serato</div>{"".join(items_li)}</div>'

    html = f"""<!DOCTYPE html>
<html lang="pt-BR">
<head>
<meta charset="utf-8">
<title>Diagnóstico da Biblioteca Serato - {data_hora}</title>
<style>
  * {{ box-sizing: border-box; margin: 0; padding: 0; }}
  body {{
    background-color: #0b0f19;
    color: #e2e8f0;
    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Helvetica, Arial, sans-serif;
    padding: 32px;
    line-height: 1.5;
  }}
  .container {{ max-width: 960px; margin: 0 auto; }}
  header {{
    border-bottom: 1px solid #1e293b;
    padding-bottom: 24px;
    margin-bottom: 28px;
    display: flex;
    justify-content: space-between;
    align-items: center;
  }}
  h1 {{ font-size: 24px; color: #ffd700; font-weight: 800; display: flex; align-items: center; gap: 8px; }}
  .badge {{ background: rgba(0, 229, 255, 0.15); color: #00e5ff; border: 1px solid rgba(0, 229, 255, 0.4); padding: 4px 10px; border-radius: 6px; font-size: 12px; font-weight: 700; }}
  .meta-sub {{ color: #94a3b8; font-size: 13px; margin-top: 4px; }}
  .grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(200px, 1fr)); gap: 16px; margin-bottom: 28px; }}
  .two-col {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(320px, 1fr)); gap: 16px; }}
  .card {{
    background: #131b2e;
    border: 1px solid #1e293b;
    border-radius: 12px;
    padding: 20px;
    box-shadow: 0 4px 6px -1px rgba(0, 0, 0, 0.3);
  }}
  .card-title {{ font-size: 12px; font-weight: 700; text-transform: uppercase; color: #94a3b8; margin-bottom: 8px; }}
  .card-value {{ font-size: 28px; font-weight: 800; color: #ffffff; font-family: ui-monospace, monospace; }}
  .card-desc {{ font-size: 12px; color: #64748b; margin-top: 4px; }}
  .section {{
    background: #131b2e;
    border: 1px solid #1e293b;
    border-radius: 12px;
    padding: 24px;
    margin-bottom: 24px;
  }}
  .section-title {{ font-size: 16px; font-weight: 700; color: #ffffff; margin-bottom: 16px; }}
  .progress-item {{ margin-bottom: 16px; }}
  .progress-label {{ display: flex; justify-content: space-between; font-size: 13px; margin-bottom: 6px; }}
  .bar-bg {{ background: #0b0f19; height: 8px; border-radius: 4px; overflow: hidden; border: 1px solid #1e293b; }}
  .bar-fill {{ height: 100%; border-radius: 4px; }}
  .btn-print {{
    background: #ffd700;
    color: #000;
    font-weight: 700;
    border: none;
    padding: 10px 18px;
    border-radius: 8px;
    cursor: pointer;
    font-size: 13px;
  }}
  @media print {{
    body {{ background: #fff; color: #000; }}
    .card, .section {{ background: #f8fafc; border-color: #cbd5e1; page-break-inside: avoid; }}
    .card-value, h1, .section-title {{ color: #0f172a; }}
    .btn-print {{ display: none; }}
  }}
</style>
</head>
<body>
<div class="container">
  <header>
    <div>
      <h1>🎧 Serato 5 Sync Manager Pro</h1>
      <div class="meta-sub">Diagnóstico Executivo da Biblioteca • Gerado em {data_hora}</div>
    </div>
    <button class="btn-print" onclick="window.print()">Imprimir / Salvar PDF</button>
  </header>

  <div class="grid">
    <div class="card">
      <div class="card-title">Músicas</div>
      <div class="card-value" style="color: #10b981;">{total:,}</div>
      <div class="card-desc">{tamanho} GB ocupados • {total_hours}h de som</div>
    </div>
    <div class="card">
      <div class="card-title">Playlists / Crates</div>
      <div class="card-value" style="color: #00e5ff;">{crates_count:,}</div>
      <div class="card-desc">{total_allocs:,} alocações • {quebradas} quebradas</div>
    </div>
    <div class="card">
      <div class="card-title">Saúde da Biblioteca</div>
      <div class="card-value" style="color: #ffd700;">{health_score}%</div>
      <div class="card-desc">BPM {pct_bpm}% • Tom {pct_tom}% • ≥{limiar_kbps}k {pct_alta}%</div>
    </div>
    <div class="card">
      <div class="card-title">Hot Cues Prontos</div>
      <div class="card-value" style="color: #a855f7;">{pct_cues}%</div>
      <div class="card-desc">{com_cues:,} faixas com marcadores</div>
    </div>
  </div>

  <div class="section">
    <div class="section-title">Índices de Prontidão para Apresentação ao Vivo</div>
    <div class="progress-item">
      <div class="progress-label"><span>BPM Mapeado: {com_bpm:,} de {total:,}</span><span style="font-weight: 700; color: #00e5ff;">{pct_bpm}%</span></div>
      <div class="bar-bg"><div class="bar-fill" style="width: {pct_bpm}%; background: #00e5ff;"></div></div>
    </div>
    <div class="progress-item">
      <div class="progress-label"><span>Tonalidade Camelot: {com_tom:,} de {total:,}</span><span style="font-weight: 700; color: #ffd700;">{pct_tom}%</span></div>
      <div class="bar-bg"><div class="bar-fill" style="width: {pct_tom}%; background: #ffd700;"></div></div>
    </div>
    <div class="progress-item">
      <div class="progress-label"><span>Hot Cues Serato Markers2: {com_cues:,} de {total:,}</span><span style="font-weight: 700; color: #a855f7;">{pct_cues}%</span></div>
      <div class="bar-bg"><div class="bar-fill" style="width: {pct_cues}%; background: #a855f7;"></div></div>
    </div>
    <div class="progress-item">
      <div class="progress-label"><span>Qualidade de Áudio (&ge; {limiar_kbps} kbps): {alta_qual:,} de {total:,}</span><span style="font-weight: 700; color: #10b981;">{pct_alta}%</span></div>
      <div class="bar-bg"><div class="bar-fill" style="width: {pct_alta}%; background: #10b981;"></div></div>
    </div>
  </div>

  <div class="two-col">
    <div class="section"><div class="section-title">Distribuição de BPM</div>{bpm_html}</div>
    <div class="section"><div class="section-title">Top Tons Camelot</div>{keys_html}</div>
  </div>

  <div class="two-col">
    <div class="section"><div class="section-title">Gêneros Musicais</div>{genres_html}</div>
    <div class="section"><div class="section-title">Qualidade (Bitrate) & Formatos</div>{bitrate_html}<div style="margin-top:16px;">{format_html}</div></div>
  </div>

  <div class="section"><div class="section-title">Maiores Crates / Playlists</div>{crates_html}</div>
  {played_rows}

  <div class="section">
    <div class="section-title">Diretórios Mapeados</div>
    <div style="font-family: ui-monospace, monospace; font-size: 12px; color: #94a3b8; line-height: 1.8;">
      <div>📂 <strong>Pasta MP3 Master:</strong> {mp3_folder}</div>
      <div>💽 <strong>Pasta Serato:</strong> {serato_dir or "Não informada"}</div>
    </div>
  </div>
</div>
</body>
</html>
"""

    if not out_html_path:
        out_html_path = Path.home() / "Desktop" / f"diagnostico_serato_{datetime.now().strftime('%Y%m%d_%H%M%S')}.html"
    else:
        out_html_path = Path(out_html_path)

    out_html_path.parent.mkdir(parents=True, exist_ok=True)
    out_html_path.write_text(html, encoding="utf-8")

    return {
        "sucesso": True,
        "arquivo": str(out_html_path),
        "health": health
    }


# ------------------------------------------------------------------------------
# Crates inteligentes
# ------------------------------------------------------------------------------
def _matches_rules(meta, rules):
    bpm_min = rules.get("bpm_min")
    bpm_max = rules.get("bpm_max")
    if bpm_min or bpm_max:
        if meta["bpm"] is None:
            return False
        if bpm_min and meta["bpm"] < int(bpm_min):
            return False
        if bpm_max and meta["bpm"] > int(bpm_max):
            return False

    camelot = rules.get("camelot") or []
    if camelot:
        if meta["camelot"] not in [c.upper() for c in camelot]:
            return False

    com_cues = rules.get("com_cues")
    if com_cues is True and not meta["tem_cues"]:
        return False
    if com_cues is False and meta["tem_cues"]:
        return False

    bitrate_min = rules.get("bitrate_min")
    if bitrate_min and (meta["bitrate_kbps"] or 0) < int(bitrate_min):
        return False
    return True


def build_smart_items(mp3_folder, rules, serato_dir):
    root = library_root_for(serato_dir, mp3_folder)
    items = []
    for p in _iter_audio(mp3_folder):
        meta = read_track_meta(p)
        if _matches_rules(meta, rules):
            try:
                rel = unicodedata.normalize("NFC", str(p.resolve().relative_to(root.resolve())))
            except ValueError:
                continue
            items.append({"caminho_rel": rel})
    items.sort(key=lambda i: i["caminho_rel"])
    return items


def _load_smart_rules():
    if not SMART_RULES_PATH.exists():
        return []
    try:
        return json.loads(SMART_RULES_PATH.read_text(encoding="utf-8"))
    except Exception:
        return []


def _save_smart_rules(rules):
    SMART_RULES_PATH.write_text(json.dumps(rules, ensure_ascii=False, indent=2), encoding="utf-8")


def _file_sha256(filepath: str) -> str:
    h = hashlib.sha256()
    with open(filepath, "rb") as f:
        while chunk := f.read(65536):
            h.update(chunk)
    return h.hexdigest()


def _compute_smart_plan_hash(nome: str, rules: dict, caminhos: list, file_hashes: dict) -> str:
    payload = {
        "nome": nome.strip(),
        "regras": rules or {},
        "caminhos": caminhos,
        "file_hashes": file_hashes,
    }
    return hashlib.sha256(
        json.dumps(payload, sort_keys=True, ensure_ascii=False).encode("utf-8")
    ).hexdigest()


def create_smart_crate(mp3_folder, serato_dir, nome, rules, salvar_regra=True, dry_run=False, plan=None):
    if not nome or not nome.strip():
        return {"sucesso": False, "erro": "Informe um nome para a crate inteligente"}
    nome_limpo = nome.strip()

    if dry_run:
        root = library_root_for(serato_dir, mp3_folder).resolve()
        items = build_smart_items(mp3_folder, rules, serato_dir)
        caminhos = [item["caminho_rel"] for item in items]
        file_hashes = {}
        for rel in caminhos:
            abs_p = (root / rel).resolve()
            try:
                file_hashes[rel] = _file_sha256(str(abs_p))
            except OSError as e_h:
                return {"sucesso": False, "erro": f"Falha ao ler faixa na prévia ({rel}): {e_h}"}
        plan_id = uuid.uuid4().hex[:12]
        plan_hash = _compute_smart_plan_hash(nome_limpo, rules, caminhos, file_hashes)
        return {
            "sucesso": True,
            "dry_run": True,
            "total": len(items),
            "plano": {
                "plan_id": plan_id,
                "nome": nome_limpo,
                "regras": rules or {},
                "caminhos": caminhos,
                "file_hashes": file_hashes,
                "plan_hash": plan_hash,
                "total": len(items),
            },
            "mensagem": "Prévia: %d faixas correspondem às regras." % len(items),
        }

    if plan is not None:
        if not isinstance(plan, dict) or not plan.get("plan_id") or not plan.get("plan_hash"):
            return {"sucesso": False, "erro": "Plano de Smart Crate inválido. Gere uma nova prévia."}
        caminhos_plan = plan.get("caminhos")
        file_hashes_plan = plan.get("file_hashes") or {}
        if not isinstance(caminhos_plan, list):
            return {"sucesso": False, "erro": "Lista de faixas do plano inválida. Gere uma nova prévia."}
        expected_hash = _compute_smart_plan_hash(nome_limpo, rules, caminhos_plan, file_hashes_plan)
        if expected_hash != plan.get("plan_hash"):
            return {"sucesso": False, "erro": "Plano divergente dos critérios atuais ou adulterado. Gere uma nova prévia."}
        root = library_root_for(serato_dir, mp3_folder).resolve()
        for rel in caminhos_plan:
            p_obj = (root / rel).resolve()
            if not p_obj.exists():
                return {"sucesso": False, "erro": f"Faixa da prévia não encontrada no disco: {p_obj.name}. Gere uma nova prévia."}
            expected_fh = file_hashes_plan.get(rel)
            if expected_fh:
                try:
                    if _file_sha256(str(p_obj)) != expected_fh:
                        return {"sucesso": False, "erro": f"Faixa da prévia foi modificada no disco: {p_obj.name}. Gere uma nova prévia."}
                except OSError as e_chk:
                    return {"sucesso": False, "erro": f"Falha ao validar faixa {p_obj.name}: {e_chk}"}
        items = [{"caminho_rel": rel} for rel in caminhos_plan]
    else:
        items = build_smart_items(mp3_folder, rules, serato_dir)

    if not items:
        return {"sucesso": False, "erro": "Nenhuma faixa corresponde às regras; crate não criada"}
    res = export_matched_to_serato_crate(nome_limpo, items, str(serato_dir))
    if res.get("sucesso") and plan is not None:
        res["plan_id"] = plan.get("plan_id")
        res["plan_hash"] = plan.get("plan_hash")
    if res.get("sucesso") and salvar_regra:
        existentes = [r for r in _load_smart_rules() if r.get("nome") != nome_limpo]
        existentes.append({"nome": nome_limpo, "regras": rules})
        _save_smart_rules(existentes)
    return res


def refresh_smart_crates(mp3_folder, serato_dir):
    resultados = []
    for regra in _load_smart_rules():
        res = create_smart_crate(mp3_folder, serato_dir, regra["nome"], regra["regras"],
                                 salvar_regra=False, dry_run=False)
        resultados.append({"nome": regra["nome"], "sucesso": bool(res.get("sucesso")),
                           "total": res.get("total_faixas", 0), "erro": res.get("erro")})
    return {"sucesso": True, "atualizadas": sum(1 for r in resultados if r["sucesso"]), "itens": resultados}


def list_smart_crates():
    return {"sucesso": True, "items": _load_smart_rules()}


def delete_smart_crate_rule(nome):
    restantes = [r for r in _load_smart_rules() if r.get("nome") != nome]
    _save_smart_rules(restantes)
    return {"sucesso": True, "mensagem": "Regra removida (a crate gerada no Serato não é apagada)."}


# ------------------------------------------------------------------------------
# Novas faixas desde a última verificação
# ------------------------------------------------------------------------------
def scan_new_files(mp3_folder):
    root = str(Path(os.path.expanduser(str(mp3_folder))).resolve())
    atual = {}
    for p in _iter_audio(root):
        try:
            st = p.stat()
            atual[str(p)] = [st.st_size, int(st.st_mtime)]
        except OSError:
            continue

    with _WATCH_STATE_LOCK:
        estado = {}
        if WATCH_STATE_PATH.exists():
            try:
                estado = json.loads(WATCH_STATE_PATH.read_text(encoding="utf-8"))
            except Exception:
                estado = {}

        anterior = estado.get(root)
        WATCH_STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
        estado[root] = atual
        tmp_watch = WATCH_STATE_PATH.with_name(f".tmp_watch_{uuid.uuid4().hex[:8]}.json")
        try:
            tmp_watch.write_text(json.dumps(estado, ensure_ascii=False), encoding="utf-8")
            os.replace(tmp_watch, WATCH_STATE_PATH)
        finally:
            if tmp_watch.exists():
                try:
                    tmp_watch.unlink()
                except Exception:
                    pass

    if anterior is None:
        return {"sucesso": True, "linha_base": True, "novos": [], "removidos": 0,
                "mensagem": "Primeira verificação: linha de base registrada (%d arquivos)." % len(atual)}

    novos = sorted(p for p in atual if p not in anterior)
    removidos = sum(1 for p in anterior if p not in atual)
    return {"sucesso": True, "linha_base": False,
            "novos": [{"arquivo": p, "nome": Path(p).name} for p in novos[:500]],
            "total_novos": len(novos), "removidos": removidos}


# ------------------------------------------------------------------------------
# CLI
# ------------------------------------------------------------------------------
def main():
    parser = argparse.ArgumentParser(description="Serato 5 Sync Manager Pro - Ferramentas de biblioteca")
    parser.add_argument("--serato", type=str, default="", help="Pasta _Serato_")
    parser.add_argument("--mp3", type=str, default="", help="Pasta MP3 da biblioteca")
    parser.add_argument("--check-refs", action="store_true")
    parser.add_argument("--export-m3u", type=str, default="", help="Nome do arquivo .crate a exportar")
    parser.add_argument("--out", type=str, default="", help="Destino do M3U")
    parser.add_argument("--import-m3u", type=str, default="", help="Caminho do M3U a importar")
    parser.add_argument("--crate-name", type=str, default="", help="Nome da crate a criar")
    parser.add_argument("--health", action="store_true")
    parser.add_argument("--export-html-report", action="store_true", help="Gera dashboard executivo HTML da biblioteca")
    parser.add_argument("--health-json", type=str, default="", help="Caminho para JSON de health já calculado")
    parser.add_argument("--smart-create", type=str, default="", help="JSON com nome e regras")
    parser.add_argument("--smart-dry-run", action="store_true")
    parser.add_argument("--smart-refresh", action="store_true")
    parser.add_argument("--smart-list", action="store_true")
    parser.add_argument("--smart-delete", type=str, default="")
    parser.add_argument("--scan-new", action="store_true")
    args = parser.parse_args()

    if args.check_refs:
        res = check_crate_references(args.serato)
    elif args.export_m3u:
        res = export_crate_m3u(args.serato, args.export_m3u, args.out or None)
    elif args.import_m3u:
        res = import_m3u_as_crate(args.serato, args.import_m3u, args.crate_name)
    elif args.health:
        res = library_health(args.mp3, args.serato or None)
    elif args.export_html_report:
        health_payload = None
        if args.health_json and Path(args.health_json).exists():
            try:
                health_payload = json.loads(Path(args.health_json).read_text(encoding="utf-8"))
            except Exception:
                health_payload = None
        res = generate_html_report(args.mp3, args.serato or None, args.out or None, health_data=health_payload)
    elif args.smart_create:
        cfg = json.loads(args.smart_create)
        res = create_smart_crate(args.mp3, args.serato, cfg.get("nome", ""), cfg.get("regras", {}),
                                 dry_run=args.smart_dry_run, plan=cfg.get("plan"))
    elif args.smart_refresh:
        res = refresh_smart_crates(args.mp3, args.serato)
    elif args.smart_list:
        res = list_smart_crates()
    elif args.smart_delete:
        res = delete_smart_crate_rule(args.smart_delete)
    elif args.scan_new:
        res = scan_new_files(args.mp3)
    else:
        parser.print_help()
        sys.exit(0)

    print(json.dumps(res, ensure_ascii=False))
    sys.exit(0 if res.get("sucesso", True) else 1)


if __name__ == "__main__":
    main()
