#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
================================================================================
SERATO 5 SYNC MANAGER PRO - RECONHECIMENTO DE ÁUDIO (audio_recognizer.py)
================================================================================
Identifica a faixa em reprodução para confronto durante a revisão de nomes:
1. Shazam (via shazamio, se instalado no ambiente Python — sem API key)
2. Fingerprint Acústico (via /opt/homebrew/bin/fpcalc + AcoustID API)
3. Cruzamento Online (Deezer + iTunes + MusicBrainz) usando duração + tags/nome
Inclui cache SQLite incremental (~/.serato_recognizer_cache.sqlite).
================================================================================
"""

import os
import re
import sys

sys.dont_write_bytecode = True
import json
import uuid
import shutil
import sqlite3
import argparse
import asyncio
import subprocess
import unicodedata
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

_VENDOR_DIR = Path(__file__).resolve().parent / "vendor"
if _VENDOR_DIR.is_dir() and str(_VENDOR_DIR) not in sys.path:
    sys.path.insert(0, str(_VENDOR_DIR))

try:
    import mutagen
except ImportError:
    mutagen = None

try:
    from shazamio import Shazam
except Exception:
    Shazam = None

CACHE_DB_PATH = Path.home() / ".serato_recognizer_cache.sqlite"


def _find_bin(name: str, extra: List[str]) -> str:
    for c in extra + [shutil.which(name) or ""]:
        if c and Path(c).is_file():
            return c
    return ""


def get_ffmpeg_bin() -> str:
    return _find_bin("ffmpeg", [
        str(Path(__file__).resolve().parent / "bin" / "ffmpeg"),
        "/opt/homebrew/bin/ffmpeg",
        "/usr/local/bin/ffmpeg",
    ])


def get_fpcalc_bin() -> str:
    return _find_bin("fpcalc", [
        str(Path(__file__).resolve().parent / "bin" / "fpcalc"),
        "/opt/homebrew/bin/fpcalc",
        "/usr/local/bin/fpcalc",
    ])


def _open_cache() -> Optional[sqlite3.Connection]:
    try:
        CACHE_DB_PATH.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(CACHE_DB_PATH), timeout=10.0)
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("""
            CREATE TABLE IF NOT EXISTS recognizer_cache (
                path_norm TEXT PRIMARY KEY,
                mtime_ns INTEGER NOT NULL,
                file_size INTEGER NOT NULL,
                payload_json TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
        """)
        conn.commit()
        return conn
    except Exception:
        return None


def _file_sig(p: Path) -> tuple:
    try:
        st = p.stat()
        return int(getattr(st, "st_mtime_ns", int(st.st_mtime * 1_000_000_000))), int(st.st_size)
    except OSError:
        return 0, 0


def _http_get_json(url: str, timeout: int = 8) -> Optional[Dict[str, Any]]:
    try:
        req = urllib.request.Request(
            url,
            headers={"User-Agent": "Serato5SyncPro/5.0 (https://github.com/pastteur/Serato4SyncManagerPro)"},
        )
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8", errors="ignore"))
    except Exception:
        return None


def _extract_audio_sample(filepath: Path, start_sec: float = -1.0, dur_sec: float = 14.0) -> Optional[Path]:
    ffmpeg = get_ffmpeg_bin()
    if not ffmpeg:
        return None
    total_dur = 0.0
    if mutagen is not None:
        try:
            a = mutagen.File(str(filepath))
            if a is not None and getattr(a, "info", None):
                total_dur = float(getattr(a.info, "length", 0.0) or 0.0)
        except Exception:
            pass
    if start_sec < 0:
        start_sec = max(0.0, total_dur * 0.28) if total_dur > 25.0 else 0.0

    tmp_wav = Path(os.environ.get("TMPDIR", "/tmp")) / f"serato_rec_{uuid.uuid4().hex[:8]}.wav"
    cmd = [
        ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
        "-ss", str(round(start_sec, 1)),
        "-t", str(dur_sec),
        "-i", str(filepath),
        "-ac", "1", "-ar", "44100",
        str(tmp_wav),
    ]
    try:
        proc = subprocess.run(cmd, capture_output=True, timeout=20)
        if proc.returncode == 0 and tmp_wav.is_file() and tmp_wav.stat().st_size > 1000:
            return tmp_wav
    except Exception:
        pass
    if tmp_wav.exists():
        try:
            tmp_wav.unlink()
        except Exception:
            pass
    return None


def _recognize_shazam(filepath: Path, start_sec: float = -1.0) -> List[Dict[str, Any]]:
    if Shazam is None:
        return []

    total_dur = 0.0
    if mutagen is not None:
        try:
            a = mutagen.File(str(filepath))
            if a is not None and getattr(a, "info", None):
                total_dur = float(getattr(a.info, "length", 0.0) or 0.0)
        except Exception:
            pass

    if start_sec >= 0:
        offsets = [start_sec]
    elif total_dur > 30.0:
        offsets = [round(total_dur * 0.30, 1), round(total_dur * 0.58, 1), round(total_dur * 0.15, 1)]
    else:
        offsets = [0.0]

    async def _run_offsets():
        shazam = Shazam()
        found: List[Dict[str, Any]] = []
        try:
            for idx, off in enumerate(offsets):
                if idx > 0:
                    await asyncio.sleep(0.25)
                sample = _extract_audio_sample(filepath, start_sec=off, dur_sec=7.0)
                target = sample or filepath
                try:
                    out = await asyncio.wait_for(shazam.recognize(str(target)), timeout=7.5)
                    track = (out or {}).get("track")
                    if isinstance(track, dict) and track.get("title"):
                        sections = track.get("sections") or []
                        album = ""
                        year = ""
                        for sec in sections:
                            for meta in sec.get("metadata") or []:
                                if meta.get("title") == "Album":
                                    album = str(meta.get("text") or "")
                                elif meta.get("title") == "Released":
                                    year = str(meta.get("text") or "")
                        cover = ((track.get("images") or {}).get("coverart") or "")
                        found.append({
                            "fonte": "Shazam (Áudio)",
                            "confianca": 98,
                            "artista": str(track.get("subtitle") or "").strip(),
                            "titulo": str(track.get("title") or "").strip(),
                            "album": album,
                            "ano": year,
                            "capa": cover,
                            "duracao_seg": 0,
                        })
                        break
                except Exception:
                    pass
                finally:
                    if sample is not None and sample.exists():
                        try:
                            sample.unlink()
                        except Exception:
                            pass
        finally:
            hc = getattr(shazam, "http_client", None)
            if hc is not None:
                for obj in (hc, getattr(hc, "client", None), getattr(hc, "_client", None)):
                    if obj is not None and hasattr(obj, "close"):
                        try:
                            await obj.close()
                        except Exception:
                            pass
        return found

    try:
        return asyncio.run(_run_offsets())
    except Exception:
        return []


def _recognize_acoustid(filepath: Path, api_key: str) -> List[Dict[str, Any]]:
    fpcalc = get_fpcalc_bin()
    if not fpcalc or not api_key.strip():
        return []
    try:
        proc = subprocess.run([fpcalc, "-length", "120", "-json", str(filepath)], capture_output=True, text=True, timeout=12)
        if proc.returncode != 0:
            return []
        fp_data = json.loads(proc.stdout)
        duration = int(round(float(fp_data.get("duration", 0) or 0)))
        fingerprint = fp_data.get("fingerprint", "")
        if not fingerprint or duration <= 0:
            return []
        url = (
            "https://api.acoustid.org/v2/lookup?"
            f"client={urllib.parse.quote(api_key.strip())}"
            f"&meta=recordings+releasegroups+compress"
            f"&duration={duration}"
            f"&fingerprint={urllib.parse.quote(fingerprint)}"
        )
        data = _http_get_json(url, timeout=10)
        if not data or data.get("status") != "ok":
            return []
        results: List[Dict[str, Any]] = []
        for res in (data.get("results") or [])[:3]:
            score = int(round(float(res.get("score", 0.0) or 0.0) * 100))
            for rec in (res.get("recordings") or [])[:2]:
                title = str(rec.get("title") or "").strip()
                artists = ", ".join(a.get("name", "") for a in (rec.get("artists") or []) if a.get("name"))
                rgs = rec.get("releasegroups") or []
                album = str(rgs[0].get("title") or "") if rgs else ""
                if title and artists:
                    results.append({
                        "fonte": "AcoustID (Fingerprint)",
                        "confianca": score,
                        "artista": artists,
                        "titulo": title,
                        "album": album,
                        "ano": "",
                        "capa": "",
                        "duracao_seg": int(rec.get("duration") or duration),
                    })
        return results
    except Exception:
        return []


def _clean_search_query(filepath: Path) -> tuple:
    stem = re.sub(r"^\s*\d{1,3}\s*[-._]\s*", "", filepath.stem)
    stem = re.sub(r"\[[^\]]+\]", " ", stem)
    stem = re.sub(r"\s{2,}", " ", stem).strip()
    dur = 0.0
    id3_art = ""
    id3_tit = ""
    if mutagen is not None:
        try:
            a = mutagen.File(str(filepath))
            if a is not None:
                if getattr(a, "info", None):
                    dur = float(getattr(a.info, "length", 0.0) or 0.0)
                tags = getattr(a, "tags", None)
                if tags:
                    if "TPE1" in tags:
                        id3_art = str(tags["TPE1"]).strip()
                    if "TIT2" in tags:
                        id3_tit = str(tags["TIT2"]).strip()
        except Exception:
            pass
    query = f"{id3_art} {id3_tit}".strip() if (id3_art and id3_tit) else stem.replace(" - ", " ")
    return query, dur


def _recognize_online_metadata(filepath: Path) -> List[Dict[str, Any]]:
    query, dur = _clean_search_query(filepath)
    if not query:
        return []
    candidates: List[Dict[str, Any]] = []

    # 1. Deezer Search API (sem chave)
    dz = _http_get_json(f"https://api.deezer.com/search?q={urllib.parse.quote(query)}&limit=4")
    if dz and isinstance(dz.get("data"), list):
        for item in dz["data"][:3]:
            c_dur = float(item.get("duration") or 0)
            dur_diff = abs(c_dur - dur) if (dur > 0 and c_dur > 0) else 10.0
            conf = 88 if dur_diff <= 3.0 else (76 if dur_diff <= 8.0 else 62)
            candidates.append({
                "fonte": "Deezer",
                "confianca": conf,
                "artista": str((item.get("artist") or {}).get("name") or "").strip(),
                "titulo": str(item.get("title") or "").strip(),
                "album": str((item.get("album") or {}).get("title") or "").strip(),
                "ano": "",
                "capa": str((item.get("album") or {}).get("cover_medium") or ""),
                "duracao_seg": int(c_dur),
            })

    # 2. iTunes Search API (sem chave)
    it = _http_get_json(f"https://itunes.apple.com/search?term={urllib.parse.quote(query)}&media=music&limit=4")
    if it and isinstance(it.get("results"), list):
        for item in it["results"][:3]:
            c_dur = float(item.get("trackTimeMillis") or 0) / 1000.0
            dur_diff = abs(c_dur - dur) if (dur > 0 and c_dur > 0) else 10.0
            conf = 86 if dur_diff <= 3.0 else (74 if dur_diff <= 8.0 else 60)
            rel_date = str(item.get("releaseDate") or "")
            candidates.append({
                "fonte": "iTunes / Apple Music",
                "confianca": conf,
                "artista": str(item.get("artistName") or "").strip(),
                "titulo": str(item.get("trackName") or "").strip(),
                "album": str(item.get("collectionName") or "").strip(),
                "ano": rel_date[:4] if len(rel_date) >= 4 else "",
                "capa": str(item.get("artworkUrl100") or ""),
                "duracao_seg": int(round(c_dur)),
            })

    return candidates


def _resolve_unicode_path(filepath_str: str) -> Optional[Path]:
    raw = os.path.expanduser(filepath_str)
    for variant in (raw, unicodedata.normalize("NFC", raw), unicodedata.normalize("NFD", raw)):
        cand = Path(variant)
        if cand.is_file():
            return cand
    return None


def recognize_track(
    filepath_str: str,
    acoustid_key: str = "",
    start_sec: float = -1.0,
    force_refresh: bool = False,
    audio_only: bool = True,
) -> Dict[str, Any]:
    p = _resolve_unicode_path(filepath_str)
    if p is None:
        return {
            "sucesso": False,
            "erro": f"Arquivo não encontrado no disco (pode ter sido renomeado/movido; sincronize ou limpe as crates): {filepath_str}",
        }

    p_norm = unicodedata.normalize("NFC", str(p))
    mtime_ns, sz = _file_sig(p)
    conn = _open_cache()
    if conn is not None and not force_refresh:
        try:
            row = conn.execute(
                "SELECT mtime_ns, file_size, payload_json FROM recognizer_cache WHERE path_norm = ?;",
                (p_norm,),
            ).fetchone()
            if row and row[0] == mtime_ns and row[1] == sz:
                cached = json.loads(row[2])
                # Só usa cache se tiver o modo compatível (ou se shazam já rodou)
                if not audio_only or cached.get("audio_only") is True or cached.get("shazam_disponivel") is True:
                    cached["cached"] = True
                    conn.close()
                    return cached
        except Exception:
            pass

    candidatos: List[Dict[str, Any]] = []
    # 1. Shazam (100% por áudio, ignora nome do arquivo; ~0.5s)
    candidatos.extend(_recognize_shazam(p, start_sec=start_sec))
    # 2. AcoustID (fpcalc fingerprint): só roda como fallback se Shazam não encontrou nada!
    key_eff = acoustid_key.strip() or os.environ.get("ACOUSTID_API_KEY", "").strip()
    if not candidatos and key_eff:
        candidatos.extend(_recognize_acoustid(p, key_eff))
    # 3. Cruzamento textual Deezer + iTunes (somente se audio_only=False)
    if not audio_only and len(candidatos) < 3:
        candidatos.extend(_recognize_online_metadata(p))

    # Deduplica por (artista, titulo) mantendo maior confiança
    seen = {}
    for c in sorted(candidatos, key=lambda x: -int(x.get("confianca", 0))):
        k = (c["artista"].lower(), c["titulo"].lower())
        if k not in seen and c["artista"] and c["titulo"]:
            seen[k] = c

    res = {
        "sucesso": True,
        "arquivo": p.name,
        "caminho_abs": p_norm,
        "audio_only": audio_only,
        "shazam_disponivel": Shazam is not None,
        "fpcalc_disponivel": bool(get_fpcalc_bin()),
        "acoustid_configurado": bool(key_eff),
        "candidatos": list(seen.values())[:6],
    }

    if conn is not None:
        try:
            conn.execute("""
                INSERT OR REPLACE INTO recognizer_cache (path_norm, mtime_ns, file_size, payload_json, updated_at)
                VALUES (?, ?, ?, ?, ?);
            """, (p_norm, mtime_ns, sz, json.dumps(res, ensure_ascii=False), datetime.now().isoformat(timespec="seconds")))
            conn.commit()
            conn.close()
        except Exception:
            pass

    return res


def recognize_batch(paths: List[str], acoustid_key: str = "", audio_only: bool = True) -> Dict[str, Any]:
    """Reconhece um lote de faixas com concorrência limitada (2 workers) para evitar rate limit 429."""
    resultados: List[Dict[str, Any]] = []
    if not paths:
        return {"sucesso": True, "total": 0, "resultados": []}
    with ThreadPoolExecutor(max_workers=2) as pool:
        resultados = list(pool.map(
            lambda p: recognize_track(p, acoustid_key=acoustid_key, force_refresh=False, audio_only=audio_only),
            paths,
        ))
    return {
        "sucesso": True,
        "total": len(resultados),
        "resultados": resultados,
    }


def main():
    parser = argparse.ArgumentParser(description="Serato 5 Sync Manager Pro - Reconhecimento de Áudio")
    parser.add_argument("--recognize", type=str, default="", help="Caminho do arquivo de áudio")
    parser.add_argument("--recognize-batch-json", type=str, default="", help="JSON com lista de caminhos")
    parser.add_argument("--acoustid-key", type=str, default="", help="Chave API AcoustID opcional")
    parser.add_argument("--start-sec", type=float, default=-1.0, help="Posição inicial da amostra (s)")
    parser.add_argument("--force", action="store_true", help="Ignora cache")
    parser.add_argument("--allow-metadata-fallback", action="store_true", help="Permite busca textual em Deezer/iTunes se áudio não bater")
    args = parser.parse_args()

    audio_only = not args.allow_metadata_fallback

    if args.recognize_batch_json:
        paths = json.loads(Path(args.recognize_batch_json).read_text(encoding="utf-8"))
        res = recognize_batch(paths, acoustid_key=args.acoustid_key, audio_only=audio_only)
        print(json.dumps(res, ensure_ascii=False))
        sys.exit(0)

    if args.recognize:
        res = recognize_track(
            args.recognize,
            acoustid_key=args.acoustid_key,
            start_sec=args.start_sec,
            force_refresh=args.force,
            audio_only=audio_only,
        )
        print(json.dumps(res, ensure_ascii=False))
        sys.exit(0)

    parser.print_help()


if __name__ == "__main__":
    main()
