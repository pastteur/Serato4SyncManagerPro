import os
import sys
import tempfile
import unittest
from pathlib import Path

import mutagen
from mutagen.id3 import ID3, TIT2, TPE1, TALB, TCON

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import tag_doctor
from recipe_engine import RecipeEngine


def _make_minimal_mp3(path: Path, artist: str = "", title: str = "", album: str = "", genre: str = ""):
    """Cria um arquivo MP3 mínimo válido com frames MPEG silenciosos e tags ID3v2.3."""
    # 4 frames MPEG1 Layer3 128kbps 44.1kHz válidos (417 bytes cada)
    mpeg_frame = b"\xff\xfb\x90\x00" + b"\x00" * 413
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(mpeg_frame * 4)

    tags = ID3()
    if title:
        tags["TIT2"] = TIT2(encoding=3, text=title)
    if artist:
        tags["TPE1"] = TPE1(encoding=3, text=artist)
    if album:
        tags["TALB"] = TALB(encoding=3, text=album)
    if genre:
        tags["TCON"] = TCON(encoding=3, text=genre)
    tags.save(str(path), v2_version=3)


class TestGenreCleanupAndNaming(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.mp3_dir = Path(self.tmp.name) / "MP3"
        (self.mp3_dir / "House").mkdir(parents=True, exist_ok=True)
        (self.mp3_dir / "EMusic" / "03").mkdir(parents=True, exist_ok=True)
        self.db_path = Path(self.tmp.name) / "recipes_test.sqlite"
        self._orig_sound_seal_db = tag_doctor.SOUND_SEAL_DB
        tag_doctor.SOUND_SEAL_DB = Path(self.tmp.name) / "sound_seals_test.sqlite"

    def tearDown(self):
        tag_doctor.SOUND_SEAL_DB = self._orig_sound_seal_db
        self.tmp.cleanup()

    def test_01_naming_formats_order_album_before_crate(self):
        res = tag_doctor.clean_track_name(
            "Ivete Sangalo - Acelera Ae (Extended Mix)",
            rel_folder="EMusic/03",
            existing_artist="Ivete Sangalo",
            existing_title="Acelera Ae (Extended Mix)",
            existing_album="Ao Vivo",
            known_crates={"house", "emusic"},
        )
        self.assertEqual(res["fmt_dj"], "Ivete Sangalo - Acelera Ae (Extended Mix)")
        self.assertEqual(res["fmt_crate"], "Ivete Sangalo - Acelera Ae (Extended Mix) - EMusic")
        self.assertEqual(res["fmt_completo"], "Ivete Sangalo - Acelera Ae (Extended Mix) - Ao Vivo - EMusic")

    def test_02_moved_track_strips_old_crate_and_old_album(self):
        # Faixa movida de House para EMusic/03 carregando "- Ao Vivo - House"
        res = tag_doctor.clean_track_name(
            "Rihanna - Only Girl (In The World) - Ao Vivo - House",
            rel_folder="EMusic/03",
            existing_artist="Rihanna",
            existing_title="Only Girl (In The World)",
            existing_album="Ao Vivo",
            known_crates={"house", "emusic"},
        )
        self.assertEqual(res["fmt_dj"], "Rihanna - Only Girl (In The World)")
        self.assertEqual(res["fmt_crate"], "Rihanna - Only Girl (In The World) - EMusic")
        self.assertEqual(res["fmt_completo"], "Rihanna - Only Girl (In The World) - Ao Vivo - EMusic")

    def test_03_scan_flags_tracks_not_matching_selected_naming_mode(self):
        track_no_crate = self.mp3_dir / "EMusic" / "03" / "Depeche Mode - Enjoy The Silence.mp3"
        _make_minimal_mp3(
            track_no_crate,
            artist="Depeche Mode",
            title="Enjoy The Silence",
            album="Violator",
            genre="Synthpop",
        )

        # No modo 'crate', arquivo sem "- EMusic" deve precisar limpeza/rename
        scan_crate = tag_doctor.scan_audio_tags(str(self.mp3_dir), limit=0, naming_mode="crate")
        self.assertTrue(scan_crate["sucesso"])
        self.assertEqual(scan_crate["total_precisam_limpeza"], 1)
        self.assertTrue(scan_crate["items"][0]["precisa_limpeza"])
        self.assertEqual(scan_crate["items"][0]["arquivo_sugerido"], "Depeche Mode - Enjoy The Silence - EMusic.mp3")

        # No modo 'full', sugestão deve ser Artista - Título - Álbum - Crate
        scan_full = tag_doctor.scan_audio_tags(str(self.mp3_dir), limit=0, naming_mode="full")
        self.assertEqual(scan_full["total_precisam_limpeza"], 1)
        self.assertEqual(
            scan_full["items"][0]["arquivo_sugerido"],
            "Depeche Mode - Enjoy The Silence - Violator - EMusic.mp3",
        )

        # No modo 'dj', arquivo já está no formato clássico e tags batem -> limpo
        scan_dj = tag_doctor.scan_audio_tags(str(self.mp3_dir), limit=0, naming_mode="dj")
        self.assertEqual(scan_dj["total_precisam_limpeza"], 0)
        self.assertFalse(scan_dj["items"][0]["precisa_limpeza"])

    def test_04_genre_cleanup_updates_genre_renames_and_undoes(self):
        new_track = self.mp3_dir / "EMusic" / "03" / "Flo Rida - Club Can't Handle Me.mp3"
        moved_track = self.mp3_dir / "EMusic" / "03" / "Rihanna - Only Girl - House.mp3"
        _make_minimal_mp3(new_track, artist="Flo Rida", title="Club Can't Handle Me", genre="tech-house")
        _make_minimal_mp3(moved_track, artist="Rihanna", title="Only Girl", genre="House")

        engine = RecipeEngine(db_path=self.db_path)
        files = [str(new_track), str(moved_track)]

        # Dry run
        preview = engine.apply_recipe(
            "genre_cleanup",
            files,
            params={"mp3_path": str(self.mp3_dir), "naming_mode": "crate", "rename_files": True},
            dry_run=True,
        )
        self.assertTrue(preview["sucesso"])
        self.assertEqual(preview["alteracoes_propostas"], 2)
        proposed_names = {it["arquivo_proposto"] for it in preview["itens"]}
        self.assertEqual(
            proposed_names,
            {"Flo Rida - Club Can't Handle Me - EMusic.mp3", "Rihanna - Only Girl - EMusic.mp3"},
        )

        # Apply
        applied = engine.apply_recipe(
            "genre_cleanup",
            files,
            params={"mp3_path": str(self.mp3_dir), "naming_mode": "crate", "rename_files": True},
            dry_run=False,
        )
        self.assertTrue(applied["sucesso"])
        self.assertEqual(applied["affected_count"], 2)

        renamed_new = self.mp3_dir / "EMusic" / "03" / "Flo Rida - Club Can't Handle Me - EMusic.mp3"
        renamed_moved = self.mp3_dir / "EMusic" / "03" / "Rihanna - Only Girl - EMusic.mp3"
        self.assertTrue(renamed_new.exists())
        self.assertTrue(renamed_moved.exists())
        self.assertFalse(new_track.exists())
        self.assertFalse(moved_track.exists())
        self.assertEqual(str(ID3(str(renamed_new))["TCON"]), "EMusic")
        self.assertEqual(str(ID3(str(renamed_moved))["TCON"]), "EMusic")

        # Undo restores filenames and original TCON
        undone = engine.undo_last()
        self.assertTrue(undone["sucesso"])
        self.assertEqual(undone["restored_count"], 2)
        self.assertTrue(new_track.exists())
        self.assertTrue(moved_track.exists())
        self.assertEqual(str(ID3(str(new_track))["TCON"]), "tech-house")
        self.assertEqual(str(ID3(str(moved_track))["TCON"]), "House")

    def test_scan_batch_apply_idempotency_no_phantom_growth(self):
        """Verifica que scan -> batch_apply -> scan zera pendências sem inflar contagens."""
        import io
        import json
        from contextlib import redirect_stdout

        old_env_idx = os.environ.get("SERATO_TAG_INDEX_DB")
        old_env_jrn = os.environ.get("SERATO_JOURNAL_DB")
        os.environ["SERATO_TAG_INDEX_DB"] = str(Path(self.tmp.name) / "tag_index_test.sqlite")
        os.environ["SERATO_JOURNAL_DB"] = str(Path(self.tmp.name) / "journal_test.sqlite")

        try:
            # 1. Faixa já 100% limpa em modo full
            _make_minimal_mp3(
                self.mp3_dir / "House" / "Daft Punk - One More Time - House.mp3",
                artist="Daft Punk",
                title="One More Time",
                genre="House",
            )
            # 2. Faixa com álbum contendo " - " (antigo bug de drift na 2ª verificação)
            _make_minimal_mp3(
                self.mp3_dir / "House" / "Calvin Harris - Summer - House.mp3",
                artist="Calvin Harris",
                title="Summer",
                album="Best Of - Vol 1",
                genre="House",
            )
            # 3. Faixa com nome sujo
            _make_minimal_mp3(
                self.mp3_dir / "House" / "01 - Avicii - Levels (www.myfreemp3.vip).mp3",
                artist="Avicii",
                title="Levels",
                genre="House",
            )

            scan1 = tag_doctor.scan_audio_tags(str(self.mp3_dir), limit=0, naming_mode="full")
            self.assertTrue(scan1["sucesso"])
            self.assertEqual(scan1["total_encontrados"], 3)
            self.assertEqual(scan1["total_precisam_limpeza"], 2)

            buf = io.StringIO()
            with redirect_stdout(buf):
                tag_doctor.batch_apply_tags(str(self.mp3_dir), naming_mode="full", rename_files=True)
            events = [json.loads(line) for line in buf.getvalue().splitlines() if line.strip().startswith("{")]
            fim = [e for e in events if e.get("tipo") == "fim"][-1]
            self.assertTrue(fim["sucesso"])
            # Deve processar apenas as 2 faixas sujas, não a biblioteca inteira
            self.assertEqual(fim["total"], 2)
            self.assertEqual(fim["atualizados"], 2)

            # 2ª e 3ª verificações devem permanecer em 0 pendências
            scan2 = tag_doctor.scan_audio_tags(str(self.mp3_dir), limit=0, naming_mode="full")
            self.assertEqual(scan2["total_encontrados"], 3)
            self.assertEqual(scan2["total_precisam_limpeza"], 0)

            scan3 = tag_doctor.scan_audio_tags(str(self.mp3_dir), limit=0, naming_mode="full")
            self.assertEqual(scan3["total_encontrados"], 3)
            self.assertEqual(scan3["total_precisam_limpeza"], 0)
        finally:
            if old_env_idx is None:
                os.environ.pop("SERATO_TAG_INDEX_DB", None)
            else:
                os.environ["SERATO_TAG_INDEX_DB"] = old_env_idx
            if old_env_jrn is None:
                os.environ.pop("SERATO_JOURNAL_DB", None)
            else:
                os.environ["SERATO_JOURNAL_DB"] = old_env_jrn

    def test_scan_crate_mode_detects_dirty_id3_on_clean_filename(self):
        """Em modo crate/dj, faixa com nome limpo mas tags ID3 sujas deve ser detectada já no 1º scan."""
        old_env_idx = os.environ.get("SERATO_TAG_INDEX_DB")
        os.environ["SERATO_TAG_INDEX_DB"] = str(Path(self.tmp.name) / "tag_index_crate_test.sqlite")
        try:
            _make_minimal_mp3(
                self.mp3_dir / "House" / "Alok - Hear Me Now - House.mp3",
                artist="",
                title="01 - Hear Me Now (www.site.com)",
                genre="House",
            )
            scan = tag_doctor.scan_audio_tags(str(self.mp3_dir), limit=0, naming_mode="crate")
            self.assertTrue(scan["sucesso"])
            self.assertEqual(scan["total_precisam_limpeza"], 1)
        finally:
            if old_env_idx is None:
                os.environ.pop("SERATO_TAG_INDEX_DB", None)
            else:
                os.environ["SERATO_TAG_INDEX_DB"] = old_env_idx


if __name__ == "__main__":
    unittest.main()
