#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Testes unitários para o Mapa de Ligações (reference_mapper.py)."""

import struct
from pathlib import Path

from crate_ops import read_and_validate_crate_full, write_crate_atomic
from reference_mapper import (
    apply_relinks,
    preview_prefix_remap,
    propose_relinks,
    remove_links,
    scan_references,
)
from serato_binary import criar_tag_tlv, parse_database_v2_blocks


def _build_db_v2(rel_paths):
    vrsn_text = "2.0/Serato ScratchLIVE Database ".encode("utf-16-be")  # 64 bytes -> header 72 bytes
    header = b"vrsn" + struct.pack(">I", len(vrsn_text)) + vrsn_text
    blocks = bytearray()
    for rp in rel_paths:
        pfil = criar_tag_tlv("pfil", rp)
        blocks.extend(b"otrk" + struct.pack(">I", len(pfil)) + pfil)
    return header + bytes(blocks)


def test_reference_mapper_full_lifecycle(tmp_path: Path):
    # Estrutura:
    # Lib/Music/MP3/Funk/TrackA.mp3 (oficial)
    # Lib/Music/MP3/Funk/TrackB.mp3 (cópia oficial)
    # Backup/BKP_duplicadas/Funk/TrackB.mp3 (cópia fora da pasta oficial)
    mp3_dir = tmp_path / "Lib" / "Music" / "MP3"
    (mp3_dir / "Funk").mkdir(parents=True)
    track_a_official = mp3_dir / "Funk" / "TrackA.mp3"
    track_b_official = mp3_dir / "Funk" / "TrackB.mp3"
    track_a_official.write_bytes(b"FAKE-MP3-A" * 100)
    track_b_official.write_bytes(b"FAKE-MP3-B" * 100)

    bkp_dir = tmp_path / "Backup" / "BKP_duplicadas" / "Funk"
    bkp_dir.mkdir(parents=True)
    track_b_bkp = bkp_dir / "TrackB.mp3"
    track_b_bkp.write_bytes(b"FAKE-MP3-B" * 100)

    serato_dir = tmp_path / "Lib" / "Music" / "_Serato_"
    subcrates = serato_dir / "Subcrates"
    subcrates.mkdir(parents=True)

    crate_funk = subcrates / "Funk.crate"
    missing_path = str(tmp_path / "Missing" / "Ghost.mp3")
    write_crate_atomic(
        crate_funk,
        [str(track_a_official), str(track_b_bkp), missing_path],
    )

    db_v2 = serato_dir / "database V2"
    db_v2.write_bytes(
        _build_db_v2([str(track_a_official), str(track_b_bkp), missing_path])
    )

    # 1. Scan
    scan = scan_references(str(mp3_dir), str(serato_dir))
    assert scan["status"] == "success"
    assert scan["summary"]["total_refs"] == 3
    assert scan["summary"]["official_count"] == 1
    assert scan["summary"]["outside_official_count"] == 1
    assert scan["summary"]["missing_count"] == 1
    assert scan["summary"]["backup_pattern_count"] == 1

    # 2. Propose relinks
    prop = propose_relinks(str(mp3_dir), str(serato_dir))
    assert prop["matched"] == 1
    assert prop["proposals"][0]["proposed_path"] == str(track_b_official.resolve())
    assert prop["proposals"][0]["confidence"] >= 90

    # 3. Preview prefix remap
    prev = preview_prefix_remap(
        str(mp3_dir),
        str(serato_dir),
        str(tmp_path / "Backup" / "BKP_duplicadas"),
        str(mp3_dir),
    )
    assert prev["total_matched"] == 1
    assert prev["found_count"] == 1

    # 4. Apply relink (sem alterar arquivos locais)
    rel_bkp = prop["proposals"][0]["rel_path"]
    apply_res = apply_relinks(
        str(mp3_dir),
        [{"rel_path": rel_bkp, "source_path": str(track_b_official)}],
        str(serato_dir),
    )
    assert apply_res.get("status") != "error"
    assert track_b_bkp.exists()  # arquivo de backup local intacto!

    scan_after_relink = scan_references(str(mp3_dir), str(serato_dir))
    assert scan_after_relink["summary"]["official_count"] == 2
    assert scan_after_relink["summary"]["outside_official_count"] == 0

    # 5. Remove link somente da crate (missing_path)
    rm_crate = remove_links(
        str(mp3_dir),
        str(serato_dir),
        [{"rel_path": missing_path}],
        scope="crates_only",
    )
    assert rm_crate["crate_entries_removed"] == 1
    assert rm_crate["database_v2_removed"] == 0

    _, tracks_now, _, _ = read_and_validate_crate_full(crate_funk)
    assert missing_path not in tracks_now

    # database V2 ainda tem missing_path até remover com scope='crates_and_db'
    _, db_blocks_before = parse_database_v2_blocks(db_v2.read_bytes())
    assert len(db_blocks_before) == 3

    rm_both = remove_links(
        str(mp3_dir),
        str(serato_dir),
        [{"rel_path": missing_path}],
        scope="crates_and_db",
    )
    assert rm_both["database_v2_removed"] == 1
    _, db_blocks_after = parse_database_v2_blocks(db_v2.read_bytes())
    assert len(db_blocks_after) == 2
    assert track_a_official.exists()
    assert track_b_official.exists()
