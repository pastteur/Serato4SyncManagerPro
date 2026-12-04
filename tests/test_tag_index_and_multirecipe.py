import os
import sys
from pathlib import Path
from unittest import mock

import pytest
from mutagen.id3 import ID3, TIT2, TPE1

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import tag_index_db
import tag_doctor
from recipe_engine import RecipeEngine


def _make_mp3(path: Path, title: str, artist: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    # Minimal valid MP3 frame + ID3v2.3 tags
    path.write_bytes(b"\xff\xfb\x90\x00" + b"\x00" * 256)
    audio = ID3()
    audio["TIT2"] = TIT2(encoding=3, text=title)
    audio["TPE1"] = TPE1(encoding=3, text=artist)
    audio.save(str(path), v2_version=3)
    return path


def test_sqlite_incremental_index_and_stale_lifecycle(tmp_path, monkeypatch):
    db_file = tmp_path / "tag_index.sqlite"
    monkeypatch.setenv("SERATO_TAG_INDEX_DB", str(db_file))
    monkeypatch.setattr(tag_doctor, "SOUND_SEAL_DB", tmp_path / "seals.sqlite")
    monkeypatch.setattr(tag_doctor, "TAG_CACHE_DB", tmp_path / "tag_cache.sqlite")

    mp3_dir = tmp_path / "MP3"
    t1 = _make_mp3(mp3_dir / "House" / "track_one.mp3", "my_dirty_track", "dj_test")
    t2 = _make_mp3(mp3_dir / "House" / "track_two.mp3", "second_track", "artist_two")

    # 1. First scan: cache miss -> populates SQLite
    res1 = tag_doctor.scan_audio_tags(str(mp3_dir), limit=0)
    assert res1["sucesso"] is True
    assert res1["total_encontrados"] == 2
    assert res1["cache_misses"] == 2
    assert res1["cache_hits"] == 0

    stats = tag_index_db.get_index_stats(str(mp3_dir))
    assert stats["total_indexados"] == 2
    assert stats["pendentes_reconciliacao"] == 0

    # 2. Second scan: 100% cache hits (no mutagen disk reads)
    with mock.patch.object(tag_index_db, "extract_tags_from_disk", side_effect=AssertionError("Should not read disk on cache hit!")):
        res2 = tag_doctor.scan_audio_tags(str(mp3_dir), limit=0)
    assert res2["sucesso"] is True
    assert res2["cache_hits"] == 2
    assert res2["cache_misses"] == 0

    # 3. Mark t1 stale and delete t2 -> only t1 re-read, t2 removed
    t2.unlink()
    stale_res = tag_index_db.mark_paths_stale([str(t1), str(t2)])
    assert stale_res["marked_stale"] == 1
    assert stale_res["removed"] == 1

    res3 = tag_doctor.scan_audio_tags(str(mp3_dir), limit=0)
    assert res3["total_encontrados"] == 1
    assert res3["cache_misses"] == 1


def test_multi_recipe_single_pass_with_cache_and_undo(tmp_path, monkeypatch):
    db_file = tmp_path / "tag_index.sqlite"
    recipe_db = tmp_path / "recipes.sqlite"
    monkeypatch.setenv("SERATO_TAG_INDEX_DB", str(db_file))
    monkeypatch.setattr(tag_doctor, "SOUND_SEAL_DB", tmp_path / "seals.sqlite")
    monkeypatch.setattr(tag_doctor, "TAG_CACHE_DB", tmp_path / "tag_cache.sqlite")

    mp3_dir = tmp_path / "MP3"
    t1 = _make_mp3(mp3_dir / "Pop" / "sample.mp3", "my_cool_track [  ] --", "dj_alpha")

    # Warm the SQLite index
    tag_doctor.scan_audio_tags(str(mp3_dir), limit=0)

    engine = RecipeEngine(db_path=recipe_db)
    ordered = engine.order_recipes_canonically(["fix_casing", "remove_garbage", "replace_with_space", "fix_casing"])
    assert ordered == ["remove_garbage", "replace_with_space", "fix_casing"]

    # Dry-run must hit SQLite cache and chain all 3 recipes in memory
    dry = engine.apply_recipes(
        ["fix_casing", "remove_garbage", "replace_with_space"],
        [str(t1)],
        params={"mp3_path": str(mp3_dir)},
        dry_run=True,
    )
    assert dry["sucesso"] is True
    assert dry["cache_hits"] == 1
    assert dry["cache_misses"] == 0
    assert dry["alteracoes_propostas"] == 1
    prop = dry["itens"][0]["proposto"]
    assert prop["titulo"] == "My Cool Track"
    assert prop["artista"] == "DJ Alpha"

    # Real apply writes once and updates SQLite index
    applied = engine.apply_recipes(
        ["fix_casing", "remove_garbage", "replace_with_space"],
        [str(t1)],
        params={"mp3_path": str(mp3_dir)},
        dry_run=False,
    )
    assert applied["sucesso"] is True
    assert applied["affected_count"] == 1

    audio_after = ID3(str(t1))
    assert str(audio_after["TIT2"]) == "My Cool Track"
    assert str(audio_after["TPE1"]) == "DJ Alpha"

    cached_after = tag_index_db.get_cached_tracks_for_paths([str(t1)])
    rec = cached_after[tag_index_db.norm_path(str(t1))]
    assert rec["titulo_atual"] == "My Cool Track"
    assert rec["artista_atual"] == "DJ Alpha"
    assert rec["stale"] == 0

    # Undo restores original tags and syncs index
    undone = engine.undo_last()
    assert undone["sucesso"] is True
    audio_undo = ID3(str(t1))
    assert str(audio_undo["TIT2"]) == "my_cool_track [  ] --"
    assert str(audio_undo["TPE1"]) == "dj_alpha"
