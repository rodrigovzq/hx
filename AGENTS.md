# AGENTS.md

Este repo es `hx`, una historia clínica personal en markdown (`~/.hx/records/`) con índice
SQLite + embeddings locales (`~/.hx/index.db`).

- Leé `agents/SKILL.md`: es el procedimiento (registrar / consultar / reglas).
- CLI: `hx init | add | add-file | ingest <carpeta> | set <id> | search | show | timeline | stats | reindex`.
- Datos en `~/.hx` (`HX_HOME`), fuera del repo. No los publiques.
- El agente registra lo que le pasan y responde citando el `id`. No diagnostica.
