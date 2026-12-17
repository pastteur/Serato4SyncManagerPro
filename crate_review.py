#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
================================================================================
SERATO 5 SYNC MANAGER PRO - REVISÃO EM BLOCOS DE CRATES (crate_review.py)
================================================================================
- Leitura paralela e cache SQLite incremental (~/.serato_crate_review.sqlite)
- Decomposição em 5 blocos editáveis: Artista, Título, Remixer, Comentário, Gênero
- Auditoria de consistência entre Nome do Arquivo <-> Tags ID3v2.3
- Gravação atômica tripla:
  1. Renomeação segura do arquivo no disco (case-safe APFS)
  2. Gravação estrita em ID3v2.3 com journal/rollback (preservando Serato Markers2)
  3. Relink atômico de todas as .crates afetadas via write_crate_atomic
================================================================================
"""

import os
import re
import sys

sys.dont_write_bytecode = True
import json
import uuid
import sqlite3
import argparse
import unicodedata
from concurrent.futures import ThreadPoolExecutor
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
    from mutagen.id3 import ID3, TPE1, TIT2, COMM, TCON
except ImportError:
    mutagen = None
    ID3 = None

from crate_ops import library_root_for, write_crate_atomic
from serato_macos_app import ler_faixas_crate_binaria

REVIEW_DB_PATH = Path.home() / ".serato_crate_review.sqlite"

_REMIX_KEYWORDS_RE = re.compile(
    r"\b(remix|rmx|mix|extended|radio\s*edit|club|dub|vip|bootleg|mashup|edit|"
    r"rework|flip|refix|instrumental|acapella|acappella|ao\s*vivo|live|acoustic|"
    r"ac[uú]stico|unplugged|desplugado|pot[\s-]*pourri|medley|vers[aã]o|b[oô]nus|"
    r"demo|ensaio|vinheta|dj\s*tool|intro|outro|clean|dirty|short|version|original)\b",
    re.IGNORECASE,
)
_TRAILING_VERSION_RE = re.compile(
    r"\s+(?:-+\s*)?((?:ao\s+vivo(?:\s+em\s+[^-()\[\]]+)?|ac[uú]stico|unplugged|"
    r"desplugado|pot[\s-]+pourri|medley|extended(?:\s+mix)?|radio\s+edit|"
    r"club\s+mix|instrumental|acapella|acappella|vers[aã]o\s+[^-()\[\]]+|"
    r"[\w\s]+?\s+(?:remix|rmx|bootleg|mashup|vip|edit|rework|flip)))$",
    re.IGNORECASE,
)
_BAD_FS_RE = re.compile(r'[*?:"<>|\\/\x00-\x1f\x7f]')


def _open_review_db() -> Optional[sqlite3.Connection]:
    try:
        db_path = Path(os.environ.get("SERATO_CRATE_REVIEW_DB", "").strip() or REVIEW_DB_PATH)
        db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(db_path), timeout=15.0)
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA synchronous=NORMAL;")
        conn.execute("""
            CREATE TABLE IF NOT EXISTS review_state (
                path_norm TEXT PRIMARY KEY,
                mtime_ns INTEGER NOT NULL DEFAULT 0,
                file_size INTEGER NOT NULL DEFAULT 0,
                reviewed INTEGER NOT NULL DEFAULT 0,
                id3_artist TEXT NOT NULL DEFAULT '',
                id3_title TEXT NOT NULL DEFAULT '',
                id3_comment TEXT NOT NULL DEFAULT '',
                id3_genre TEXT NOT NULL DEFAULT '',
                updated_at TEXT NOT NULL DEFAULT ''
            );
        """)
        conn.commit()
        return conn
    except Exception:
        return None


def _resolve_unicode_path(raw_p: str) -> Optional[Path]:
    raw = os.path.expanduser(str(raw_p))
    for variant in (raw, unicodedata.normalize("NFC", raw), unicodedata.normalize("NFD", raw)):
        cand = Path(variant)
        if cand.is_file():
            return cand
    return None


def _file_sig(p: Path) -> tuple:
    try:
        st = p.stat()
        return int(getattr(st, "st_mtime_ns", int(st.st_mtime * 1_000_000_000))), int(st.st_size)
    except OSError:
        return 0, 0


def _split_parens_and_brackets(text: str):
    """Extrai blocos (...) e [...] de um texto e retorna (base_limpa, remixers, comentarios)."""
    remixers: List[str] = []
    comments: List[str] = []

    def _repl_paren(m):
        inner = m.group(1).strip()
        if not inner:
            return ""
        if _REMIX_KEYWORDS_RE.search(inner):
            remixers.append(inner)
        else:
            comments.append(inner)
        return ""

    def _repl_bracket(m):
        inner = m.group(1).strip()
        if inner:
            comments.append(inner)
        return ""

    cleaned = re.sub(r"\(([^()]+)\)", _repl_paren, text)
    cleaned = re.sub(r"\[([^\[\]]+)\]", _repl_bracket, cleaned)
    cleaned = re.sub(r"\s{2,}", " ", cleaned).strip(" -_")
    # Também extrai sufixos de versão sem parênteses no final do título (ex: "... Ao Vivo", "... Acústico")
    m_trail = _TRAILING_VERSION_RE.search(cleaned)
    if m_trail:
        trail_ver = m_trail.group(1).strip()
        base_candidate = cleaned[:m_trail.start()].strip(" -_")
        if base_candidate:
            cleaned = base_candidate
            remixers.append(trail_ver)
    return cleaned, " / ".join(remixers), " / ".join(comments)


def _parse_filename_tokens(stem: str) -> Dict[str, str]:
    """Decompõe o nome do arquivo em Artista, Título, Remixer e Comentário."""
    s = re.sub(r"^\s*\d{1,3}\s*[-._]\s*", "", stem.strip())
    if " - " in s:
        parts = s.split(" - ", 1)
        raw_artist = parts[0].strip()
        raw_rest = parts[1].strip()
    else:
        raw_artist = ""
        raw_rest = s

    title_clean, remixer, comment = _split_parens_and_brackets(raw_rest)
    # Se houver sufixo "- Algum Remix" após o título
    if " - " in title_clean and _REMIX_KEYWORDS_RE.search(title_clean.split(" - ", 1)[1]):
        t_main, t_extra = title_clean.split(" - ", 1)
        title_clean = t_main.strip()
        remixer = f"{remixer} / {t_extra.strip()}".strip(" /") if remixer else t_extra.strip()

    return {
        "artist": raw_artist,
        "title": title_clean,
        "remixer": remixer,
        "comment": comment,
    }


def _read_id3_fields(p: Path) -> Dict[str, str]:
    res = {"artist": "", "title": "", "comment": "", "genre": ""}
    if mutagen is None or not p.is_file():
        return res
    try:
        audio = mutagen.File(str(p))
        if audio is None or not getattr(audio, "tags", None):
            return res
        tags = audio.tags

        def _get_first(keys):
            for k in keys:
                if k in tags:
                    v = tags[k]
                    if hasattr(v, "text") and v.text:
                        return str(v.text[0]).strip()
                    if isinstance(v, (list, tuple)) and v:
                        return str(v[0]).strip()
                    return str(v).strip()
            return ""

        res["artist"] = _get_first(("TPE1", "artist", "\xa9ART"))
        res["title"] = _get_first(("TIT2", "title", "\xa9nam"))
        res["genre"] = _get_first(("TCON", "genre", "\xa9gen"))

        # Comentário ID3 (COMM::eng, COMM::por, COMM::, etc.)
        if isinstance(tags, ID3):
            for k, frame in tags.items():
                if k.startswith("COMM"):
                    txt = getattr(frame, "text", None)
                    if txt:
                        res["comment"] = str(txt[0]).strip()
                        break
        else:
            res["comment"] = _get_first(("comment", "\xa9cmt"))
    except Exception:
        pass
    return res


def _norm_cmp(text: str) -> str:
    return re.sub(r"\s+", " ", unicodedata.normalize("NFC", (text or "").strip().lower()))


def _inspect_one_review_track(p: Path, crate_name: str, cached_row: Optional[tuple]) -> Dict[str, Any]:
    p_norm = unicodedata.normalize("NFC", str(p))
    mtime_ns, sz = _file_sig(p)
    reviewed = bool(cached_row[3]) if cached_row is not None else False

    if cached_row is not None and cached_row[1] == mtime_ns and cached_row[2] == sz:
        id3_fields = {
            "artist": cached_row[4] or "",
            "title": cached_row[5] or "",
            "comment": cached_row[6] or "",
            "genre": cached_row[7] or "",
        }
        cache_hit = True
    else:
        id3_fields = _read_id3_fields(p)
        cache_hit = False

    fn_tokens = _parse_filename_tokens(p.stem)
    # Combina ID3 com o que foi extraído do arquivo
    id3_title_base, id3_remixer, id3_paren_comment = _split_parens_and_brackets(id3_fields["title"])

    artist = id3_fields["artist"] or fn_tokens["artist"]
    title = id3_title_base or fn_tokens["title"]
    remixer = fn_tokens["remixer"] or id3_remixer
    comment = id3_fields["comment"] or fn_tokens["comment"] or id3_paren_comment
    genre = id3_fields["genre"] or crate_name

    # Consistência Arquivo <-> ID3
    if not artist or not title or _BAD_FS_RE.search(p.name):
        consistency = "missing"
    elif (
        _norm_cmp(fn_tokens["artist"]) != _norm_cmp(id3_fields["artist"])
        or _norm_cmp(fn_tokens["title"]) != _norm_cmp(id3_title_base)
    ):
        consistency = "divergent"
    else:
        consistency = "ok"

    return {
        "caminho_abs": p_norm,
        "arquivo": p.name,
        "ext": p.suffix.lower() or ".mp3",
        "artist": artist,
        "title": title,
        "remixer": remixer,
        "comment": comment,
        "genre": genre,
        "id3_artist": id3_fields["artist"],
        "id3_title": id3_fields["title"],
        "id3_comment": id3_fields["comment"],
        "id3_genre": id3_fields["genre"],
        "fn_artist": fn_tokens["artist"],
        "fn_title": fn_tokens["title"],
        "consistency": consistency,
        "reviewed": reviewed,
        "_cache_tuple": None if cache_hit else (
            p_norm, mtime_ns, sz, 1 if reviewed else 0,
            id3_fields["artist"], id3_fields["title"], id3_fields["comment"], id3_fields["genre"],
            datetime.now().isoformat(timespec="seconds"),
        ),
    }


def inspect_crate_tracks_for_review(paths: List[str], crate_name: str = "") -> Dict[str, Any]:
    conn = _open_review_db()
    cache_map: Dict[str, tuple] = {}
    if conn is not None:
        try:
            cur = conn.execute(
                "SELECT path_norm, mtime_ns, file_size, reviewed, id3_artist, id3_title, id3_comment, id3_genre FROM review_state;"
            )
            cache_map = {r[0]: r for r in cur.fetchall()}
        except Exception:
            cache_map = {}

    path_objs = [Path(os.path.expanduser(str(p))) for p in paths]
    if len(path_objs) > 24:
        is_ext = any(str(p).startswith("/Volumes/") for p in path_objs[:3])
        workers = 4 if is_ext else min(8, max(2, os.cpu_count() or 4))
        with ThreadPoolExecutor(max_workers=workers) as pool:
            items = list(pool.map(
                lambda p: _inspect_one_review_track(
                    p, crate_name, cache_map.get(unicodedata.normalize("NFC", str(p)))
                ),
                path_objs,
                chunksize=16,
            ))
    else:
        items = [
            _inspect_one_review_track(p, crate_name, cache_map.get(unicodedata.normalize("NFC", str(p))))
            for p in path_objs
        ]

    upserts = [it.pop("_cache_tuple") for it in items if it.get("_cache_tuple") is not None]
    for it in items:
        it.pop("_cache_tuple", None)

    if conn is not None and upserts:
        try:
            conn.executemany("""
                INSERT INTO review_state (
                    path_norm, mtime_ns, file_size, reviewed,
                    id3_artist, id3_title, id3_comment, id3_genre, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(path_norm) DO UPDATE SET
                    mtime_ns=excluded.mtime_ns,
                    file_size=excluded.file_size,
                    id3_artist=excluded.id3_artist,
                    id3_title=excluded.id3_title,
                    id3_comment=excluded.id3_comment,
                    id3_genre=excluded.id3_genre,
                    updated_at=excluded.updated_at;
            """, upserts)
            conn.commit()
        except Exception:
            pass

    if conn is not None:
        try:
            conn.close()
        except Exception:
            pass

    return {
        "sucesso": True,
        "total": len(items),
        "items": items,
    }


def _relink_crates(serato_dir: Optional[str], replacements: List[tuple]) -> int:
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

    updated = 0
    for crate in sorted(subs.glob("*.crate")):
        try:
            _, faixas, outros, header = ler_faixas_crate_binaria(crate)
            changed = False
            novas = []
            for rel in faixas:
                norm = unicodedata.normalize("NFC", rel.replace("\\", "/")).lstrip("/")
                if norm in rel_map:
                    novas.append(rel_map[norm])
                    changed = True
                else:
                    novas.append(rel)
            if changed:
                res = write_crate_atomic(
                    crate, novas, header_antigo=header, outros_blocos=outros,
                    action_name="crate_review_relink",
                )
                if res.get("sucesso"):
                    updated += 1
        except Exception:
            continue
    return updated


def _build_review_filename(
    artist: str,
    full_title: str,
    comment: str,
    genre: str,
    append_crate_suffix: bool,
    fallback_stem: str,
    ext: str,
    collision_tag: str = "",
) -> str:
    base_name = f"{artist} - {full_title}" if artist and full_title else (full_title or artist or fallback_stem)
    if comment:
        base_name = f"{base_name} [{comment}]"
    if collision_tag:
        base_name = f"{base_name} {collision_tag}"
    if append_crate_suffix and genre:
        clean_crate = _BAD_FS_RE.sub("", genre.split(">")[0].strip())
        if clean_crate and not base_name.lower().endswith(f" - {clean_crate.lower()}"):
            base_name = f"{base_name} - {clean_crate}"
    base_name = re.sub(r"\s{2,}", " ", base_name).strip(" .")
    return f"{base_name}{ext}"


def _get_audio_bitrate_kbps(src: Path) -> Optional[int]:
    if mutagen is None:
        return None
    try:
        audio = mutagen.File(str(src))
        if audio is not None and getattr(audio, "info", None) is not None:
            br = int(getattr(audio.info, "bitrate", 0) or 0)
            if br > 0:
                return br // 1000
    except Exception:
        pass
    return None


def _resolve_collision_candidate(
    src: Path,
    artist: str,
    full_title: str,
    comment: str,
    genre: str,
    append_crate_suffix: bool,
    collision_mode: str,
) -> Optional[Path]:
    """
    Resolve o caminho de destino na MESMA pasta sem mover/excluir arquivos existentes.
    Retorna None se o nome já coincide com o arquivo atual (sem necessidade de renomear).
    """
    ext = src.suffix.lower()
    new_filename = _build_review_filename(
        artist, full_title, comment, genre, append_crate_suffix, src.stem, ext
    )
    if new_filename == src.name:
        return None

    cand = src.with_name(new_filename)
    if not cand.exists() or cand.resolve() == src.resolve():
        return cand

    mode = (collision_mode or "number").strip().lower()
    if mode == "block":
        raise RuntimeError(f"Já existe arquivo com o nome destino: {new_filename}")

    if mode == "bitrate":
        kbps = _get_audio_bitrate_kbps(src)
        br_tag = f"[{kbps}k]" if kbps else "[v2]"
        br_name = _build_review_filename(
            artist, full_title, comment, genre, append_crate_suffix, src.stem, ext, collision_tag=br_tag
        )
        if br_name == src.name:
            return None
        br_cand = src.with_name(br_name)
        if not br_cand.exists() or br_cand.resolve() == src.resolve():
            return br_cand
        for idx in range(2, 1000):
            alt_name = _build_review_filename(
                artist, full_title, comment, genre, append_crate_suffix, src.stem, ext, collision_tag=f"{br_tag} ({idx})"
            )
            if alt_name == src.name:
                return None
            alt_cand = src.with_name(alt_name)
            if not alt_cand.exists() or alt_cand.resolve() == src.resolve():
                return alt_cand

    for idx in range(2, 1000):
        alt_name = _build_review_filename(
            artist, full_title, comment, genre, append_crate_suffix, src.stem, ext, collision_tag=f"({idx})"
        )
        if alt_name == src.name:
            return None
        alt_cand = src.with_name(alt_name)
        if not alt_cand.exists() or alt_cand.resolve() == src.resolve():
            return alt_cand

    raise RuntimeError(f"Muitas duplicatas na pasta para: {new_filename}")


def apply_crate_review_batch(
    items: List[Dict[str, Any]],
    serato_dir: Optional[str] = None,
    sync_mode: str = "both",
    mark_reviewed: bool = True,
    append_crate_suffix: bool = False,
    collision_mode: str = "number",
) -> Dict[str, Any]:
    """
    Aplica edições dos bloquinhos:
    - sync_mode='both': grava ID3v2.3 (com journal) + renomeia arquivo + relinka .crates
    - sync_mode='id3': grava apenas ID3v2.3
    - sync_mode='file': renomeia apenas arquivo + relinka .crates
    """
    conn = _open_review_db()
    aplicadas = 0
    erros = 0
    replacements: List[tuple] = []
    resultados: List[Dict[str, Any]] = []

    for entry in items:
        raw_p = entry.get("caminho_abs", "")
        src = _resolve_unicode_path(raw_p)
        if src is None:
            erros += 1
            resultados.append({"caminho_abs": str(raw_p), "sucesso": False, "erro": f"Arquivo não encontrado: {raw_p}"})
            continue

        artist = _BAD_FS_RE.sub("", (entry.get("artist") or "").strip())
        title = _BAD_FS_RE.sub("", (entry.get("title") or "").strip())
        remixer = _BAD_FS_RE.sub("", (entry.get("remixer") or "").strip())
        comment = _BAD_FS_RE.sub("", (entry.get("comment") or "").strip())
        genre = (entry.get("genre") or "").strip()

        full_title = f"{title} ({remixer})" if remixer else title

        try:
            # 1. Gravação ID3v2.3 segura com Journal
            id3_gravado = False
            if sync_mode in ("both", "id3") and src.suffix.lower() == ".mp3" and ID3 is not None:
                from journal import record_id3_before_change, record_operation_after
                op_id = record_id3_before_change(str(src), action="crate_review_blocks")
                try:
                    tags = ID3(str(src))
                except Exception:
                    tags = ID3()
                if artist:
                    tags.delall("TPE1")
                    tags.add(TPE1(encoding=3, text=artist))
                if full_title:
                    tags.delall("TIT2")
                    tags.add(TIT2(encoding=3, text=full_title))
                tags.delall("COMM")
                if comment:
                    tags.add(COMM(encoding=3, lang="eng", desc="", text=comment))
                if genre:
                    tags.delall("TCON")
                    tags.add(TCON(encoding=3, text=genre))
                tags.save(str(src), v2_version=3)
                record_operation_after(op_id, str(src))
                id3_gravado = True

            # 2. Renomeação segura no disco (sem alterar pasta)
            dst = src
            arquivo_renomeado = False
            if sync_mode in ("both", "file"):
                cand = _resolve_collision_candidate(
                    src,
                    artist=artist,
                    full_title=full_title,
                    comment=comment,
                    genre=genre,
                    append_crate_suffix=append_crate_suffix,
                    collision_mode=collision_mode,
                )
                if cand is not None:
                    tmp = src.with_name(f".tmp_rev_{uuid.uuid4().hex[:6]}{src.suffix.lower()}")
                    os.rename(str(src), str(tmp))
                    os.rename(str(tmp), str(cand))
                    dst = cand
                    arquivo_renomeado = True
                    replacements.append((str(src), str(dst)))

            # 3. Atualiza cache & marca como revisada
            if conn is not None:
                p_norm = unicodedata.normalize("NFC", str(dst))
                mtime_ns, sz = _file_sig(dst)
                conn.execute("""
                    INSERT INTO review_state (
                        path_norm, mtime_ns, file_size, reviewed,
                        id3_artist, id3_title, id3_comment, id3_genre, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(path_norm) DO UPDATE SET
                        mtime_ns=excluded.mtime_ns,
                        file_size=excluded.file_size,
                        reviewed=excluded.reviewed,
                        id3_artist=excluded.id3_artist,
                        id3_title=excluded.id3_title,
                        id3_comment=excluded.id3_comment,
                        id3_genre=excluded.id3_genre,
                        updated_at=excluded.updated_at;
                """, (
                    p_norm, mtime_ns, sz, 1 if mark_reviewed else 0,
                    artist, full_title, comment, genre,
                    datetime.now().isoformat(timespec="seconds"),
                ))

            aplicadas += 1
            resultados.append({
                "caminho_antigo": str(raw_p),
                "caminho_novo": unicodedata.normalize("NFC", str(dst)),
                "arquivo_novo": dst.name,
                "id3_gravado": id3_gravado,
                "arquivo_renomeado": arquivo_renomeado,
                "sucesso": True,
            })
        except Exception as exc:
            erros += 1
            resultados.append({"caminho_abs": str(src), "sucesso": False, "erro": str(exc)})

    if conn is not None:
        try:
            conn.commit()
            conn.close()
        except Exception:
            pass

    crates_atualizadas = _relink_crates(serato_dir, replacements)
    return {
        "sucesso": True,
        "aplicadas": aplicadas,
        "erros": erros,
        "crates_atualizadas": crates_atualizadas,
        "resultados": resultados,
    }


def set_review_marks(paths: List[str], reviewed: bool = True) -> Dict[str, Any]:
    conn = _open_review_db()
    if conn is None:
        return {"sucesso": False, "erro": "Falha ao abrir banco de revisão"}
    now = datetime.now().isoformat(timespec="seconds")
    rows = []
    for raw_p in paths:
        p = Path(os.path.expanduser(str(raw_p)))
        p_norm = unicodedata.normalize("NFC", str(p))
        mtime_ns, sz = _file_sig(p)
        rows.append((p_norm, mtime_ns, sz, 1 if reviewed else 0, now))
    try:
        conn.executemany("""
            INSERT INTO review_state (path_norm, mtime_ns, file_size, reviewed, updated_at)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(path_norm) DO UPDATE SET
                reviewed=excluded.reviewed,
                updated_at=excluded.updated_at;
        """, rows)
        conn.commit()
        conn.close()
    except Exception as exc:
        return {"sucesso": False, "erro": str(exc)}
    return {"sucesso": True, "atualizadas": len(rows), "reviewed": reviewed}


def get_review_marks() -> Dict[str, Any]:
    conn = _open_review_db()
    if conn is None:
        return {"sucesso": True, "reviewed_paths": []}
    try:
        cur = conn.execute("SELECT path_norm FROM review_state WHERE reviewed = 1;")
        paths = [r[0] for r in cur.fetchall()]
        conn.close()
        return {"sucesso": True, "reviewed_paths": paths}
    except Exception:
        return {"sucesso": True, "reviewed_paths": []}


def main():
    parser = argparse.ArgumentParser(description="Serato 5 Sync Manager Pro - Revisão em Blocos")
    parser.add_argument("--inspect-json", type=str, default="", help="JSON com lista de caminhos para inspecionar")
    parser.add_argument("--crate-name", type=str, default="", help="Nome da crate atual")
    parser.add_argument("--apply-json", type=str, default="", help="JSON com edições de blocos para aplicar")
    parser.add_argument("--serato", type=str, default="", help="Pasta _Serato_")
    parser.add_argument("--sync-mode", type=str, default="both", choices=["both", "id3", "file"])
    parser.add_argument("--append-crate-suffix", action="store_true", help="Inclui ' - <Crate>' ao final do nome do arquivo")
    parser.add_argument("--collision-mode", type=str, default="number", choices=["number", "bitrate", "block"])
    parser.add_argument("--mark-json", type=str, default="", help="JSON com caminhos para marcar/desmarcar revisão")
    parser.add_argument("--reviewed", type=int, default=1, help="1 para revisada, 0 para pendente")
    parser.add_argument("--get-marks", action="store_true", help="Lista caminhos já validados")
    args = parser.parse_args()

    if args.inspect_json:
        paths = json.loads(Path(args.inspect_json).read_text(encoding="utf-8"))
        res = inspect_crate_tracks_for_review(paths, crate_name=args.crate_name)
        print(json.dumps(res, ensure_ascii=False))
        sys.exit(0)

    if args.apply_json:
        items = json.loads(Path(args.apply_json).read_text(encoding="utf-8"))
        res = apply_crate_review_batch(
            items,
            serato_dir=args.serato or None,
            sync_mode=args.sync_mode,
            append_crate_suffix=args.append_crate_suffix,
            collision_mode=args.collision_mode,
        )
        print(json.dumps(res, ensure_ascii=False))
        sys.exit(0)

    if args.get_marks:
        res = get_review_marks()
        print(json.dumps(res, ensure_ascii=False))
        sys.exit(0)

    if args.mark_json:
        paths = json.loads(Path(args.mark_json).read_text(encoding="utf-8"))
        res = set_review_marks(paths, reviewed=bool(args.reviewed))
        print(json.dumps(res, ensure_ascii=False))
        sys.exit(0)

    parser.print_help()


if __name__ == "__main__":
    main()
