#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
================================================================================
SERATO 5 SYNC MANAGER PRO - TAG DOCTOR & BACKUP ENGINE (tag_doctor.py)
macOS Tahoe / Apple Silicon & Intel
================================================================================
Motor de alta fidelidade para análise, higienização de nomes e regravação de tags ID3,
preservando 100% dos marcadores Serato (GEOB Markers, Beatgrids, BPM e Key).
================================================================================
"""

import sys
import os

sys.dont_write_bytecode = True
import re
import html
import shutil
import datetime
import json
import sqlite3
import argparse
import unicodedata
from pathlib import Path

# Garante flushing imediato
if hasattr(sys.stdout, 'reconfigure'):
    sys.stdout.reconfigure(line_buffering=True)
if hasattr(sys.stderr, 'reconfigure'):
    sys.stderr.reconfigure(line_buffering=True)

# Vendor fallback: permite carregar dependências empacotadas sem exigir pip local
_THIS_DIR = str(Path(__file__).resolve().parent)
if _THIS_DIR not in sys.path:
    sys.path.insert(0, _THIS_DIR)

_VENDOR_DIR = Path(__file__).resolve().parent / "vendor"
if _VENDOR_DIR.is_dir() and str(_VENDOR_DIR) not in sys.path:
    sys.path.insert(0, str(_VENDOR_DIR))

try:
    from tag_index_db import (
        extract_tags_from_disk,
        get_cached_tracks_by_root,
        norm_path as index_norm_path,
        remove_paths as index_remove_paths,
        sync_rename_in_index,
        upsert_tracks_batch,
    )
except ImportError:
    extract_tags_from_disk = None
    get_cached_tracks_by_root = None
    index_norm_path = None
    index_remove_paths = None
    sync_rename_in_index = None
    upsert_tracks_batch = None

try:
    import mutagen
    from mutagen.easyid3 import EasyID3
    from mutagen.id3 import ID3, TIT2, TPE1, TALB, TCON, TBPM, TKEY
except ImportError:
    mutagen = None

DEFAULT_BACKUPS_DIR = Path.home() / "pasync" / "backups"
SERATO_INTERNAL_DB = Path.home() / "Library" / "Application Support" / "Serato" / "Library" / "master.sqlite"
AUDIO_EXTENSIONS = ('.mp3', '.flac', '.wav', '.aif', '.aiff', '.m4a', '.mp4', '.aac', '.ogg')

# Padrões rápidos e seguros de remoção de domínios, sites e sujeiras de download da web
NOISE_PATTERNS = [
    re.compile(r'\[\s*(?:www|http)[^\]]*\]?', re.IGNORECASE),
    # Domínios com ou sem protocolo, respeitando limites de palavras e glued names (ex: .NetWallace -> Wallace)
    re.compile(r'\b(?:https?://)?(?:www\.)[a-zA-Z0-9\-]+(?:\.[a-zA-Z0-9\-]+)*\.(?:com|net|org|website|site|top|ru|io|co|me|vip|cc|club|online|link|info|ws|biz|fm|dj|mp3s?)(?=[A-Z\s\-_]|$)', re.IGNORECASE),
    re.compile(r'\b(?:by\s+)?www\s*RadioFLy(?:\s*ws)?\b', re.IGNORECASE),
    re.compile(r'\bRadioFLy\s*ws\b', re.IGNORECASE),
    re.compile(r'\b(?:myfreemp3|123savemp3|spotidown|mp3clan|convert2mp3|y2mate|savefrom|360ytmp3)\.[a-z]{2,5}\b', re.IGNORECASE),
    re.compile(r'\bmy-free-mp3s?\.com\b', re.IGNORECASE),
    re.compile(r'\bwww[a-z0-9\-]+(?:com|net|br|org)[a-z0-9\-]*\b', re.IGNORECASE),
    re.compile(r'\bwww\s+[a-zA-Z0-9\-]+\s+(?:es|ru|com|net|org|top|biz)\b', re.IGNORECASE),
    re.compile(r'\b[a-zA-Z0-9\-]+\s+spb\s+ru\b', re.IGNORECASE),
    re.compile(r'tarapiwww\b', re.IGNORECASE),
    re.compile(r'(?:^|\s)www[\.\-_/]*(?:\s|$)', re.IGNORECASE),
    re.compile(r'\s+www\s*$', re.IGNORECASE),
    re.compile(r'\s+www\.\s*$', re.IGNORECASE),
    re.compile(r'\bwww\b[\.\-_/]*', re.IGNORECASE),
    re.compile(r'^\s*www\.\s*', re.IGNORECASE),
    # Tags de videoclipes / YouTube / Qualidade que NÃO são nomes nem álbuns
    re.compile(r'[\(\[]\s*(?:clipe|vídeo|video|áudio|audio|webclipe|lyric\s*video|music\s*video|official\s*(?:video|audio|music\s*video|lyric\s*video)?)\s*(?:oficial)?(?:\s*\(?[0-9]{3,4}p\)?|\s*\(?hd\)?|\s*\(?4k\)?)?\s*[\)\]]', re.IGNORECASE),
    re.compile(r'\b(?:clipe|vídeo|video|áudio|audio|webclipe)\s*oficial\b', re.IGNORECASE),
    re.compile(r'[\(\[]\s*(?:hd|hq|4k|1080p|720p)\s*[\)\]]', re.IGNORECASE),
    re.compile(r'\s*-\s*(?:clipe|vídeo|video|áudio|audio|webclipe)\s*oficial\b', re.IGNORECASE),
    re.compile(r'-[a-f0-9]{6,8}\b', re.IGNORECASE),
    re.compile(r'\[\s*Release\s*Date\s*[-–]\s*\d{4}\s*\]', re.IGNORECASE),
    re.compile(r'\[FDM\]', re.IGNORECASE),
    re.compile(r'\bKondZilla\b', re.IGNORECASE),
    re.compile(r'\b\d{2,3}\s*kbps\b', re.IGNORECASE),
    re.compile(r'\[dj\s*pool\]', re.IGNORECASE),
    re.compile(r'\(dj\s*pool\)', re.IGNORECASE),
    re.compile(r'\[exclusive\]', re.IGNORECASE),
    re.compile(r'\[megapack\]', re.IGNORECASE),
    re.compile(r'\[\d{3}\s*kbps\]', re.IGNORECASE),
    re.compile(r'\(\d{3}\s*kbps\)', re.IGNORECASE),
    re.compile(r'\(official\s*(?:audio|video|music\s*video|lyric\s*video)?\)', re.IGNORECASE),
    re.compile(r'\[official\s*(?:audio|video|music\s*video|lyric\s*video)?\]', re.IGNORECASE),
    re.compile(r'\s*-\s*cópia(?:\s*\d+)?\b', re.IGNORECASE),
    re.compile(r'\s*-\s*copy(?:\s*\d+)?\b', re.IGNORECASE),
    re.compile(r'\s*\(\d+\)\s*$'),
    re.compile(r'_\-_'),
    re.compile(r'-\s*-'),
]

INVALID_ARTISTS = {
    "rock nacional", "rock nacional 80s", "rock nacional anos 80", "mpb", "funk",
    "sertanejo", "pop rock", "black", "axe", "axé", "pagode", "samba", "samba rock", "samba rock seu jorge",
    "desconhecido", "unknown", "sem artista", "artista desconhecido", "various", "various artists",
    "va", "v.a.", "320kbps", "128kbps", "256kbps", "192kbps", "sbornik", "download", "musica", "música",
    "mc", "dj", "oi", "vários", "varios", "diversos", "flashback", "nacionais e remixes", "nacionais", "remixes",
    "e-music", "eletronica", "eletrônica", "reggae", "rap", "hip hop", "trap", "top brasil", "especificos sonorização",
    "especificos sonorizacao", "cópia", "copia", "copy", "track", "faixa", "audio"
}

GENRE_AND_CRATE_NAMES = {
    "pop rock", "funk", "black", "sertanejo", "flashback", "nacionais e remixes",
    "nacionais", "remixes", "axe", "axé", "pagode", "video oficial", "vídeo oficial",
    "clipe oficial", "audio oficial", "oficial", "oi", "e-music", "eletronica",
    "eletrônica", "top brasil", "especificos sonorização", "especificos sonorizacao",
    "reggae", "rap", "hip hop", "trap", "samba", "sambaduro", "sambarock", "rock nacional", "mpb"
}

PALCOMP3_UPLOADERS = {
    "brazilfunkoficial", "detonafunkbsb", "funkneurotico", "portaldofunk", "sistemasertanejo"
}

# Padrão de BPM/Key no final do nome: ex: " . 80 . Fm", " . 128 . Am", " . 96 . C#"
TRAILING_BPM_KEY = re.compile(r'\s*\.\s*\d{2,3}(?:\.\d+)?\s*\.\s*[A-G][b#]?(?:m|maj|min)?\s*$', re.IGNORECASE)
TRAILING_DOTS = re.compile(r'[\s\._]+$')
TRAILING_PUNCT = re.compile(r'(?<=\s)[\._]+$|\.{2,}$|[\s_]+$')
# Remove apenas numerações explícitas de faixa (ex: "01 - ", "11. ", "09) ", ou "01 " com zero à esquerda),
# preservando nomes de artistas com números como "50 Cent", "20 Century Fox", "21 Savage", "2 Chainz".
LEADING_TRACK_NUM = re.compile(r'^(?:\d{1,3}\s*[-–.)]\s*(?=[A-Za-zÀ-ÿ0-9])|0[1-9]\s+(?=[A-Za-zÀ-ÿ]))')

TAG_CACHE_DB = Path.home() / ".serato_tag_cache.sqlite"
SOUND_SEAL_DB = Path.home() / ".serato_sound_seals.sqlite"
_SEEDED_TITLES = set()


def get_sound_seals_map(filepaths: list) -> dict:
    """
    Retorna mapa de caminhos para metadados acústicos:
    filepath -> { 'audio_seal': seal, 'bpm': bpm, 'key': key, 'duration': dur, 'sound_copies_count': cnt, 'twin_sample_fn': fn }
    """
    if not SOUND_SEAL_DB.exists() or not filepaths:
        return {}

    try:
        conn = sqlite3.connect(str(SOUND_SEAL_DB))
        cur = conn.cursor()

        result = {}
        for i in range(0, len(filepaths), 500):
            batch = filepaths[i:i+500]
            placeholders = ','.join(['?'] * len(batch))
            cur.execute(f"""
                SELECT filepath, filename, audio_seal, bpm, key, duration 
                FROM sound_seals 
                WHERE filepath IN ({placeholders})
            """, batch)
            for row in cur.fetchall():
                fp, fn, seal, bpm, key, dur = row
                result[fp] = {
                    "filename": fn,
                    "audio_seal": seal,
                    "bpm": bpm,
                    "key": key,
                    "duration": dur
                }

        seals = [v["audio_seal"] for v in result.values() if v.get("audio_seal")]
        if seals:
            unique_seals = list(set(seals))
            counts_map = {}
            twins_sample_map = {}
            for i in range(0, len(unique_seals), 500):
                b_seals = unique_seals[i:i+500]
                ph = ','.join(['?'] * len(b_seals))
                cur.execute(f"""
                    SELECT audio_seal, count(*), min(filename), min(filepath)
                    FROM sound_seals
                    WHERE audio_seal IN ({ph})
                    GROUP BY audio_seal
                """, b_seals)
                for s, cnt, sample_fn, sample_fp in cur.fetchall():
                    counts_map[s] = cnt
                    twins_sample_map[s] = (sample_fn, sample_fp)

            for fp, data in result.items():
                s = data.get("audio_seal")
                if s and s in counts_map:
                    data["sound_copies_count"] = counts_map[s]
                    data["twin_sample_fn"] = twins_sample_map[s][0]
                    data["twin_sample_fp"] = twins_sample_map[s][1]

        conn.close()
        return result
    except Exception:
        return {}


def sync_sound_seal_rename(old_path: str, new_path: str):
    """Atualiza o banco de dados do Sound Seal após renomeio físico no HD."""
    if not SOUND_SEAL_DB.exists():
        return
    try:
        conn = sqlite3.connect(str(SOUND_SEAL_DB))
        conn.execute("""
            UPDATE sound_seals 
            SET filepath = ?, filename = ?, updated_at = CURRENT_TIMESTAMP 
            WHERE filepath = ?
        """, (str(new_path), Path(new_path).name, str(old_path)))
        conn.commit()
        conn.close()
    except Exception:
        pass


def check_sound_seal_collision(src_path: str, dest_path: str) -> bool:
    """Verifica se o arquivo de destino já existente tem a mesma assinatura acústica SHA-256."""
    if not SOUND_SEAL_DB.exists():
        return False
    try:
        conn = sqlite3.connect(str(SOUND_SEAL_DB))
        cur = conn.cursor()
        cur.execute("SELECT filepath, audio_seal FROM sound_seals WHERE filepath IN (?, ?)", (str(src_path), str(dest_path)))
        rows = dict(cur.fetchall())
        conn.close()
        seal1 = rows.get(str(src_path))
        seal2 = rows.get(str(dest_path))
        return bool(seal1 and seal2 and seal1 == seal2)
    except Exception:
        return False


def lookup_sound_seal_twin(filepath_str: str):
    """
    Busca se há gêmeo acústico (mesmo áudio SHA-256) na biblioteca que já tenha Artista e Título de alta qualidade.
    Retorna (artista, titulo, nome_origem) ou (None, None, None).
    """
    if not SOUND_SEAL_DB.exists():
        return None, None, None

    try:
        conn = sqlite3.connect(str(SOUND_SEAL_DB))
        cur = conn.cursor()
        cur.execute("SELECT audio_seal FROM sound_seals WHERE filepath = ?", (str(filepath_str),))
        row = cur.fetchone()
        if not row or not row[0]:
            conn.close()
            return None, None, None

        seal = row[0]
        cur.execute("""
            SELECT filepath, filename 
            FROM sound_seals 
            WHERE audio_seal = ? AND filepath != ?
            LIMIT 5
        """, (seal, str(filepath_str)))
        twins = cur.fetchall()
        conn.close()

        for twin_fp, twin_fn in twins:
            p = Path(twin_fp)
            if not p.exists():
                continue

            # 1. Tenta ler tags ID3 do gêmeo
            if mutagen:
                try:
                    audio = mutagen.File(str(p))
                    if audio:
                        t_art = ""
                        t_tit = ""
                        if 'TPE1' in audio: t_art = str(audio['TPE1']).strip()
                        elif 'artist' in audio: t_art = str(audio['artist'][0]).strip()
                        if 'TIT2' in audio: t_tit = str(audio['TIT2']).strip()
                        elif 'title' in audio: t_tit = str(audio['title'][0]).strip()

                        if t_art and t_tit and t_art.lower() not in INVALID_ARTISTS and len(t_art) >= 2:
                            return t_art, t_tit, twin_fn
                except Exception:
                    pass

            # 2. Tenta inferir pelo nome do arquivo do gêmeo se for no padrão Artista - Título
            stem = p.stem
            clean_res = clean_track_name(stem)
            if clean_res.get("artist") and clean_res.get("title"):
                return clean_res["artist"], clean_res["title"], twin_fn

        return None, None, None
    except Exception:
        return None, None, None


def init_tag_cache():
    """Inicializa banco SQLite de cache de correspondência de metadados."""
    try:
        conn = sqlite3.connect(str(TAG_CACHE_DB))
        conn.execute('''
            CREATE TABLE IF NOT EXISTS metadata_cache (
                title_norm TEXT PRIMARY KEY,
                artist TEXT,
                title TEXT,
                score INT,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );
        ''')
        conn.commit()
        conn.close()
    except Exception:
        pass


def normalize_title_for_lookup(t: str) -> str:
    """Normaliza título removendo acentos, parênteses e pontuação para busca fonética e correspondência uniforme."""
    t = unicodedata.normalize('NFKD', t or '').encode('ASCII', 'ignore').decode('utf-8')
    t = re.sub(r'[\(\[\{].*?[\)\]\}]', '', t)
    t = re.sub(r'[^\w\s]', '', t)
    return re.sub(r'\s+', ' ', t).strip().lower()


def get_cached_artist(title: str) -> str:
    """Busca artista em cache local instantâneo (SQLite) com validação de segurança."""
    norm = normalize_title_for_lookup(title)
    if not norm or norm in GENRE_AND_CRATE_NAMES or len(norm) <= 2:
        return ""
    try:
        conn = sqlite3.connect(str(TAG_CACHE_DB))
        cur = conn.cursor()
        cur.execute("SELECT artist FROM metadata_cache WHERE title_norm = ?;", (norm,))
        row = cur.fetchone()
        conn.close()
        if row and row[0]:
            cand = row[0].strip()
            if cand.lower() not in INVALID_ARTISTS and len(cand) > 2:
                return cand
    except Exception:
        pass
    return ""


def seed_tag_cache(title: str, artist: str):
    """Alimenta o cache com títulos e artistas conhecidos da biblioteca com validação rigorosa."""
    norm = normalize_title_for_lookup(title)
    if not norm or not artist or norm in _SEEDED_TITLES:
        return
    # Rejeita títulos que sejam nomes de crate, gênero ou termos genéricos
    if norm in GENRE_AND_CRATE_NAMES or len(norm) <= 2:
        return
    art_clean = artist.strip()
    art_lower = art_clean.lower()
    # Rejeita números puros (ex: "01", "06"), bitrates, gêneros, "MC", "DJ", "Oi" e "Desconhecido"
    if re.match(r'^\d+$', art_lower) or art_lower in INVALID_ARTISTS or art_lower in PALCOMP3_UPLOADERS:
        return
    if len(art_clean) <= 2:
        return
    if re.search(r'\b(?:kbps|www|http|\.com|\.net|\.org)\b', art_lower):
        return
    if norm == normalize_title_for_lookup(art_clean):
        return

    _SEEDED_TITLES.add(norm)
    try:
        conn = sqlite3.connect(str(TAG_CACHE_DB))
        conn.execute("INSERT OR REPLACE INTO metadata_cache (title_norm, artist, title, score) VALUES (?, ?, ?, 100);",
                     (norm, art_clean, title.strip()))
        conn.commit()
        conn.close()
    except Exception:
        pass


def lookup_musicbrainz_artist(title: str, crate: str = "") -> str:
    """Consulta MusicBrainz na nuvem com fallback no cache local."""
    art, _ = lookup_musicbrainz_track(title, crate=crate)
    return art


def lookup_musicbrainz_track(title: str, artist: str = "", crate: str = ""):
    """Consulta MusicBrainz na nuvem com fallback no cache local, retornando (artista, título)."""
    norm_t = normalize_title_for_lookup(title)
    if norm_t in GENRE_AND_CRATE_NAMES:
        norm_t = ""
        title = ""

    if not norm_t and not artist:
        return "", ""

    if norm_t:
        cached_art = get_cached_artist(title)
        if cached_art and cached_art.lower() not in INVALID_ARTISTS and len(cached_art) > 2:
            return cached_art, title

    # Consulta endpoint público do MusicBrainz
    try:
        import urllib.request
        import urllib.parse
        if title and artist:
            q = f'artist:"{artist}" AND recording:"{title}"'
        elif title:
            q = f'recording:"{title}"'
        else:
            q = f'artist:"{artist}"'

        url = f'https://musicbrainz.org/ws/2/recording/?query={urllib.parse.quote(q)}&fmt=json&limit=3'
        req = urllib.request.Request(url, headers={'User-Agent': 'Serato5SyncPro/5.0 (contact@serato5sync.pro)'})
        with urllib.request.urlopen(req, timeout=3.5) as res:
            data = json.loads(res.read().decode())
            recs = data.get('recordings', [])
            if recs:
                best = recs[0]
                art = best.get('artist-credit', [{}])[0].get('name', '')
                tit = best.get('title', '')
                score = int(best.get('score', 0))
                if (art or tit) and score >= 70:
                    art_str = art.strip()
                    tit_str = tit.strip() or title
                    if art_str.lower() in INVALID_ARTISTS or len(art_str) <= 2:
                        return "", tit_str
                    if norm_t and art_str and norm_t not in GENRE_AND_CRATE_NAMES:
                        conn = sqlite3.connect(str(TAG_CACHE_DB))
                        conn.execute("INSERT OR REPLACE INTO metadata_cache (title_norm, artist, title, score) VALUES (?, ?, ?, ?);",
                                     (norm_t, art_str, tit_str, score))
                        conn.commit()
                        conn.close()
                    return art_str, tit_str
    except Exception:
        pass
    return "", ""


def enrich_missing_artists(items: list, stream_progress: bool = True):
    """Identifica artistas e títulos para itens usando MusicBrainz e Cache com streaming de progresso."""
    init_tag_cache()
    total = len(items)
    if stream_progress:
        print(json.dumps({"tipo": "inicio", "total": total}, ensure_ascii=False), flush=True)

    enriched_count = 0
    updated_items = []

    for idx, item in enumerate(items, 1):
        art = (item.get("artista_sugerido") or item.get("artista_atual") or "").strip()
        tit = (item.get("titulo_sugerido") or item.get("titulo_atual") or "").strip()
        crate = item.get("crate_raiz") or ""

        # Descarta valores inválidos como "Desconhecido", "06", "MC", "DJ", "Oi", gêneros ou uploaders
        if art.lower() in INVALID_ARTISTS or art.lower() in PALCOMP3_UPLOADERS or re.match(r'^\d+$', art):
            art = ""

        # Verifica se é genérico (Track 01, Faixa 1, etc.)
        is_generic_title = bool(re.match(r'^(?:track|faixa|audio|pista|musica|música)\s*\d+$', tit, re.IGNORECASE))

        # 1. Tenta primeiro correspondência acústica com 100% de precisão criptográfica (Sound Seal)
        found_art = ""
        found_tit = ""
        caminho_arquivo = item.get("caminho") or item.get("arquivo_atual")
        if caminho_arquivo and not art:
            twin_art, twin_tit, twin_fn = lookup_sound_seal_twin(caminho_arquivo)
            if twin_art and twin_tit:
                found_art = twin_art
                found_tit = twin_tit
                item["sha_verified"] = True
                item["sha_origem"] = f"Gêmeo Acústico: {twin_fn}"

        # 2. Se não tem artista, ou não tem título, ou título é genérico
        if not found_art and (not art or not tit or is_generic_title):
            found_art, found_tit = lookup_musicbrainz_track(tit if not is_generic_title else "", art, crate)

            # Se não encontrou pelo título, tenta pelo stem do arquivo caso tenha hífens
            if not found_art and not found_tit and item.get("arquivo_atual"):
                stem = Path(item["arquivo_atual"]).stem
                parts = [p.strip() for p in stem.split(' - ') if p.strip()]
                # Remove o nome da Crate do final de parts para NUNCA passar a Crate como título!
                crate_norm = crate.lower().replace('_', ' ').strip()
                while len(parts) >= 2:
                    last_norm = parts[-1].lower().replace('_', ' ').strip()
                    if last_norm == crate_norm or last_norm in GENRE_AND_CRATE_NAMES:
                        parts.pop()
                    else:
                        break

                if len(parts) >= 2:
                    # parts[0] é Artista, parts[1] é Título
                    found_art, found_tit = lookup_musicbrainz_track(title=parts[1], artist=parts[0], crate=crate)
                    if not found_art and not found_tit:
                        found_art, found_tit = lookup_musicbrainz_track(title=parts[1], artist="", crate=crate)
                elif len(parts) == 1:
                    found_art, found_tit = lookup_musicbrainz_track(title=parts[0], artist="", crate=crate)

            changed = False
            if found_art and found_art.lower() not in INVALID_ARTISTS and len(found_art) > 2 and found_art != art:
                item["artista_sugerido"] = found_art
                art = found_art
                changed = True
            if found_tit and (not tit or is_generic_title):
                item["titulo_sugerido"] = found_tit
                tit = found_tit
                changed = True

            if changed:
                ext = Path(item["caminho"]).suffix if item.get("caminho") else ".mp3"
                clean_res = clean_track_name(
                    Path(item.get("caminho", "")).stem or f"{art} - {tit}",
                    rel_folder=item.get("crate_completa") or item.get("crate_raiz", ""),
                    existing_artist=art,
                    existing_title=tit
                )
                item["arquivo_sugerido"] = f"{clean_res['fmt_completo']}{ext}"
                item["nome_dj"] = f"{clean_res['fmt_dj']}{ext}"
                item["nome_crate"] = f"{clean_res['fmt_crate']}{ext}"
                item["nome_completo"] = f"{clean_res['fmt_completo']}{ext}"
                item["precisa_limpeza"] = True
                enriched_count += 1

        updated_items.append(item)

        track_display = item.get("arquivo_atual") or (Path(item.get("caminho", "")).name if item.get("caminho") else "")
        if stream_progress and (idx % 2 == 0 or idx == total or total <= 30):
            pct = round((idx / max(1, total)) * 100, 1)
            print(json.dumps({
                "tipo": "progresso",
                "processados": idx,
                "total": total,
                "percentual": pct,
                "enriquecidos": enriched_count,
                "faixa_atual": track_display
            }, ensure_ascii=False), flush=True)

    res = {
        "sucesso": True,
        "enriquecidos": enriched_count,
        "total_enriquecidos": enriched_count,
        "total": total,
        "items": updated_items
    }
    if stream_progress:
        print(json.dumps({"tipo": "fim", **res}, ensure_ascii=False), flush=True)
    return res



def get_master_database_path() -> Path:
    """Localiza confiavelmente o arquivo master.sqlite do Serato (priorizando ambiente paralelo configurado)."""
    candidates = []
    env_app_sup = os.environ.get("SERATO_APP_SUPPORT_DIR", "").strip()
    if env_app_sup:
        ep = Path(os.path.expanduser(env_app_sup))
        candidates.extend([
            ep / "Library" / "master.sqlite",
            ep / "master.sqlite",
        ])
    candidates.extend([
        SERATO_INTERNAL_DB,
        Path.home() / "Library" / "Application Support" / "Serato" / "Library" / "master.sqlite",
        Path.home() / "Library" / "Application Support" / "Serato" / "master.sqlite"
    ])
    for c in candidates:
        try:
            if c.exists():
                return c
        except Exception:
            pass
    return SERATO_INTERNAL_DB


def backup_master_database():
    """Realiza snapshot seguro de master.sqlite com carimbo de data/hora."""
    target_db = get_master_database_path()
    if not target_db.exists():
        return {
            "sucesso": False,
            "erro": f"Banco central do Serato não encontrado em: {target_db}"
        }

    DEFAULT_BACKUPS_DIR.mkdir(parents=True, exist_ok=True)
    ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    backup_file = DEFAULT_BACKUPS_DIR / f"master_backup_{ts}.sqlite"

    try:
        shutil.copy2(target_db, backup_file)
        size_mb = backup_file.stat().st_size / (1024 * 1024)
        return {
            "sucesso": True,
            "arquivo": str(backup_file),
            "tamanho_mb": round(size_mb, 2),
            "timestamp": ts,
            "mensagem": f"Backup do master.sqlite gerado com sucesso ({round(size_mb, 2)} MB)"
        }
    except Exception as e:
        return {
            "sucesso": False,
            "erro": f"Falha ao gerar backup: {e}"
        }


def list_master_backups():
    """Lista todos os backups existentes do master.sqlite."""
    if not DEFAULT_BACKUPS_DIR.exists():
        return []

    backups = []
    for f in sorted(DEFAULT_BACKUPS_DIR.glob("master_backup_*.sqlite"), reverse=True):
        size_mb = f.stat().st_size / (1024 * 1024)
        mtime = datetime.datetime.fromtimestamp(f.stat().st_mtime).strftime("%d/%m/%Y %H:%M:%S")
        backups.append({
            "nome": f.name,
            "caminho": str(f),
            "tamanho_mb": round(size_mb, 2),
            "data": mtime
        })
    return backups


def restore_master_database(backup_path_str: str):
    """Restaura com segurança uma versão anterior de master.sqlite."""
    backup_file = Path(backup_path_str)
    if not backup_file.exists():
        return {"sucesso": False, "erro": "Arquivo de backup não encontrado."}

    target_db = get_master_database_path()
    try:
        # Gera salvaguarda do atual antes de substituir
        if target_db.exists():
            salvaguarda = DEFAULT_BACKUPS_DIR / f"master_pre_restore_{datetime.datetime.now().strftime('%Y%m%d_%H%M%S')}.sqlite"
            shutil.copy2(target_db, salvaguarda)

        shutil.copy2(backup_file, target_db)
        return {"sucesso": True, "mensagem": f"Banco restaurado com sucesso a partir de {backup_file.name}"}
    except Exception as e:
        return {"sucesso": False, "erro": f"Erro ao restaurar: {e}"}


def discover_known_crates(base_path: Path) -> set:
    """Descobre os nomes normalizados de todas as crates raiz da biblioteca para limpeza de movimentações internas."""
    known = set()
    try:
        if base_path and base_path.exists():
            for entry in base_path.iterdir():
                if entry.is_dir() and not entry.name.startswith('.') and not entry.name.startswith('_'):
                    norm = unicodedata.normalize('NFC', entry.name).lower().replace('_', ' ').strip()
                    if norm:
                        known.add(norm)
                        known.add(norm.replace(' ', ''))
            subcrates_dir = base_path / "_Serato_" / "Subcrates"
            if subcrates_dir.exists():
                for cf in subcrates_dir.glob("*.crate"):
                    root_name = cf.stem.split("%%")[0]
                    norm = unicodedata.normalize('NFC', root_name).lower().replace('_', ' ').strip()
                    if norm:
                        known.add(norm)
                        known.add(norm.replace(' ', ''))
    except Exception:
        pass
    return known


def clean_track_name(filename_no_ext: str, rel_folder: str = "", existing_artist: str = "", existing_title: str = "", existing_album: str = "", known_crates: set = None):
    """
    Higieniza nomes de faixas e títulos preservando 100% de versões/remixes/feats,
    e detecta Crate Raiz (ex: Axé, Funk, Sertanejo, Pop Rock) e Álbum.
    Remove propagandas de sites da web (myfreemp3, pool, etc.), aspas soltas,
    deduplica repetições infinitas de crates/álbuns no nome, deduplica artistas
    no título e garante consistência e idempotência total (f(f(x)) == f(x)).
    """
    # 0. Normalização Unicode NFC e decodificação de entidades HTML (&amp; etc.)
    text = html.unescape(unicodedata.normalize('NFC', filename_no_ext))
    if text.count('+') > 2:
        text = text.replace('+', ' ')

    # 1. Identificação da Crate Raiz e Hierarquia (com normalização NFC e sem underscore)
    folder_parts = [p for p in rel_folder.replace(' -> ', '/').replace('\\', '/').split('/') if p]
    crate_raiz_raw = folder_parts[0] if folder_parts else ""
    crate_raiz = unicodedata.normalize('NFC', crate_raiz_raw.replace('_', ' ').strip())
    crate_completa = " -> ".join(folder_parts) if folder_parts else ""

    # Normaliza underscores e hífens duplos antes da remoção de URLs
    text = text.replace('_', ' ')
    text = re.sub(r'\s*-\s*-\s*', ' - ', text)

    # 2. Remove URLs e sujeiras de download da web
    for pattern in NOISE_PATTERNS:
        text = pattern.sub(' ', text)

    # Normaliza apenas travessões (–, —) e hífens delimitadores que possuem ao menos um espaço
    # PRESERVANDO palavras compostas e nomes artísticos com hífen intra-palavra (ex: Blink-182, Homem-Aranha, T-Pain, G-Eazy)
    text = re.sub(r'[\u2013\u2014]', '-', text)
    text = re.sub(r'(?:\s+-\s*|\s*-\s+|\s*--+\s*)', ' - ', text)
    text = re.sub(r'\s*-\s*-\s*', ' - ', text)
    # Converte hífen após prefixos de artistas (MC-, DJ-, Dr-, Mr-) para espaço
    text = re.sub(r'\b(mc|dj|dr|mr|mrs)\-([A-Za-z0-9])', r'\1 \2', text, flags=re.IGNORECASE)
    text = re.sub(r'\s+', ' ', text).strip()

    # 3. Extrai e remove cauda/marcadores de BPM e Key (ex: " . 80 . Fm", " . 130 . Dm", " . 128")
    detected_bpm = ""
    detected_key = ""
    bpm_key_match = TRAILING_BPM_KEY.search(text)
    if bpm_key_match:
        part = bpm_key_match.group(0).strip(" .")
        subparts = [p.strip() for p in part.split('.') if p.strip()]
        if len(subparts) >= 2:
            detected_bpm = subparts[0]
            detected_key = subparts[1]
        elif len(subparts) == 1:
            detected_bpm = subparts[0]
        text = TRAILING_BPM_KEY.sub('', text)

    # Remove BPMs isolados residuais tipo " . 130 " ou " - 128 bpm"
    bpm_isolated = re.search(r'\s*\.\s*(\d{2,3}(?:\.\d+)?)\s*(?:\.|$)', text)
    if bpm_isolated and not detected_bpm:
        detected_bpm = bpm_isolated.group(1)
        text = re.sub(r'\s*\.\s*\d{2,3}(?:\.\d+)?\s*(?:\.|$)', ' ', text)

    # 4. Remove numeração de faixa inicial se houver (ex: "01 - ", "11. ", "09 ", "09) ")
    # Protege artistas que começam com número caso a tag ID3 existente confirme o prefixo numérico.
    m_lead = LEADING_TRACK_NUM.match(text)
    if m_lead:
        lead_digits = re.match(r'^\d+', m_lead.group(0)).group(0)
        ex_art_clean = (existing_artist or "").strip()
        if not (ex_art_clean and re.match(rf'^{re.escape(lead_digits)}\b', ex_art_clean)):
            text = text[m_lead.end():]

    # 5. Remove duplicação de parênteses/colchetes: ex (Single Version) (Single Version)
    text = re.sub(r'(\([^\)]+\))\s*\1', r'\1', text, flags=re.IGNORECASE)
    text = re.sub(r'(\[[^\]]+\])\s*\1', r'\1', text, flags=re.IGNORECASE)

    # 6. Normaliza aspas soltas e espaços múltiplos
    text = re.sub(r'(?<=\s)\"\s*(.*?)\s*\"(?=\s|$)', r'\1', text)
    text = text.replace('\"', '')
    text = re.sub(r'\s*-\s*-\s*', ' - ', text)
    text = re.sub(r'\s+', ' ', text).strip()

    # 7. Separação Inteligente: split por " - "
    raw_parts = [unicodedata.normalize('NFC', p.strip()) for p in text.split(" - ") if p.strip()]

    # 8. Remove todas as ocorrências de Crate Raiz embutidas no nome do arquivo (com suporte a Unicode NFC)
    non_crate_parts = []
    crate_norm_lower = crate_raiz.lower().replace('_', ' ')
    for p in raw_parts:
        p_norm = unicodedata.normalize('NFC', p).lower().replace('_', ' ')
        if crate_norm_lower and (p_norm == crate_norm_lower or p_norm == crate_norm_lower.replace(' ', '')):
            continue
        non_crate_parts.append(p)

    # 8b. Remove crate antiga no final do nome (após o último hífen) caso a faixa tenha sido movimentada internamente
    if known_crates:
        while len(non_crate_parts) >= 3:
            last_norm = unicodedata.normalize('NFC', non_crate_parts[-1]).lower().replace('_', ' ').strip()
            if last_norm in known_crates or last_norm.replace(' ', '') in known_crates:
                non_crate_parts.pop()
            else:
                break

    # 9. Deduplica partes repetidas consecutivas ou cíclicas mantendo a ordem original
    unique_parts = []
    for p in non_crate_parts:
        p_clean = TRAILING_PUNCT.sub('', p).strip(" -–:").strip()
        if not p_clean:
            continue
        p_norm = unicodedata.normalize('NFC', p_clean).lower()
        if p_norm not in [unicodedata.normalize('NFC', u).lower() for u in unique_parts]:
            unique_parts.append(p_clean)

    # Deduplica artista repetido entre Parte 0 e Parte 1 (ex: "Rich Gang feat..." e "Rich Gang ft...")
    if len(unique_parts) >= 2:
        def norm_art_comp(a):
            a = unicodedata.normalize('NFKD', a or '').encode('ASCII', 'ignore').decode('utf-8').lower()
            a = re.sub(r'\s+(?:feat\.?|ft\.?)\s+', ' feat ', a)
            a = re.sub(r'[^\w\s]', '', a)
            return re.sub(r'\s+', ' ', a).strip()
        if norm_art_comp(unique_parts[0]) == norm_art_comp(unique_parts[1]):
            unique_parts.pop(1)

    # Detecção de Compilação Russa / Coletânea / Uploaders de sites
    if unique_parts and (unique_parts[0].lower() in ['sbornik', 'various', 'various artists', 'v.a.', 'va'] or unique_parts[0].lower() in PALCOMP3_UPLOADERS):
        unique_parts = unique_parts[1:]

    # Kebab-case / slugified download title handling (ex: thiago-brava-amiga-parceira-part-mc...)
    if len(unique_parts) == 1 and unique_parts[0].count('-') >= 3 and ' - ' not in unique_parts[0]:
        slug_text = re.sub(r'^-+', '', unique_parts[0]).replace('-', ' ').strip()
        unique_parts = [slug_text]

    # Separação de Artista-Título colados sem espaço (ex: Jamiroquai-Cosmic Girl, RÜFÜS-Brighter)
    if len(unique_parts) == 1:
        m_hyphen = re.match(r'^([A-Za-z0-9\s&]+?)-([A-Z0-9].+)$', unique_parts[0])
        if m_hyphen:
            p_art_cand = m_hyphen.group(1).strip()
            p_tit_cand = m_hyphen.group(2).strip()
            if p_art_cand.lower() in ('mc', 'dj', 'dr', 'lil', 'sr', 'mr', 'mrs'):
                unique_parts = [f"{p_art_cand} {p_tit_cand}"]
            elif p_art_cand.lower() not in INVALID_ARTISTS and len(p_art_cand) >= 2:
                unique_parts = [p_art_cand, p_tit_cand]

    # Correção de prefixo MC ou DJ separado erroneamente pelo traço (ex: "Mc - Kevinho" -> "MC Kevinho")
    if len(unique_parts) >= 2 and unique_parts[0].lower() in ('mc', 'dj', 'mr', 'mister', 'dr'):
        pfx = "MC" if unique_parts[0].lower() == 'mc' else "DJ" if unique_parts[0].lower() == 'dj' else unique_parts[0].title()
        unique_parts[0] = f"{pfx} {unique_parts[1]}"
        unique_parts.pop(1)

    # Correção de bandas compostas separadas erroneamente pelo traço
    if len(unique_parts) >= 2 and unique_parts[0].lower() == 'a' and unique_parts[1].lower() in ('ha', 'h-a'):
        unique_parts[0] = 'A-ha'
        unique_parts.pop(1)
    elif len(unique_parts) >= 2 and unique_parts[0].lower() == 'g' and unique_parts[1].lower().startswith('eazy'):
        unique_parts[0] = 'G-Eazy'
        unique_parts[1] = re.sub(r'^eazy\s*[-–:]*\s*', '', unique_parts[1], flags=re.IGNORECASE).strip()
    elif len(unique_parts) >= 2 and unique_parts[0].lower() == 'blink' and ('182' in unique_parts[1].lower()):
        unique_parts[0] = 'Blink-182'
        unique_parts[1] = re.sub(r'^182\s*[-–:]*\s*', '', unique_parts[1], flags=re.IGNORECASE).strip()
    elif len(unique_parts) >= 2 and unique_parts[0].lower() == 't' and unique_parts[1].lower().startswith('pain'):
        unique_parts[0] = 'T-Pain'
        unique_parts[1] = re.sub(r'^pain\s*[-–:]*\s*', '', unique_parts[1], flags=re.IGNORECASE).strip()
        if not unique_parts[1]: unique_parts.pop(1)
    elif len(unique_parts) >= 2 and unique_parts[0].lower() == 'ne' and unique_parts[1].lower().startswith('yo'):
        unique_parts[0] = 'Ne-Yo'
        unique_parts[1] = re.sub(r'^yo\s*[-–:]*\s*', '', unique_parts[1], flags=re.IGNORECASE).strip()
        if not unique_parts[1]: unique_parts.pop(1)

    # 10. Sanitiza tags existentes passadas via Mutagen
    clean_ex_art = html.unescape(unicodedata.normalize('NFC', existing_artist)).replace('_', ' ').strip() if existing_artist else ""
    clean_ex_tit = html.unescape(unicodedata.normalize('NFC', existing_title)).replace('_', ' ').strip() if existing_title else ""
    clean_ex_alb = html.unescape(unicodedata.normalize('NFC', existing_album)).replace('_', ' ').strip() if existing_album else ""

    for pattern in NOISE_PATTERNS:
        if clean_ex_art: clean_ex_art = pattern.sub('', clean_ex_art)
        if clean_ex_tit: clean_ex_tit = pattern.sub('', clean_ex_tit)
        if clean_ex_alb: clean_ex_alb = pattern.sub('', clean_ex_alb)

    if clean_ex_art:
        clean_ex_art = TRAILING_PUNCT.sub('', clean_ex_art).strip(' -–:').strip()
        if re.match(r'^\d+$', clean_ex_art) or clean_ex_art.lower() in INVALID_ARTISTS or clean_ex_art.lower() in PALCOMP3_UPLOADERS or clean_ex_art.lower() in ('mc', 'dj'):
            clean_ex_art = ""

    if clean_ex_tit:
        clean_ex_tit = TRAILING_BPM_KEY.sub('', clean_ex_tit)
        clean_ex_tit = re.sub(r'^\d{1,3}\s*[-–.]\s*', '', clean_ex_tit)
        clean_ex_tit = TRAILING_PUNCT.sub('', clean_ex_tit).strip(' -–:').strip()
        if crate_raiz and clean_ex_tit.lower().endswith(f" - {crate_raiz.lower()}"):
            clean_ex_tit = clean_ex_tit[:-(len(crate_raiz) + 3)].strip()

    if clean_ex_alb:
        clean_ex_alb = TRAILING_PUNCT.sub('', clean_ex_alb).strip(' -–:').strip()
        if clean_ex_alb.lower() == crate_raiz.lower():
            clean_ex_alb = ""
        elif re.search(r'\b(?:clipe|vídeo|video|áudio|audio|webclipe|lyric|oficial|official|hd|4k|1080p|720p|cópia|copia|copy|download|mp3|faixa|track)\b', clean_ex_alb.lower()):
            clean_ex_alb = ""

    if clean_ex_tit and (clean_ex_tit.lower() == filename_no_ext.lower() or clean_ex_tit.lower() == text.lower()):
        clean_ex_tit = ""

    # Se o nome do arquivo já carregava o álbum no final (de uma renomeação 'full' anterior), remove do título
    if len(unique_parts) >= 3 and clean_ex_alb:
        last_u_norm = unicodedata.normalize('NFC', unique_parts[-1]).lower().strip()
        alb_u_norm = unicodedata.normalize('NFC', clean_ex_alb).lower().strip()
        if last_u_norm == alb_u_norm:
            unique_parts.pop()

    # Determina partes base a partir de unique_parts
    if len(unique_parts) >= 3:
        p_art = unique_parts[0]
        # Se for um medley / pot-pourri de 3 ou mais faixas, preserva todas as faixas subsequentes no título
        p_tit = " - ".join(unique_parts[1:])
        p_alb = clean_ex_alb
    elif len(unique_parts) == 2:
        p_art = unique_parts[0]
        p_tit = unique_parts[1]
        p_alb = clean_ex_alb
    elif len(unique_parts) == 1:
        if clean_ex_art and clean_ex_art.lower() != unique_parts[0].lower():
            p_art = clean_ex_art
            p_tit = unique_parts[0]
        elif clean_ex_tit and clean_ex_tit.lower() != unique_parts[0].lower():
            # O nome do arquivo é o artista, e a tag ID3 contém o título real da música
            p_art = unique_parts[0]
            p_tit = clean_ex_tit
        elif clean_ex_alb and clean_ex_alb.lower() != unique_parts[0].lower():
            # O nome do arquivo é o artista, e a tag de álbum contém o título da música (ex: A-ha)
            p_art = unique_parts[0]
            p_tit = clean_ex_alb
            clean_ex_alb = ""
        else:
            p_art = ""
            p_tit = unique_parts[0]
        p_alb = clean_ex_alb
    else:
        p_art, p_tit, p_alb = "", "", ""

    # Se a tag do título tinha o álbum duplicado no final, remove
    if p_alb and clean_ex_tit.lower().endswith(f" - {p_alb.lower()}"):
        clean_ex_tit = clean_ex_tit[:-(len(p_alb) + 3)].strip()
    if clean_ex_alb and clean_ex_tit.lower().endswith(f" - {clean_ex_alb.lower()}"):
        clean_ex_tit = clean_ex_tit[:-(len(clean_ex_alb) + 3)].strip()

    artist = p_art or clean_ex_art
    title = p_tit or clean_ex_tit
    album = p_alb or clean_ex_alb

    # Se album for termo de vídeo, qualidade ou clipe, descarta para nunca sujar o nome completo
    if album:
        alb_lower = album.lower().strip()
        if re.search(r'\b(?:clipe|vídeo|video|áudio|audio|webclipe|lyric|oficial|official|hd|4k|1080p|720p|cópia|copia|copy|download|mp3|faixa|track)\b', alb_lower):
            album = ""
        elif re.search(r'\b(?:remix|mix|edit|bootleg|dub|extended|radio|version|versão|vip|rework)\b', alb_lower):
            if alb_lower not in title.lower():
                title = f"{title} ({album})"
            album = ""

    if artist and (artist.lower() in INVALID_ARTISTS or artist.lower() in ('mc', 'dj') or re.match(r'^\d+$', artist)):
        artist = ""

    # Se a tag de título tem versão rica que o nome do arquivo perdeu, recupera
    if clean_ex_tit and re.search(r'[\(\[].*(?:remix|mix|feat|ft\.|ao vivo|live|acustic|acústic|vers|edit|bootleg|dub)[\)\]]', clean_ex_tit, re.IGNORECASE):
        if not re.search(r'[\(\[].*(?:remix|mix|feat|ft\.|ao vivo|live|acustic|acústic|vers|edit|bootleg|dub)[\)\]]', title, re.IGNORECASE):
            title = clean_ex_tit

    # Detecção e remoção avançada de Artista Duplicado no Título!
    if artist and title:
        art_clean = re.escape(artist.strip())
        title_stripped = re.sub(r'^' + art_clean + r'\s*[-–:]*\s*', '', title, flags=re.IGNORECASE).strip()
        if title_stripped:
            title = title_stripped
        if len(artist) > 4:
            title_glued = re.sub(r'^' + art_clean + r'(?=[A-Z0-9])', '', title, flags=re.IGNORECASE).strip()
            if title_glued and title_glued != title:
                title = title_glued

        # Artista com feat/ft que difere na escrita (ex: "feat." vs "ft." ou colado)
        tokens = re.split(r'\s+(?:feat\.?|ft\.?)\s+', artist, flags=re.IGNORECASE)
        if len(tokens) == 2:
            art1, art2 = re.escape(tokens[0].strip()), re.escape(tokens[1].strip())
            t_feat = re.sub(rf'^{art1}\s+(?:feat\.?|ft\.?)\s+{art2}\s*[-–:]*\s*', '', title, flags=re.IGNORECASE).strip()
            if t_feat and t_feat != title:
                title = t_feat
            t_glued = re.sub(rf'^{art1}\s+(?:feat\.?|ft\.?)\s+{art2}(?=[A-Z0-9])', '', title, flags=re.IGNORECASE).strip()
            if t_glued and t_glued != title:
                title = t_glued

        # Artista principal antes de vírgula ou feat
        main_art = re.split(r'\s+(?:feat\.?|ft\.?|vs\.?|x|&|,)\s+', artist, flags=re.IGNORECASE)[0].strip()
        if len(main_art) >= 3:
            main_esc = re.escape(main_art)
            t_main = re.sub(r'^' + main_esc + r'(?:\s+(?:feat\.?|ft\.?|vs\.?|x|&|,)\s+[^–-]+?)?\s*[-–:]+\s*', '', title, flags=re.IGNORECASE).strip()
            if t_main and t_main != title:
                title = t_main

        if artist.strip().lower() == title.strip().lower():
            artist = ""

    # Caso CPM 22 ou similar sem traço
    if not artist and title:
        m_cpm = re.match(r'^(cpm\s*22)\s+([^-–].+)$', title, re.IGNORECASE)
        if m_cpm:
            artist = "CPM 22"
            title = m_cpm.group(2).strip()

    # Se ainda não tem artista, consulta o cache de títulos conhecidos / MusicBrainz
    if not artist and title:
        cached_art = get_cached_artist(title)
        if cached_art and cached_art.lower() not in INVALID_ARTISTS:
            artist = cached_art

    # Casos especiais de bandas compostas abreviadas:
    if artist:
        art_l = artist.lower()
        tit_l = title.lower()
        if 'blink' in art_l and '182' in tit_l:
            m_b = re.match(r'^blink[-_ ]?182\s*[-–]\s*(.+)$', title, re.IGNORECASE)
            if m_b:
                artist = "Blink-182"
                title = m_b.group(1).strip()
        elif 'guns' in art_l and 'rose' in tit_l:
            m_g = re.match(r'^guns[-_ ]?(?:n|and)[-_ ]?roses?\s*[-–]\s*(.+)$', title, re.IGNORECASE)
            if m_g:
                artist = "Guns N' Roses"
                title = m_g.group(1).strip()

    # Se ainda restou reticências truncadas no título:
    if title and '...' in title and artist:
        title = re.sub(r'^[^\.]*\.\.\.\s*', '', title).strip()

    # Se o álbum for igual à Crate ou Título, ou contido no título, anula para evitar duplicação
    if album and (album.lower() == crate_raiz.lower() or album.lower() in title.lower() or title.lower() in album.lower()):
        album = ""

    # Limpeza final de traços e espaços residuais
    title = title.strip(' -–:').strip()
    artist = artist.strip(' -–:').strip()

    if artist:
        art_l = artist.lower()
        if art_l in ['cpm 22', 'cpm22']:
            artist = "CPM 22"
        elif art_l == 'u2':
            artist = "U2"
        elif art_l == 'rbd':
            artist = "RBD"
        elif art_l == 'ac/dc':
            artist = "AC/DC"
        elif (artist.isupper() and len(artist) > 4) or artist.islower():
            artist = artist.title()

    # Formatos de Nomenclatura para o DJ escolher:
    fmt_dj = f"{artist} - {title}".strip(" -") if artist else title
    fmt_crate = f"{fmt_dj} - {crate_raiz}".strip(" -") if crate_raiz else fmt_dj

    extra_parts = []
    if album and album.lower() != crate_raiz.lower() and album.lower() not in title.lower():
        extra_parts.append(album)
    if crate_raiz:
        extra_parts.append(crate_raiz)

    if extra_parts:
        fmt_completo = f"{fmt_dj} - {' - '.join(extra_parts)}".strip(" -")
    else:
        fmt_completo = fmt_dj

    # Trava matemática anti-estouro de nome de arquivo no APFS (max 180 chars para stem)
    if len(fmt_completo) > 180:
        fmt_completo = fmt_completo[:180].rstrip(" -–:")
    if len(fmt_crate) > 180:
        fmt_crate = fmt_crate[:180].rstrip(" -–:")
    if len(fmt_dj) > 180:
        fmt_dj = fmt_dj[:180].rstrip(" -–:")

    return {
        "artist": artist,
        "title": title,
        "album": album,
        "crate_raiz": crate_raiz,
        "crate_completa": crate_completa,
        "clean_filename": fmt_dj,
        "fmt_dj": fmt_dj,
        "fmt_crate": fmt_crate,
        "fmt_completo": fmt_completo,
        "detected_bpm": detected_bpm,
        "detected_key": detected_key
    }


def list_crates_and_subcrates(mp3_dir_str: str):
    """Mapeia rapidamente todas as crates raiz e suas respectivas subcrates."""
    base_path = Path(os.path.expanduser(mp3_dir_str)).resolve()
    if not base_path.exists():
        return {"sucesso": False, "erro": f"Pasta não encontrada: {base_path}"}

    crates_dict = {}
    for entry in base_path.iterdir():
        if entry.is_dir() and not entry.name.startswith('.'):
            crates_dict[entry.name] = {
                "nome": entry.name,
                "total": 0,
                "subcrates": {}
            }

    for root, dirs, files in os.walk(str(base_path)):
        if '/.' in root or '\\.' in root:
            continue
        rel = os.path.relpath(root, str(base_path))
        if rel == '.':
            continue
        parts = rel.split(os.sep)
        crate_raiz = parts[0]
        if crate_raiz in crates_dict:
            audio_count = sum(1 for f in files if Path(f).suffix.lower() in AUDIO_EXTENSIONS and not f.startswith('.'))
            crates_dict[crate_raiz]["total"] += audio_count
            if len(parts) > 1:
                sub = "/".join(parts[1:])
                crates_dict[crate_raiz]["subcrates"][sub] = audio_count

    # Formata lista ordenada
    result_crates = []
    for crate_name in sorted(crates_dict.keys(), key=lambda x: x.lower()):
        c_data = crates_dict[crate_name]
        subs_list = []
        for sub_name in sorted(c_data["subcrates"].keys(), key=lambda x: x.lower()):
            subs_list.append({
                "nome": sub_name,
                "caminho_rel": sub_name,
                "total": c_data["subcrates"][sub_name]
            })
        result_crates.append({
            "nome": crate_name,
            "total": c_data["total"],
            "subcrates": subs_list
        })

    return {"sucesso": True, "crates": result_crates}


def scan_audio_tags(mp3_dir_str: str, limit: int = 50, offset: int = 0, search_filter: str = "",
                    crate_raiz: str = "", subcrate: str = "", include_subcrates: bool = True,
                    naming_mode: str = "full"):
    """Varre arquivos de áudio, inspeciona nomes em altíssima velocidade e lê tags ID3 da página atual."""
    base_path = Path(os.path.expanduser(mp3_dir_str)).resolve()
    if not base_path.exists():
        return {"sucesso": False, "erro": f"Pasta não encontrada: {base_path}"}

    known_crates = discover_known_crates(base_path)

    cached_map = {}
    if get_cached_tracks_by_root is not None:
        try:
            cached_map = get_cached_tracks_by_root(str(base_path))
        except Exception:
            cached_map = {}

    records_to_upsert = []
    seen_norm_paths = set()
    cache_hits = 0
    cache_misses = 0

    items = []
    total_found = 0
    total_dirty = 0
    effective_limit = 999999 if limit <= 0 else limit

    search_lower = search_filter.strip().lower() if search_filter else ""

    target_dir = base_path
    if crate_raiz:
        target_dir = base_path / crate_raiz
        if subcrate:
            target_dir = target_dir / subcrate

    if not target_dir.exists():
        return {
            "sucesso": True,
            "total_encontrados": 0,
            "total_precisam_limpeza": 0,
            "limite": limit,
            "offset": offset,
            "items": []
        }

    # Pré-contagem ultrarrápida (0.05s) para cálculo exato de progresso
    total_audio_files = 0
    for root, dirs, files in os.walk(str(target_dir)):
        if '/.' in root or '\\.' in root:
            continue
        total_audio_files += sum(1 for f in files if not f.startswith('.') and Path(f).suffix.lower() in AUDIO_EXTENSIONS)

    print(json.dumps({
        "tipo": "progresso",
        "processados": 0,
        "total": total_audio_files,
        "percentual": 0.0,
        "crate": crate_raiz or "Biblioteca Completa",
        "faixa": "Iniciando análise das faixas..."
    }, ensure_ascii=False), flush=True)

    for root, dirs, files in os.walk(str(target_dir)):
        # Ignora lixeiras e pastas ocultas
        if '/.' in root or '\\.' in root:
            continue

        if crate_raiz and not include_subcrates and not subcrate:
            if root != str(target_dir):
                dirs.clear()
                continue
            dirs.clear()

        rel_folder = os.path.relpath(root, str(base_path))

        for f in files:
            if f.startswith('._') or f.startswith('.'):
                continue

            ext = Path(f).suffix.lower()
            if ext in AUDIO_EXTENSIONS:
                total_found += 1

                if total_found % 150 == 0 or total_found == total_audio_files:
                    pct = round((total_found / max(1, total_audio_files)) * 100, 1)
                    print(json.dumps({
                        "tipo": "progresso",
                        "processados": total_found,
                        "total": total_audio_files,
                        "percentual": pct,
                        "crate": rel_folder,
                        "faixa": f
                    }, ensure_ascii=False), flush=True)

                # Filtro de busca se houver
                if search_lower and search_lower not in f.lower():
                    continue

                name_no_ext = Path(f).stem
                clean_quick = clean_track_name(name_no_ext, rel_folder=rel_folder, known_crates=known_crates)

                clean_dj = f"{clean_quick['fmt_dj']}{ext}"
                clean_crate = f"{clean_quick['fmt_crate']}{ext}"
                clean_full = f"{clean_quick['fmt_completo']}{ext}"

                if naming_mode == 'dj':
                    clean_target_name = clean_dj
                elif naming_mode == 'crate':
                    clean_target_name = clean_crate
                else:
                    clean_target_name = clean_full

                # Uma faixa já tem o nome limpo no disco apenas se bate com o padrão selecionado em naming_mode
                f_norm = unicodedata.normalize('NFC', f)
                is_name_clean = (f_norm == clean_target_name)

                # Identifica se é uma duplicata física legítima no disco com sufixo (1), (2) ou "- cópia"
                is_collision_duplicate = False
                if not is_name_clean:
                    m_dup = re.search(r'(\s*\(\d+\)|\s*-\s*c[oó]pia)$', name_no_ext, re.IGNORECASE)
                    if m_dup:
                        base_name_stem = name_no_ext[:m_dup.start()].strip()
                        base_candidate = Path(root) / f"{base_name_stem}{ext}"
                        if base_candidate.exists() and not os.path.samefile(Path(root) / f, base_candidate):
                            base_norm = unicodedata.normalize('NFC', f"{base_name_stem}{ext}")
                            if base_norm == clean_target_name:
                                is_collision_duplicate = True
                                is_name_clean = True

                if not is_name_clean:
                    total_dirty += 1

                # Apenas lê tags ID3 pesadas via mutagen para os itens da página atual
                if total_found > offset and len(items) < effective_limit:
                    full_path = Path(root) / f
                    p_norm = index_norm_path(str(full_path)) if index_norm_path else str(full_path)
                    seen_norm_paths.add(p_norm)

                    try:
                        st = full_path.stat()
                        mtime_ns = int(getattr(st, "st_mtime_ns", int(st.st_mtime * 1e9)))
                        file_size = int(st.st_size)
                    except Exception:
                        mtime_ns = 0
                        file_size = 0

                    cached_row = cached_map.get(p_norm) if cached_map else None
                    is_cache_hit = (
                        cached_row is not None
                        and int(cached_row.get("stale", 0)) == 0
                        and int(cached_row.get("mtime_ns", -1)) == mtime_ns
                        and int(cached_row.get("file_size", -1)) == file_size
                    )

                    if is_cache_hit:
                        cache_hits += 1
                        artist_current = cached_row.get("artista_atual", "")
                        title_current = cached_row.get("titulo_atual", "")
                        album_current = cached_row.get("album_atual", "")
                        genre_current = cached_row.get("genero_atual", "")
                        bpm_current = cached_row.get("bpm_atual", "")
                        key_current = cached_row.get("key_atual", "")
                        clean_res = clean_track_name(
                            name_no_ext,
                            rel_folder=rel_folder,
                            existing_artist=artist_current,
                            existing_title=title_current,
                            existing_album=album_current,
                            known_crates=known_crates
                        )
                        final_bpm = bpm_current or clean_res["detected_bpm"]
                        final_key = key_current or clean_res["detected_key"]
                    elif is_name_clean and naming_mode != 'full' and cached_row is None:
                        # Otimização ultrarrápida: se o arquivo já está 100% no padrão limpo,
                        # aproveita os metadados higienizados sem leitura redundante de disco com mutagen
                        cache_misses += 1
                        clean_res = clean_track_name(
                            name_no_ext,
                            rel_folder=rel_folder,
                            known_crates=known_crates
                        )
                        artist_current = clean_quick["artist"]
                        title_current = clean_quick["title"]
                        album_current = clean_quick["album"]
                        genre_current = clean_quick["crate_raiz"]
                        final_bpm = clean_quick["detected_bpm"]
                        final_key = clean_quick["detected_key"]
                        records_to_upsert.append({
                            "path_norm": p_norm,
                            "path_raw": str(full_path),
                            "mp3_root": str(base_path),
                            "crate_raiz": clean_res.get("crate_raiz", ""),
                            "subcrate": Path(rel_folder).parts[1] if len(Path(rel_folder).parts) > 1 else "",
                            "rel_folder": rel_folder,
                            "filename": f,
                            "ext": ext,
                            "mtime_ns": mtime_ns,
                            "file_size": file_size,
                            "artista_atual": artist_current,
                            "titulo_atual": title_current,
                            "remixer_atual": "",
                            "album_atual": album_current,
                            "grouping_atual": "",
                            "genero_atual": genre_current,
                            "bpm_atual": final_bpm,
                            "key_atual": final_key,
                            "stale": 0,
                        })
                    else:
                        cache_misses += 1
                        if extract_tags_from_disk is not None:
                            disk_tags = extract_tags_from_disk(full_path)
                            title_current = disk_tags["titulo_atual"]
                            artist_current = disk_tags["artista_atual"]
                            album_current = disk_tags["album_atual"]
                            genre_current = disk_tags["genero_atual"]
                            bpm_current = disk_tags["bpm_atual"]
                            key_current = disk_tags["key_atual"]
                            remixer_current = disk_tags["remixer_atual"]
                            grouping_current = disk_tags["grouping_atual"]
                        else:
                            # Faixa com nome sujo/fora do padrão: lê mutagen para recuperar dados originais
                            artist_current = ""
                            title_current = ""
                            album_current = ""
                            genre_current = ""
                            bpm_current = ""
                            key_current = ""
                            remixer_current = ""
                            grouping_current = ""

                            if mutagen:
                                try:
                                    audio = mutagen.File(str(full_path))
                                    if audio is not None:
                                        if 'TIT2' in audio:
                                            title_current = str(audio['TIT2'])
                                        elif 'title' in audio:
                                            title_current = str(audio['title'][0])

                                        if 'TPE1' in audio:
                                            artist_current = str(audio['TPE1'])
                                        elif 'artist' in audio:
                                            artist_current = str(audio['artist'][0])

                                        if 'TALB' in audio:
                                            album_current = str(audio['TALB'])
                                        elif 'album' in audio:
                                            album_current = str(audio['album'][0])

                                        if 'TCON' in audio:
                                            genre_current = str(audio['TCON'])
                                        elif 'genre' in audio:
                                            genre_current = str(audio['genre'][0])

                                        if 'TBPM' in audio:
                                            bpm_current = str(audio['TBPM'])
                                        elif 'bpm' in audio:
                                            bpm_current = str(audio['bpm'][0])

                                        if 'TKEY' in audio:
                                            key_current = str(audio['TKEY'])
                                        elif 'initialkey' in audio:
                                            key_current = str(audio['initialkey'][0])
                                except Exception:
                                    pass

                        clean_res = clean_track_name(
                            name_no_ext,
                            rel_folder=rel_folder,
                            existing_artist=artist_current,
                            existing_title=title_current,
                            existing_album=album_current,
                            known_crates=known_crates
                        )
                        final_bpm = bpm_current or clean_res["detected_bpm"]
                        final_key = key_current or clean_res["detected_key"]

                        records_to_upsert.append({
                            "path_norm": p_norm,
                            "path_raw": str(full_path),
                            "mp3_root": str(base_path),
                            "crate_raiz": clean_res.get("crate_raiz", ""),
                            "subcrate": Path(rel_folder).parts[1] if len(Path(rel_folder).parts) > 1 else "",
                            "rel_folder": rel_folder,
                            "filename": f,
                            "ext": ext,
                            "mtime_ns": mtime_ns,
                            "file_size": file_size,
                            "artista_atual": artist_current,
                            "titulo_atual": title_current,
                            "remixer_atual": remixer_current,
                            "album_atual": album_current,
                            "grouping_atual": grouping_current,
                            "genero_atual": genre_current,
                            "bpm_atual": final_bpm,
                            "key_atual": final_key,
                            "stale": 0,
                        })

                    item_clean_dj = f"{clean_res['fmt_dj']}{ext}"
                    item_clean_crate = f"{clean_res['fmt_crate']}{ext}"
                    item_clean_full = f"{clean_res['fmt_completo']}{ext}"

                    if naming_mode == 'dj':
                        item_target = item_clean_dj
                    elif naming_mode == 'crate':
                        item_target = item_clean_crate
                    else:
                        item_target = item_clean_full

                    f_norm = unicodedata.normalize('NFC', f)
                    is_item_name_clean = (f_norm == item_target or is_collision_duplicate)

                    if artist_current and title_current:
                        seed_tag_cache(title_current, artist_current)

                    # Normalização Unicode NFC para eliminar falsos positivos de acentos (NFD vs NFC APFS)
                    art_nfc = unicodedata.normalize('NFC', artist_current).strip().lower() if artist_current else ""
                    tit_nfc = unicodedata.normalize('NFC', title_current).strip().lower() if title_current else ""
                    res_art_nfc = unicodedata.normalize('NFC', clean_res["artist"]).strip().lower() if clean_res["artist"] else ""
                    res_tit_nfc = unicodedata.normalize('NFC', clean_res["title"]).strip().lower() if clean_res["title"] else ""

                    # Verifica se as tags ID3 oficiais já estão limpas e coincidem com Artista e Título limpos
                    if res_art_nfc:
                        tags_clean = bool(art_nfc and tit_nfc and art_nfc == res_art_nfc and tit_nfc == res_tit_nfc)
                    else:
                        tags_clean = bool(tit_nfc and tit_nfc == res_tit_nfc)

                    needs_clean = not (is_item_name_clean and tags_clean)

                    items.append({
                        "id": f"tag-{total_found}",
                        "caminho": str(full_path),
                        "arquivo_atual": f,
                        "arquivo_sugerido": item_target,
                        "nome_dj": item_clean_dj,
                        "nome_crate": item_clean_crate,
                        "nome_completo": item_clean_full,
                        "pasta": str(Path(root)),
                        "crate_raiz": clean_res["crate_raiz"],
                        "crate_completa": clean_res["crate_completa"],
                        "artista_atual": artist_current,
                        "artista_sugerido": clean_res["artist"],
                        "titulo_atual": title_current,
                        "titulo_sugerido": clean_res["title"],
                        "album_atual": album_current,
                        "album_sugerido": clean_res["album"],
                        "genero_atual": genre_current,
                        "genero_sugerido": clean_res["crate_raiz"],
                        "bpm": final_bpm,
                        "key": final_key,
                        "formato": ext.upper().replace('.', ''),
                        "precisa_limpeza": needs_clean,
                        "duplicata_hd": is_collision_duplicate
                    })

    # Enriquece os itens da página atual com dados acústicos e de duplicatas do Sound Seal
    if items:
        fps = [it["caminho"] for it in items]
        seals_info = get_sound_seals_map(fps)
        for it in items:
            s = seals_info.get(it["caminho"])
            if s:
                it["audio_seal"] = s.get("audio_seal") or ""
                it["sound_copies_count"] = s.get("sound_copies_count", 1)
                it["twin_sample_fn"] = s.get("twin_sample_fn") or ""
                if not it.get("bpm") and s.get("bpm"):
                    it["bpm"] = s["bpm"]
                if not it.get("key") and s.get("key"):
                    it["key"] = s["key"]
                if s.get("sound_copies_count", 1) > 1:
                    it["sha_verified"] = True

    # Persiste atualizações incrementais e remove faixas excluídas do disco no índice SQLite
    if upsert_tracks_batch is not None and records_to_upsert:
        try:
            upsert_tracks_batch(records_to_upsert)
        except Exception:
            pass

    if (
        index_remove_paths is not None
        and cached_map
        and not crate_raiz
        and not subcrate
        and not search_lower
        and limit <= 0
    ):
        missing_paths = [p for p in cached_map.keys() if p not in seen_norm_paths]
        if missing_paths:
            try:
                index_remove_paths(missing_paths)
            except Exception:
                pass

    # Se carregou toda a biblioteca (limit <= 0), garante que total_dirty seja 100% idêntico
    # à contagem real de items com precisa_limpeza para eliminar qualquer divergência entre botão e tabela
    if limit <= 0 and items:
        total_dirty = sum(1 for it in items if it.get("precisa_limpeza"))

    return {
        "sucesso": True,
        "total_encontrados": total_found,
        "total_precisam_limpeza": total_dirty,
        "cache_hits": cache_hits,
        "cache_misses": cache_misses,
        "limite": limit,
        "offset": offset,
        "items": items
    }


def safe_save_tags(file_path: Path, tag_modifier_fn, action: str = "tag_doctor") -> None:
    """
    Aplica modificações de tags em uma cópia temporária do arquivo de áudio,
    valida a integridade física e lógica pós-escrita com mutagen, registra
    no journal de segurança e substitui atomicamente via os.replace.
    Em caso de falha durante a escrita ou validação, o arquivo original
    permanece 100% inalterado (rollback garantido e ausência de mutilação).
    """
    import uuid
    import shutil
    from journal import record_id3_before_change, record_operation_after

    if not file_path.exists():
        raise FileNotFoundError(f"Arquivo não encontrado: {file_path}")

    orig_size = file_path.stat().st_size
    temp_file = file_path.with_name(f".tmp_tag_{file_path.name}_{uuid.uuid4().hex[:8]}")
    pre_backup = file_path.with_name(f".tmp_prebak_{file_path.name}_{uuid.uuid4().hex[:8]}")

    try:
        shutil.copy2(str(file_path), str(temp_file))
        if not temp_file.exists() or temp_file.stat().st_size != orig_size:
            raise IOError("Falha ao criar cópia temporária de trabalho para atualização de tags.")

        shutil.copy2(str(file_path), str(pre_backup))
        if not pre_backup.exists() or pre_backup.stat().st_size != orig_size:
            raise IOError("Falha ao criar backup temporário pré-operação.")

        temp_audio = mutagen.File(str(temp_file))
        if temp_audio is None:
            raise IOError("Formato de áudio não suportado ou arquivo ilegível.")

        # Aplica alterações de tags no arquivo temporário isolado
        tag_modifier_fn(temp_audio)

        if hasattr(temp_audio, 'tags'):
            # ID3v2.3 obrigatório para Serato DJ Pro
            temp_audio.save(v2_version=3)
        else:
            temp_audio.save()

        # Validação pós-escrita: reabre o temporário e valida legibilidade integral
        verified_audio = mutagen.File(str(temp_file))
        if verified_audio is None or not temp_file.exists() or temp_file.stat().st_size == 0:
            raise IOError("Validação pós-escrita falhou: arquivo temporário corrompido ou vazio.")

        # Registra o estado original no Journal antes da substituição atômica
        try:
            op_id = record_id3_before_change(str(file_path), action=action)
        except Exception as e_j:
            raise IOError(f"Journal indisponível; gravação cancelada por segurança: {e_j}")

        # Substituição atômica no mesmo sistema de arquivos
        os.replace(str(temp_file), str(file_path))

        # Sela obrigatoriamente o hash_posterior no Journal; se falhar, executa rollback físico usando pre_backup
        try:
            sealed = record_operation_after(op_id, str(file_path))
            if not sealed:
                raise IOError("record_operation_after não confirmou selagem.")
        except Exception as e_after:
            try:
                if not pre_backup.exists() or pre_backup.stat().st_size != orig_size:
                    raise IOError("Backup pré-operação ausente ou inválido.")
                os.replace(str(pre_backup), str(file_path))
            except Exception as e_rb:
                raise IOError(
                    f"ALERTA CRÍTICO (RECUPERAÇÃO MANUAL NECESSÁRIA): Falha ao selar Journal ({e_after}) "
                    f"e falha ao restaurar backup ({e_rb}). Backup preservado em: {pre_backup}"
                ) from e_rb
            raise IOError(f"Falha ao registrar hash posterior no Journal (rollback físico executado): {e_after}") from e_after

        if pre_backup.exists():
            try:
                pre_backup.unlink()
            except Exception:
                pass

    finally:
        if temp_file.exists():
            try:
                temp_file.unlink()
            except Exception:
                pass
        # Só apaga pre_backup se o arquivo ainda estiver no estado original intacto ou se não houve recuperação manual
        if pre_backup.exists() and not temp_file.exists():
            # Se um erro crítico de recuperação manual ocorrer, preservamos pre_backup
            pass


def apply_cleaned_tags(items_to_apply: list, rename_files_on_disk: bool = False, stream_progress: bool = True):
    """Aplica as tags limpas diretamente nos arquivos preservando tags Serato com streaming de progresso."""
    if not mutagen:
        res = {"sucesso": False, "erro": "Mutagen não está instalado no sistema."}
        if stream_progress:
            print(json.dumps({"tipo": "fim", **res}, ensure_ascii=False), flush=True)
        return res

    total = len(items_to_apply)
    if stream_progress:
        print(json.dumps({"tipo": "inicio", "total": total}, ensure_ascii=False), flush=True)

    updated_count = 0
    errors = []
    warnings = []

    for idx, item in enumerate(items_to_apply, 1):
        file_path = Path(item["caminho"])
        if not file_path.exists():
            continue

        novo_artista = item.get("artista_sugerido", "").strip()
        novo_titulo = item.get("titulo_sugerido", "").strip()
        novo_album = item.get("album_sugerido", "").strip()
        crate_raiz = item.get("crate_raiz", "").strip()

        try:
            def modify_tags(audio):
                if hasattr(audio, 'tags'):
                    if audio.tags is None:
                        audio.add_tags()

                    if novo_titulo:
                        audio.tags['TIT2'] = TIT2(encoding=3, text=novo_titulo)
                    if novo_artista:
                        audio.tags['TPE1'] = TPE1(encoding=3, text=novo_artista)
                    if novo_album:
                        audio.tags['TALB'] = TALB(encoding=3, text=novo_album)
                    elif 'TALB' in audio.tags and not novo_album:
                        del audio.tags['TALB']
                    if crate_raiz:
                        audio.tags['TCON'] = TCON(encoding=3, text=crate_raiz)
                else:
                    if novo_titulo:
                        audio['title'] = [novo_titulo]
                    if novo_artista:
                        audio['artist'] = [novo_artista]
                    if novo_album:
                        audio['album'] = [novo_album]
                    elif 'album' in audio and not novo_album:
                        del audio['album']
                    if crate_raiz:
                        audio['genre'] = [crate_raiz]

            safe_save_tags(file_path, modify_tags, action="tag_doctor")

            # Renomeação opcional segura no disco contra colisões de caixa APFS e travessia (L2)
            if rename_files_on_disk and item.get("arquivo_sugerido"):
                raw_sug = item["arquivo_sugerido"]
                if '..' in raw_sug or '/' in raw_sug or '\\' in raw_sug:
                    errors.append(f"Renomear {file_path.name}: Tentativa de travessia de diretório detectada ({raw_sug})")
                else:
                    novo_nome = raw_sug.strip()
                    novo_caminho = file_path.parent / novo_nome
                    if novo_caminho.resolve().parent != file_path.parent.resolve():
                        errors.append(f"Renomear {file_path.name}: Destino fora do diretório autorizado ({novo_nome})")
                    elif novo_caminho != file_path:
                        old_path_str = str(file_path)
                        is_same_file = False
                        try:
                            if novo_caminho.exists():
                                is_same_file = os.path.samefile(file_path, novo_caminho)
                        except Exception:
                            pass

                        if not novo_caminho.exists() or is_same_file:
                            try:
                                if is_same_file:
                                    temp_path = file_path.parent / f".tmp_{abs(hash(str(file_path)))}.tmp"
                                    file_path.rename(temp_path)
                                    temp_path.rename(novo_caminho)
                                else:
                                    file_path.rename(novo_caminho)
                                sync_sound_seal_rename(old_path_str, str(novo_caminho))
                                file_path = novo_caminho
                            except Exception as e_ren:
                                errors.append(f"Renomear {file_path.name}: {e_ren}")
                        else:
                            # Colisão: verifica se é cópia idêntica por Sound Seal SHA-256
                            is_twin = check_sound_seal_collision(str(file_path), str(novo_caminho))
                            try:
                                c = 1
                                alt_stem = Path(novo_nome).stem
                                alt_dest = file_path.parent / f"{alt_stem} ({c}){file_path.suffix}"
                                while alt_dest.exists():
                                    try:
                                        if os.path.samefile(file_path, alt_dest):
                                            break
                                    except Exception:
                                        pass
                                    c += 1
                                    alt_dest = file_path.parent / f"{alt_stem} ({c}){file_path.suffix}"
                                file_path.rename(alt_dest)
                                sync_sound_seal_rename(old_path_str, str(alt_dest))
                                file_path = alt_dest
                                if is_twin:
                                    errors.append(f"Aviso: {file_path.name} é cópia acústica de {novo_caminho.name}.")
                            except Exception as e_ren:
                                errors.append(f"Renomear {file_path.name}: {e_ren}")

            if sync_rename_in_index is not None:
                try:
                    sync_rename_in_index(old_path_str, str(file_path))
                except Exception:
                    pass

            updated_count += 1
        except Exception as e:
            errors.append(f"{file_path.name}: {e}")

        if stream_progress:
            pct = round((idx / max(1, total)) * 100, 1)
            print(json.dumps({
                "tipo": "progresso",
                "processados": idx,
                "total": total,
                "percentual": pct,
                "atualizados": updated_count,
                "faixa_atual": file_path.name
            }, ensure_ascii=False), flush=True)

    has_errors = len(errors) > 0
    res = {
        "sucesso": not has_errors,
        "sucesso_parcial": (has_errors and updated_count > 0),
        "atualizados": updated_count,
        "total": total,
        "total_solicitados": total,
        "erros": errors[:10]
    }
    if stream_progress:
        print(json.dumps({"tipo": "fim", **res}, ensure_ascii=False), flush=True)
    return res


def batch_apply_tags(mp3_dir_str: str, crate_raiz: str = "", subcrate: str = "",
                     include_subcrates: bool = True, naming_mode: str = "full",
                     rename_files: bool = False, search_filter: str = ""):
    """Executa higienização em massa para uma Crate, Subcrate ou toda a biblioteca com streaming de progresso."""
    if not mutagen:
        print(json.dumps({"tipo": "fim", "sucesso": False, "erro": "Mutagen não está instalado no sistema."}, ensure_ascii=False), flush=True)
        return

    base_path = Path(os.path.expanduser(mp3_dir_str)).resolve()
    if not base_path.exists():
        print(json.dumps({"tipo": "fim", "sucesso": False, "erro": f"Pasta não encontrada: {base_path}"}, ensure_ascii=False), flush=True)
        return

    known_crates = discover_known_crates(base_path)

    target_dir = base_path
    if crate_raiz:
        target_dir = base_path / crate_raiz
        if subcrate:
            target_dir = target_dir / subcrate

    if not target_dir.exists():
        print(json.dumps({"tipo": "fim", "sucesso": False, "erro": f"Caminho não encontrado: {target_dir}"}, ensure_ascii=False), flush=True)
        return

    search_lower = search_filter.strip().lower() if search_filter else ""

    # 1. Enumera rapidamente e filtra estritamente os arquivos que precisam de correção
    files_to_process = []
    for root, dirs, files in os.walk(str(target_dir)):
        if '/.' in root or '\\.' in root:
            continue
        if crate_raiz and not include_subcrates and not subcrate:
            if root != str(target_dir):
                dirs.clear()
                continue
            dirs.clear()

        rel_folder = os.path.relpath(root, str(base_path))

        for f in files:
            if f.startswith('._') or f.startswith('.'):
                continue
            ext = Path(f).suffix.lower()
            if ext in AUDIO_EXTENSIONS:
                if search_lower and search_lower not in f.lower():
                    continue

                name_no_ext = Path(f).stem
                clean_quick = clean_track_name(name_no_ext, rel_folder=rel_folder, known_crates=known_crates)

                clean_dj = f"{clean_quick['fmt_dj']}{ext}"
                clean_crate = f"{clean_quick['fmt_crate']}{ext}"
                clean_full = f"{clean_quick['fmt_completo']}{ext}"

                if naming_mode == 'dj':
                    target_name = clean_dj
                elif naming_mode == 'crate':
                    target_name = clean_crate
                else:
                    target_name = clean_full

                f_norm = unicodedata.normalize('NFC', f)
                is_name_clean = (f_norm == target_name)

                # Identifica se é uma duplicata física legítima no disco com sufixo (1), (2) ou "- cópia"
                is_collision_duplicate = False
                if not is_name_clean:
                    m_dup = re.search(r'(\s*\(\d+\)|\s*-\s*c[oó]pia)$', name_no_ext, re.IGNORECASE)
                    if m_dup:
                        base_name_stem = name_no_ext[:m_dup.start()].strip()
                        base_candidate = Path(root) / f"{base_name_stem}{ext}"
                        if base_candidate.exists() and not os.path.samefile(Path(root) / f, base_candidate):
                            base_norm = unicodedata.normalize('NFC', f"{base_name_stem}{ext}")
                            if base_norm == target_name:
                                is_collision_duplicate = True
                                is_name_clean = True

                needs_rename = (rename_files and f_norm != target_name and not is_collision_duplicate)
                needs_clean = not is_name_clean
                needs_album_check = (naming_mode == 'full' and rename_files and not is_collision_duplicate)

                if needs_clean or needs_rename or needs_album_check:
                    files_to_process.append((Path(root) / f, rel_folder, f, ext))

    total = len(files_to_process)
    print(json.dumps({"tipo": "inicio", "total": total}, ensure_ascii=False), flush=True)

    if total == 0:
        print(json.dumps({"tipo": "fim", "sucesso": True, "atualizados": 0, "total": 0, "erros": []}, ensure_ascii=False), flush=True)
        return

    updated_count = 0
    errors = []
    warnings = []

    for idx, (full_path, rel_folder, filename, ext) in enumerate(files_to_process, 1):
        try:
            name_no_ext = Path(filename).stem
            artist_current = ""
            title_current = ""
            album_current = ""
            try:
                audio = mutagen.File(str(full_path))
                if audio is not None:
                    if 'TIT2' in audio: title_current = str(audio['TIT2'])
                    elif 'title' in audio: title_current = str(audio['title'][0])
                    if 'TPE1' in audio: artist_current = str(audio['TPE1'])
                    elif 'artist' in audio: artist_current = str(audio['artist'][0])
                    if 'TALB' in audio: album_current = str(audio['TALB'])
                    elif 'album' in audio: album_current = str(audio['album'][0])
            except Exception:
                pass

            clean_res = clean_track_name(
                name_no_ext,
                rel_folder=rel_folder,
                existing_artist=artist_current,
                existing_title=title_current,
                existing_album=album_current,
                known_crates=known_crates
            )

            # Escolhe nomenclatura conforme o modo selecionado
            if naming_mode == 'full' and clean_res.get('fmt_completo'):
                suggested_stem = clean_res['fmt_completo']
            elif naming_mode == 'crate' and clean_res.get('fmt_crate'):
                suggested_stem = clean_res['fmt_crate']
            elif naming_mode == 'dj' and clean_res.get('fmt_dj'):
                suggested_stem = clean_res['fmt_dj']
            else:
                suggested_stem = clean_res['clean_filename']

            suggested_filename = f"{suggested_stem}{ext}"

            # Grava tags ID3 com gravação atômica segura (preservando GEOB Serato Markers2)
            def modify_tags_lote(audio):
                from mutagen.id3 import ID3 as MutagenID3
                is_id3 = isinstance(audio, MutagenID3) or (hasattr(audio, 'tags') and isinstance(audio.tags, MutagenID3))
                if hasattr(audio, 'tags') and (is_id3 or audio.tags is None):
                    if audio.tags is None:
                        audio.add_tags()
                    if isinstance(audio.tags, MutagenID3):
                        if clean_res['title']:
                            audio.tags['TIT2'] = TIT2(encoding=3, text=clean_res['title'])
                        if clean_res['artist']:
                            audio.tags['TPE1'] = TPE1(encoding=3, text=clean_res['artist'])
                        if clean_res['album']:
                            audio.tags['TALB'] = TALB(encoding=3, text=clean_res['album'])
                        elif 'TALB' in audio.tags and not clean_res['album']:
                            del audio.tags['TALB']
                        if clean_res['crate_raiz']:
                            audio.tags['TCON'] = TCON(encoding=3, text=clean_res['crate_raiz'])
                        return
                if clean_res['title']: audio['title'] = [clean_res['title']]
                if clean_res['artist']: audio['artist'] = [clean_res['artist']]
                if clean_res['album']: audio['album'] = [clean_res['album']]
                elif 'album' in audio and not clean_res['album']: del audio['album']
                if clean_res['crate_raiz']: audio['genre'] = [clean_res['crate_raiz']]

            safe_save_tags(full_path, modify_tags_lote, action="tag_doctor_lote")

            # Renomeação opcional no disco segura contra colisões de caixa e NFD/NFC no APFS
            if rename_files and unicodedata.normalize('NFC', suggested_filename) != unicodedata.normalize('NFC', filename):
                dest_path = full_path.parent / suggested_filename
                if dest_path != full_path:
                    old_path_str = str(full_path)
                    is_same_file = False
                    try:
                        if dest_path.exists():
                            is_same_file = os.path.samefile(full_path, dest_path)
                    except Exception:
                        pass

                    if not dest_path.exists() or is_same_file:
                        try:
                            if is_same_file:
                                temp_path = full_path.parent / f".tmp_{abs(hash(str(full_path)))}.tmp"
                                full_path.rename(temp_path)
                                temp_path.rename(dest_path)
                            else:
                                full_path.rename(dest_path)
                            sync_sound_seal_rename(old_path_str, str(dest_path))
                            full_path = dest_path
                        except Exception as e_rename:
                            errors.append(f"Renomear {filename}: {e_rename}")
                    else:
                        # Colisão: verifica se é cópia acústica por Sound Seal SHA-256
                        is_twin = check_sound_seal_collision(str(full_path), str(dest_path))
                        try:
                            c = 1
                            alt_dest = full_path.parent / f"{suggested_stem} ({c}){ext}"
                            while alt_dest.exists():
                                try:
                                    if os.path.samefile(full_path, alt_dest):
                                        break
                                except Exception:
                                    pass
                                c += 1
                                alt_dest = full_path.parent / f"{suggested_stem} ({c}){ext}"
                            full_path.rename(alt_dest)
                            sync_sound_seal_rename(old_path_str, str(alt_dest))
                            full_path = alt_dest
                            if is_twin:
                                warnings.append(f"Aviso: {full_path.name} é cópia acústica de {dest_path.name}.")
                        except Exception as e_rename:
                            errors.append(f"Renomear {filename}: {e_rename}")

            if sync_rename_in_index is not None:
                try:
                    sync_rename_in_index(old_path_str, str(file_path))
                except Exception:
                    pass

            updated_count += 1
        except Exception as e:
            errors.append(f"{filename}: {e}")

        pct = round((idx / total) * 100, 1)
        print(json.dumps({
            "tipo": "progresso",
            "processados": idx,
            "total": total,
            "percentual": pct,
            "atualizados": updated_count,
            "faixa_atual": filename
        }, ensure_ascii=False), flush=True)

    has_errors = len(errors) > 0
    print(json.dumps({
        "tipo": "fim",
        "sucesso": not has_errors,
        "sucesso_parcial": (has_errors and updated_count > 0),
        "atualizados": updated_count,
        "total": total,
        "erros": errors[:15],
        "avisos": warnings[:15]
    }, ensure_ascii=False), flush=True)


def main():
    parser = argparse.ArgumentParser(description="Serato 5 Sync Manager Pro - Tag Doctor")
    parser.add_argument("--backup-db", action="store_true", help="Cria backup seguro do master.sqlite")
    parser.add_argument("--list-backups", action="store_true", help="Lista backups do banco")
    parser.add_argument("--restore-db", type=str, default="", help="Restaura banco especificado")
    parser.add_argument("--list-crates", action="store_true", help="Lista crates e subcrates disponíveis")
    parser.add_argument("--scan-tags", action="store_true", help="Analisa tags da pasta MP3")
    parser.add_argument("--batch-apply", action="store_true", help="Aplica correções em lote para Crate ou biblioteca")
    parser.add_argument("--mp3", type=str, default="", help="Caminho da pasta MP3")
    parser.add_argument("--crate-raiz", type=str, default="", help="Nome da Crate Raiz")
    parser.add_argument("--subcrate", type=str, default="", help="Subcrate específica")
    parser.add_argument("--no-subcrates", action="store_true", help="Não incluir subcrates automaticamente")
    parser.add_argument("--naming-mode", type=str, default="full", choices=["full", "crate", "dj"], help="Modo de nomenclatura")
    parser.add_argument("--limit", type=int, default=100, help="Limite de faixas na listagem")
    parser.add_argument("--offset", type=int, default=0, help="Offset de paginação")
    parser.add_argument("--search", type=str, default="", help="Filtro de busca")
    parser.add_argument("--apply-tags", type=str, default="", help="Caminho do arquivo JSON com itens a atualizar")
    parser.add_argument("--rename-files", action="store_true", help="Renomeia arquivos fisicamente no disco")
    parser.add_argument("--enrich-artists", type=str, default="", help="Identifica artistas faltantes via MusicBrainz/Cache para itens JSON")

    args = parser.parse_args()

    if args.backup_db:
        res = backup_master_database()
        print(json.dumps(res, ensure_ascii=False), flush=True)
        sys.exit(0 if res.get("sucesso") else 1)

    if args.list_backups:
        backups = list_master_backups()
        print(json.dumps(backups, ensure_ascii=False), flush=True)
        sys.exit(0)

    if args.restore_db:
        res = restore_master_database(args.restore_db)
        print(json.dumps(res, ensure_ascii=False), flush=True)
        sys.exit(0 if res.get("sucesso") else 1)

    mp3_dir = args.mp3 or str(Path.home() / "Music" / "MP3")

    if args.list_crates:
        res = list_crates_and_subcrates(mp3_dir)
        print(json.dumps(res, ensure_ascii=False), flush=True)
        sys.exit(0 if res.get("sucesso") else 1)

    if args.batch_apply:
        batch_apply_tags(
            mp3_dir_str=mp3_dir,
            crate_raiz=args.crate_raiz,
            subcrate=args.subcrate,
            include_subcrates=not args.no_subcrates,
            naming_mode=args.naming_mode,
            rename_files=args.rename_files,
            search_filter=args.search
        )
        sys.exit(0)

    if args.scan_tags:
        res = scan_audio_tags(
            mp3_dir_str=mp3_dir,
            limit=args.limit,
            offset=args.offset,
            search_filter=args.search,
            crate_raiz=args.crate_raiz,
            subcrate=args.subcrate,
            include_subcrates=not args.no_subcrates,
            naming_mode=args.naming_mode
        )
        print(json.dumps({"tipo": "resultado", "dados": res}, ensure_ascii=False), flush=True)
        sys.exit(0 if res.get("sucesso") else 1)

    if args.enrich_artists:
        try:
            if args.enrich_artists == "-":
                items = json.load(sys.stdin)
            elif os.path.exists(args.enrich_artists):
                with open(args.enrich_artists, "r", encoding="utf-8") as f:
                    items = json.load(f)
            else:
                items = json.loads(args.enrich_artists)
            res = enrich_missing_artists(items, stream_progress=True)
            sys.exit(0 if res.get("sucesso") else 1)
        except Exception as e:
            print(json.dumps({"tipo": "fim", "sucesso": False, "erro": str(e)}, ensure_ascii=False), flush=True)
            sys.exit(1)

    if args.apply_tags:
        try:
            if args.apply_tags == "-":
                items = json.load(sys.stdin)
            elif os.path.exists(args.apply_tags):
                with open(args.apply_tags, "r", encoding="utf-8") as f:
                    items = json.load(f)
            else:
                items = json.loads(args.apply_tags)
            res = apply_cleaned_tags(items, rename_files_on_disk=args.rename_files, stream_progress=True)
            sys.exit(0 if res.get("sucesso") else 1)
        except Exception as e:
            print(json.dumps({"tipo": "fim", "sucesso": False, "erro": str(e)}, ensure_ascii=False), flush=True)
            sys.exit(1)

    parser.print_help()


if __name__ == "__main__":
    main()
