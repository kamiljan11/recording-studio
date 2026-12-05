import json
import os
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest import mock

from voice_prompter import library, load, store
from voice_prompter.server import Prompter, make_handler


class StoreTest(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())

    def test_name_survives_restart(self):
        store.save("Ala ma kota.", "ai-95-procent-v17", self.dir)
        s = store.load(self.dir)
        self.assertEqual((s.text, s.name), ("Ala ma kota.", "ai-95-procent-v17"))
        self.assertTrue(s.saved)

    def test_blank_name_means_pasted(self):
        self.assertEqual(store.save("x", "  ", self.dir).name, store.UNNAMED)

    def test_old_store_without_name(self):
        (self.dir / "script.txt").write_text("stary tekst", encoding="utf-8")
        self.assertEqual(store.load(self.dir).name, "bez nazwy")
        (self.dir / "script.json").write_text("{zepsute", encoding="utf-8")
        self.assertEqual(store.load(self.dir).text, "stary tekst")

    def test_nothing_saved_yet(self):
        self.assertEqual(store.load(self.dir).text, store.DEFAULT_SCRIPT)


class ScriptEndpointTest(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        # store.save's default argument was bound at import: route it to the temp dir
        real_save = store.save
        save = mock.patch.object(store, "save", lambda t, n, d=self.dir: real_save(t, n, d))
        save.start()
        self.addCleanup(save.stop)
        self.lib = self.dir / "scripts"
        self.lib.mkdir()
        real_add = library.add
        add = mock.patch.object(library, "add", lambda t, n, d=self.lib: real_add(t, n, d))  # load.py's default dir
        add.start()
        self.addCleanup(add.stop)
        self.state = Prompter(store.Script("stary tekst", "v2", ""))
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(self.state, 0, self.lib))
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def get_state(self) -> dict:
        with urllib.request.urlopen(f"http://127.0.0.1:{self.port}/state", timeout=5) as r:
            return json.load(r)

    def test_post_with_name_is_shown_and_saved(self):
        req = urllib.request.Request(f"http://127.0.0.1:{self.port}/script?name=ai%2095%20v17",
                                     data="Dziewięćdziesiąt pięć procent firm".encode(), method="POST")
        urllib.request.urlopen(req, timeout=5).read()
        d = self.get_state()
        self.assertEqual(d["script_info"]["name"], "ai 95 v17")
        self.assertEqual((d["total"], d["pos"]), (4, 0))
        self.assertEqual(store.load(self.dir).name, "ai 95 v17")

    def post(self, path: str, body: bytes) -> tuple[int, dict]:
        req = urllib.request.Request(f"http://127.0.0.1:{self.port}{path}", data=body, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=5) as r:
                return r.status, json.load(r)
        except urllib.error.HTTPError as e:
            with e:
                return e.code, json.load(e)

    def test_list_newest_first_and_pick_one(self):
        (self.lib / "stary.txt").write_text("Pierwsza wersja tekstu.", encoding="utf-8")
        (self.lib / "nowy.txt").write_text("Druga wersja.", encoding="utf-8")
        os.utime(self.lib / "stary.txt", (1_000_000, 1_000_000))
        (self.lib / "notatki.md").write_text("nie skrypt", encoding="utf-8")
        with urllib.request.urlopen(f"http://127.0.0.1:{self.port}/scripts", timeout=5) as r:
            d = json.load(r)
        self.assertEqual([(x["name"], x["words"]) for x in d["scripts"]], [("nowy", 2), ("stary", 3)])
        self.assertEqual(d["current"], "v2")
        self.state.control("set", 1)
        self.assertEqual(self.post("/script/select", b'{"file": "stary.txt"}')[0], 200)
        st = self.get_state()
        self.assertEqual((st["script_info"]["name"], st["script"], st["pos"]), ("stary", "Pierwsza wersja tekstu.", 0))
        self.assertEqual(store.load(self.dir).name, "stary")  # survives a restart

    def test_pick_refuses_paths_outside_the_library(self):
        (self.dir / "sekret.txt").write_text("poza biblioteką", encoding="utf-8")
        for bad in (b'{"file": "../sekret.txt"}', b'{"file": "/etc/passwd"}', b'{"file": ".ukryty.txt"}',
                    b'{"file": "brak.txt"}', b'{"file": 5}', b'[1]', b'{"file": "scripts"}', b'{zepsute'):
            with self.subTest(body=bad):
                self.assertEqual(self.post("/script/select", bad)[0], 400)
        self.assertEqual(self.get_state()["script"], "stary tekst")

    def test_pasted_script_lands_in_the_list(self):
        self.post("/script?name=wklejka", b"Tekst A.")
        self.post("/script?name=wklejka", b"Tekst B, inny.")  # same name, other text: kept, not overwritten
        self.post("/script?name=wklejka", b"Tekst A.")        # same text again: no new copy
        self.assertEqual(sorted(p.name for p in self.lib.iterdir()), ["wklejka (2).txt", "wklejka.txt"])
        self.assertEqual((self.lib / "wklejka.txt").read_text(encoding="utf-8"), "Tekst A.")
        self.assertEqual(self.get_state()["script_info"]["name"], "wklejka")
        self.post("/script?name=wklejka", b"Tekst B, inny.")
        self.assertEqual(self.get_state()["script_info"]["name"], "wklejka (2)")

    def test_load_cli_uses_file_name(self):
        f = self.dir / "ai-95-procent-v18.txt"
        f.write_text("Nowa wersja tekstu.", encoding="utf-8")
        self.assertEqual(load.main([str(f), "--port", str(self.port)]), 0)
        d = self.get_state()
        self.assertEqual((d["script_info"]["name"], d["script"]), ("ai-95-procent-v18", "Nowa wersja tekstu."))


