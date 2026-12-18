---
name: historia-clinica
description: "Use when Rodri manda estudios médicos o relatos de salud."
version: 1.0.0
author: Hermes Agent
license: MIT
metadata:
  hermes:
    tags: [salud, historia-clinica, hx, sqlite, busqueda-semantica]
---

# Historia clínica personal (hx)

## When to Use

- Rodri manda un estudio (PDF de RM, eco, laboratorio, informe, receta) o cuenta por chat un
  síntoma, una visita, una lesión, una medicación.
- Pregunta "¿qué estudios tengo?", "¿cuándo empezó X?", "¿qué decía la eco?", "¿qué me dijeron de...?".

## Dónde vive

- CLI: `hx` (wrapper en `/root/.local/bin/hx`; repo fuente `/root/hx`, publicado en github.com/rodrigovzq/hx).
- Datos: `/root/.hx` (`records/*.md`, `raw/` originales, `index.db`). **Privados, nunca en git ni en el chat.**

## Registrar

1. **Archivo** (PDF con texto, .txt, .md):
   ```bash
   hx add-file "/ruta/informe.pdf" -k study -t "<título legible>" -p "<zona del cuerpo>" --tags "a,b,<año>"
   ```
   Extrae el texto, adjunta el original en `raw/` y saca la fecha del nombre del archivo
   (`ddmmyyyy` o `yyyy-mm-dd`); si no la encuentra, pasar `-d AAAA-MM-DD`.
   Verificar la fecha con `hx show <id>`: si el nombre miente, corregir con `-d` y el mismo `-t`.
2. **Relato de chat**: `hx add -d AAAA-MM-DD -k symptom -t "..." -p "rodilla izquierda" --tags "..." -b "..."`.
   - Un registro por evento y por fecha; no fusionar días distintos.
   - El cuerpo va con **sus palabras**, sin interpretar ni reordenar; lo interpretado no se guarda.
   - `-k`: `study` | `symptom` | `visit` | `med` | `procedure` | `note` | `injury`.
   - Si es un relato que ya se guardó antes, actualizar con el mismo id (`--id`).
3. **Imagen escaneada o foto**: `hx` no hace OCR. `add-file` solo acepta `.pdf/.txt/.md`. Para imágenes,
   OCRear y cargar con `hx add --attach <img> -b "<transcripción>"` (un registro por estudio, no por foto).
   - OCR: `python3 -c "from rapidocr_onnxruntime import RapidOCR; ..."` (instalado en el python del sistema;
     no hay tesseract). Imprimí el texto crudo con `\n`.join(t[1] for t in res) y guardalo tal cual, con la
     leyenda de que es transcripción y no interpretación.
   - Manuscrito: OCR y visión no son confiables → registrar el documento y marcar "pendiente transcripción de Rodri".
   - Para cuadros numéricos chicos, verificar con `vision_analyze` sobre un crop ampliado (la primera lectura
     de un ECG entero puede diferir de la del crop: vale el crop).
   - Radiografías/ecografías impresas: no se interpretan; como mucho se transcribe el encabezado legible.
   - Sets grandes (ej. 21 fotos clínicas): UN registro con todos los adjuntos `--attach` repetido, no 21 registros.
4. Después de cargar, `hx stats` confirma conteo y si quedó embebido (`vectores == registros`);
   si no, `hx reindex`.

### Cargar una carpeta entera

Cuando Rodri pasa una carpeta (o un zip descomprimido) con estudios:

```bash
hx ingest "<carpeta>" --dry-run                 # ver qué cargaría, sin escribir
hx ingest "<carpeta>" -p "<zona>" --tags "<año>"
hx timeline --limit 30                          # revisar títulos y fechas
hx set <id> -t "<título legible>" -d AAAA-MM-DD -p "<zona>" --tags "a,b"   # curar metadatos
hx stats                                        # docs == vectores
```

- Es idempotente: saltea por nombre de archivo lo que ya está en `raw/`.
- Los **pendientes** del `ingest` (imágenes, escaneos, PDF sin capa de texto) no se registran:
  avisar cuáles son y pedir la transcripción, o pasar el texto con `hx add`.
- El título sale del nombre del archivo y la fecha del nombre (`ddmmyyyy`/`yyyy-mm-dd`):
  revisar y corregir con `hx set`, que no toca el cuerpo.

## Consultar

- `hx search "consulta"` — híbrida (texto + semántica), devuelve `id` y fragmento.
- `hx search "..." --kind study --json` / `hx search "..." --no-semantic --json` para parsear.
- `hx show <id>` · `hx timeline --body-part rodilla --limit 20 --json` · `hx stats --json`.
- **Citar siempre el id** del registro del que sale el dato. Si no está en la base, decir que no está.
- Para responder dudas clínicas: cruzar con la skill `injury-rehab-guidance` (reglas clínicas, sin diagnosticar).

## Origen: Nextcloud (documentos de Rodri)

Sus estudios viven en Nextcloud: `Documents/Medico/{Ordenes,Resultados medicos/...}`.
Path del host TrueNAS (requiere ssh, ver skill `truenas-ssh`):
`/mnt/Data/app_data/Cloud/<usuario-nextcloud>/files/Documents/Medico` (owner `www-data` 700 → `sudo -n tar/ls/cat`).
Bajada completa sin `scp` (que falla por permisos):
`$SSH "sudo -n tar cf - -C '<dir>' ." 2>/dev/null | tar xf -` en un directorio local de staging, y borrar el staging al terminar.
Ojo: `--exclude` de `tar` en un pipe se comportó distinto de lo esperado (bajó lo excluido); no confiar en él, filtrar al cargar.

Antes de cargar, revisar: tamaño 0 (archivos corruptos en Nextcloud), y **la fecha del nombre puede mentir**
(ej. `laboratorio ... 2024.PDF` tenía fecha 10/02/2025 adentro) → manda la fecha del informe, y el nombre
viejo queda como tag (`archivo-nombrado-2024`).

## Reglas

- Registro primero, respuesta después: cargar el estudio/relato en el mismo turno en que llega.
- No borrar ni reescribir registros sin permiso; corregir = nuevo `add` con el mismo id.
- No inventar datos clínicos ni completar campos que no vinieron.
- Antes de pegar algo de la base en un issue/README/chat público: recortar nombre, DNI y número de estudio.
