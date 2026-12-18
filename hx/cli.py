"""CLI de hx: historia clinica personal."""
from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
from pathlib import Path

from .store import KINDS, Store, guess_date_from_name


def extract_text(path: Path) -> tuple[str, str]:
    """Devuelve (texto, aviso)."""
    suf = path.suffix.lower()
    if suf == ".pdf":
        import pymupdf as fitz
        doc = fitz.open(path)
        txt = "\n\n".join(page.get_text("text").strip() for page in doc)
        doc.close()
        txt = "\n".join(l for l in txt.splitlines() if l.strip())
        return txt.strip(), "" if txt.strip() else "PDF sin capa de texto (escaneado): hay que OCRearlo."
    if suf in (".txt", ".md"):
        return path.read_text(encoding="utf-8", errors="replace").strip(), ""
    raise SystemExit(f"Formato no soportado: {path.suffix}. Convertir a texto con `hx add`.")


def _tag_list(s: str | None):
    return [t.strip() for t in (s or "").split(",") if t.strip()]


def cmd_init(a, s: Store):
    s.init()
    print(f"hx listo en {s.root}")


def cmd_add(a, s: Store):
    body = a.body
    if body is None:
        if sys.stdin.isatty():
            body = ""
        else:
            body = sys.stdin.read()
    atts = [s.attach(p) for p in (a.attach or [])]
    rid, created = s.add(date=a.date or dt.date.today().isoformat(), kind=a.kind, title=a.title,
                         body=body or "", body_part=a.body_part or "", tags=_tag_list(a.tags),
                         source=a.source or ("chat" if not atts else "file"), attachments=atts,
                         rec_id=a.id)
    n = s.embed_missing() if not a.no_embed else 0
    print(f"{'creado' if created else 'actualizado'} {rid}" + (f" (embeddings: {n})" if n else ""))


def cmd_add_file(a, s: Store):
    s.init()
    for raw in a.files:
        p = Path(raw).expanduser()
        if not p.exists():
            raise SystemExit(f"no existe: {p}")
        txt, warn = extract_text(p)
        title = a.title or p.stem.replace("_", " ").replace("__", " ").strip()
        date = a.date or guess_date_from_name(p.name) or dt.date.today().isoformat()
        att = s.attach(p)
        rid, created = s.add(date=date, kind=a.kind, title=title, body=txt,
                             body_part=a.body_part or "", tags=_tag_list(a.tags),
                             source=f"{p.suffix[1:] or 'file'}:{p.name}", attachments=[att],
                             rec_id=a.id)
        n = s.embed_missing() if not a.no_embed else 0
        print(f"{'creado' if created else 'actualizado'} {rid} ({len(txt.split())} palabras)"
              + (f" [embeddings: {n}]" if n else ""))
        if warn:
            print(f"  aviso: {warn}")


TEXT_EXTS = (".pdf", ".txt", ".md")
SKIP_PARTS = {".git", ".venv", "__pycache__", "node_modules"}


def cmd_ingest(a, s: Store):
    """Carga una carpeta entera de estudios. Idempotente: saltea lo que ya esta por nombre."""
    s.init()
    root = Path(a.dir).expanduser()
    if not root.is_dir():
        raise SystemExit(f"no es una carpeta: {root}")
    known = {Path(x).name for rec in s.list() for x in (rec.get("attachments") or [])}

    paths = []
    for p in sorted(root.rglob("*")):
        rel = p.relative_to(root).parts
        if any(part in SKIP_PARTS or part.startswith(".") for part in rel):
            continue
        if p.is_file():
            paths.append(p)
        if len(paths) >= a.limit:
            print(f"aviso: tope de {a.limit} archivos alcanzado; el resto no se miro")
            break

    created = skipped = 0
    pending = []
    for p in paths:
        if p.suffix.lower() not in TEXT_EXTS:
            pending.append((p, "no es PDF/txt/md: requiere transcripcion"))
            continue
        if p.name in known:
            skipped += 1
            print(f"= ya cargado   {p.name}")
            continue
        try:
            txt, warn = extract_text(p)
        except Exception as e:
            pending.append((p, f"no se pudo leer: {e}"))
            continue
        if not txt.strip():
            pending.append((p, warn or "sin texto extraible"))
            continue
        title = p.stem.replace("_", " ").replace("__", " ").strip()
        date = a.date or guess_date_from_name(p.name) or dt.date.fromtimestamp(p.stat().st_mtime).isoformat()
        if a.dry_run:
            created += 1
            print(f"? cargaria     {date}  {title}  ({len(txt.split())} palabras)")
            continue
        att = s.attach(p)
        rid, was_created = s.add(date=date, kind=a.kind, title=title, body=txt,
                                 body_part=a.body_part or "", tags=_tag_list(a.tags),
                                 source=f"{p.suffix[1:] or 'file'}:{p.name}", attachments=[att])
        created += 1
        print(f"+ {'creado' if was_created else 'actualizado'}  {rid}  ({len(txt.split())} palabras)")

    n = 0 if (a.dry_run or a.no_embed) else s.embed_missing()
    print(f"--- {created} cargados, {skipped} ya estaban, {len(pending)} pendientes de transcripcion"
          + (f", {n} embebidos" if n else ""))
    for p, why in pending:
        print(f"  pendiente: {p.name} — {why}")
    if pending:
        print("Los pendientes (imagenes, escaneos) no se registran solos: pasar su texto con `hx add`.")


