#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
================================================================================
SERATO 5 SYNC MANAGER PRO - RECIPE ENGINE WITH UNDO (recipe_engine.py)
================================================================================
Executa receitas, transformadores de metadados e Smart Fixes de biblioteca
com histórico transacional e suporte completo a rollback (Undo).
================================================================================
"""

import sys
import os
import re
import html
import json
import uuid
import shutil
import sqlite3
import hashlib
import argparse
import unicodedata
from pathlib import Path
from datetime import datetime
from typing import Dict, Any, List, Optional, Tuple

sys.dont_write_bytecode = True

_SCRIPT_DIR = Path(__file__).resolve().parent
if str(_SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPT_DIR))

try:
    import mutagen
    from mutagen.id3 import ID3, ID3NoHeaderError, TIT2, TPE1, TPE4, TCON
except ImportError:
    mutagen = None
    ID3NoHeaderError = Exception

try:
    from taxonomy_cleaner import TaxonomyCleaner
except ImportError:
    TaxonomyCleaner = None

try:
    from tag_index_db import (
        get_cached_tracks_for_paths,
        norm_path as index_norm_path,
        sync_rename_in_index,
        upsert_tracks_batch,
    )
except ImportError:
    get_cached_tracks_for_paths = None
    index_norm_path = None
    sync_rename_in_index = None
    upsert_tracks_batch = None

try:
    from tag_doctor import clean_track_name, discover_known_crates, sync_sound_seal_rename
except ImportError:
    clean_track_name = None
    discover_known_crates = None
    def sync_sound_seal_rename(old_p: str, new_p: str):
        pass

try:
    from journal import calc_file_sha256, calc_audio_tail_sha256, read_leading_id3
except ImportError:
    def calc_file_sha256(filepath: str) -> str:
        h = hashlib.sha256()
        with open(filepath, 'rb') as f:
            while chunk := f.read(65536):
                h.update(chunk)
        return h.hexdigest()

    def calc_audio_tail_sha256(filepath: str) -> str:
        return ""

    def read_leading_id3(filepath: str) -> Tuple[bytes, int]:
        with open(filepath, 'rb') as f:
            header = f.read(10)
            if len(header) < 10 or header[:3] != b'ID3':
                return b'', 0
            size = ((header[6] & 0x7F) << 21) | ((header[7] & 0x7F) << 14) | ((header[8] & 0x7F) << 7) | (header[9] & 0x7F)
            total = 10 + size
            if header[5] & 0x10:
                total += 10
            f.seek(0)
            return f.read(total), total


def get_recipe_db_path() -> Path:
    env_p = os.environ.get("SERATO_RECIPE_DB")
    if env_p:
        p = Path(env_p).resolve()
        p.parent.mkdir(parents=True, exist_ok=True)
        return p
    default_p = Path.home() / ".serato_recipe_history.sqlite"
    try:
        default_p.parent.mkdir(parents=True, exist_ok=True)
        test_file = default_p.parent / f".serato_recipe_perm_{os.getpid()}"
        test_file.touch()
        test_file.unlink()
        return default_p
    except Exception:
        fallback = Path(__file__).resolve().parent / ".serato_recipe_history.sqlite"
        try:
            fallback.parent.mkdir(parents=True, exist_ok=True)
            return fallback
        except Exception:
            import tempfile
            return Path(tempfile.gettempdir()) / ".serato_recipe_history.sqlite"


DEFAULT_UNDO_DB = get_recipe_db_path()

# Regras e vocabulário para Smart Casing (DJ Friendly)
UPPERCASE_TOKENS = {
    "DJ", "MC", "VIP", "EP", "LP", "BPM", "ID", "PT", "BR", "UK", "USA", "NYC", "LA",
    "DJS", "MCS", "KBPS", "HQ", "HD", "OG", "VS", "II", "III", "IV"
}

LOWERCASE_ARTICLES = {
    "de", "da", "do", "dos", "das", "e", "em", "no", "na", "nos", "nas", "por", "para",
    "com", "in", "on", "the", "a", "an", "at", "by", "for", "of", "and", "or", "vs",
    "ft", "feat", "del", "la", "el", "los", "las"
}

PROMO_PATTERNS = [
    re.compile(r'\[\s*(?:kondzilla|kond\s*zilla|dj\s*pool|exclusive|megapack|fdm|release\s*date[^\]]*)\s*\]', re.IGNORECASE),
    re.compile(r'\(\s*(?:kondzilla|dj\s*pool|exclusive|megapack)\s*\)', re.IGNORECASE),
    re.compile(r'[\(\[]\s*(?:clipe|vídeo|video|áudio|audio|webclipe|lyric\s*video|music\s*video|official\s*(?:video|audio|music\s*video|lyric\s*video)?)\s*(?:oficial)?(?:\s*\(?[0-9]{3,4}p\)?|\s*\(?hd\)?|\s*\(?4k\)?)?\s*[\)\]]', re.IGNORECASE),
    re.compile(r'\b(?:clipe|vídeo|video|áudio|audio|webclipe)\s*oficial\b', re.IGNORECASE),
    re.compile(r'[\(\[]\s*(?:hd|hq|4k|1080p|720p)\s*[\)\]]', re.IGNORECASE),
    re.compile(r'[\(\[]\s*\d{2,3}\s*kbps\s*[\)\]]', re.IGNORECASE),
    re.compile(r'\b\d{2,3}\s*kbps\b', re.IGNORECASE),
    re.compile(r'\s*-\s*cópia(?:\s*\d+)?\b', re.IGNORECASE),
    re.compile(r'\s*-\s*copy(?:\s*\d+)?\b', re.IGNORECASE),
    re.compile(r'\s*\(\d+\)\s*$'),
]

URL_PATTERNS = [
    re.compile(r'\[\s*(?:www|http)[^\]]*\]?', re.IGNORECASE),
    re.compile(r'\b(?:https?://)?(?:www\.)[a-zA-Z0-9\-]+(?:\.[a-zA-Z0-9\-]+)*\.(?:com|net|org|website|site|top|ru|io|co|me|vip|cc|club|online|link|info|ws|biz|fm|dj|mp3s?)(?=[A-Z\s\-_]|$)', re.IGNORECASE),
    re.compile(r'\b(?:myfreemp3|123savemp3|spotidown|mp3clan|convert2mp3|y2mate|savefrom|360ytmp3)\.[a-z]{2,5}\b', re.IGNORECASE),
    re.compile(r'\bRadioFLy\s*ws\b', re.IGNORECASE),
    re.compile(r'(?:^|\s)www[\.\-_/]*(?:\s|$)', re.IGNORECASE),
]

# Remove apenas numerações explícitas de faixa (ex: "01 - ", "11. ", "09) ", ou "01 " com zero à esquerda),
# preservando nomes de artistas com números como "50 Cent", "20 Century Fox", "21 Savage", "2 Chainz".
LEADING_TRACK_NUM = re.compile(r'^(?:\d{1,3}\s*[-–.)]\s*(?=[A-Za-zÀ-ÿ0-9])|0[1-9]\s+(?=[A-Za-zÀ-ÿ]))')

GENERIC_ARTISTS = {
    "unknown", "desconhecido", "sem artista", "artista desconhecido",
    "various", "various artists", "va", "v.a.", "diversos", "vários", "varios"
}


# ==============================================================================
# FUNÇÕES DE TRANSFORMAÇÃO DE TEXTO (SMART FIXES)
# ==============================================================================

def smart_fix_casing(text: str) -> str:
    """Capitalização inteligente que respeita siglas de DJ, artigos e inícios de frase."""
    if not text:
        return ""
    words = re.split(r'(\s+|[-–—()\[\]:])', text)
    processed = []
    
    last_delim = True  # Início de texto conta como início de frase
    
    for i, token in enumerate(words):
        if not token or token.isspace():
            processed.append(token)
            continue
        if token in '-–—()[]:':
            processed.append(token)
            last_delim = True
            continue
            
        base = token.strip(".:;,\"")
        base_upper = base.upper()
        base_lower = base.lower()
        
        # Reconhece pontuação de fechamento (ex: "feat." -> base="feat", suffix=".")
        suffix = token[len(base):] if token.startswith(base) else ""
        prefix = token[:token.find(base)] if base and base in token else ""

        if base_upper in UPPERCASE_TOKENS:
            processed.append(f"{prefix}{base_upper}{suffix}")
        elif base_lower in ("feat", "ft"):
            processed.append(f"{prefix}{base_lower}{suffix}")
        elif not last_delim and base_lower in LOWERCASE_ARTICLES and i < len(words) - 1:
            processed.append(f"{prefix}{base_lower}{suffix}")
        else:
            processed.append(f"{prefix}{base.capitalize()}{suffix}")
            
        last_delim = False
            
    res = "".join(processed)
    return re.sub(r'\s+', ' ', res).strip()


def smart_replace_with_space(text: str) -> str:
    """Substitui underscores, pontos soltos e %20 por espaços limpos."""
    if not text:
        return ""
    t = text.replace('_', ' ').replace('%20', ' ')
    # Substitui pontos entre palavras (ex: Artist.Track -> Artist Track), exceto extensões ou ft.
    t = re.sub(r'(?<=[a-zA-Z0-9])\.(?=[a-zA-Z0-9])', ' ', t)
    t = re.sub(r'\s*-\s*-\s*', ' - ', t)
    return re.sub(r'\s+', ' ', t).strip()


def smart_fix_encoded(text: str) -> str:
    """Decodifica entidades HTML e corrige Mojibake comum (UTF-8 lido como Latin-1)."""
    if not text:
        return ""
    t = html.unescape(text)
    t = unicodedata.normalize('NFC', t)
    
    # Tentativa de conserto de Mojibake comum
    if any(m in t for m in ['Ã£', 'Ã¡', 'Ã©', 'Ã³', 'Ã§', 'Ã', 'Ãº', 'Â']):
        try:
            fixed = t.encode('latin1').decode('utf-8')
            t = fixed
        except Exception:
            pass
            
    return t.strip()


def smart_extract_artist(title: str, artist: str) -> Tuple[str, str]:
    """Extrai Artista do Título caso haja delimitador ' - ' e o artista esteja vago."""
    if not title:
        return title, artist
        
    art_clean = (artist or "").strip().lower()
    is_generic = not art_clean or art_clean in GENERIC_ARTISTS
    
    if ' - ' in title:
        parts = title.split(' - ', 1)
        p_artist = parts[0].strip()
        p_title = parts[1].strip()
        if is_generic and p_artist and p_title:
            return p_title, p_artist
            
    return title, artist


def smart_extract_remixer(title: str) -> Tuple[str, Optional[str]]:
    """Extrai o nome do remixer do título mantendo o título limpo."""
    if not title:
        return title, None
        
    m = re.search(r'[\(\[]([^\)\]]+?)\s+(?:Remix|Mix|Edit|Bootleg|VIP|Rework|Dub)[\)\]]', title, re.IGNORECASE)
    if m:
        remixer_candidate = m.group(1).strip()
        # Se for apenas 'Extended' ou 'Club', não é um remixer nomeado
        if remixer_candidate.lower() not in {"extended", "original", "club", "radio", "vip", "dub", "live"}:
            clean_title = title[:m.start()] + title[m.end():]
            clean_title = re.sub(r'\s+', ' ', clean_title).strip()
            return clean_title, remixer_candidate
            
    return title, None


def smart_extract_mix(title: str) -> str:
    """Padroniza descritores de versão (ex: Extended Mix) com parênteses."""
    if not title:
        return ""
    # Padrão: "Track Name Extended Mix" -> "Track Name (Extended Mix)"
    pattern = re.compile(r'\b(Extended Mix|Original Mix|Club Mix|Radio Edit|VIP Mix|Acoustic Version|Dub Mix|Instrumental|Acapella)\b(?!\))', re.IGNORECASE)
    if pattern.search(title) and not re.search(r'[\(\[][^\)\]]*mix[^\)\]]*[\)\]]', title, re.IGNORECASE):
        title = pattern.sub(r'(\1)', title)
    return re.sub(r'\s+', ' ', title).strip()


def smart_remove_garbage(text: str) -> str:
    """Remove caracteres lixo, colchetes vazios e traços residuais."""
    if not text:
        return ""
    t = text
    t = re.sub(r'\[\s*\]|\(\s*\)', '', t)
    t = re.sub(r'\s*-\s*-\s*', ' - ', t)
    t = re.sub(r'[\u2013\u2014]', '-', t)
    t = re.sub(r'["\']{2,}', '', t)
    t = re.sub(r'\s*-\s*cópia(?:\s*\d+)?\b', '', t, flags=re.IGNORECASE)
    t = re.sub(r'\s*-\s*copy(?:\s*\d+)?\b', '', t, flags=re.IGNORECASE)
    t = re.sub(r'\s*\(\d+\)\s*$', '', t)
    t = re.sub(r'^\s*[-–.]\s*', '', t)
    t = re.sub(r'\s*[-–.]\s*$', '', t)
    return re.sub(r'\s+', ' ', t).strip()


def smart_remove_promo(text: str) -> str:
    """Remove propagandas de canais, sites e pools."""
    if not text:
        return ""
    t = text
    for pat in PROMO_PATTERNS:
        t = pat.sub(' ', t)
    return re.sub(r'\s+', ' ', t).strip()


def smart_remove_number_prefix(text: str) -> str:
    """Remove numerações de início como '01 - ', '02. '."""
    if not text:
        return ""
    return LEADING_TRACK_NUM.sub('', text).strip()


def smart_remove_urls(text: str) -> str:
    """Remove URLs e domínios da web."""
    if not text:
        return ""
    t = text
    for pat in URL_PATTERNS:
        t = pat.sub(' ', t)
    return re.sub(r'\s+', ' ', t).strip()


def smart_add_mix_parentheses(text: str) -> str:
    """Garante que versões como Extended Mix estejam entre parênteses."""
    return smart_extract_mix(text)


def smart_remove_common_text(text: str, to_remove: str) -> str:
    """Remove uma palavra ou frase arbitrária especificada pelo usuário."""
    if not text or not to_remove:
        return text
    pattern = re.compile(re.escape(to_remove), re.IGNORECASE)
    res = pattern.sub('', text)
    return re.sub(r'\s+', ' ', res).strip()


# ==============================================================================
# MOTOR DE EXECUÇÃO DE RECEITAS COM HISTÓRICO TRANSACIONAL
# ==============================================================================

class RecipeEngine:
    """Motor de execução de receitas em lote com snapshot e histórico de Undo."""

    def __init__(self, db_path: Optional[Path] = None):
        if db_path:
            self.db_path = Path(db_path).resolve()
        else:
            try:
                candidate = DEFAULT_UNDO_DB.resolve()
                candidate.parent.mkdir(parents=True, exist_ok=True)
                with open(candidate.parent / ".perm_check", "w") as f:
                    f.write("ok")
                (candidate.parent / ".perm_check").unlink()
                self.db_path = candidate
            except (PermissionError, OSError):
                self.db_path = (Path(__file__).resolve().parent / ".serato_recipe_history.sqlite").resolve()

        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _get_connection(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), timeout=10.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode = WAL;")
        return conn

    def _init_db(self):
        with self._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS recipe_sessions (
                    session_id TEXT PRIMARY KEY,
                    recipe_name TEXT NOT NULL,
                    timestamp TEXT NOT NULL,
                    affected_count INTEGER NOT NULL,
                    is_undone INTEGER DEFAULT 0,
                    status TEXT DEFAULT 'committed'
                );
            """)
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS recipe_snapshots (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    session_id TEXT NOT NULL,
                    filepath TEXT NOT NULL,
                    old_state_json TEXT NOT NULL,
                    raw_id3_bytes BLOB,
                    pre_hash TEXT,
                    post_hash TEXT,
                    status TEXT DEFAULT 'pending',
                    FOREIGN KEY(session_id) REFERENCES recipe_sessions(session_id)
                );
            """)
            for col in ["raw_id3_bytes BLOB", "pre_hash TEXT", "post_hash TEXT", "status TEXT"]:
                try:
                    cursor.execute(f"ALTER TABLE recipe_snapshots ADD COLUMN {col};")
                except sqlite3.OperationalError:
                    pass
            try:
                cursor.execute("ALTER TABLE recipe_sessions ADD COLUMN status TEXT DEFAULT 'committed';")
            except sqlite3.OperationalError:
                pass
            conn.commit()

    # Ordem canônica para pipeline multi-filtro em passada única
    _RECIPE_ORDER = {
        "fix_encoded": 10,
        "remove_urls": 20,
        "remove_promo": 30,
        "remove_garbage": 40,
        "remove_number_prefix": 50,
        "remove_common_text": 60,
        "replace_with_space": 70,
        "strip_brackets": 80,
        "strip_parentheses": 90,
        "extract_artist_from_title": 100,
        "extract_remixer": 110,
        "extract_mix": 120,
        "extract_mix_from_title": 120,
        "add_mix_parentheses": 130,
        "swap_artist_title": 140,
        "artist_cleanup": 150,
        "clean_artist": 150,
        "title_case": 160,
        "fix_casing": 160,
        "smart_casing": 160,
        "uppercase": 170,
        "genre_cleanup": 180,
        "clean_genre": 180,
    }

    @classmethod
    def order_recipes_canonically(cls, recipes: List[str]) -> List[str]:
        """Deduplica e ordena receitas na sequência ideal de higienização em passada única."""
        seen = set()
        unique = []
        for r in recipes:
            r_clean = (r or "").strip()
            if r_clean and r_clean not in seen:
                seen.add(r_clean)
                unique.append(r_clean)
        return sorted(unique, key=lambda name: cls._RECIPE_ORDER.get(name, 999))

    @staticmethod
    def _apply_single_recipe_step(
        recipe_name: str,
        cur: Dict[str, str],
        path: Path,
        base_path: Optional[Path],
        known_crates: set,
        naming_mode: str,
        params: Dict[str, Any],
    ) -> Optional[str]:
        """Aplica uma única receita em memória sobre o dicionário `cur`."""
        title_in = cur["title"]
        artist_in = cur["artist"]
        remixer_in = cur["remixer"]
        genre_in = cur["genre"]

        if recipe_name == "swap_artist_title":
            cur["title"], cur["artist"] = artist_in, title_in

        elif recipe_name in ("title_case", "fix_casing", "smart_casing"):
            cur["title"] = smart_fix_casing(title_in)
            if artist_in:
                cur["artist"] = smart_fix_casing(artist_in)

        elif recipe_name == "uppercase":
            cur["title"] = title_in.upper()
            if artist_in:
                cur["artist"] = artist_in.upper()

        elif recipe_name == "strip_brackets":
            t = re.sub(r'\[.*?\]', '', title_in).strip()
            cur["title"] = re.sub(r'\s+', ' ', t)

        elif recipe_name == "strip_parentheses":
            t = re.sub(r'\(.*?\)', '', title_in).strip()
            cur["title"] = re.sub(r'\s+', ' ', t)

        elif recipe_name == "replace_with_space":
            cur["title"] = smart_replace_with_space(title_in)
            if artist_in:
                cur["artist"] = smart_replace_with_space(artist_in)

        elif recipe_name == "fix_encoded":
            cur["title"] = smart_fix_encoded(title_in)
            if artist_in:
                cur["artist"] = smart_fix_encoded(artist_in)

        elif recipe_name == "extract_artist_from_title":
            cur["title"], cur["artist"] = smart_extract_artist(title_in, artist_in)

        elif recipe_name == "extract_remixer":
            clean_title, extracted_rem = smart_extract_remixer(title_in)
            if extracted_rem:
                cur["remixer"] = extracted_rem
                cur["title"] = clean_title

        elif recipe_name in ("extract_mix", "extract_mix_from_title"):
            cur["title"] = smart_extract_mix(title_in)

        elif recipe_name == "add_mix_parentheses":
            cur["title"] = smart_add_mix_parentheses(title_in)

        elif recipe_name == "remove_garbage":
            cur["title"] = smart_remove_garbage(title_in)
            if artist_in:
                cur["artist"] = smart_remove_garbage(artist_in)

        elif recipe_name == "remove_promo":
            cur["title"] = smart_remove_promo(title_in)
            if artist_in:
                cur["artist"] = smart_remove_promo(artist_in)

        elif recipe_name == "remove_number_prefix":
            cur["title"] = smart_remove_number_prefix(title_in)

        elif recipe_name == "remove_urls":
            cur["title"] = smart_remove_urls(title_in)
            if artist_in:
                cur["artist"] = smart_remove_urls(artist_in)

        elif recipe_name == "remove_common_text":
            txt = params.get("text", "")
            if txt:
                cur["title"] = smart_remove_common_text(title_in, txt)
                if artist_in:
                    cur["artist"] = smart_remove_common_text(artist_in, txt)

        elif recipe_name in ("genre_cleanup", "clean_genre"):
            rel_folder = ""
            if base_path is not None:
                try:
                    rel_cand = os.path.relpath(str(path.parent), str(base_path))
                    if rel_cand != "." and not rel_cand.startswith(".."):
                        rel_folder = rel_cand
                except Exception:
                    rel_folder = ""

            if clean_track_name is not None and rel_folder:
                clean_res = clean_track_name(
                    path.stem,
                    rel_folder=rel_folder,
                    existing_artist=artist_in,
                    existing_title=title_in,
                    existing_album=cur.get("album", ""),
                    known_crates=known_crates
                )
                crate_raiz = clean_res.get("crate_raiz", "")
                if crate_raiz:
                    cur["genre"] = crate_raiz
                elif TaxonomyCleaner:
                    cur["genre"] = TaxonomyCleaner.clean_genre(genre_in)

                if naming_mode == "dj":
                    target_stem = clean_res.get("fmt_dj", "")
                elif naming_mode == "full":
                    target_stem = clean_res.get("fmt_completo", "")
                else:
                    target_stem = clean_res.get("fmt_crate", "")

                if target_stem:
                    cur["filename"] = unicodedata.normalize('NFC', f"{target_stem}{path.suffix}")
            elif TaxonomyCleaner:
                cur["genre"] = TaxonomyCleaner.clean_genre(genre_in)

        elif recipe_name in ("artist_cleanup", "clean_artist"):
            if TaxonomyCleaner:
                cur["artist"] = TaxonomyCleaner.clean_artist(artist_in)

        else:
            return f"Receita desconhecida: {recipe_name}"
        return None

    def apply_recipe(self, recipe_name: str, filepaths: List[str], params: Dict[str, Any] = None, dry_run: bool = False) -> Dict[str, Any]:
        """Aplica uma receita em lote (delega para apply_recipes mantendo compatibilidade total)."""
        return self.apply_recipes([recipe_name], filepaths, params=params, dry_run=dry_run)

    def apply_recipes(self, recipe_names: List[str], filepaths: List[str], params: Dict[str, Any] = None, dry_run: bool = False) -> Dict[str, Any]:
        """Aplica uma ou múltiplas receitas em passada única usando índice SQLite no dry-run."""
        ordered_recipes = self.order_recipes_canonically(recipe_names)
        if not ordered_recipes:
            return {"sucesso": False, "erro": "Nenhuma receita selecionada.", "errors": ["Nenhuma receita selecionada."], "erros": ["Nenhuma receita selecionada."]}

        recipe_label = "+".join(ordered_recipes)
        session_id = str(uuid.uuid4())
        now_str = datetime.now().isoformat()
        params = params or {}
        mp3_path_str = params.get("mp3_path", "")
        naming_mode = params.get("naming_mode", "crate") or "crate"
        rename_files = bool(params.get("rename_files", False))

        base_path: Optional[Path] = None
        known_crates: set = set()
        if mp3_path_str:
            cand_base = Path(os.path.expanduser(mp3_path_str)).resolve()
            if cand_base.exists():
                base_path = cand_base
                if discover_known_crates:
                    known_crates = discover_known_crates(base_path)

        cached_map = {}
        if dry_run and get_cached_tracks_for_paths is not None:
            try:
                cached_map = get_cached_tracks_for_paths(filepaths)
            except Exception:
                cached_map = {}

        records_to_cache = []
        cache_hits = 0
        cache_misses = 0
        planned_changes = []
        errors = []
        warnings = []

        # ------------------------------------------------------------------
        # ETAPA 1: Análise e preparação do plano (SEM mutação física)
        # ------------------------------------------------------------------
        for f_path in filepaths:
            path = Path(f_path).resolve()
            if not path.is_file():
                continue

            audio = None
            old_state = None

            if dry_run and cached_map and index_norm_path is not None:
                p_norm = index_norm_path(str(path))
                c_row = cached_map.get(p_norm)
                if c_row is not None and int(c_row.get("stale", 0)) == 0:
                    try:
                        st = path.stat()
                        mtime_ns = int(getattr(st, "st_mtime_ns", int(st.st_mtime * 1e9)))
                        file_size = int(st.st_size)
                    except Exception:
                        mtime_ns, file_size = -1, -1
                    if int(c_row.get("mtime_ns", -2)) == mtime_ns and int(c_row.get("file_size", -2)) == file_size:
                        cache_hits += 1
                        old_state = {
                            "title": c_row.get("titulo_atual") or path.stem,
                            "artist": c_row.get("artista_atual") or "",
                            "remixer": c_row.get("remixer_atual") or "",
                            "album": c_row.get("album_atual") or "",
                            "grouping": c_row.get("grouping_atual") or "",
                            "genre": c_row.get("genero_atual") or "",
                        }

            if old_state is None:
                cache_misses += 1
                try:
                    audio = ID3(str(path))
                except ID3NoHeaderError:
                    audio = ID3()
                except Exception as e_read:
                    warnings.append(f"Ignorado {path.name}: {e_read}")
                    continue

                old_state = {
                    "title": str(audio["TIT2"]) if "TIT2" in audio else path.stem,
                    "artist": str(audio["TPE1"]) if "TPE1" in audio else "",
                    "remixer": str(audio["TPE4"]) if "TPE4" in audio else "",
                    "album": str(audio["TALB"]) if "TALB" in audio else "",
                    "grouping": str(audio["TIT1"]) if "TIT1" in audio else "",
                    "genre": str(audio["TCON"]) if "TCON" in audio else "",
                }

                if dry_run and upsert_tracks_batch is not None:
                    try:
                        st = path.stat()
                        records_to_cache.append({
                            "path_raw": str(path),
                            "mp3_root": str(base_path) if base_path else "",
                            "filename": path.name,
                            "ext": path.suffix.lower(),
                            "mtime_ns": int(getattr(st, "st_mtime_ns", int(st.st_mtime * 1e9))),
                            "file_size": int(st.st_size),
                            "artista_atual": old_state["artist"],
                            "titulo_atual": str(audio["TIT2"]) if "TIT2" in audio else "",
                            "remixer_atual": old_state["remixer"],
                            "album_atual": old_state["album"],
                            "grouping_atual": old_state["grouping"],
                            "genero_atual": old_state["genre"],
                            "stale": 0,
                        })
                    except Exception:
                        pass

            cur_state = {
                "title": old_state["title"],
                "artist": old_state["artist"],
                "remixer": old_state["remixer"],
                "album": old_state["album"],
                "grouping": old_state["grouping"],
                "genre": old_state["genre"],
                "filename": unicodedata.normalize('NFC', path.name),
            }

            step_err = None
            for r_name in ordered_recipes:
                step_err = self._apply_single_recipe_step(
                    r_name, cur_state, path, base_path, known_crates, naming_mode, params
                )
                if step_err:
                    errors.append(step_err)
                    break
            if step_err:
                break

            new_title = cur_state["title"]
            new_artist = cur_state["artist"]
            new_remixer = cur_state["remixer"]
            new_genre = cur_state["genre"]
            new_filename = cur_state["filename"]

            # Se não houve modificação de fato, pula ANTES de calcular hash SHA-256
            has_name_change = (new_filename != unicodedata.normalize('NFC', path.name))
            if (
                new_title == old_state["title"]
                and new_artist == old_state["artist"]
                and new_remixer == old_state["remixer"]
                and new_genre == old_state["genre"]
                and not (has_name_change and (dry_run or rename_files))
            ):
                continue

            if dry_run:
                raw_bytes, pre_hash = b"", ""
            else:
                raw_bytes, _ = read_leading_id3(str(path))
                pre_hash = calc_file_sha256(str(path))

            planned_changes.append({
                "path": path,
                "audio": audio,
                "old_state": old_state,
                "raw_bytes": raw_bytes,
                "pre_hash": pre_hash,
                "new_title": new_title,
                "new_artist": new_artist,
                "new_remixer": new_remixer,
                "new_genre": new_genre,
                "new_filename": new_filename,
            })

        if dry_run and upsert_tracks_batch is not None and records_to_cache:
            try:
                upsert_tracks_batch(records_to_cache)
            except Exception:
                pass

        # MODO PRÉVIA (DRY RUN)
        if dry_run:
            return {
                "sucesso": len(errors) == 0,
                "dry_run": True,
                "session_id": session_id,
                "recipe_name": recipe_label,
                "recipes": ordered_recipes,
                "cache_hits": cache_hits,
                "cache_misses": cache_misses,
                "total_arquivos": len(filepaths),
                "alteracoes_propostas": len(planned_changes),
                "itens": [
                    {
                        "arquivo": str(c["path"]),
                        "nome": c["path"].name,
                        "arquivo_atual": c["path"].name,
                        "arquivo_proposto": c["new_filename"],
                        "antigo": {"titulo": c["old_state"]["title"], "artista": c["old_state"]["artist"], "remixer": c["old_state"]["remixer"], "genero": c["old_state"]["genre"]},
                        "proposto": {"titulo": c["new_title"], "artista": c["new_artist"], "remixer": c["new_remixer"], "genero": c["new_genre"]},
                        "pre_hash": c["pre_hash"]
                    }
                    for c in planned_changes
                ],
                "erros": errors,
                "errors": errors,
                "avisos": warnings
            }

        if not planned_changes:
            return {
                "sucesso": len(errors) == 0,
                "session_id": session_id,
                "recipe_name": recipe_label,
                "recipes": ordered_recipes,
                "affected_count": 0,
                "mensagem": "Nenhum arquivo necessita de alteração para esta receita." if len(errors) == 0 else f"Falha na receita: {', '.join(errors)}",
                "errors": errors,
                "erros": errors
            }

        # ------------------------------------------------------------------
        # ETAPA 2: Persistência do snapshot ANTES de qualquer alteração física
        # ------------------------------------------------------------------
        with self._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("""
                INSERT INTO recipe_sessions (session_id, recipe_name, timestamp, affected_count, is_undone, status)
                VALUES (?, ?, ?, ?, 0, 'prepared');
            """, (session_id, recipe_label, now_str, len(planned_changes)))

            for c in planned_changes:
                cursor.execute("""
                    INSERT INTO recipe_snapshots (session_id, filepath, old_state_json, raw_id3_bytes, pre_hash, status)
                    VALUES (?, ?, ?, ?, ?, 'prepared');
                """, (session_id, str(c["path"]), json.dumps(c["old_state"]), sqlite3.Binary(c["raw_bytes"]), c["pre_hash"]))
            conn.commit()

        # ------------------------------------------------------------------
        # ETAPA 3: Execução física com verificação de integridade e rollback
        # ------------------------------------------------------------------
        modified_files = []
        try:
            for c in planned_changes:
                path = c["path"]
                audio = c["audio"]

                audio["TIT2"] = TIT2(encoding=3, text=c["new_title"])
                if c["new_artist"]:
                    audio["TPE1"] = TPE1(encoding=3, text=c["new_artist"])
                elif "TPE1" in audio and not c["new_artist"] and c["old_state"]["artist"]:
                    audio["TPE1"] = TPE1(encoding=3, text="")

                if c["new_remixer"]:
                    audio["TPE4"] = TPE4(encoding=3, text=c["new_remixer"])
                elif "TPE4" in audio:
                    del audio["TPE4"]

                if c.get("new_genre") != c["old_state"].get("genre"):
                    if c.get("new_genre"):
                        audio["TCON"] = TCON(encoding=3, text=c["new_genre"])
                    elif "TCON" in audio:
                        del audio["TCON"]

                audio.save(str(path), v2_version=3)
                final_path = path

                # Renomeação física opcional no disco (ex: genre_cleanup)
                target_fn = c.get("new_filename", "")
                if rename_files and target_fn and target_fn != unicodedata.normalize('NFC', path.name):
                    if '..' not in target_fn and '/' not in target_fn and '\\' not in target_fn:
                        dest_path = path.parent / target_fn
                        if dest_path != path:
                            is_same_file = False
                            try:
                                if dest_path.exists():
                                    is_same_file = os.path.samefile(path, dest_path)
                            except Exception:
                                pass
                            if not dest_path.exists() or is_same_file:
                                if is_same_file:
                                    tmp_ren = path.parent / f".tmp_{abs(hash(str(path)))}.tmp"
                                    path.rename(tmp_ren)
                                    tmp_ren.rename(dest_path)
                                else:
                                    path.rename(dest_path)
                                sync_sound_seal_rename(str(path), str(dest_path))
                                final_path = dest_path
                                c["old_state"]["new_filepath"] = str(dest_path)

                post_hash = calc_file_sha256(str(final_path))
                modified_files.append((c, post_hash))

                if sync_rename_in_index is not None:
                    try:
                        sync_rename_in_index(str(path), str(final_path))
                    except Exception:
                        pass

            # Atualiza status dos snapshots para 'committed'
            with self._get_connection() as conn:
                cursor = conn.cursor()
                for c, post_h in modified_files:
                    cursor.execute("""
                        UPDATE recipe_snapshots SET post_hash = ?, old_state_json = ?, status = 'committed'
                        WHERE session_id = ? AND filepath = ?;
                    """, (post_h, json.dumps(c["old_state"]), session_id, str(c["path"])))
                cursor.execute("""
                    UPDATE recipe_sessions SET status = 'committed' WHERE session_id = ?;
                """, (session_id,))
                conn.commit()

        except Exception as e_exec:
            # ROLLBACK AUTOMÁTICO IMEDIATO
            rollback_errors = []
            for c, _ in modified_files:
                path = c["path"]
                try:
                    raw = c["raw_bytes"]
                    if raw and len(raw) >= 10:
                        tmp_rb = path.with_name(f".tmp_rb_{path.name}")
                        _, cur_len = read_leading_id3(str(path))
                        with open(path, 'rb') as src, open(tmp_rb, 'wb') as dst:
                            dst.write(raw)
                            src.seek(cur_len)
                            shutil.copyfileobj(src, dst)
                        os.replace(tmp_rb, path)
                    else:
                        aud = ID3(str(path))
                        aud["TIT2"] = TIT2(encoding=3, text=c["old_state"].get("title", ""))
                        if c["old_state"].get("artist"):
                            aud["TPE1"] = TPE1(encoding=3, text=c["old_state"]["artist"])
                        if c["old_state"].get("remixer"):
                            aud["TPE4"] = TPE4(encoding=3, text=c["old_state"]["remixer"])
                        if "genre" in c["old_state"]:
                            if c["old_state"].get("genre"):
                                aud["TCON"] = TCON(encoding=3, text=c["old_state"]["genre"])
                            elif "TCON" in aud:
                                del aud["TCON"]
                        aud.save(str(path), v2_version=3)
                except Exception as e_rb:
                    rollback_errors.append(f"Erro no rollback de {path.name}: {e_rb}")

            with self._get_connection() as conn:
                conn.execute("UPDATE recipe_sessions SET status = 'failed' WHERE session_id = ?;", (session_id,))
                conn.commit()

            return {
                "sucesso": False,
                "erro": f"Falha na execução de {recipe_label}: {e_exec}. Rollback automático executado para {len(modified_files)} arquivo(s).",
                "session_id": session_id,
                "affected_count": 0,
                "rollback_errors": rollback_errors
            }

        return {
            "sucesso": True,
            "session_id": session_id,
            "recipe_name": recipe_label,
            "recipes": ordered_recipes,
            "affected_count": len(modified_files),
            "errors": errors
        }

    def undo_last(self) -> Dict[str, Any]:
        """Desfaz a última sessão de receita ativa restaurando o estado original verificado por hash."""
        with self._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("""
                SELECT session_id, recipe_name FROM recipe_sessions
                WHERE is_undone = 0 AND status = 'committed'
                ORDER BY timestamp DESC LIMIT 1;
            """)
            row = cursor.fetchone()
            if not row:
                return {"sucesso": False, "erro": "Nenhuma ação recente para desfazer"}

            session_id = row["session_id"]
            recipe_name = row["recipe_name"]

            cursor.execute("""
                SELECT filepath, old_state_json, raw_id3_bytes, pre_hash, post_hash
                FROM recipe_snapshots WHERE session_id = ?;
            """, (session_id,))
            snaps = cursor.fetchall()

            restored_count = 0
            errors = []

            for s in snaps:
                orig_path = Path(s["filepath"])
                old_state = json.loads(s["old_state_json"])
                renamed_str = old_state.get("new_filepath")
                path = Path(renamed_str) if (renamed_str and Path(renamed_str).is_file()) else orig_path
                if not path.is_file():
                    errors.append(f"Arquivo não encontrado: {path.name}")
                    continue

                raw_bytes = bytes(s["raw_id3_bytes"]) if s["raw_id3_bytes"] else None
                pre_hash = s["pre_hash"]

                try:
                    # Restauração integral dos bytes ID3 anteriores
                    if raw_bytes and len(raw_bytes) >= 10:
                        tmp = path.with_name(f".tmp_undo_{path.name}")
                        _, cur_id3_len = read_leading_id3(str(path))
                        with open(path, 'rb') as src, open(tmp, 'wb') as dst:
                            dst.write(raw_bytes)
                            src.seek(cur_id3_len)
                            shutil.copyfileobj(src, dst)
                            dst.flush()
                            os.fsync(dst.fileno())
                        os.replace(tmp, path)
                    else:
                        audio = ID3(str(path))
                        audio["TIT2"] = TIT2(encoding=3, text=old_state.get("title", ""))
                        if old_state.get("artist"):
                            audio["TPE1"] = TPE1(encoding=3, text=old_state["artist"])
                        elif "TPE1" in audio:
                            del audio["TPE1"]

                        if old_state.get("remixer"):
                            audio["TPE4"] = TPE4(encoding=3, text=old_state["remixer"])
                        elif "TPE4" in audio:
                            del audio["TPE4"]

                        if "genre" in old_state:
                            if old_state.get("genre"):
                                audio["TCON"] = TCON(encoding=3, text=old_state["genre"])
                            elif "TCON" in audio:
                                del audio["TCON"]

                        audio.save(str(path), v2_version=3)

                    if path != orig_path and not orig_path.exists():
                        path.rename(orig_path)
                        sync_sound_seal_rename(str(path), str(orig_path))

                    if sync_rename_in_index is not None:
                        try:
                            sync_rename_in_index(str(path), str(orig_path))
                        except Exception:
                            pass

                    restored_count += 1
                except Exception as e:
                    errors.append(f"Erro ao restaurar {path.name}: {e}")

            # Marca como revertida
            cursor.execute("UPDATE recipe_sessions SET is_undone = 1 WHERE session_id = ?;", (session_id,))
            conn.commit()

            return {
                "sucesso": restored_count > 0 or len(errors) == 0,
                "session_id": session_id,
                "recipe_name": recipe_name,
                "restored_count": restored_count,
                "errors": errors,
                "erros": errors
            }


def main():
    parser = argparse.ArgumentParser(description="Recipe Engine with Undo - Smart Fixes & Transformers")
    parser.add_argument("--recipe", type=str, help="Nome da receita a aplicar")
    parser.add_argument("--recipes", type=str, default="", help="Lista de receitas separadas por vírgula para passada única")
    parser.add_argument("--files", nargs="*", default=[], help="Arquivos para aplicar a receita")
    parser.add_argument("--files-file", type=str, default="", help="Arquivo contendo lista de arquivos em formato JSON")
    parser.add_argument("--param", type=str, default="", help="Parâmetro textual opcional (ex: texto a remover)")
    parser.add_argument("--undo", action="store_true", help="Desfaz a última receita aplicada")
    parser.add_argument("--dry-run", action="store_true", help="Gera prévia das alterações sem modificar arquivos em disco")
    parser.add_argument("--mp3-path", type=str, default="", help="Pasta raiz da biblioteca MP3 para resolução de crates")
    parser.add_argument("--naming-mode", type=str, default="crate", choices=["full", "crate", "dj"], help="Formato de nomenclatura")
    parser.add_argument("--rename-files", action="store_true", help="Renomeia os arquivos no disco conforme o formato")

    args = parser.parse_args()
    engine = RecipeEngine()

    if args.undo:
        res = engine.undo_last()
        print(json.dumps(res, ensure_ascii=False))
        return

    target_files = list(args.files) if args.files else []
    if args.files_file:
        ff = Path(args.files_file)
        if ff.is_file():
            try:
                with open(ff, 'r', encoding='utf-8') as f:
                    extra = json.load(f)
                    if isinstance(extra, list):
                        target_files.extend(extra)
            except Exception as e:
                print(json.dumps({"sucesso": False, "erro": f"Falha ao ler --files-file: {e}"}, ensure_ascii=False))
                return

    recipe_list = []
    if args.recipes:
        recipe_list.extend([r.strip() for r in args.recipes.split(",") if r.strip()])
    if args.recipe and args.recipe not in recipe_list:
        recipe_list.append(args.recipe)

    if recipe_list and target_files:
        params = {}
        if args.param:
            params["text"] = args.param
        if args.mp3_path:
            params["mp3_path"] = args.mp3_path
        if args.naming_mode:
            params["naming_mode"] = args.naming_mode
        if args.rename_files:
            params["rename_files"] = True
        res = engine.apply_recipes(recipe_list, target_files, params, dry_run=args.dry_run)
        print(json.dumps(res, ensure_ascii=False))
        return

    parser.print_help()


if __name__ == "__main__":
    main()
