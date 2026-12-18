"""Almacen de la historia clinica: un .md por evento en ~/.hx/records + indice SQLite.

- Fuente de verdad: los .md (git-friendly, legibles por humanos y agentes).
- Indice: ~/.hx/index.db (FTS5 para busqueda literal, tabla vecs para semantica).
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import re
import shutil
import sqlite3
import unicodedata
from pathlib import Path

import yaml

KINDS = ("study", "symptom", "visit", "med", "procedure", "note", "injury")

SCHEMA = """
CREATE TABLE IF NOT EXISTS docs(
  id TEXT PRIMARY KEY, date TEXT, kind TEXT, title TEXT, body_part TEXT,
  tags TEXT, source TEXT, path TEXT, sha TEXT, added TEXT, updated TEXT
);
CREATE VIRTUAL TABLE IF NOT EXISTS docs_fts USING fts5(
  id UNINDEXED, title, body, tags, tokenize='unicode61 remove_diacritics 2'
);
CREATE TABLE IF NOT EXISTS vecs(id TEXT PRIMARY KEY, model TEXT, dim INTEGER, blob BLOB);
CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY, value TEXT);
"""
FM_RE = re.compile(r"^---\n(.*?)\n---\n?", re.S)


def slugify(s: str) -> str:
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode()
    s = re.sub(r"[^a-zA-Z0-9]+", "-", s).strip("-").lower()
    return (s[:48].strip("-") or "record")


def guess_date_from_name(name: str) -> str | None:
    """ddmmyyyy o yyyy-mm-dd en el nombre de archivo."""
    m = re.search(r"(20\d{2})[-_](\d{2})[-_](\d{2})", name)
    if m:
        return f"{m.group(1)}-{m.group(2)}-{m.group(3)}"
    m = re.search(r"(?<!\d)(\d{2})(\d{2})(20\d{2})(?!\d)", name)
    if m:
        d, mo, y = m.groups()
        if 1 <= int(mo) <= 12 and 1 <= int(d) <= 31:
            return f"{y}-{mo}-{d}"
    return None


def dump_md(meta: dict, body: str) -> str:
    head = yaml.safe_dump(meta, allow_unicode=True, sort_keys=False).rstrip()
    return f"---\n{head}\n---\n\n{body.strip()}\n"


def read_md(path: Path):
    t = path.read_text(encoding="utf-8")
    m = FM_RE.match(t)
    if m:
        meta = yaml.safe_load(m.group(1)) or {}
        body = t[m.end():].strip()
    else:
        meta, body = {}, t.strip()
    return meta, body


class Store:
    def __init__(self, root: str | os.PathLike | None = None):
        self.root = Path(os.environ.get("HX_HOME") or root or (Path.home() / ".hx")).expanduser()
        self.records = self.root / "records"
        self.raw = self.root / "raw"
        self.db_path = self.root / "index.db"

    # -- infraestructura -------------------------------------------------
    def init(self):
        for d in (self.root, self.records, self.raw):
            d.mkdir(parents=True, exist_ok=True)
        c = self.conn()
        c.executescript(SCHEMA)
        c.commit()
        return self

    def conn(self):
        c = sqlite3.connect(self.db_path)
        c.row_factory = sqlite3.Row
        return c

    def get(self, rec_id: str):
        p = self.records / f"{rec_id}.md"
        if not p.exists():
            return None
        meta, body = read_md(p)
        meta["body"] = body
        return meta

    def list(self, kind: str | None = None, body_part: str | None = None, limit: int = 0):
        out = []
        for p in sorted(self.records.glob("*.md"), reverse=True):
            meta, _ = read_md(p)
            meta.setdefault("id", p.stem)
            if kind and meta.get("kind") != kind:
                continue
            if body_part and body_part.lower() not in str(meta.get("body_part", "")).lower():
                continue
            out.append(meta)
            if limit and len(out) >= limit:
                break
        return out

    # -- alta -------------------------------------------------------------
    def add(self, *, date: str, kind: str, title: str, body: str, body_part: str = "",
            tags: list[str] | None = None, source: str = "", attachments: list[str] | None = None,
            rec_id: str | None = None) -> tuple[str, bool]:
        """Crea o actualiza un registro. Devuelve (id, creado)."""
        self.init()
        date = date or dt.date.today().isoformat()
        rec_id = rec_id or f"{date}-{slugify(title)}"
        p = self.records / f"{rec_id}.md"
        created = not p.exists()
        old = read_md(p)[0] if not created else {}
        now = dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat()
        meta = {
            "id": rec_id, "date": date, "kind": kind, "title": title,
            "body_part": body_part, "tags": list(tags or []),
            "source": source, "attachments": list(attachments or []),
            "added": old.get("added", now), "updated": now,
        }
        p.write_text(dump_md(meta, body), encoding="utf-8")
        self._upsert(meta, body)
        return rec_id, created

    def attach(self, src_path: str | os.PathLike) -> str:
        """Copia un archivo a raw/ y devuelve el nombre relativo."""
        self.init()
        src = Path(src_path)
        name = src.name
        dest = self.raw / name
        i = 2
        while dest.exists() and dest.stat().st_size != src.stat().st_size:
            dest = self.raw / f"{src.stem}-{i}{src.suffix}"
            i += 1
        if not dest.exists():
            shutil.copy2(src, dest)
        return f"raw/{dest.name}"

    # -- indice -----------------------------------------------------------
    def _upsert(self, meta: dict, body: str):
        c = self.conn()
        sha = hashlib.sha1((meta["title"] + "\n" + body).encode()).hexdigest()
        c.execute(
            "INSERT INTO docs(id,date,kind,title,body_part,tags,source,path,sha,added,updated)"
            " VALUES(?,?,?,?,?,?,?,?,?,?,?)"
            " ON CONFLICT(id) DO UPDATE SET date=excluded.date, kind=excluded.kind,"
            " title=excluded.title, body_part=excluded.body_part, tags=excluded.tags,"
            " source=excluded.source, path=excluded.path, sha=excluded.sha,"
            " updated=excluded.updated",
            (meta["id"], meta["date"], meta["kind"], meta["title"], meta.get("body_part", ""),
             ",".join(meta.get("tags") or []), meta.get("source", ""), f"records/{meta['id']}.md",
             sha, meta.get("added", ""), meta.get("updated", "")))
        c.execute("DELETE FROM docs_fts WHERE id=?", (meta["id"],))
        c.execute("INSERT INTO docs_fts(id,title,body,tags) VALUES(?,?,?,?)",
                  (meta["id"], meta["title"], body, " ".join(meta.get("tags") or [])))
        c.commit()
        c.close()

    def reindex(self, force_vectors: bool = False) -> dict[str, int]:
        """Reconstruye el indice desde los .md y re-embebe lo que falte."""
        self.init()
        c = self.conn()
        c.execute("DELETE FROM docs"); c.execute("DELETE FROM docs_fts")
        if force_vectors:
            c.execute("DELETE FROM vecs")
        c.commit()
        n = 0
        for p in sorted(self.records.glob("*.md")):
            meta, body = read_md(p)
            meta.setdefault("id", p.stem)
            meta.setdefault("date", "")
            meta.setdefault("kind", "note")
            meta.setdefault("title", p.stem)
            self._upsert(meta, body)
            n += 1
        embedded = self.embed_missing()
        c = self.conn()
        c.execute("INSERT OR REPLACE INTO meta(key,value) VALUES('reindexed_at',?)",
                  (dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),))
        c.commit()
        c.close()
        return {"docs": n, "embedded": embedded}

    # -- embeddings -------------------------------------------------------
    def embed_missing(self) -> int:
        from . import embed
        if not embed.available():
            return 0
        self.init()
        c = self.conn()
        model = embed.MODEL
        have = {r[0] for r in c.execute("SELECT id FROM vecs WHERE model=?", (model,))}
        todo = []
        for p in sorted(self.records.glob("*.md")):
            rec_id = p.stem
            if rec_id in have:
                continue
            meta, body = read_md(p)
            todo.append((rec_id, self._embed_text(meta, body)))
        if not todo:
            c.close()
            return 0
        vecs = embed.embed_many([t for _, t in todo])
        for (rec_id, _), v in zip(todo, vecs):
            c.execute("INSERT OR REPLACE INTO vecs(id,model,dim,blob) VALUES(?,?,?,?)",
                      (rec_id, model, int(v.shape[0]), v.astype("float32").tobytes()))
        c.commit()
        c.close()
        return len(todo)

    @staticmethod
    def _embed_text(meta: dict, body: str) -> str:
        return "\n".join([str(meta.get("title", "")), str(meta.get("body_part", "")),
                          " ".join(meta.get("tags") or []), body[:3000]])

    # -- busqueda ---------------------------------------------------------
    def search(self, query: str, k: int = 6, kind: str | None = None, semantic: bool = True):
        self.init()
        c = self.conn()
        rrf: dict[str, float] = {}
        hits: dict[str, dict] = {}

        # 1) literal (FTS5, BM25)
        toks = [t for t in re.findall(r"\w+", query, re.UNICODE) if len(t) > 1]
        if toks:
            match = " OR ".join(f'"{t}"' for t in toks)
            try:
                rows = c.execute(
                    "SELECT id, bm25(docs_fts) AS s FROM docs_fts WHERE docs_fts MATCH ?"
                    " ORDER BY s LIMIT ?", (match, k * 3)).fetchall()
            except sqlite3.OperationalError:
                rows = []
            for i, r in enumerate(rows):
                rrf[r["id"]] = rrf.get(r["id"], 0) + 1.0 / (60 + i + 1)
                hits.setdefault(r["id"], {})["fts"] = i + 1

        # 2) semantica (coseno sobre vectores normalizados)
        if semantic:
            from . import embed
            if embed.available():
                n = c.execute("SELECT COUNT(*) FROM vecs WHERE model=?", (embed.MODEL,)).fetchone()[0]
                if n:
                    import numpy as np
                    q = embed.embed_one(query)
                    rows = c.execute("SELECT id, blob FROM vecs WHERE model=?", (embed.MODEL,)).fetchall()
                    ids = [r["id"] for r in rows]
                    m = np.frombuffer(b"".join(r["blob"] for r in rows), dtype="float32").reshape(len(rows), -1)
                    sims = m @ q
                    order = np.argsort(-sims)[: k * 3]
                    for i, j in enumerate(order):
                        rrf[ids[j]] = rrf.get(ids[j], 0) + 1.0 / (60 + i + 1)
                        hits.setdefault(ids[j], {})["vec"] = float(sims[j])
                        hits[ids[j]].setdefault("cos", float(sims[j]))

        # metadata + filtro de kind
        out = []
        for rec_id, score in rrf.items():
            row = c.execute("SELECT * FROM docs WHERE id=?", (rec_id,)).fetchone()
            if not row or (kind and row["kind"] != kind):
                continue
            body = c.execute("SELECT body FROM docs_fts WHERE id=?", (rec_id,)).fetchone()
            out.append({
                "id": rec_id, "date": row["date"], "kind": row["kind"], "title": row["title"],
                "body_part": row["body_part"], "tags": row["tags"], "score": round(score, 5),
                "cos": round(hits[rec_id].get("cos", 0.0), 3),
                "snippet": _snippet(body["body"] if body else "", query),
            })
        out.sort(key=lambda r: -r["score"])
        c.close()
        return out[:k]

    def stats(self) -> dict:
        self.init()
        c = self.conn()
        by_kind = {r[0] or "?": r[1] for r in c.execute(
            "SELECT kind, COUNT(*) FROM docs GROUP BY kind ORDER BY 2 DESC")}
        docs = c.execute("SELECT COUNT(*) FROM docs").fetchone()[0]
        vecs = c.execute("SELECT COUNT(*) FROM vecs").fetchone()[0]
        dates = c.execute("SELECT MIN(date), MAX(date) FROM docs").fetchone()
        last = c.execute("SELECT MAX(updated) FROM docs").fetchone()[0]
        c.close()
        return {"docs": docs, "vecs": vecs, "by_kind": by_kind,
                "from": dates[0], "to": dates[1], "last_update": last, "data_dir": str(self.root)}


def _snippet(body: str, query: str, width: int = 220) -> str:
    low = body.lower()
    pos = -1
    for t in re.findall(r"\w+", query, re.UNICODE):
        if len(t) < 3:
            continue
        p = low.find(t.lower())
        if p >= 0 and (pos < 0 or p < pos):
            pos = p
    if pos < 0:
        return re.sub(r"\s+", " ", body[:width]).strip()
    a = max(0, pos - width // 3)
    return ("…" if a else "") + re.sub(r"\s+", " ", body[a:a + width]).strip() + "…"