def cmd_set(a, s: Store):
    """Corrige metadatos de un registro sin tocar el cuerpo (titulo, fecha, zona, tags)."""
    rec = s.get(a.id)
    if not rec:
        raise SystemExit(f"no existe: {a.id}")
    body = rec.pop("body", "")
    if a.title:
        rec["title"] = a.title
    if a.date:
        rec["date"] = a.date
    if a.body_part is not None:
        rec["body_part"] = a.body_part
    if a.tags is not None:
        rec["tags"] = _tag_list(a.tags)
    rid, _ = s.add(date=rec.get("date", ""), kind=rec.get("kind", "note"), title=rec.get("title", a.id),
                   body=body, body_part=rec.get("body_part", ""), tags=rec.get("tags") or [],
                   source=rec.get("source", ""), attachments=rec.get("attachments") or [], rec_id=a.id)
    c = s.conn(); c.execute("DELETE FROM vecs WHERE id=?", (a.id,)); c.commit(); c.close()
    s.embed_missing()
    print(f"actualizado {rid}")


def cmd_search(a, s: Store):
    res = s.search(a.query, k=a.k, kind=a.kind, semantic=not a.no_semantic)
    if a.json:
        print(json.dumps(res, ensure_ascii=False, indent=1))
        return
    if not res:
        print("sin resultados")
        return
    for i, r in enumerate(res, 1):
        extra = f"cos={r['cos']}" if r["cos"] else "solo texto"
        print(f"{i}. {r['date']} · {r['kind']} · {r['title']}  ({extra})")
        print(f"   {r['snippet']}")
        print(f"   id: {r['id']}")


def cmd_show(a, s: Store):
    rec = s.get(a.id)
    if not rec:
        raise SystemExit(f"no existe: {a.id}")
    if a.json:
        print(json.dumps(rec, ensure_ascii=False, indent=1))
        return
    for k in ("id", "date", "kind", "title", "body_part", "tags", "source", "attachments"):
        v = rec.get(k)
        if v:
            print(f"{k}: {v}")
    print("\n" + (rec.get("body") or "").strip())


def cmd_timeline(a, s: Store):
    rows = s.list(kind=a.kind, body_part=a.body_part, limit=a.limit)
    rows.sort(key=lambda m: str(m.get("date", "")))
    if a.json:
        print(json.dumps(rows, ensure_ascii=False, indent=1))
        return
    for m in rows[-a.limit:]:
        print(f"{m.get('date','?'):10} · {m.get('kind','?'):9} · {m.get('title','?')}"
              + (f"  [{m.get('body_part')}]" if m.get("body_part") else ""))


def cmd_stats(a, s: Store):
    st = s.stats()
    if a.json:
        print(json.dumps(st, ensure_ascii=False, indent=1))
        return
    print(f"registros: {st['docs']}  ·  vectores: {st['vecs']}")
    print(f"rango de fechas: {st['from']} → {st['to']}")
    print("por tipo: " + ", ".join(f"{k}={v}" for k, v in st["by_kind"].items()))
    print(f"datos: {st['data_dir']}")


