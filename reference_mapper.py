#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Mapa de Ligações (Reference Mapper) para Serato 5 Sync Manager Pro.

Inspeciona todas as referências ativas em `.crate`s e `database V2`,
identifica caminhos fora da pasta oficial, propõe novos caminhos
na biblioteca oficial e permite relink lógico ou remoção seletiva
de ligações sem tocar nos arquivos de áudio locais.
"""

import argparse
import json
import os
import re
import sys
import unicodedata
from collections import defaultdict
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

from crate_ops import (
    calc_crate_sha256,
    read_and_validate_crate_full,
    write_crate_atomic,
)
from serato_binary import normalizar_nfc, parse_database_v2_blocks
from sound_seal import (
    _apply_logical_relink_batch,
    compute_audio_seal,
    get_serato_target_path,
    norm_key,
    remove_from_database_v2,
    resolve_serato_dir,
    resolve_serato_path,
)

AUDIO_EXTS = {".mp3", ".flac", ".wav", ".aiff", ".aif", ".m4a", ".ogg", ".aac", ".alac"}
BACKUP_KEYWORDS = (
    "duplicate",
    "duplicada",
    "duplicadas",
    "bkp",
    "backup",
    "copia",
    "cópia",
    "copy",
    "trash",
    "lixeira",
    "old",
)


def _normalize_stem(name: str) -> str:
    """Normaliza nome de arquivo para comparação tolerante."""
    stem = Path(name).stem
    stem = unicodedata.normalize("NFKD", stem)
    stem = "".join(c for c in stem if not unicodedata.combining(c))
    stem = stem.lower()
    stem = re.sub(r"\(mp3\s*\d+k?\)", "", stem)
    stem = re.sub(r"\[[^\]]*\]", " ", stem)
    stem = re.sub(r"[^a-z0-9]+", " ", stem).strip()
    return stem


def _is_inside_dir(path: Path, base_dir: Path) -> bool:
    """Verifica com segurança se `path` está contido dentro de `base_dir`."""
    try:
        p_res = os.path.normpath(os.path.abspath(str(path)))
        b_res = os.path.normpath(os.path.abspath(str(base_dir)))
        if p_res == b_res:
            return True
        return p_res.startswith(b_res.rstrip(os.sep) + os.sep)
    except Exception:
        return False


def _extract_root_folder(abs_path_str: str, mp3_base: Path) -> str:
    """Extrai um prefixo de pasta raiz legível para agrupamento na UI."""
    norm = os.path.normpath(abs_path_str)
    mp3_norm = os.path.normpath(str(mp3_base))
    if norm.startswith(mp3_norm.rstrip(os.sep) + os.sep) or norm == mp3_norm:
        return mp3_norm

    parts = Path(norm).parts
    # /Volumes/<Vol>/<TopFolder> -> até 4 componentes
    if len(parts) >= 4 and parts[0] == "/" and parts[1] == "Volumes":
        return str(Path(*parts[:4]))
    if len(parts) >= 3:
        return str(Path(*parts[:3]))
    return str(Path(norm).parent)


def _has_backup_pattern(path_str: str) -> bool:
    low = path_str.lower()
    return any(kw in low for kw in BACKUP_KEYWORDS)


def _collect_all_references(serato_dir: Path, mp3_base: Path) -> Tuple[Dict[str, Dict[str, Any]], int]:
    """
    Lê todas as `.crate`s em `Subcrates/` e `database V2`, consolidando
    cada caminho lógico (`rel_path`) único com suas crates e status físico.
    """
    refs: Dict[str, Dict[str, Any]] = {}
    subcrates_dir = serato_dir / "Subcrates"
    crates_scanned = 0

    def _ensure_entry(rel_path: str) -> Dict[str, Any]:
        key = normalizar_nfc(rel_path).lstrip("/")
        if key not in refs:
            abs_p = resolve_serato_path(key, mp3_base) or get_serato_target_path(key, mp3_base)
            abs_str = str(abs_p)
            exists = abs_p.exists() and abs_p.is_file()
            in_official = _is_inside_dir(abs_p, mp3_base)
            is_ext_vol = abs_str.startswith("/Volumes/") and not in_official
            is_backup = (not in_official) and _has_backup_pattern(abs_str)

            if not exists:
                status = "missing"
            elif in_official:
                status = "official"
            else:
                status = "outside_official"

            size_bytes = 0
            if exists:
                try:
                    size_bytes = abs_p.stat().st_size
                except OSError:
                    size_bytes = 0

            refs[key] = {
                "rel_path": key,
                "abs_path": abs_str,
                "filename": abs_p.name,
                "root_folder": _extract_root_folder(abs_str, mp3_base),
                "exists": exists,
                "in_official_dir": in_official,
                "is_external_volume": is_ext_vol,
                "is_backup_pattern": is_backup,
                "status": status,
                "size_bytes": size_bytes,
                "crates": [],
                "in_database_v2": False,
            }
        return refs[key]

    if subcrates_dir.exists():
        for crate_file in sorted(subcrates_dir.glob("*.crate")):
            crates_scanned += 1
            crate_name = crate_file.stem
            try:
                _, tracks, _, _ = read_and_validate_crate_full(crate_file)
            except Exception:
                continue
            for rel_p in tracks:
                if not rel_p:
                    continue
                entry = _ensure_entry(rel_p)
                if crate_name not in entry["crates"]:
                    entry["crates"].append(crate_name)

    db_file = serato_dir / "database V2"
    if db_file.exists():
        try:
            _, blocks = parse_database_v2_blocks(db_file.read_bytes())
            for rel_p, _raw in blocks:
                if not rel_p:
                    continue
                entry = _ensure_entry(rel_p)
                entry["in_database_v2"] = True
        except Exception:
            pass

    return refs, crates_scanned


def scan_references(mp3_dir_str: str, serato_dir_str: str = "") -> Dict[str, Any]:
    """Escaneia e classifica todas as referências ativas do Serato."""
    mp3_base = Path(mp3_dir_str).expanduser().resolve()
    serato_dir = resolve_serato_dir(serato_dir_str)

    if not serato_dir.exists():
        return {
            "status": "error",
            "message": f"Pasta _Serato_ não encontrada: {serato_dir}",
        }

    refs_map, crates_scanned = _collect_all_references(serato_dir, mp3_base)
    items = list(refs_map.values())

    # Ordena priorizando problemas: fora da pasta oficial -> ausentes -> oficiais
    priority = {"outside_official": 0, "missing": 1, "official": 2}
    items.sort(key=lambda x: (priority.get(x["status"], 9), x["abs_path"].lower()))

    root_counts: Dict[str, Dict[str, Any]] = {}
    crate_counts: Dict[str, int] = defaultdict(int)

    official_count = 0
    outside_official_count = 0
    missing_count = 0
    external_volume_count = 0
    backup_pattern_count = 0

    for item in items:
        item["crate_count"] = len(item["crates"])
        st = item["status"]
        if st == "official":
            official_count += 1
        elif st == "outside_official":
            outside_official_count += 1
        elif st == "missing":
            missing_count += 1

        if item["is_external_volume"]:
            external_volume_count += 1
        if item["is_backup_pattern"]:
            backup_pattern_count += 1

        rf = item["root_folder"]
        if rf not in root_counts:
            root_counts[rf] = {
                "root_folder": rf,
                "total": 0,
                "outside_official": 0,
                "missing": 0,
                "official": 0,
            }
        root_counts[rf]["total"] += 1
        root_counts[rf][st] = root_counts[rf].get(st, 0) + 1

        for c in item["crates"]:
            crate_counts[c] += 1

    root_folders = sorted(
        root_counts.values(),
        key=lambda r: (-(r["outside_official"] + r["missing"]), -r["total"], r["root_folder"]),
    )
    crates_list = [
        {"name": k, "count": v}
        for k, v in sorted(crate_counts.items(), key=lambda kv: (-kv[1], kv[0].lower()))
    ]

    return {
        "status": "success",
        "mp3_base": str(mp3_base),
        "serato_dir": str(serato_dir),
        "summary": {
            "total_refs": len(items),
            "official_count": official_count,
            "outside_official_count": outside_official_count,
            "missing_count": missing_count,
            "external_volume_count": external_volume_count,
            "backup_pattern_count": backup_pattern_count,
            "crates_scanned": crates_scanned,
        },
        "root_folders": root_folders,
        "crates": crates_list,
        "items": items,
    }


def _index_official_library(mp3_base: Path) -> Tuple[Dict[str, List[Path]], Dict[str, List[Path]]]:
    """Indexa arquivos de áudio na biblioteca oficial por nome exato e stem normalizado."""
    by_filename: Dict[str, List[Path]] = defaultdict(list)
    by_stem: Dict[str, List[Path]] = defaultdict(list)

    if not mp3_base.exists():
        return by_filename, by_stem

    for root, dirs, files in os.walk(mp3_base):
        dirs[:] = [d for d in dirs if not d.startswith(".") and d != "_Serato_"]
        for fname in files:
            if fname.startswith("._"):
                continue
            ext = Path(fname).suffix.lower()
            if ext not in AUDIO_EXTS:
                continue
            full_p = Path(root) / fname
            by_filename[normalizar_nfc(fname).lower()].append(full_p)
            norm_s = _normalize_stem(fname)
            if norm_s:
                by_stem[norm_s].append(full_p)

    return by_filename, by_stem


def propose_relinks(
    mp3_dir_str: str,
    serato_dir_str: str = "",
    target_rel_paths: Optional[List[str]] = None,
) -> Dict[str, Any]:
    """
    Reavalia ligações fora da pasta oficial (ou ausentes) e propõe novos
    caminhos equivalentes dentro de `mp3_base` sem alterar nada em disco.
    """
    mp3_base = Path(mp3_dir_str).expanduser().resolve()
    serato_dir = resolve_serato_dir(serato_dir_str)

    refs_map, _ = _collect_all_references(serato_dir, mp3_base)
    by_filename, by_stem = _index_official_library(mp3_base)

    target_set: Optional[Set[str]] = None
    if target_rel_paths:
        target_set = {normalizar_nfc(p) for p in target_rel_paths if p}

    candidates_to_eval = []
    for rel_p, entry in refs_map.items():
        if target_set is not None:
            if rel_p in target_set:
                candidates_to_eval.append(entry)
        elif entry["status"] != "official":
            candidates_to_eval.append(entry)

    proposals: List[Dict[str, Any]] = []
    seal_cache: Dict[str, str] = {}

    def _get_seal(p: Path) -> str:
        k = str(p)
        if k not in seal_cache:
            seal_cache[k] = compute_audio_seal(k) or ""
        return seal_cache[k]

    for entry in candidates_to_eval:
        rel_p = entry["rel_path"]
        abs_p = Path(entry["abs_path"])
        fname_key = normalizar_nfc(entry["filename"]).lower()
        stem_key = _normalize_stem(entry["filename"])

        best_match: Optional[Path] = None
        confidence = 0
        reason = ""

        # 1. Match por nome de arquivo exato
        exact_cands = by_filename.get(fname_key, [])
        if exact_cands:
            if entry["exists"] and len(exact_cands) >= 1:
                src_seal = _get_seal(abs_p)
                if src_seal:
                    for cand in exact_cands:
                        if _get_seal(cand) == src_seal:
                            best_match = cand
                            confidence = 100
                            reason = "Hash de áudio puro idêntico"
                            break
            if best_match is None:
                best_match = exact_cands[0]
                if entry["exists"] and entry["size_bytes"] > 0:
                    try:
                        c_size = best_match.stat().st_size
                        if abs(c_size - entry["size_bytes"]) <= 4096:
                            confidence = 96
                            reason = "Nome exato e tamanho compatível"
                        else:
                            confidence = 90
                            reason = "Nome exato na biblioteca oficial"
                    except OSError:
                        confidence = 90
                        reason = "Nome exato na biblioteca oficial"
                else:
                    confidence = 92
                    reason = "Nome exato na biblioteca oficial"

        # 2. Match por stem normalizado (sem tags de bitrate/colchetes)
        if best_match is None and stem_key:
            stem_cands = by_stem.get(stem_key, [])
            if stem_cands:
                if entry["exists"]:
                    src_seal = _get_seal(abs_p)
                    if src_seal:
                        for cand in stem_cands:
                            if _get_seal(cand) == src_seal:
                                best_match = cand
                                confidence = 100
                                reason = "Hash de áudio puro idêntico"
                                break
                if best_match is None:
                    best_match = stem_cands[0]
                    confidence = 78 if len(stem_cands) == 1 else 70
                    reason = "Nome normalizado compatível"

        if best_match is not None:
            proposed_size = 0
            try:
                proposed_size = best_match.stat().st_size
            except OSError:
                pass
            proposals.append(
                {
                    "rel_path": rel_p,
                    "proposed_path": str(best_match),
                    "confidence": confidence,
                    "reason": reason,
                    "proposed_size": proposed_size,
                }
            )

    return {
        "status": "success",
        "total_evaluated": len(candidates_to_eval),
        "matched": len(proposals),
        "proposals": proposals,
    }


def preview_prefix_remap(
    mp3_dir_str: str,
    serato_dir_str: str,
    old_prefix: str,
    new_prefix: str,
) -> Dict[str, Any]:
    """Simula redirecionamento em lote trocando um prefixo de caminho."""
    mp3_base = Path(mp3_dir_str).expanduser().resolve()
    serato_dir = resolve_serato_dir(serato_dir_str)
    old_norm = os.path.normpath(old_prefix).rstrip(os.sep)
    new_norm = os.path.normpath(new_prefix).rstrip(os.sep)

    refs_map, _ = _collect_all_references(serato_dir, mp3_base)
    matches = []
    found_count = 0
    missing_target_count = 0

    for rel_p, entry in refs_map.items():
        abs_norm = os.path.normpath(entry["abs_path"])
        if abs_norm == old_norm or abs_norm.startswith(old_norm + os.sep):
            suffix = abs_norm[len(old_norm):].lstrip(os.sep)
            candidate_path = Path(new_norm) / suffix if suffix else Path(new_norm)
            exists_at_target = candidate_path.exists() and candidate_path.is_file()
            if exists_at_target:
                found_count += 1
            else:
                missing_target_count += 1
            matches.append(
                {
                    "rel_path": rel_p,
                    "current_abs_path": entry["abs_path"],
                    "proposed_path": str(candidate_path),
                    "exists_at_target": exists_at_target,
                    "crates": entry["crates"],
                }
            )

    return {
        "status": "success",
        "total_matched": len(matches),
        "found_count": found_count,
        "missing_at_target_count": missing_target_count,
        "items": matches,
    }


def apply_relinks(
    mp3_dir_str: str,
    items: List[Dict[str, str]],
    serato_dir_str: str = "",
) -> Dict[str, Any]:
    """Aplica relink lógico nas `.crate`s e `database V2` sem mover arquivos locais."""
    expanded: List[Dict[str, str]] = []
    for it in items:
        rp = str(it.get("rel_path", "")).strip()
        sp = str(it.get("source_path", "")).strip()
        if not rp or not sp:
            continue
        expanded.append({"rel_path": rp, "source_path": sp})
        alt_rp = ("/" + rp) if not rp.startswith("/") else rp.lstrip("/")
        if alt_rp != rp:
            expanded.append({"rel_path": alt_rp, "source_path": sp})

    res = _apply_logical_relink_batch(
        mp3_base_dir=mp3_dir_str,
        relink_items=expanded,
        serato_dir_str=serato_dir_str,
        stream_json=False,
    )
    if isinstance(res, dict):
        ok = res.get("sucesso", True)
        return {
            "status": "success" if ok else "error",
            "message": res.get("mensagem", ""),
            **res,
        }
    return {"status": "error", "message": "Resposta inválida do relink."}


def remove_links(
    mp3_dir_str: str,
    serato_dir_str: str,
    items: List[Dict[str, Any]],
    scope: str = "crates_only",
) -> Dict[str, Any]:
    """
    Remove ligações lógicas apenas das `.crate`s (ou `.crate`s + `database V2`),
    sem nunca tocar nos arquivos de áudio locais.
    """
    mp3_base = Path(mp3_dir_str).expanduser().resolve()
    serato_dir = resolve_serato_dir(serato_dir_str)
    subcrates_dir = serato_dir / "Subcrates"

    # Mapeia rel_path -> conjunto de crates específicas (vazio = todas)
    target_all: Set[str] = set()
    target_per_crate: Dict[str, Set[str]] = defaultdict(set)

    for it in items:
        if isinstance(it, str):
            rp = normalizar_nfc(it).lstrip("/")
            if rp:
                target_all.add(rp)
                target_all.add("/" + rp)
        elif isinstance(it, dict):
            rp = normalizar_nfc(it.get("rel_path", "")).lstrip("/")
            if not rp:
                continue
            crates = it.get("crates") or []
            if crates:
                for c in crates:
                    target_per_crate[str(c)].add(rp)
                    target_per_crate[str(c)].add("/" + rp)
            else:
                target_all.add(rp)
                target_all.add("/" + rp)

    crates_updated = 0
    crate_entries_removed = 0
    all_removed_paths: Set[str] = set()

    if subcrates_dir.exists():
        for crate_file in sorted(subcrates_dir.glob("*.crate")):
            crate_name = crate_file.stem
            to_remove = set(target_all) | target_per_crate.get(crate_name, set())
            if not to_remove:
                continue

            try:
                header, tracks, track_entries, extra_blocks = read_and_validate_crate_full(crate_file)
            except Exception:
                continue

            kept_tracks: List[str] = []
            kept_blocks: List[Tuple[str, bytes]] = []
            removed_here = 0

            for idx, tr in enumerate(tracks):
                norm_tr = normalizar_nfc(tr).lstrip("/")
                if norm_tr in to_remove or normalizar_nfc(tr) in to_remove:
                    removed_here += 1
                    all_removed_paths.add(norm_tr)
                    all_removed_paths.add("/" + norm_tr)
                else:
                    kept_tracks.append(tr)
                    if idx < len(track_entries):
                        kept_blocks.append(track_entries[idx])

            if removed_here > 0:
                write_crate_atomic(
                    crate_file,
                    kept_tracks,
                    header_antigo=header,
                    outros_blocos=extra_blocks,
                    action_name="reference_mapper_remove_link",
                    track_blocks=kept_blocks,
                )
                crates_updated += 1
                crate_entries_removed += removed_here

    db_removed = 0
    if scope == "crates_and_db":
        db_targets = set(target_all) | all_removed_paths
        for s in target_per_crate.values():
            db_targets |= s
        if db_targets:
            db_file = serato_dir / "database V2"
            if db_file.exists():
                db_removed = remove_from_database_v2(
                    db_file,
                    {norm_key(p) for p in db_targets if p},
                    mp3_base=mp3_base,
                    max_pct=1.0,
                )

    return {
        "status": "success",
        "scope": scope,
        "crates_updated": crates_updated,
        "crate_entries_removed": crate_entries_removed,
        "database_v2_removed": db_removed,
        "message": (
            f"Removidas {crate_entries_removed} ligação(ões) em {crates_updated} crate(s)"
            + (f" e {db_removed} registro(s) do database V2." if scope == "crates_and_db" else ".")
            + " Nenhum arquivo local foi alterado."
        ),
    }


def main():
    parser = argparse.ArgumentParser(description="Mapa de Ligações (Reference Mapper) Serato")
    parser.add_argument("--scan", action="store_true", help="Escaneia todas as ligações ativas")
    parser.add_argument("--propose-relinks", action="store_true", help="Propõe novos caminhos na pasta oficial")
    parser.add_argument("--apply-relinks", action="store_true", help="Aplica relinks lógicos em lote")
    parser.add_argument("--remove-links", action="store_true", help="Remove ligações de crates/database V2")
    parser.add_argument("--preview-prefix", action="store_true", help="Pré-visualiza remapeamento por prefixo")

    parser.add_argument("--mp3", required=True, help="Caminho da biblioteca oficial de MP3")
    parser.add_argument("--serato", default="", help="Caminho da pasta _Serato_")
    parser.add_argument("--targets", default="", help="JSON list de rel_paths alvo")
    parser.add_argument("--items", default="", help="JSON list de itens para relink/remoção")
    parser.add_argument("--scope", default="crates_only", choices=["crates_only", "crates_and_db"])
    parser.add_argument("--old-prefix", default="")
    parser.add_argument("--new-prefix", default="")

    args = parser.parse_args()

    if args.scan:
        res = scan_references(args.mp3, args.serato)
        print(json.dumps(res, ensure_ascii=False))
        return

    if args.propose_relinks:
        targets = json.loads(args.targets) if args.targets.strip() else None
        res = propose_relinks(args.mp3, args.serato, targets)
        print(json.dumps(res, ensure_ascii=False))
        return

    if args.preview_prefix:
        res = preview_prefix_remap(args.mp3, args.serato, args.old_prefix, args.new_prefix)
        print(json.dumps(res, ensure_ascii=False))
        return

    if args.apply_relinks:
        items = json.loads(args.items) if args.items.strip() else []
        res = apply_relinks(args.mp3, items, args.serato)
        print(json.dumps(res, ensure_ascii=False))
        return

    if args.remove_links:
        items = json.loads(args.items) if args.items.strip() else []
        res = remove_links(args.mp3, args.serato, items, args.scope)
        print(json.dumps(res, ensure_ascii=False))
        return

    print(json.dumps({"status": "error", "message": "Nenhuma ação especificada."}))
    sys.exit(1)


if __name__ == "__main__":
    main()
