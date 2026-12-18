# hx — historia clínica personal para agentes

Tu historia clínica, los estudios y los relatos en **archivos de texto** que lee un humano,
más un **índice semántico** que consulta un agente (Hermes y compañía).

- Fuente de verdad: un `.md` por evento en `~/.hx/records/` (YAML frontmatter + texto).
- Originales: los PDF/imágenes tal cual, en `~/.hx/raw/`.
- Índice: `~/.hx/index.db` (SQLite: FTS5 para texto + vectores para semántica).
- Búsqueda híbrida: BM25 + coseno, fusionados con RRF.
- Embeddings **locales** (fastembed / ONNX, modelo multilingüe): el dato no sale de la máquina.

No hay servidor, no hay cuenta, no hay base de datos que administrar. Es un repo y una carpeta.

## Por qué así

| Alternativa | Por qué no (para este caso) |
|---|---|
| Chroma / Qdrant / Weaviate | vector store puro: hay que poner un servicio, y el texto queda en una DB binaria; no se lee a ojo ni se versiona |
| sqlite-vec | buena opción si los vectores crecen; acá la búsqueda coseno por numpy alcanza para miles de registros |
| Khoj / Reor / Obsidian | apps para humanos, con su propio formato; al agente le cuesta meter datos y citar IDs |
| mem0 | orientado a memoria de chat, no a documentos clínicos ni a estudios con adjuntos |
| Fasten Health / OpenEMR | PHR/EMR con interfaz y esquema de historia clínica; pesados y orientados a clínica, no a un agente de archivos |

La gracia de archivos + SQLite: se lee con `cat`, se diffea, se respalda con git o rsync,
se consulta con o sin embeddings, y el agente no depende de un servicio que tenga que estar arriba.

## Instalación

```bash
git clone https://github.com/rodrigovzq/hx && cd hx
uv venv .venv --python 3.11
uv pip install --python .venv/bin/python -e ".[semantic]"
hx init
```

Sin `[semantic]` funciona igual, solo con búsqueda literal (FTS5).
Los datos van a `~/.hx` (`HX_HOME` o `-home` para cambiarlo). El repo **no** contiene datos.

## Uso

```bash
hx add-file "informe.pdf" -k study -t "RM de rodilla" -p "rodilla" --tags "rm,rodilla"
hx add -d 2025-05-02 -k symptom -t "Dolor en la rodilla al flexionar" -p "rodilla" \
       -b "Aparece al día siguiente de jugar, cede en reposo."
hx ingest ~/estudios -p "rodilla" --tags "2025"   # una carpeta entera; saltea lo ya cargado
hx set 2025-04-12-rm-de-rodilla -t "RM de rodilla"  # corregir metadatos
hx search "dolor en la rodilla al subir escaleras"
hx timeline --body-part rodilla --limit 20
hx show 2025-04-12-rm-de-rodilla
hx stats
hx reindex            # reconstruye índice y embeddings desde los .md
```

## Para un agente: desplegar y cargar una carpeta de estudios

El caso de uso central: **te dan una carpeta con estudios médicos y tenés que cargarla en la base.**

```bash
# 1. desplegar (una vez)
git clone https://github.com/rodrigovzq/hx && cd hx
uv venv .venv --python 3.11
uv pip install --python .venv/bin/python -e ".[semantic]"
hx init                                    # datos en ~/.hx

# 2. ver qué haría, sin escribir nada
hx ingest ~/estudios --dry-run

# 3. cargar (idempotente: correrlo dos veces no duplica)
hx ingest ~/estudios

# 4. verificar
hx stats                                   # docs == vectores; rango de fechas; por tipo
hx timeline --limit 20
hx search "el hallazgo que te interesa"
```

Lo que el agente tiene que hacer además de correr los comandos:

1. **Mirar el resultado del `ingest`.** Lista lo cargado, lo que ya estaba y los *pendientes de
   transcripción* (imágenes, escaneos, PDF sin capa de texto). Esos no se cargan solos: hay que
   pedir el texto y pasarlo con `hx add -k study -t "..." -b "..."`.
2. **Curar los metadatos.** El título sale del nombre del archivo y la fecha del nombre
   (`ddmmyyyy`/`yyyy-mm-dd`) o de la fecha del archivo. Revisar con `hx timeline` y corregir con
   `hx set <id> -t "..." -d AAAA-MM-DD -p "..." --tags "..."`. El cuerpo no se toca.
3. **Leer de a uno si algo no es obvio.** `hx show <id>` devuelve el texto completo.
4. **Verificar** `hx stats`: `docs == vectores` (si no, `hx reindex`) y que las fechas tengan sentido.
5. **No inventar**: si un campo no está en el estudio, se deja vacío. La fecha es la del estudio,
   no la de carga.

Salida típica:

```
+ creado  2024-03-12-laboratorio-12032024  (7 palabras)
+ creado  2026-09-17-informe-eco-musculo-esqueletica  (76 palabras)
--- 2 cargados, 0 ya estaban, 1 pendientes de transcripcion, 2 embebidos
  pendiente: foto_rodilla.jpg — no es PDF/txt/md: requiere transcripcion
```

### Registro

```markdown
---
id: 2025-04-12-rm-de-rodilla
date: 2025-04-12
kind: study
title: RM de rodilla
body_part: rodilla
tags: [rm, rodilla, 2025]
source: pdf:informe_rm_rodilla_12042025.pdf
attachments: [raw/informe_rm_rodilla_12042025.pdf]
added: '2025-04-13T10:00:00+00:00'
updated: '2025-04-13T10:00:00+00:00'
---

Texto del estudio (extraído del PDF si aplica).
```

`kind`: `study`, `symptom`, `visit`, `med`, `procedure`, `note`, `injury`.
La fecha es la del **evento** (el estudio, el día que empezó el dolor), no la de carga.

### Búsqueda

- `search` consulta FTS5 (`bm25`) y, si hay vectores, también coseno contra el modelo
  `sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2`. Los resultados se fusionan
  con Reciprocal Rank Fusion. `--no-semantic` deja solo texto; `--json` devuelve las filas.
- Los acentos se ignoran (tokenizer `remove_diacritics 2`).
- `search` devuelve `id`: ese es el identificador citable.

## Integración con agentes

- `agents/SKILL.md`: skill de Hermes (se copia a `~/.hermes/skills/`).
- `AGENTS.md`: instrucciones cortas para cualquier agente que abra el repo.

La regla: el agente **registra lo que le pasan** (texto o PDF) y **consulta por CLI**, citando el `id`.
No diagnostica; para eso hay reglas clínicas aparte.

## Privacidad

- Los datos viven en `~/.hx` (fuera del repo, en `.gitignore`) y los embeddings se calculan localmente.
- El repo publica solo el código.
- Antes de publicar algo de `~/.hx` (issue, PR, mensaje), recortar nombres, DNI y números de estudio.

## Límites conocidos

- PDF escaneado sin capa de texto: no hay OCR (queda registrado con un aviso; el texto se agrega a mano).
- Los PDF largos se recortan a 3000 caracteres para embeber; el texto completo se guarda igual y se busca por FTS.
- No hay multi-usuario, ni cifrado en reposo, ni control de acceso: es la carpeta privada de una persona.