def cmd_reindex(a, s: Store):
    r = s.reindex(force_vectors=a.force)
    print(json.dumps(r, ensure_ascii=False))


def build_parser():
    p = argparse.ArgumentParser(prog="hx", description="Historia clinica personal con busqueda semantica")
    p.add_argument("--home", help="directorio de datos (o HX_HOME; default ~/.hx)")
    sub = p.add_subparsers(dest="cmd", required=True)

    sub.add_parser("init", help="crea el directorio de datos y la base").set_defaults(fn=cmd_init)

    a = sub.add_parser("add", help="alta/actualizacion de un registro de texto")
    a.add_argument("-d", "--date", help="fecha del evento YYYY-MM-DD")
    a.add_argument("-k", "--kind", choices=KINDS, default="note")
    a.add_argument("-t", "--title", required=True)
    a.add_argument("-b", "--body", help="cuerpo; '-' o vacío = stdin")
    a.add_argument("-p", "--body-part", help="zona del cuerpo, ej. 'rodilla izquierda'")
    a.add_argument("--tags", help="separados por coma")
    a.add_argument("--source", help="origen (chat, pdf, visita, ...)")
    a.add_argument("--attach", action="append", help="archivo a adjuntar en raw/ (repetible)")
    a.add_argument("--id", help="forzar id")
    a.add_argument("--no-embed", action="store_true")
    a.set_defaults(fn=cmd_add)

    a = sub.add_parser("add-file", help="alta desde PDF/texto (adjunta el original)")
    a.add_argument("files", nargs="+")
    a.add_argument("-d", "--date")
    a.add_argument("-k", "--kind", choices=KINDS, default="study")
    a.add_argument("-t", "--title")
    a.add_argument("-p", "--body-part")
    a.add_argument("--tags")
    a.add_argument("--id")
    a.add_argument("--no-embed", action="store_true")
    a.set_defaults(fn=cmd_add_file)

    a = sub.add_parser("ingest", help="carga una carpeta entera de estudios (idempotente)")
    a.add_argument("dir")
    a.add_argument("-k", "--kind", choices=KINDS, default="study")
    a.add_argument("-d", "--date")
    a.add_argument("-p", "--body-part")
    a.add_argument("--tags")
    a.add_argument("--limit", type=int, default=200)
    a.add_argument("--dry-run", action="store_true")
    a.add_argument("--no-embed", action="store_true")
    a.set_defaults(fn=cmd_ingest)

    a = sub.add_parser("set", help="corrige metadatos de un registro (titulo, fecha, zona, tags)")
    a.add_argument("id")
    a.add_argument("-t", "--title")
    a.add_argument("-d", "--date")
    a.add_argument("-p", "--body-part")
    a.add_argument("--tags")
    a.set_defaults(fn=cmd_set)

    a = sub.add_parser("search", help="busqueda hibrida (texto + semantica)")
    a.add_argument("query")
    a.add_argument("-k", type=int, default=6)
    a.add_argument("--kind", choices=KINDS)
    a.add_argument("--no-semantic", action="store_true")
    a.add_argument("--json", action="store_true")
    a.set_defaults(fn=cmd_search)

    a = sub.add_parser("show", help="ver un registro completo")
    a.add_argument("id")
    a.add_argument("--json", action="store_true")
    a.set_defaults(fn=cmd_show)

    a = sub.add_parser("timeline", help="lista cronologica")
    a.add_argument("--kind", choices=KINDS)
    a.add_argument("--body-part")
    a.add_argument("--limit", type=int, default=30)
    a.add_argument("--json", action="store_true")
    a.set_defaults(fn=cmd_timeline)

    a = sub.add_parser("stats", help="resumen")
    a.add_argument("--json", action="store_true")
    a.set_defaults(fn=cmd_stats)

    a = sub.add_parser("reindex", help="reconstruye indice y embeddings")
    a.add_argument("--force", action="store_true", help="re-embebe todo")
    a.set_defaults(fn=cmd_reindex)

    return p


def main(argv=None):
    args = build_parser().parse_args(argv)
    s = Store(args.home)
    try:
        args.fn(args, s)
    except BrokenPipeError:
        pass


if __name__ == "__main__":
    main()
