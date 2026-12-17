#!/usr/bin/env python3
# -*- coding: utf-8 -*-
import os
import sys
import json
import struct
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "vendor"))

from mutagen.id3 import ID3, TPE1, TIT2, TBPM, TKEY, COMM, GEOB
import crate_review
import audio_recognizer
from crate_ops import write_crate_atomic
from serato_macos_app import ler_faixas_crate_binaria


def _make_minimal_mp3(path: Path) -> None:
    # Frame MPEG1 Layer3 128kbps 44100Hz válido (~26ms) repetido
    frame = b"\xff\xfb\x90\x00" + b"\x00" * 413
    path.write_bytes(frame * 12)


class TestCrateReviewAndRecognizer(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)
        self.lib_root = self.base / "Lib"
        self.mp3_dir = self.lib_root / "Music" / "MP3" / "Axé" / "01"
        self.serato_dir = self.lib_root / "_Serato_"
        self.subcrates = self.serato_dir / "Subcrates"
        self.mp3_dir.mkdir(parents=True, exist_ok=True)
        self.subcrates.mkdir(parents=True, exist_ok=True)

        os.environ["SERATO_CRATE_REVIEW_DB"] = str(self.base / "review_test.sqlite")
        os.environ["SERATO_SYNC_JOURNAL_DB"] = str(self.base / "journal_test.sqlite")

    def tearDown(self):
        self.tmp.cleanup()

    def test_parse_versions_with_and_without_parens(self):
        t1 = crate_review._parse_filename_tokens("01. Banda Beijo - Tempo Perdido Ao Vivo")
        self.assertEqual(t1["artist"], "Banda Beijo")
        self.assertEqual(t1["title"], "Tempo Perdido")
        self.assertEqual(t1["remixer"], "Ao Vivo")

        t2 = crate_review._parse_filename_tokens("Ara Ketu - Carta Branca (Acústico) [Intro Limpa]")
        self.assertEqual(t2["artist"], "Ara Ketu")
        self.assertEqual(t2["title"], "Carta Branca")
        self.assertEqual(t2["remixer"], "Acústico")
        self.assertEqual(t2["comment"], "Intro Limpa")

    def test_apply_review_syncs_id3v23_preserves_serato_cues_and_relinks_crate(self):
        track_path = self.mp3_dir / "01 - tempo perdido.mp3"
        _make_minimal_mp3(track_path)

        # Grava TBPM, TKEY e GEOB:Serato Markers2 prévios + COMM antigo
        tags = ID3()
        tags.add(TBPM(encoding=3, text="132"))
        tags.add(TKEY(encoding=3, text="8A"))
        tags.add(COMM(encoding=3, lang="eng", desc="", text="Old Comment"))
        tags.add(GEOB(encoding=0, mime="application/octet-stream", desc="Serato Markers2", data=b"\x01\x00TESTDATA"))
        tags.save(str(track_path), v2_version=3)

        # Cria .crate apontando para a faixa
        crate_file = self.subcrates / "Axé%%01.crate"
        rel_old = track_path.relative_to(self.lib_root).as_posix()
        write_crate_atomic(crate_file, [rel_old])

        # Aplica revisão em blocos com sufixo - Axé e comment vazio (deve limpar COMM!)
        res = crate_review.apply_crate_review_batch(
            [{
                "caminho_abs": str(track_path),
                "artist": "Banda Beijo",
                "title": "Tempo Perdido",
                "remixer": "Ao Vivo",
                "comment": "",
                "genre": "Axé",
            }],
            serato_dir=str(self.serato_dir),
            sync_mode="both",
            append_crate_suffix=True,
        )

        self.assertTrue(res["sucesso"])
        self.assertEqual(res["aplicadas"], 1)
        self.assertEqual(res["erros"], 0)
        self.assertEqual(res["crates_atualizadas"], 1)

        new_path = Path(res["resultados"][0]["caminho_novo"])
        self.assertTrue(new_path.is_file())
        self.assertEqual(new_path.name, "Banda Beijo - Tempo Perdido (Ao Vivo) - Axé.mp3")

        # Verifica ID3v2.3 e preservação de Serato Markers2 / TBPM / TKEY
        new_tags = ID3(str(new_path))
        self.assertEqual(new_tags.version, (2, 3, 0))
        self.assertEqual(str(new_tags["TPE1"]), "Banda Beijo")
        self.assertEqual(str(new_tags["TIT2"]), "Tempo Perdido (Ao Vivo)")
        self.assertEqual(str(new_tags["TCON"]), "Axé")
        self.assertEqual(str(new_tags["TBPM"]), "132")
        self.assertEqual(str(new_tags["TKEY"]), "8A")
        self.assertIn("GEOB:Serato Markers2", new_tags)
        self.assertFalse(any(k.startswith("COMM") for k in new_tags.keys()))

        # Verifica .crate relinkada
        _, faixas_crate, _, _ = ler_faixas_crate_binaria(crate_file)
        self.assertEqual(faixas_crate, [new_path.relative_to(self.lib_root).as_posix()])

    def test_apply_review_collision_number_keeps_same_folder_and_block_fails(self):
        existing = self.mp3_dir / "Artist - Track - Axé.mp3"
        _make_minimal_mp3(existing)
        dup_src = self.mp3_dir / "raw_dup_track.mp3"
        _make_minimal_mp3(dup_src)

        # Modo block deve falhar sem alterar o arquivo
        res_block = crate_review.apply_crate_review_batch(
            [{
                "caminho_abs": str(dup_src),
                "artist": "Artist",
                "title": "Track",
                "remixer": "",
                "comment": "",
                "genre": "Axé",
            }],
            serato_dir=str(self.serato_dir),
            sync_mode="file",
            mark_reviewed=False,
            append_crate_suffix=True,
            collision_mode="block",
        )
        self.assertEqual(res_block["erros"], 1)
        self.assertTrue(dup_src.is_file())

        # Modo number deve numerar (2) na mesma pasta sem remover o existente
        res_num = crate_review.apply_crate_review_batch(
            [{
                "caminho_abs": str(dup_src),
                "artist": "Artist",
                "title": "Track",
                "remixer": "",
                "comment": "",
                "genre": "Axé",
            }],
            serato_dir=str(self.serato_dir),
            sync_mode="file",
            mark_reviewed=False,
            append_crate_suffix=True,
            collision_mode="number",
        )
        self.assertEqual(res_num["aplicadas"], 1)
        self.assertEqual(res_num["erros"], 0)
        renamed = Path(res_num["resultados"][0]["caminho_novo"])
        self.assertEqual(renamed.parent, self.mp3_dir)
        self.assertEqual(renamed.name, "Artist - Track (2) - Axé.mp3")
        self.assertTrue(existing.is_file())
        self.assertTrue(renamed.is_file())

    def test_audio_recognizer_missing_file_returns_clean_json(self):
        res = audio_recognizer.recognize_track(str(self.base / "nao_existe.mp3"), audio_only=True)
        self.assertFalse(res["sucesso"])
        self.assertIn("Arquivo não encontrado", res["erro"])


if __name__ == "__main__":
    unittest.main()
