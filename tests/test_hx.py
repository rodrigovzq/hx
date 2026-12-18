"""Autochequeo minimo de hx (sin embeddings, sin red).

Corre: python -m unittest discover -s tests -v
"""
import os
import tempfile
import unittest

from hx import store as store_mod
from hx.store import Store, guess_date_from_name, slugify


class TestHx(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        os.environ["HX_HOME"] = self.tmp.name
        self.s = Store()
        self.s.init()

    def tearDown(self):
        self.tmp.cleanup()

    def test_slug_y_fecha(self):
        self.assertEqual(slugify("RM de rodilla: derecha / 2"), "rm-de-rodilla-derecha-2")
        self.assertEqual(guess_date_from_name("Informe_RM__12042025_1.pdf"), "2025-04-12")
        self.assertEqual(guess_date_from_name("eco-2026-01-05.pdf"), "2026-01-05")
        self.assertIsNone(guess_date_from_name("informe.pdf"))

    def test_add_y_busqueda_literal(self):
        rid, created = self.s.add(date="2025-04-12", kind="study", title="RM de rodilla",
                                  body="Los ligamentos se observan integros. Sin hallazgos.",
                                  body_part="rodilla", tags=["rm", "rodilla"])
        self.assertTrue(created)
        self.assertEqual(rid, "2025-04-12-rm-de-rodilla")

        res = self.s.search("ligamentos", semantic=False)
        self.assertEqual([r["id"] for r in res], [rid])

        # sin acentos tambien encuentra (remove_diacritics)
        self.s.add(date="2026-12-02", kind="symptom", title="Rigidez",
                   body="Rigidez matinal y limitacion de la flexión.", body_part="rodilla izquierda")
        self.assertTrue(self.s.search("flexion", semantic=False))
        self.assertTrue(self.s.search("limitacion", semantic=False))
        self.assertTrue(self.s.search("rigidez", kind="symptom", semantic=False))

    def test_timeline_y_stats(self):
        self.s.add(date="2025-05-02", kind="symptom", title="B", body="x")
        self.s.add(date="2025-04-12", kind="study", title="A", body="y")
        rows = self.s.list()
        self.assertEqual(len(rows), 2)
        st = self.s.stats()
        self.assertEqual(st["docs"], 2)
        self.assertEqual(st["by_kind"], {"study": 1, "symptom": 1})

    def test_actualizar_mismo_id_no_duplica(self):
        self.s.add(date="2025-05-02", kind="symptom", title="A", body="uno", rec_id="x")
        _, created = self.s.add(date="2025-05-02", kind="symptom", title="A", body="dos", rec_id="x")
        self.assertFalse(created)
        self.assertEqual(self.s.get("x")["body"], "dos")
        self.assertEqual(self.s.stats()["docs"], 1)

    def test_reindex_reconstruye_indice(self):
        self.s.add(date="2025-05-02", kind="note", title="Nota", body="texto con hallazgo")
        self.s.reindex()
        self.assertTrue(self.s.search("hallazgo", semantic=False))


class TestIngest(unittest.TestCase):
    def setUp(self):
        import io
        import contextlib
        from pathlib import Path
        self.io, self.ctx, self.Path = io, contextlib, Path
        self.tmp = tempfile.TemporaryDirectory()
        os.environ["HX_HOME"] = self.tmp.name
        self.src = Path(self.tmp.name) / "estudios"
        self.src.mkdir()
        (self.src / "laboratorio_12032024.txt").write_text("Hemograma dentro de rango.", encoding="utf-8")
        (self.src / "foto.jpg").write_bytes(b"\xff\xd8\xff")
        self.s = Store().init()

    def tearDown(self):
        self.tmp.cleanup()

    def _run(self, *argv):
        from hx.cli import main
        buf = self.io.StringIO()
        with self.ctx.redirect_stdout(buf):
            main(["--home", self.tmp.name, *argv])
        return buf.getvalue()

    def test_ingest_carga_y_es_idempotente(self):
        import json
        out = self._run("ingest", str(self.src), "--no-embed")
        self.assertIn("1 cargados", out)
        self.assertIn("1 pendientes", out)  # la foto pide transcripcion
        self.savejson = json.loads(self._run("stats", "--json"))
        self.assertEqual(self.savejson["docs"], 1)

        out2 = self._run("ingest", str(self.src), "--no-embed")
        self.assertIn("0 cargados", out2)
        self.assertIn("1 ya estaban", out2)

        # fecha tomada del nombre (ddmmyyyy)
        self.assertEqual(self.savejson["from"], "2024-03-12")

    def test_set_corrige_titulo(self):
        self._run("ingest", str(self.src), "--no-embed")
        rec = self._run("timeline", "--json")
        aid = __import__("json").loads(rec)[0]["id"]
        self._run("set", aid, "-t", "Laboratorio de sangre")
        self.assertEqual(self.s.get(aid)["title"], "Laboratorio de sangre")


if __name__ == "__main__":
    unittest.main()