class LoadOfflineTest(unittest.TestCase):
    def test_server_off_saves_for_next_start(self):
        d = Path(tempfile.mkdtemp())
        f = d / "v19.txt"
        f.write_text("tekst", encoding="utf-8")
        real_save = store.save
        real_add = library.add
        with mock.patch.object(load.store, "save", lambda t, n: real_save(t, n, d / "store")), \
             mock.patch.object(load.library, "add", lambda t, n: real_add(t, n, d / "lib")):
            self.assertEqual(load.main([str(f), "--port", "1"]), 0)
        self.assertEqual(store.load(d / "store").name, "v19")
        self.assertEqual((d / "lib" / "v19.txt").read_text(encoding="utf-8"), "tekst")


class LibraryTest(unittest.TestCase):
    def test_file_name_is_safe_and_keeps_polish(self):
        self.assertEqual(library.file_name("Żółć/../v1: test"), "Żółć_.._v1_ test.txt")
        self.assertEqual(library.file_name("..."), "skrypt.txt")

    def test_unreadable_entries_are_skipped(self):
        d = Path(tempfile.mkdtemp())
        (d / "ok.txt").write_text("raz dwa", encoding="utf-8")
        (d / "folder.txt").mkdir()
        self.assertEqual([e.name for e in library.entries(d)], ["ok"])
        self.assertEqual(library.add("inne", "folder", d), "folder (2).txt")

    def test_too_big_and_outside_links_are_neither_listed_nor_read(self):
        d, out = Path(tempfile.mkdtemp()), Path(tempfile.mkdtemp())
        (d / "duzy.txt").write_text("a " * library.MAX_BYTES, encoding="utf-8")
        (out / "x.txt").write_text("poza", encoding="utf-8")
        os.symlink(out / "x.txt", d / "link.txt")
        self.assertEqual(library.entries(d), [])
        for f in ("duzy.txt", "link.txt"):
            with self.subTest(f=f), self.assertRaises(ValueError):
                library.read(f, d)

    def test_parallel_saves_of_one_name_keep_both_texts(self):
        for _ in range(50):
            d, got = Path(tempfile.mkdtemp()), {}
            gate = threading.Barrier(2)

            def save(text: str, d: Path = d, got: dict = got, gate: threading.Barrier = gate) -> None:
                gate.wait()
                got[text] = library.add(text, "x", d)
            ts = [threading.Thread(target=save, args=(t,)) for t in ("AAA", "BBB")]
            for t in ts:
                t.start()
            for t in ts:
                t.join()
            self.assertNotEqual(got["AAA"], got["BBB"])
            self.assertEqual({(d / f).read_text(encoding="utf-8") for f in got.values()}, {"AAA", "BBB"})


if __name__ == "__main__":
    unittest.main()
