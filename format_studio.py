#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
================================================================================
SERATO 5 SYNC MANAGER PRO - ESTÚDIO DE FORMATOS & CONVERSÃO (format_studio.py)
================================================================================
- Resumo completo de extensões da biblioteca de áudio com caminhos absolutos
- Auditoria de anomalias de formato/nome (extensão maiúscula, espaços duplos,
  caminhos longos, sample rate atípico, ausência de BPM)
- Mapeamento de uso de cada faixa nas .crates do Serato
- Conversor seguro para MP3 (320 kbps CBR / 44.1 kHz / ID3v2.3) via FFmpeg,
  com backup obrigatório em quarentena (~/.serato_quarentena_audio), preservação
  de tags/Serato Markers2 e atualização atômica das .crates afetadas.
================================================================================
"""

import os
import re
import sys

sys.dont_write_bytecode = True
import json
import time
import uuid
import shutil
import sqlite3
import argparse
import subprocess
import unicodedata
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

_VENDOR_DIR = Path(__file__).resolve().parent / "vendor"
if _VENDOR_DIR.is_dir() and str(_VENDOR_DIR) not in sys.path:
    sys.path.insert(0, str(_VENDOR_DIR))

_THIS_DIR = str(Path(__file__).resolve().parent)
if _THIS_DIR not in sys.path:
    sys.path.insert(0, _THIS_DIR)

try:
    import mutagen
    from mutagen.id3 import ID3, TBPM, TKEY, TIT2, TPE1, TALB, TCON, TXXX
    from mutagen.mp3 import MP3, BitrateMode
except ImportError:
    mutagen = None
    ID3 = None
    TXXX = None
    MP3 = None
    BitrateMode = None

from crate_ops import library_root_for, write_crate_atomic
from serato_macos_app import ler_faixas_crate_binaria

try:
    from audio_health import detect_fake_320k_cutoff
except Exception:
    detect_fake_320k_cutoff = None

AUDIO_EXTENSIONS = (
    ".mp3", ".wav", ".flac", ".aif", ".aiff", ".m4a",
    ".mp4", ".aac", ".ogg", ".opus", ".wma", ".alac", ".caf",
)
_SKIP_DIR_NAMES = frozenset({
    "_Serato_", "_Serato_Backup", "System Volume Information", "$RECYCLE.BIN",
})
QUARANTINE_DIR = Path.home() / ".serato_quarentena_audio" / "format_studio"
FORMAT_CACHE_PATH = Path.home() / ".serato_format_cache.sqlite"


def _open_format_cache() -> Optional[sqlite3.Connection]:
    try:
        db_path = Path(os.environ.get("SERATO_FORMAT_CACHE_DB", "").strip() or FORMAT_CACHE_PATH)
        db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(db_path), timeout=15.0)
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA synchronous=NORMAL;")
        conn.execute("""
            CREATE TABLE IF NOT EXISTS format_cache (
                path_norm TEXT PRIMARY KEY,
                mtime_ns INTEGER NOT NULL,
                file_size INTEGER NOT NULL,
                bitrate_kbps INTEGER NOT NULL DEFAULT 0,
                sample_rate INTEGER NOT NULL DEFAULT 0,
                duracao_seg REAL NOT NULL DEFAULT 0.0,
                bpm INTEGER,
                camelot TEXT NOT NULL DEFAULT '',
                is_vbr INTEGER,
                vbr_mode TEXT NOT NULL DEFAULT '',
                lufs REAL,
                true_peak REAL,
                fake_320 INTEGER,
                fake_320_motivo TEXT NOT NULL DEFAULT ''
            );
        """)
        conn.commit()
        return conn
    except Exception:
        return None


def _load_format_cache_map(conn: Optional[sqlite3.Connection]) -> Dict[str, tuple]:
    if conn is None:
        return {}
    try:
        cur = conn.execute("""
            SELECT path_norm, mtime_ns, file_size, bitrate_kbps, sample_rate, duracao_seg,
                   bpm, camelot, is_vbr, vbr_mode, lufs, true_peak, fake_320, fake_320_motivo
            FROM format_cache;
        """)
        return {row[0]: row for row in cur.fetchall()}
    except Exception:
        return {}


def _upsert_format_cache_batch(conn: Optional[sqlite3.Connection], rows: List[tuple]) -> None:
    if conn is None or not rows:
        return
    try:
        conn.executemany("""
            INSERT INTO format_cache (
                path_norm, mtime_ns, file_size, bitrate_kbps, sample_rate, duracao_seg,
                bpm, camelot, is_vbr, vbr_mode, lufs, true_peak, fake_320, fake_320_motivo
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(path_norm) DO UPDATE SET
                mtime_ns=excluded.mtime_ns,
                file_size=excluded.file_size,
                bitrate_kbps=CASE WHEN excluded.bitrate_kbps > 0 THEN excluded.bitrate_kbps ELSE format_cache.bitrate_kbps END,
                sample_rate=CASE WHEN excluded.sample_rate > 0 THEN excluded.sample_rate ELSE format_cache.sample_rate END,
                duracao_seg=CASE WHEN excluded.duracao_seg > 0 THEN excluded.duracao_seg ELSE format_cache.duracao_seg END,
                bpm=COALESCE(excluded.bpm, format_cache.bpm),
                camelot=CASE WHEN excluded.camelot != '' THEN excluded.camelot ELSE format_cache.camelot END,
                is_vbr=COALESCE(excluded.is_vbr, format_cache.is_vbr),
                vbr_mode=CASE WHEN excluded.vbr_mode != '' THEN excluded.vbr_mode ELSE format_cache.vbr_mode END,
                lufs=COALESCE(excluded.lufs, format_cache.lufs),
                true_peak=COALESCE(excluded.true_peak, format_cache.true_peak),
                fake_320=COALESCE(excluded.fake_320, format_cache.fake_320),
                fake_320_motivo=CASE WHEN excluded.fake_320_motivo != '' THEN excluded.fake_320_motivo ELSE format_cache.fake_320_motivo END;
        """, rows)
        conn.commit()
    except Exception:
        pass


def _file_sig(p: Path) -> tuple:
    try:
        st = p.stat()
        sz = int(st.st_size)
        mtime_ns = int(getattr(st, "st_mtime_ns", int(st.st_mtime * 1_000_000_000)))
        return mtime_ns, sz
    except OSError:
        return 0, 0


def _optimal_workers(sample_path: str) -> int:
    is_ext = str(sample_path).startswith("/Volumes/")
    return 4 if is_ext else min(8, max(2, os.cpu_count() or 4))


def get_ffmpeg_bin() -> str:
    candidates = [
        str(Path(__file__).resolve().parent / "bin" / "ffmpeg"),
        "/opt/homebrew/bin/ffmpeg",
        "/usr/local/bin/ffmpeg",
        shutil.which("ffmpeg") or "",
    ]
    for c in candidates:
        if c and Path(c).is_file():
            return c
    return ""


_BAD_FS_CHARS_RE = re.compile(r'[*?:"<>|\\/\x00-\x1f\x7f]')
_NON_BMP_RE = re.compile(r'[\U00010000-\U0010ffff]')


def _has_incompatible_chars(filename: str) -> bool:
    stem = Path(filename).stem
    if _BAD_FS_CHARS_RE.search(filename) or _NON_BMP_RE.search(filename):
        return True
    if stem != stem.strip() or stem.endswith("."):
        return True
    return False


def _sanitize_filename(filename: str, strip_accents: bool = False) -> str:
    p = Path(filename)
    stem = p.stem
    ext = p.suffix.lower()
    if strip_accents:
        nfkd = unicodedata.normalize("NFKD", stem)
        stem = "".join(ch for ch in nfkd if not unicodedata.combining(ch))
    else:
        stem = unicodedata.normalize("NFC", stem)
    stem = _BAD_FS_CHARS_RE.sub("_", stem)
    stem = _NON_BMP_RE.sub("", stem)
    stem = re.sub(r"\s{2,}", " ", stem).strip(" .")
    if not stem:
        stem = "track"
    return f"{stem}{ext}"


def _iter_audio_files(folder: str):
    root = Path(os.path.expanduser(str(folder)))
    if not root.is_dir():
        return
    for dirpath, dirnames, filenames in os.walk(str(root)):
        dirnames[:] = [
            d for d in dirnames
            if not d.startswith(".") and d not in _SKIP_DIR_NAMES
        ]
        for fname in filenames:
            if fname.startswith("."):
                continue
            ext = Path(fname).suffix.lower()
            if ext in AUDIO_EXTENSIONS:
                yield Path(dirpath) / fname


def _build_crate_usage_map(serato_dir: Optional[str], lib_root: Path) -> Dict[str, List[str]]:
    """Mapeia caminho relativo normalizado (NFC, lower) -> lista de crates que usam a faixa."""
    usage: Dict[str, List[str]] = {}
    if not serato_dir:
        return usage
    subs = Path(os.path.expanduser(str(serato_dir))) / "Subcrates"
    if not subs.is_dir():
        return usage
    for crate in sorted(subs.glob("*.crate")):
        try:
            _, faixas, _, _ = ler_faixas_crate_binaria(crate)
            crate_label = crate.stem.replace("%%", " > ")
            for rel in faixas:
                key = unicodedata.normalize("NFC", rel.replace("\\", "/")).lstrip("/")
                usage.setdefault(key, []).append(crate_label)
        except Exception:
            continue
    return usage


def _inspect_single_file(p: Path, root_resolved: Path, crate_usage: Dict[str, List[str]]) -> Dict[str, Any]:
    abs_str = unicodedata.normalize("NFC", str(p))
    try:
        rel_str = unicodedata.normalize("NFC", p.resolve().relative_to(root_resolved).as_posix())
    except Exception:
        rel_str = unicodedata.normalize("NFC", p.name)

    try:
        st = p.stat()
        sz = int(st.st_size)
    except OSError:
        sz = 0

    raw_suffix = p.suffix
    ext = raw_suffix.lower()
    bitrate_kbps = 0
    sample_rate = 0
    duracao = 0.0
    bpm: Optional[int] = None
    camelot = ""

    if mutagen is not None:
        try:
            audio = mutagen.File(str(p))
            if audio is not None:
                info = getattr(audio, "info", None)
                if info is not None:
                    bitrate_kbps = int(round((getattr(info, "bitrate", 0) or 0) / 1000.0))
                    sample_rate = int(getattr(info, "sample_rate", 0) or 0)
                    duracao = float(getattr(info, "length", 0.0) or 0.0)
                tags = getattr(audio, "tags", None)
                if tags is not None:
                    bpm_raw = None
                    if "TBPM" in tags:
                        bpm_raw = str(tags["TBPM"])
                    elif hasattr(tags, "get"):
                        for bf in ("BPM", "tmpo", "bpm"):
                            v = tags.get(bf)
                            if v:
                                bpm_raw = str(v[0] if isinstance(v, (list, tuple)) else v)
                                break
                    if bpm_raw:
                        try:
                            val = float(bpm_raw.replace(",", ".").strip())
                            if val > 0:
                                bpm = int(round(val))
                        except Exception:
                            pass
                    if "TKEY" in tags:
                        camelot = str(tags["TKEY"]).strip()
                    elif hasattr(tags, "get"):
                        for kf in ("INITIALKEY", "KEY", "initialkey", "key"):
                            v = tags.get(kf)
                            if v:
                                camelot = str(v[0] if isinstance(v, (list, tuple)) else v).strip()
                                break
        except Exception:
            pass

    anomalias: List[str] = []
    if ext != ".mp3":
        anomalias.append("nao_mp3")
    if raw_suffix != ext:
        anomalias.append("extensao_maiuscula")
    if "  " in p.name:
        anomalias.append("espacos_duplos")
    if len(abs_str) > 220:
        anomalias.append("caminho_longo")
    if sample_rate and sample_rate not in (44100, 48000):
        anomalias.append("sample_rate_atipico")
    if bpm is None:
        anomalias.append("sem_bpm")
    if _has_incompatible_chars(p.name):
        anomalias.append("nome_incompativel")

    crates = crate_usage.get(rel_str, [])
    return {
        "caminho_absoluto": abs_str,
        "caminho_relativo": rel_str,
        "nome": p.name,
        "pasta": str(p.parent),
        "extensao": ext,
        "extensao_original": raw_suffix,
        "tamanho_bytes": sz,
        "tamanho_mb": round(sz / (1024 * 1024), 2),
        "bitrate_kbps": bitrate_kbps,
        "sample_rate": sample_rate,
        "duracao_seg": round(duracao, 1),
        "bpm": bpm,
        "camelot": camelot,
        "em_crates": crates,
        "anomalias": anomalias,
    }


def _build_track_item_from_fields(
    p: Path,
    root_resolved: Path,
    crate_usage: Dict[str, List[str]],
    sz: int,
    bitrate_kbps: int,
    sample_rate: int,
    duracao: float,
    bpm: Optional[int],
    camelot: str,
    is_vbr: Optional[int] = None,
    lufs: Optional[float] = None,
    true_peak: Optional[float] = None,
    fake_320: Optional[int] = None,
    fake_320_motivo: str = "",
) -> Dict[str, Any]:
    abs_str = unicodedata.normalize("NFC", str(p))
    try:
        rel_str = unicodedata.normalize("NFC", p.resolve().relative_to(root_resolved).as_posix())
    except Exception:
        rel_str = unicodedata.normalize("NFC", p.name)

    raw_suffix = p.suffix
    ext = raw_suffix.lower()
    anomalias: List[str] = []
    if ext != ".mp3":
        anomalias.append("nao_mp3")
    if raw_suffix != ext:
        anomalias.append("extensao_maiuscula")
    if "  " in p.name:
        anomalias.append("espacos_duplos")
    if len(abs_str) > 220:
        anomalias.append("caminho_longo")
    if sample_rate and sample_rate not in (44100, 48000):
        anomalias.append("sample_rate_atipico")
    if bpm is None:
        anomalias.append("sem_bpm")
    if _has_incompatible_chars(p.name):
        anomalias.append("nome_incompativel")

    crates = crate_usage.get(rel_str, [])
    item: Dict[str, Any] = {
        "caminho_absoluto": abs_str,
        "caminho_relativo": rel_str,
        "nome": p.name,
        "pasta": str(p.parent),
        "extensao": ext,
        "extensao_original": raw_suffix,
        "tamanho_bytes": sz,
        "tamanho_mb": round(sz / (1024 * 1024), 2),
        "bitrate_kbps": bitrate_kbps,
        "sample_rate": sample_rate,
        "duracao_seg": round(duracao, 1),
        "bpm": bpm,
        "camelot": camelot,
        "em_crates": crates,
        "anomalias": anomalias,
    }
    if is_vbr is not None:
        item["is_vbr"] = bool(is_vbr)
    if lufs is not None:
        item["lufs"] = float(lufs)
        item["true_peak"] = float(true_peak or 0.0)
    if fake_320 is not None:
        item["fake_320"] = bool(fake_320)
        item["fake_320_motivo"] = fake_320_motivo
    return item


def scan_library_extensions(mp3_folder: str, serato_dir: Optional[str] = None) -> Dict[str, Any]:
    """Varre a biblioteca usando cache SQLite incremental e retorna resumo + caminhos absolutos."""
    root = Path(os.path.expanduser(str(mp3_folder)))
    if not root.is_dir():
        return {"sucesso": False, "erro": f"Pasta não encontrada: {mp3_folder}"}

    root_resolved = root.resolve()
    lib_root = library_root_for(serato_dir) if serato_dir else root_resolved
    crate_usage = _build_crate_usage_map(serato_dir, lib_root)

    paths = sorted(_iter_audio_files(mp3_folder))
    cache_conn = _open_format_cache()
    cache_map = _load_format_cache_map(cache_conn)

    faixas: List[Dict[str, Any]] = []
    to_inspect: List[tuple] = []

    for p in paths:
        p_norm = unicodedata.normalize("NFC", str(p))
        mtime_ns, sz = _file_sig(p)
        hit = cache_map.get(p_norm)
        if hit is not None and hit[1] == mtime_ns and hit[2] == sz and int(hit[3] or 0) > 0:
            faixas.append(_build_track_item_from_fields(
                p, root_resolved, crate_usage, sz,
                bitrate_kbps=int(hit[3] or 0),
                sample_rate=int(hit[4] or 0),
                duracao=float(hit[5] or 0.0),
                bpm=hit[6],
                camelot=hit[7] or "",
                is_vbr=hit[8],
                lufs=hit[10],
                true_peak=hit[11],
                fake_320=hit[12],
                fake_320_motivo=hit[13] or "",
            ))
        else:
            to_inspect.append((p, p_norm, mtime_ns, sz, hit))

    if to_inspect:
        pending_rows: List[tuple] = []
        if len(to_inspect) > 32:
            workers = _optimal_workers(mp3_folder)
            with ThreadPoolExecutor(max_workers=workers) as pool:
                inspected = list(pool.map(
                    lambda it: _inspect_single_file(it[0], root_resolved, crate_usage),
                    to_inspect,
                    chunksize=16,
                ))
        else:
            inspected = [_inspect_single_file(it[0], root_resolved, crate_usage) for it in to_inspect]

        for (_, p_norm, mtime_ns, sz, hit), item in zip(to_inspect, inspected):
            if hit is not None and hit[1] == mtime_ns and hit[2] == sz:
                if hit[8] is not None:
                    item["is_vbr"] = bool(hit[8])
                if hit[10] is not None:
                    item["lufs"] = float(hit[10])
                    item["true_peak"] = float(hit[11] or 0.0)
                if hit[12] is not None:
                    item["fake_320"] = bool(hit[12])
                    item["fake_320_motivo"] = hit[13] or ""
            faixas.append(item)
            pending_rows.append((
                p_norm, mtime_ns, sz,
                item["bitrate_kbps"], item["sample_rate"], item["duracao_seg"],
                item["bpm"], item["camelot"],
                None, "", None, None, None, "",
            ))
            if len(pending_rows) >= 250:
                _upsert_format_cache_batch(cache_conn, pending_rows)
                pending_rows.clear()
        if pending_rows:
            _upsert_format_cache_batch(cache_conn, pending_rows)

    if cache_conn is not None:
        try:
            cache_conn.close()
        except Exception:
            pass

    faixas.sort(key=lambda x: x["caminho_absoluto"])

    ext_stats: Dict[str, Dict[str, Any]] = {}
    total_bytes = 0
    total_mp3 = 0
    total_nao_mp3 = 0
    em_crates_count = 0
    anom_ext_upper = 0
    anom_espacos = 0
    anom_longo = 0
    anom_sr = 0
    sem_bpm_count = 0
    anom_incompat = 0

    for item in faixas:
        ext = item["extensao"]
        sz = item["tamanho_bytes"]
        total_bytes += sz
        if ext == ".mp3":
            total_mp3 += 1
        else:
            total_nao_mp3 += 1
        if item["em_crates"]:
            em_crates_count += 1
        anoms = item["anomalias"]
        if "extensao_maiuscula" in anoms:
            anom_ext_upper += 1
        if "espacos_duplos" in anoms:
            anom_espacos += 1
        if "caminho_longo" in anoms:
            anom_longo += 1
        if "sample_rate_atipico" in anoms:
            anom_sr += 1
        if "sem_bpm" in anoms:
            sem_bpm_count += 1
        if "nome_incompativel" in anoms:
            anom_incompat += 1

        bucket = ext_stats.setdefault(ext, {
            "extensao": ext,
            "quantidade": 0,
            "tamanho_bytes": 0,
            "padrao_mp3": ext == ".mp3",
        })
        bucket["quantidade"] += 1
        bucket["tamanho_bytes"] += sz

    total_files = len(faixas)
    resumo_extensoes = []
    for bucket in sorted(ext_stats.values(), key=lambda x: (-x["quantidade"], x["extensao"])):
        q = bucket["quantidade"]
        b = bucket["tamanho_bytes"]
        resumo_extensoes.append({
            "extensao": bucket["extensao"],
            "quantidade": q,
            "tamanho_bytes": b,
            "tamanho_mb": round(b / (1024 * 1024), 2),
            "tamanho_gb": round(b / (1024 ** 3), 3),
            "percentual": round((q / total_files) * 100, 1) if total_files > 0 else 0.0,
            "padrao_mp3": bucket["padrao_mp3"],
        })

    extensao_dominante = resumo_extensoes[0]["extensao"] if resumo_extensoes else ""
    return {
        "sucesso": True,
        "raiz": str(root_resolved),
        "ffmpeg_disponivel": bool(get_ffmpeg_bin()),
        "resumo_geral": {
            "total_arquivos": total_files,
            "total_mp3": total_mp3,
            "total_nao_mp3": total_nao_mp3,
            "tamanho_total_mb": round(total_bytes / (1024 * 1024), 2),
            "tamanho_total_gb": round(total_bytes / (1024 ** 3), 2),
            "extensao_dominante": extensao_dominante,
            "arquivos_em_crates": em_crates_count,
            "extensoes_maiusculas": anom_ext_upper,
            "espacos_duplos": anom_espacos,
            "caminhos_longos": anom_longo,
            "sample_rate_atipico": anom_sr,
            "sem_bpm": sem_bpm_count,
            "incompativeis_nome": anom_incompat,
        },
        "resumo_extensoes": resumo_extensoes,
        "faixas": faixas,
    }


def _relink_crates_for_conversions(serato_dir: Optional[str], replacements: List[tuple]) -> int:
    """Atualiza referências .crate (caminho_rel_antigo -> caminho_rel_novo) atomicamente."""
    if not serato_dir or not replacements:
        return 0
    subs = Path(os.path.expanduser(str(serato_dir))) / "Subcrates"
    if not subs.is_dir():
        return 0
    lib_root = library_root_for(serato_dir).resolve()
    rel_map: Dict[str, str] = {}
    for old_abs, new_abs in replacements:
        try:
            old_rel = unicodedata.normalize("NFC", Path(old_abs).resolve().relative_to(lib_root).as_posix())
            new_rel = unicodedata.normalize("NFC", Path(new_abs).resolve().relative_to(lib_root).as_posix())
            rel_map[old_rel] = new_rel
        except Exception:
            continue
    if not rel_map:
        return 0

    crates_updated = 0
    for crate in sorted(subs.glob("*.crate")):
        try:
            header, faixas, outros, blocos = ler_faixas_crate_binaria(crate)
            changed = False
            novas_faixas = []
            for rel in faixas:
                norm = unicodedata.normalize("NFC", rel.replace("\\", "/")).lstrip("/")
                if norm in rel_map:
                    novas_faixas.append(rel_map[norm])
                    changed = True
                else:
                    novas_faixas.append(rel)
            if changed:
                res = write_crate_atomic(
                    crate,
                    novas_faixas,
                    header_antigo=header,
                    outros_blocos=outros,
                    action_name="format_studio_relink",
                    track_blocks=blocos,
                )
                if res.get("sucesso"):
                    crates_updated += 1
        except Exception:
            continue
    return crates_updated


def _copy_serato_and_id3_tags(src_path: Path, dst_mp3: Path) -> None:
    """Preserva tags ID3 e frames Serato (Markers2/BeatGrid) gravando estritamente ID3v2.3."""
    if mutagen is None or ID3 is None:
        return
    try:
        src_audio = mutagen.File(str(src_path))
        if src_audio is None or not getattr(src_audio, "tags", None):
            return
        try:
            dst_id3 = ID3(str(dst_mp3))
        except Exception:
            dst_id3 = ID3()

        src_tags = src_audio.tags
        # Se a origem já possui frames ID3 (ex.: WAV/AIFF com ID3 chunk)
        if isinstance(src_tags, ID3):
            for key, frame in src_tags.items():
                if key.startswith(("TIT2", "TPE1", "TALB", "TCON", "TBPM", "TKEY", "TDRC", "TRCK", "APIC", "GEOB:Serato")):
                    dst_id3.delall(key)
                    dst_id3.add(frame)
        else:
            # Mapas comuns (M4A/FLAC/OGG)
            def _first(keys):
                for k in keys:
                    v = src_tags.get(k)
                    if v:
                        return str(v[0] if isinstance(v, (list, tuple)) else v).strip()
                return ""

            title = _first(("title", "\xa9nam", "TITLE"))
            artist = _first(("artist", "\xa9ART", "ARTIST"))
            album = _first(("album", "\xa9alb", "ALBUM"))
            genre = _first(("genre", "\xa9gen", "GENRE"))
            bpm_s = _first(("bpm", "tmpo", "BPM"))
            key_s = _first(("initialkey", "key", "INITIALKEY", "KEY"))
            if title and not dst_id3.get("TIT2"):
                dst_id3.add(TIT2(encoding=3, text=title))
            if artist and not dst_id3.get("TPE1"):
                dst_id3.add(TPE1(encoding=3, text=artist))
            if album and not dst_id3.get("TALB"):
                dst_id3.add(TALB(encoding=3, text=album))
            if genre and not dst_id3.get("TCON"):
                dst_id3.add(TCON(encoding=3, text=genre))
            if bpm_s and not dst_id3.get("TBPM"):
                try:
                    val = float(bpm_s.replace(",", "."))
                    if val > 0:
                        dst_id3.add(TBPM(encoding=3, text=str(int(round(val)))))
                except Exception:
                    pass
            if key_s and not dst_id3.get("TKEY"):
                dst_id3.add(TKEY(encoding=3, text=key_s))

        dst_id3.save(str(dst_mp3), v2_version=3)
    except Exception:
        pass


def convert_tracks_to_mp3(
    paths: List[str],
    bitrate: str = "320k",
    sample_rate: int = 44100,
    serato_dir: Optional[str] = None,
    overwrite_existing: bool = False,
    reencode_mp3: bool = False,
    emit: bool = True,
) -> Dict[str, Any]:
    """Converte faixas para MP3 com quarentena obrigatória e atualização de crates."""
    ffmpeg = get_ffmpeg_bin()
    if not ffmpeg:
        final = {"sucesso": False, "erro": "FFmpeg não encontrado. Instale via: brew install ffmpeg"}
        if emit:
            print(json.dumps(final, ensure_ascii=False), flush=True)
        return final

    QUARANTINE_DIR.mkdir(parents=True, exist_ok=True)
    ts_tag = datetime.now().strftime("%Y%m%d_%H%M%S")
    total = len(paths)
    convertidas = 0
    ignoradas = 0
    erros = 0
    resultados: List[Dict[str, Any]] = []
    replacements: List[tuple] = []

    for idx, raw_p in enumerate(paths, 1):
        src = Path(os.path.expanduser(str(raw_p)))
        item: Dict[str, Any] = {"origem": str(src), "nome": src.name, "sucesso": False}

        if not src.is_file():
            item["erro"] = "Arquivo não encontrado"
            erros += 1
        elif src.suffix.lower() == ".mp3" and not reencode_mp3:
            item["sucesso"] = True
            item["ignorado"] = True
            item["mensagem"] = "Já está em formato .mp3"
            ignoradas += 1
        else:
            dst = src.with_suffix(".mp3")
            if dst.exists() and not overwrite_existing and not (reencode_mp3 and dst == src):
                item["erro"] = f"Destino já existe: {dst.name}"
                erros += 1
            else:
                tmp_mp3 = src.with_name(f".tmp_conv_{uuid.uuid4().hex[:8]}.mp3")
                cmd = [
                    ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
                    "-i", str(src),
                    "-vn",
                    "-acodec", "libmp3lame",
                    "-b:a", str(bitrate),
                    "-ar", str(sample_rate),
                    "-id3v2_version", "3",
                    "-map_metadata", "0",
                    str(tmp_mp3),
                ]
                try:
                    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=180)
                    if proc.returncode != 0 or not tmp_mp3.is_file() or tmp_mp3.stat().st_size == 0:
                        raise RuntimeError(proc.stderr.strip() or "FFmpeg falhou ao converter")

                    _copy_serato_and_id3_tags(src, tmp_mp3)

                    q_dest = QUARANTINE_DIR / f"{ts_tag}_{src.name}"
                    if q_dest.exists():
                        q_dest = QUARANTINE_DIR / f"{ts_tag}_{uuid.uuid4().hex[:6]}_{src.name}"
                    shutil.move(str(src), str(q_dest))
                    os.replace(str(tmp_mp3), str(dst))

                    item["sucesso"] = True
                    item["destino"] = str(dst)
                    item["quarentena"] = str(q_dest)
                    convertidas += 1
                    replacements.append((str(src), str(dst)))
                except Exception as exc:
                    if tmp_mp3.exists():
                        try:
                            tmp_mp3.unlink()
                        except Exception:
                            pass
                    item["erro"] = str(exc)
                    erros += 1

        resultados.append(item)
        if emit:
            print(json.dumps({
                "tipo": "progresso",
                "processados": idx,
                "total": total,
                "arquivo": src.name,
                "resultado": item,
            }, ensure_ascii=False), flush=True)

    crates_atualizadas = _relink_crates_for_conversions(serato_dir, replacements)
    final = {
        "tipo": "fim",
        "sucesso": True,
        "total": total,
        "convertidas": convertidas,
        "ignoradas": ignoradas,
        "erros": erros,
        "crates_atualizadas": crates_atualizadas,
        "quarentena_dir": str(QUARANTINE_DIR),
        "resultados": resultados,
    }
    if emit:
        print(json.dumps(final, ensure_ascii=False), flush=True)
    return final


def normalize_extension_case(paths: List[str], serato_dir: Optional[str] = None) -> Dict[str, Any]:
    """Renomeia extensões em maiúsculo (ex: .MP3 -> .mp3) de forma segura no macOS (APFS)."""
    renomeadas = 0
    erros = 0
    replacements: List[tuple] = []
    for raw_p in paths:
        src = Path(os.path.expanduser(str(raw_p)))
        if not src.is_file():
            erros += 1
            continue
        low_suf = src.suffix.lower()
        if src.suffix == low_suf:
            continue
        dst = src.with_suffix(low_suf)
        tmp = src.with_name(f".tmp_case_{uuid.uuid4().hex[:6]}{low_suf}")
        try:
            os.rename(str(src), str(tmp))
            os.rename(str(tmp), str(dst))
            renomeadas += 1
            replacements.append((str(src), str(dst)))
        except Exception:
            erros += 1
    crates_atualizadas = _relink_crates_for_conversions(serato_dir, replacements)
    return {
        "sucesso": True,
        "renomeadas": renomeadas,
        "erros": erros,
        "crates_atualizadas": crates_atualizadas,
    }


def audit_fake_320_batch(paths: List[str], emit: bool = True) -> Dict[str, Any]:
    """Audita em lote (paralelo + cache SQLite) se arquivos são transcodes Fake 320 / Upscale."""
    if detect_fake_320k_cutoff is None or mutagen is None:
        return {"sucesso": False, "erro": "Módulo audio_health/mutagen indisponível"}
    if not get_ffmpeg_bin():
        return {"sucesso": False, "erro": "FFmpeg não encontrado"}

    total = len(paths)
    fake_count = 0
    resultados: List[Dict[str, Any]] = []
    cache_conn = _open_format_cache()
    cache_map = _load_format_cache_map(cache_conn)
    to_eval: List[tuple] = []

    for raw_p in paths:
        p = Path(os.path.expanduser(str(raw_p)))
        p_norm = unicodedata.normalize("NFC", str(p))
        mtime_ns, sz = _file_sig(p)
        hit = cache_map.get(p_norm)
        if hit is not None and hit[1] == mtime_ns and hit[2] == sz and hit[12] is not None:
            is_fake = bool(hit[12])
            if is_fake:
                fake_count += 1
            item = {
                "caminho_absoluto": p_norm,
                "nome": p.name,
                "fake_320": is_fake,
                "motivo": hit[13] or "",
                "cached": True,
            }
            resultados.append(item)
            if emit:
                print(json.dumps({
                    "tipo": "progresso",
                    "processados": len(resultados),
                    "total": total,
                    "arquivo": p.name,
                    "resultado": item,
                }, ensure_ascii=False), flush=True)
        else:
            to_eval.append((p, p_norm, mtime_ns, sz))

    def _eval_one(entry):
        p, p_norm, mtime_ns, sz = entry
        item: Dict[str, Any] = {"caminho_absoluto": p_norm, "nome": p.name, "fake_320": False, "motivo": ""}
        dur = 0.0
        bitrate_kbps = 0
        if p.is_file():
            try:
                audio = mutagen.File(str(p))
                info = getattr(audio, "info", None) if audio is not None else None
                dur = float(getattr(info, "length", 0.0) or 0.0)
                bitrate = int(getattr(info, "bitrate", 0) or 0)
                bitrate_kbps = int(round(bitrate / 1000.0))
                if p.suffix.lower() in (".wav", ".flac", ".aif", ".aiff") and bitrate < 240000:
                    bitrate = 1411000
                is_fake, reason = detect_fake_320k_cutoff(p, dur, bitrate)
                item["fake_320"] = bool(is_fake)
                item["motivo"] = reason
            except Exception as exc:
                item["erro"] = str(exc)
        return entry, item, dur, bitrate_kbps

    if to_eval:
        workers = _optimal_workers(str(to_eval[0][0]))
        pending_rows: List[tuple] = []
        with ThreadPoolExecutor(max_workers=workers) as pool:
            futs = [pool.submit(_eval_one, it) for it in to_eval]
            for fut in as_completed(futs):
                (_, p_norm, mtime_ns, sz), item, dur, br_kbps = fut.result()
                if item.get("fake_320"):
                    fake_count += 1
                resultados.append(item)
                if "erro" not in item:
                    pending_rows.append((
                        p_norm, mtime_ns, sz, br_kbps, 0, round(dur, 1),
                        None, "", None, "", None, None,
                        1 if item["fake_320"] else 0, item.get("motivo", ""),
                    ))
                    if len(pending_rows) >= 50:
                        _upsert_format_cache_batch(cache_conn, pending_rows)
                        pending_rows.clear()
                if emit:
                    print(json.dumps({
                        "tipo": "progresso",
                        "processados": len(resultados),
                        "total": total,
                        "arquivo": item["nome"],
                        "resultado": item,
                    }, ensure_ascii=False), flush=True)
        if pending_rows:
            _upsert_format_cache_batch(cache_conn, pending_rows)

    if cache_conn is not None:
        try:
            cache_conn.close()
        except Exception:
            pass

    final = {
        "tipo": "fim",
        "sucesso": True,
        "total": total,
        "fake_320_count": fake_count,
        "resultados": resultados,
    }
    if emit:
        print(json.dumps(final, ensure_ascii=False), flush=True)
    return final


def analyze_vbr_batch(paths: List[str]) -> Dict[str, Any]:
    """Analisa MP3 VBR/ABR em paralelo com cache SQLite incremental."""
    if MP3 is None or BitrateMode is None:
        return {"sucesso": False, "erro": "Mutagen MP3 indisponível"}

    vbr_paths: List[str] = []
    detalhes: List[Dict[str, Any]] = []
    cache_conn = _open_format_cache()
    cache_map = _load_format_cache_map(cache_conn)
    to_eval: List[tuple] = []

    for raw_p in paths:
        p = Path(os.path.expanduser(str(raw_p)))
        if not p.is_file() or p.suffix.lower() != ".mp3":
            continue
        p_norm = unicodedata.normalize("NFC", str(p))
        mtime_ns, sz = _file_sig(p)
        hit = cache_map.get(p_norm)
        if hit is not None and hit[1] == mtime_ns and hit[2] == sz and hit[8] is not None:
            is_vbr = bool(hit[8])
            if is_vbr:
                vbr_paths.append(p_norm)
            detalhes.append({
                "caminho_absoluto": p_norm,
                "is_vbr": is_vbr,
                "modo": hit[9] or ("VBR" if is_vbr else "CBR"),
                "bitrate_kbps": int(hit[3] or 0),
            })
        else:
            to_eval.append((p, p_norm, mtime_ns, sz))

    def _eval_vbr(entry):
        p, p_norm, mtime_ns, sz = entry
        m = MP3(str(p))
        mode = getattr(m.info, "bitrate_mode", BitrateMode.UNKNOWN)
        is_vbr = mode in (BitrateMode.VBR, BitrateMode.ABR)
        mode_label = "VBR" if mode == BitrateMode.VBR else ("ABR" if mode == BitrateMode.ABR else "CBR")
        br_kbps = int(round((getattr(m.info, "bitrate", 0) or 0) / 1000.0))
        sr = int(getattr(m.info, "sample_rate", 0) or 0)
        dur = float(getattr(m.info, "length", 0.0) or 0.0)
        return entry, is_vbr, mode_label, br_kbps, sr, dur

    if to_eval:
        workers = _optimal_workers(str(to_eval[0][0]))
        pending_rows: List[tuple] = []
        with ThreadPoolExecutor(max_workers=workers) as pool:
            for res in pool.map(lambda it: _eval_vbr(it) if True else None, to_eval, chunksize=16):
                (_, p_norm, mtime_ns, sz), is_vbr, mode_label, br_kbps, sr, dur = res
                if is_vbr:
                    vbr_paths.append(p_norm)
                detalhes.append({
                    "caminho_absoluto": p_norm,
                    "is_vbr": is_vbr,
                    "modo": mode_label,
                    "bitrate_kbps": br_kbps,
                })
                pending_rows.append((
                    p_norm, mtime_ns, sz, br_kbps, sr, round(dur, 1),
                    None, "", 1 if is_vbr else 0, mode_label, None, None, None, "",
                ))
                if len(pending_rows) >= 200:
                    _upsert_format_cache_batch(cache_conn, pending_rows)
                    pending_rows.clear()
        if pending_rows:
            _upsert_format_cache_batch(cache_conn, pending_rows)

    if cache_conn is not None:
        try:
            cache_conn.close()
        except Exception:
            pass

    return {
        "sucesso": True,
        "total_verificados": len(detalhes),
        "total_vbr": len(vbr_paths),
        "vbr_paths": vbr_paths,
        "detalhes": detalhes,
    }


def analyze_gain_batch(paths: List[str], target_lufs: float = -9.0, emit: bool = True) -> Dict[str, Any]:
    """Analisa loudness integrado (EBU R128 / LUFS) e True Peak em paralelo + cache SQLite."""
    ffmpeg = get_ffmpeg_bin()
    if not ffmpeg:
        return {"sucesso": False, "erro": "FFmpeg não encontrado"}

    total = len(paths)
    resultados: List[Dict[str, Any]] = []
    erros = 0
    cache_conn = _open_format_cache()
    cache_map = _load_format_cache_map(cache_conn)
    to_eval: List[tuple] = []

    for raw_p in paths:
        p = Path(os.path.expanduser(str(raw_p)))
        p_norm = unicodedata.normalize("NFC", str(p))
        if not p.is_file():
            erros += 1
            item = {"caminho_absoluto": p_norm, "nome": p.name, "sucesso": False, "erro": "Arquivo não encontrado"}
            resultados.append(item)
            if emit:
                print(json.dumps({
                    "tipo": "progresso",
                    "processados": len(resultados),
                    "total": total,
                    "arquivo": p.name,
                    "resultado": item,
                }, ensure_ascii=False), flush=True)
            continue

        mtime_ns, sz = _file_sig(p)
        hit = cache_map.get(p_norm)
        if hit is not None and hit[1] == mtime_ns and hit[2] == sz and hit[10] is not None:
            input_i = float(hit[10])
            input_tp = float(hit[11] or 0.0)
            item = {
                "caminho_absoluto": p_norm,
                "nome": p.name,
                "sucesso": True,
                "lufs": round(input_i, 2),
                "true_peak": round(input_tp, 2),
                "gain_db": round(target_lufs - input_i, 2),
                "target_lufs": target_lufs,
                "cached": True,
            }
            resultados.append(item)
            if emit:
                print(json.dumps({
                    "tipo": "progresso",
                    "processados": len(resultados),
                    "total": total,
                    "arquivo": p.name,
                    "resultado": item,
                }, ensure_ascii=False), flush=True)
        else:
            to_eval.append((p, p_norm, mtime_ns, sz))

    def _measure_ebur128(entry):
        p, p_norm, mtime_ns, sz = entry
        item: Dict[str, Any] = {"caminho_absoluto": p_norm, "nome": p.name, "sucesso": False}
        cmd = [
            ffmpeg, "-threads", "1", "-hide_banner", "-nostats",
            "-i", str(p),
            "-vn",
            "-af", "ebur128=peak=true:framelog=quiet",
            "-f", "null", "-",
        ]
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
            stderr = proc.stderr or ""
            m_i = re.search(r"I:\s*([-+]?\d+(?:\.\d+)?)\s*LUFS", stderr)
            if not m_i:
                raise RuntimeError("Não foi possível ler medição LUFS")
            input_i = float(m_i.group(1))
            m_tp = re.search(r"Peak:\s*([-+]?\d+(?:\.\d+)?)\s*dBFS", stderr)
            input_tp = float(m_tp.group(1)) if m_tp else 0.0
            gain_db = round(target_lufs - input_i, 2)
            item.update({
                "sucesso": True,
                "lufs": round(input_i, 2),
                "true_peak": round(input_tp, 2),
                "gain_db": gain_db,
                "target_lufs": target_lufs,
            })
        except Exception as exc:
            item["erro"] = str(exc)
        return entry, item

    if to_eval:
        workers = _optimal_workers(str(to_eval[0][0]))
        pending_rows: List[tuple] = []
        with ThreadPoolExecutor(max_workers=workers) as pool:
            futs = [pool.submit(_measure_ebur128, it) for it in to_eval]
            for fut in as_completed(futs):
                (_, p_norm, mtime_ns, sz), item = fut.result()
                if not item.get("sucesso"):
                    erros += 1
                else:
                    pending_rows.append((
                        p_norm, mtime_ns, sz, 0, 0, 0.0,
                        None, "", None, "", item["lufs"], item["true_peak"], None, "",
                    ))
                    if len(pending_rows) >= 50:
                        _upsert_format_cache_batch(cache_conn, pending_rows)
                        pending_rows.clear()
                resultados.append(item)
                if emit:
                    print(json.dumps({
                        "tipo": "progresso",
                        "processados": len(resultados),
                        "total": total,
                        "arquivo": item["nome"],
                        "resultado": item,
                    }, ensure_ascii=False), flush=True)
        if pending_rows:
            _upsert_format_cache_batch(cache_conn, pending_rows)

    if cache_conn is not None:
        try:
            cache_conn.close()
        except Exception:
            pass

    final = {
        "tipo": "fim",
        "sucesso": True,
        "total": total,
        "analisadas": sum(1 for r in resultados if r.get("sucesso")),
        "erros": erros,
        "target_lufs": target_lufs,
        "resultados": resultados,
    }
    if emit:
        print(json.dumps(final, ensure_ascii=False), flush=True)
    return final


def apply_gain_batch(
    items: List[Dict[str, Any]],
    mode: str = "tag",
    bitrate: str = "320k",
    emit: bool = True,
) -> Dict[str, Any]:
    """
    Aplica ganho calculado:
    - mode='tag': grava TXXX:replaygain_track_gain / replaygain_track_peak em ID3v2.3 (sem re-encode)
    - mode='audio': aplica ganho físico via FFmpeg com backup em quarentena e preservação de tags/cues
    """
    ffmpeg = get_ffmpeg_bin() if mode == "audio" else ""
    if mode == "audio" and not ffmpeg:
        return {"sucesso": False, "erro": "FFmpeg não encontrado para aplicar ganho físico"}

    QUARANTINE_DIR.mkdir(parents=True, exist_ok=True)
    ts_tag = datetime.now().strftime("%Y%m%d_%H%M%S")
    total = len(items)
    aplicadas = 0
    erros = 0
    resultados: List[Dict[str, Any]] = []

    for idx, entry in enumerate(items, 1):
        raw_p = entry.get("caminho_absoluto", "")
        gain_db = float(entry.get("gain_db", 0.0) or 0.0)
        true_peak = float(entry.get("true_peak", 0.0) or 0.0)
        p = Path(os.path.expanduser(str(raw_p)))
        res_item: Dict[str, Any] = {"caminho_absoluto": str(p), "nome": p.name, "sucesso": False}

        if not p.is_file():
            res_item["erro"] = "Arquivo não encontrado"
            erros += 1
        elif mode == "tag":
            if ID3 is None or TXXX is None or p.suffix.lower() != ".mp3":
                res_item["erro"] = "Tags ReplayGain ID3 disponíveis apenas para MP3"
                erros += 1
            else:
                try:
                    try:
                        tags = ID3(str(p))
                    except Exception:
                        tags = ID3()
                    tags.delall("TXXX:replaygain_track_gain")
                    tags.delall("TXXX:replaygain_track_peak")
                    tags.add(TXXX(encoding=3, desc="replaygain_track_gain", text=f"{gain_db:+.2f} dB"))
                    peak_lin = round(10 ** (true_peak / 20.0), 6)
                    tags.add(TXXX(encoding=3, desc="replaygain_track_peak", text=f"{peak_lin:.6f}"))
                    tags.save(str(p), v2_version=3)
                    res_item["sucesso"] = True
                    res_item["mensagem"] = f"ReplayGain {gain_db:+.2f} dB gravado (ID3v2.3)"
                    aplicadas += 1
                except Exception as exc:
                    res_item["erro"] = str(exc)
                    erros += 1
        else:
            if abs(gain_db) < 0.2:
                res_item["sucesso"] = True
                res_item["mensagem"] = "Ganho < 0.2 dB (mantido original)"
                aplicadas += 1
            else:
                # Limita ganho para evitar clipping severo acima de -0.5 dBTP
                safe_gain = gain_db
                if true_peak + safe_gain > -0.5:
                    safe_gain = round(-0.5 - true_peak, 2)
                tmp_out = p.with_name(f".tmp_gain_{uuid.uuid4().hex[:8]}{p.suffix.lower()}")
                cmd = [
                    ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
                    "-i", str(p),
                    "-vn",
                    "-af", f"volume={safe_gain:+.2f}dB",
                    "-acodec", "libmp3lame" if p.suffix.lower() == ".mp3" else "pcm_s16le",
                    "-b:a", str(bitrate),
                    "-id3v2_version", "3",
                    "-map_metadata", "0",
                    str(tmp_out),
                ]
                if p.suffix.lower() != ".mp3":
                    cmd = [x for x in cmd if x not in ("-b:a", str(bitrate), "-id3v2_version", "3")]
                try:
                    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=180)
                    if proc.returncode != 0 or not tmp_out.is_file() or tmp_out.stat().st_size == 0:
                        raise RuntimeError(proc.stderr.strip() or "FFmpeg falhou ao aplicar ganho")
                    if p.suffix.lower() == ".mp3":
                        _copy_serato_and_id3_tags(p, tmp_out)
                    q_dest = QUARANTINE_DIR / f"{ts_tag}_gain_{p.name}"
                    if q_dest.exists():
                        q_dest = QUARANTINE_DIR / f"{ts_tag}_gain_{uuid.uuid4().hex[:6]}_{p.name}"
                    shutil.move(str(p), str(q_dest))
                    os.replace(str(tmp_out), str(p))
                    res_item["sucesso"] = True
                    res_item["mensagem"] = f"Ganho aplicado: {safe_gain:+.2f} dB"
                    res_item["quarentena"] = str(q_dest)
                    aplicadas += 1
                except Exception as exc:
                    if tmp_out.exists():
                        try:
                            tmp_out.unlink()
                        except Exception:
                            pass
                    res_item["erro"] = str(exc)
                    erros += 1

        resultados.append(res_item)
        if emit:
            print(json.dumps({
                "tipo": "progresso",
                "processados": idx,
                "total": total,
                "arquivo": p.name,
                "resultado": res_item,
            }, ensure_ascii=False), flush=True)

    final = {
        "tipo": "fim",
        "sucesso": True,
        "total": total,
        "aplicadas": aplicadas,
        "erros": erros,
        "mode": mode,
        "resultados": resultados,
    }
    if emit:
        print(json.dumps(final, ensure_ascii=False), flush=True)
    return final


def clean_incompatible_filenames(
    paths: List[str],
    serato_dir: Optional[str] = None,
    strip_accents: bool = False,
) -> Dict[str, Any]:
    """Limpa caracteres incompatíveis com CDJ/FAT32/exFAT e atualiza as .crates."""
    renomeadas = 0
    erros = 0
    replacements: List[tuple] = []
    detalhes: List[Dict[str, Any]] = []

    for raw_p in paths:
        src = Path(os.path.expanduser(str(raw_p)))
        if not src.is_file():
            erros += 1
            continue
        new_name = _sanitize_filename(src.name, strip_accents=strip_accents)
        if new_name == src.name:
            continue
        dst = src.with_name(new_name)
        if dst.exists() and dst.resolve() != src.resolve():
            # Evita colisão adicionando sufixo curto
            dst = src.with_name(f"{Path(new_name).stem}_{uuid.uuid4().hex[:4]}{Path(new_name).suffix}")
        tmp = src.with_name(f".tmp_clean_{uuid.uuid4().hex[:6]}{src.suffix.lower()}")
        try:
            os.rename(str(src), str(tmp))
            os.rename(str(tmp), str(dst))
            renomeadas += 1
            replacements.append((str(src), str(dst)))
            detalhes.append({"origem": src.name, "destino": dst.name})
        except Exception:
            erros += 1

    crates_atualizadas = _relink_crates_for_conversions(serato_dir, replacements)
    return {
        "sucesso": True,
        "renomeadas": renomeadas,
        "erros": erros,
        "crates_atualizadas": crates_atualizadas,
        "detalhes": detalhes,
    }


def main():
    parser = argparse.ArgumentParser(description="Serato 5 Sync Manager Pro - Estúdio de Formatos & Conversor")
    parser.add_argument("--scan", type=str, default="", help="Escaneia extensões e caminhos absolutos da biblioteca")
    parser.add_argument("--serato", type=str, default="", help="Diretório _Serato_ opcional para mapear crates")
    parser.add_argument("--convert-json", type=str, default="", help="Arquivo JSON com lista de caminhos para converter para MP3")
    parser.add_argument("--bitrate", type=str, default="320k", help="Bitrate MP3 alvo (ex: 320k, 256k)")
    parser.add_argument("--sample-rate", type=int, default=44100, help="Sample rate alvo em Hz (ex: 44100)")
    parser.add_argument("--overwrite", action="store_true", help="Sobrescreve MP3 destino caso já exista")
    parser.add_argument("--reencode-mp3", action="store_true", help="Permite reencodar MP3 (ex: VBR -> 320 kbps CBR)")
    parser.add_argument("--normalize-case-json", type=str, default="", help="Arquivo JSON com caminhos para padronizar extensão minúscula")
    parser.add_argument("--audit-fake320-json", type=str, default="", help="Audita Fake 320 / Upscale para lista JSON")
    parser.add_argument("--analyze-vbr-json", type=str, default="", help="Analisa MP3 VBR para lista JSON")
    parser.add_argument("--analyze-gain-json", type=str, default="", help="Analisa ganho LUFS para lista JSON")
    parser.add_argument("--target-lufs", type=float, default=-9.0, help="Alvo LUFS para análise de ganho")
    parser.add_argument("--apply-gain-json", type=str, default="", help="Aplica ganho para lista JSON de itens {caminho_absoluto, gain_db, true_peak}")
    parser.add_argument("--gain-mode", type=str, default="tag", choices=["tag", "audio"], help="tag = ReplayGain ID3v2.3; audio = ganho físico FFmpeg")
    parser.add_argument("--clean-names-json", type=str, default="", help="Limpa caracteres incompatíveis nos nomes de arquivo")
    parser.add_argument("--strip-accents", action="store_true", help="Remove acentos ao limpar nomes")
    args = parser.parse_args()

    if args.scan:
        res = scan_library_extensions(args.scan, serato_dir=args.serato or None)
        print(json.dumps(res, ensure_ascii=False))
        sys.exit(0 if res.get("sucesso") else 1)

    if args.convert_json:
        p = Path(args.convert_json)
        if not p.is_file():
            print(json.dumps({"sucesso": False, "erro": "Arquivo JSON de entrada não encontrado"}))
            sys.exit(1)
        paths = json.loads(p.read_text(encoding="utf-8"))
        res = convert_tracks_to_mp3(
            paths,
            bitrate=args.bitrate,
            sample_rate=args.sample_rate,
            serato_dir=args.serato or None,
            overwrite_existing=args.overwrite,
            reencode_mp3=args.reencode_mp3,
            emit=True,
        )
        sys.exit(0 if res.get("sucesso") else 1)

    if args.normalize_case_json:
        p = Path(args.normalize_case_json)
        if not p.is_file():
            print(json.dumps({"sucesso": False, "erro": "Arquivo JSON não encontrado"}))
            sys.exit(1)
        paths = json.loads(p.read_text(encoding="utf-8"))
        res = normalize_extension_case(paths, serato_dir=args.serato or None)
        print(json.dumps(res, ensure_ascii=False))
        sys.exit(0 if res.get("sucesso") else 1)

    if args.audit_fake320_json:
        p = Path(args.audit_fake320_json)
        if not p.is_file():
            print(json.dumps({"sucesso": False, "erro": "Arquivo JSON não encontrado"}))
            sys.exit(1)
        paths = json.loads(p.read_text(encoding="utf-8"))
        res = audit_fake_320_batch(paths, emit=True)
        sys.exit(0 if res.get("sucesso") else 1)

    if args.analyze_vbr_json:
        p = Path(args.analyze_vbr_json)
        if not p.is_file():
            print(json.dumps({"sucesso": False, "erro": "Arquivo JSON não encontrado"}))
            sys.exit(1)
        paths = json.loads(p.read_text(encoding="utf-8"))
        res = analyze_vbr_batch(paths)
        print(json.dumps(res, ensure_ascii=False))
        sys.exit(0 if res.get("sucesso") else 1)

    if args.analyze_gain_json:
        p = Path(args.analyze_gain_json)
        if not p.is_file():
            print(json.dumps({"sucesso": False, "erro": "Arquivo JSON não encontrado"}))
            sys.exit(1)
        paths = json.loads(p.read_text(encoding="utf-8"))
        res = analyze_gain_batch(paths, target_lufs=args.target_lufs, emit=True)
        sys.exit(0 if res.get("sucesso") else 1)

    if args.apply_gain_json:
        p = Path(args.apply_gain_json)
        if not p.is_file():
            print(json.dumps({"sucesso": False, "erro": "Arquivo JSON não encontrado"}))
            sys.exit(1)
        items = json.loads(p.read_text(encoding="utf-8"))
        res = apply_gain_batch(items, mode=args.gain_mode, bitrate=args.bitrate, emit=True)
        sys.exit(0 if res.get("sucesso") else 1)

    if args.clean_names_json:
        p = Path(args.clean_names_json)
        if not p.is_file():
            print(json.dumps({"sucesso": False, "erro": "Arquivo JSON não encontrado"}))
            sys.exit(1)
        paths = json.loads(p.read_text(encoding="utf-8"))
        res = clean_incompatible_filenames(paths, serato_dir=args.serato or None, strip_accents=args.strip_accents)
        print(json.dumps(res, ensure_ascii=False))
        sys.exit(0 if res.get("sucesso") else 1)

    parser.print_help()


if __name__ == "__main__":
    main()
