# Class Transcriber

Aplicación para transcribir grabaciones largas de clases universitarias (60–120
minutos) que **mezclan español e inglés** y contienen mucha terminología técnica
de informática, telecomunicaciones, IA/ML, redes y programación.

- Transcribe, **no traduce**: los términos técnicos ingleses se conservan tal
  cual dentro de una frase en español.
- Perfiles de asignatura con vocabulario propio que se inyecta como contexto al
  motor de transcripción.
- GPU NVIDIA cuando está disponible, con *fallback* automático a CPU.
- **Detección del profesor** (opcional): diarización local con pyannote,
  hablante dominante por tiempo de habla y transcripción «solo profesor» sin
  perder nunca la completa.
- **Biblioteca**: cada clase completada se conserva con su grabación,
  transcripción, exports y metadatos; sobrevive a reinicios y se reproduce en
  el navegador sincronizada con el texto.
- **Chat con la clase** (opcional): un modelo de lenguaje **local** (Ollama)
  responde preguntas sobre la transcripción — resumen por puntos, qué se acordó
  al final, tareas y fechas — después de leerla entera. Nada sale del equipo.
- Backend FastAPI + frontend React/TypeScript, con arquitectura por capas para
  poder cambiar de motor de transcripción sin reescribir la aplicación.

> **Estado: V1.5.** La cadena audio → diarización → Faster-Whisper →
> transcripción → biblioteca → exportación está completa. Ver [Roadmap](#roadmap)
> y [Estado actual](#estado-actual).

---

## Inicio rápido

En Windows, doble clic en el acceso directo **Class Transcriber** del
escritorio. Si no está, se crea con:

```powershell
.\scripts\crear-acceso-directo.ps1
```

El acceso directo ejecuta `scripts\start.ps1`, que es lo mismo que lanzar en
PowerShell:

```powershell
.\scripts\start.ps1
```

Desde **Git Bash** el equivalente es:

```bash
./scripts/start.sh
```

Eso deja el proyecto funcionando en <http://localhost:5173>. El script:

1. Comprueba Python, Node y FFmpeg, y los instala con `winget` si faltan
   (`start.ps1`; `start.sh` solo avisa).
2. Crea el entorno virtual en `backend/.venv` si no existe.
3. Instala las dependencias de Python y de Node **solo si hacen falta**, y
   también cuando detecta que alguna falta de verdad.
4. Crea `backend/.env` y `frontend/.env` a partir de los `.env.example` si faltan.
5. Comprueba que el motor de transcripción **se puede cargar**, que FFmpeg
   responde y si la GPU está disponible, y explica lo que no puede arreglar
   solo (ver [Cuando algo no arranca](#cuando-algo-no-arranca)).
6. Arranca backend (`:8000`) y frontend (`:5173`) a la vez, y **abre el
   navegador solo cuando el backend responde**: la interfaz sin API únicamente
   muestra errores. Si el frontend tarda (primer arranque de Vite), sigue
   esperando y abre en cuanto está listo.

`Ctrl+C` para y limpia ambos servidores.

Es **idempotente**: en los arranques siguientes no reinstala nada (tarda menos
de un segundo). Detecta que hay que reinstalar comparando el contenido de
`requirements*.txt` y `package-lock.json` con el de la última instalación, así
que basta con volver a ejecutarlo después de un `git pull`.

### Modos

| PowerShell                          | Git Bash                      | Qué hace                                |
| ----------------------------------- | ----------------------------- | --------------------------------------- |
| `.\scripts\start.ps1`               | `./scripts/start.sh`          | Prepara todo y lanza backend + frontend |
| `.\scripts\start.ps1 -Mode setup`   | `./scripts/start.sh setup`    | Solo prepara el entorno                 |
| `.\scripts\start.ps1 -Mode check`   | —                             | Solo diagnostica, sin instalar ni lanzar |
| `.\scripts\start.ps1 -Mode backend` | `./scripts/start.sh backend`  | Solo el backend                         |
| `.\scripts\start.ps1 -Mode frontend`| `./scripts/start.sh frontend` | Solo el frontend                        |

Opciones de `start.ps1`: `-Port 8080`, `-FrontendPort 5174`, `-ForceInstall`
(reinstala aunque no haya cambios), `-NoInstall` (solo informa), `-NoBrowser`,
`-Diarization` (instala también PyTorch y pyannote, ~3 GB), `-Reload` (reinicia
el backend al cambiar su código; solo para desarrollar, porque un reinicio mata
la transcripción en curso).

**El arranque no espera por las comprobaciones.** Tras las instantáneas (existe
el entorno, las dependencias no han cambiado) se lanzan backend y frontend a la
vez, y el diagnóstico del entorno corre **en paralelo**: su informe aparece
cuando termina, resumido en una línea si todo está bien. En el arranque normal
no carga PyTorch ni pyannote (solo mira que estén en disco; el diagnóstico
completo es `-Mode check`). Si dice que falta un paquete, se reinstalan las
dependencias y se relanza el backend. El backend, por su parte, detecta la GPU
en segundo plano: responde en cuanto está listo. En total, unos 5 s hasta poder
usar la aplicación.

**Si la aplicación ya está abierta**, volver a pulsar el acceso directo no lanza
una segunda copia: abre el navegador y termina. Y si aun así coinciden dos
backends sobre los mismos datos, el segundo no ejecuta la limpieza de arranque
(un cerrojo en `data/.backend.lock` lo impide), para no borrar los temporales
de la transcripción que el primero tenga a medias.

**Si el puerto está ocupado no hace falta hacer nada**: el lanzador avisa de
quién lo tiene y arranca en el siguiente libre (hasta 20 más arriba), tanto el
backend como el frontend. Si el backend acaba en otro puerto, al frontend se le
pasa la URL de la API por el entorno, así que siguen hablándose sin tocar
`frontend/.env`. En Git Bash es igual con `API_PORT=8080 ./scripts/start.sh`.

El diagnóstico por separado, sin tocar nada:

```powershell
.\scripts\check-env.ps1
```

```bash
python scripts/diagnose.py          # también funciona sin el entorno preparado
```

### Variables opcionales

```bash
API_PORT=8080 ./scripts/start.sh       # otro puerto para el backend
FORCE_INSTALL=1 ./scripts/start.sh     # reinstala aunque no haya cambios
```

> Si `./scripts/start.sh` da «Permission denied», ejecuta una vez
> `chmod +x scripts/start.sh` (o usa `bash scripts/start.sh`).
>
> En [`scripts/`](scripts/) hay además: `setup.ps1`, `dev-backend.ps1`,
> `dev-frontend.ps1`, `test.ps1`, `check-env.ps1`, `diagnose.py` (diagnóstico),
> `make_icon.py` (icono del acceso directo).

### Cuando algo no arranca

El lanzador distingue dos cosas que se parecen mucho en pantalla:

- **Falta de verdad** (`[FALTA]`): el paquete o el programa no están. Lo
  instala él mismo (`pip`, `npm`, `winget`).
- **Está pero Windows no lo deja cargar** (`[BLOQUEADO]`): reinstalar no sirve
  de nada. Pasa con el **Control de aplicaciones inteligente** (Smart App
  Control): bloquea las librerías nativas sin firma reconocida, entre ellas la
  de CTranslate2, que es el motor de Whisper. Síntomas: `/health` en
  `degraded`, la aplicación dice que no puede transcribir y **la GPU aparece
  como no detectada** (la consulta CUDA también pasa por esa librería).

  Se arregla desactivándolo: *Seguridad de Windows → Control de aplicaciones y
  navegador → Control de aplicaciones inteligente → Desactivado*. Windows solo
  permite desactivarlo una vez: para volver a activarlo hay que reinstalar el
  sistema. Sin desactivarlo la aplicación funciona, pero no transcribe.

  Para ver qué archivo se bloqueó:

  ```powershell
  Get-WinEvent -LogName 'Microsoft-Windows-CodeIntegrity/Operational' -MaxEvents 20
  ```

El resto del README explica los requisitos, la instalación manual paso a paso y
la configuración con detalle.

---

## Índice

1. [Inicio rápido](#inicio-rápido)
2. [Arquitectura](#arquitectura)
3. [Requisitos](#requisitos)
4. [Instalación](#instalación)
5. [Configuración](#configuración)
6. [Ejecución](#ejecución)
7. [API](#api)
8. [Speaker diarization](#speaker-diarization)
9. [Biblioteca](#biblioteca)
10. [Operaciones de audio](#operaciones-de-audio)
11. [Chat con la clase](#chat-con-la-clase)
12. [Limpiador de documentos](#limpiador-de-documentos)
13. [Perfiles de asignatura](#perfiles-de-asignatura)
14. [Estructura del proyecto](#estructura-del-proyecto)
15. [Tests y calidad](#tests-y-calidad)
16. [Estado actual](#estado-actual)
17. [Roadmap](#roadmap)

---

## Arquitectura

```
┌─────────────────────────────┐        ┌──────────────────────────────────┐
│  Frontend (React + Vite)    │  HTTP  │  Backend (FastAPI)               │
│  components / pages / hooks │ ─────▶ │  api → services → models → core  │
│  services/api.ts            │        │                                  │
└─────────────────────────────┘        └──────────────┬───────────────────┘
                                                      │
                         ┌────────────────────────────┼────────────────────────────┐
                         ▼                            ▼                            ▼
                   AudioService              TranscriptionService          PostProcessing
                   (FFmpeg, temporales)      (Faster-Whisper, CUDA/CPU)    (limpieza, V2: términos)
                         │                            │                            │
                         └────────────────────────────┴────────────────────────────┘
                                                      ▼
                                        data/transcripts/<id>.json  +  export .txt/.md/.json/.srt/.vtt
```

Capas del backend:

| Capa               | Responsabilidad                                              |
| ------------------ | ------------------------------------------------------------ |
| `app/api`          | Rutas HTTP, dependencias inyectables, mapeo de errores        |
| `app/schemas`      | DTOs de entrada/salida de la API                              |
| `app/services`     | Lógica de negocio: audio, transcripción, postproceso, export  |
| `app/models`       | Modelos de dominio (Pydantic)                                 |
| `app/core`         | Configuración, logging, excepciones, contenedor de servicios  |

El detalle de por qué está organizado así, junto con los puntos de extensión,
está en **[docs/architecture.md](docs/architecture.md)**.

---

## Requisitos

| Software  | Versión           | Notas                                                   |
| --------- | ----------------- | ------------------------------------------------------- |
| Python    | 3.11 o superior   | Probado con 3.13                                        |
| Node.js   | 20 o superior     | Probado con 24                                          |
| FFmpeg    | 6 o superior      | Obligatorio: sin él no se puede procesar audio          |
| GPU CUDA  | Opcional          | NVIDIA con drivers recientes; sin ella se usa CPU       |
| Ollama    | Opcional          | Solo para el [chat con la clase](#chat-con-la-clase); modelo `qwen3.5:9b` (6,6 GB) |

### Python

```powershell
python --version
```

Si no está instalado: <https://www.python.org/downloads/windows/> (marca
«Add python.exe to PATH» durante la instalación).

### Node.js

```powershell
node --version
npm --version
```

### FFmpeg

FFmpeg **no se instala desde Python**: es un binario del sistema.

```powershell
winget install Gyan.FFmpeg
```

Cierra la terminal, abre una nueva y comprueba que está en el `PATH`:

```powershell
ffmpeg -version
```

Si prefieres no tocar el `PATH`, indica la ruta completa en `backend/.env`:

```dotenv
FFMPEG_BINARY=C:/ffmpeg/bin/ffmpeg.exe
FFPROBE_BINARY=C:/ffmpeg/bin/ffprobe.exe
```

La aplicación comprueba FFmpeg al arrancar (aviso en el log), lo refleja en
`GET /api/v1/health` y devuelve `503` con un mensaje claro si se intenta
procesar audio sin él.

### CUDA / GPU

La transcripción usa **CTranslate2** (dentro de `faster-whisper`). Para ir por
GPU necesita dos librerías de NVIDIA que **no vienen en su rueda de pip**:
cuBLAS 12 y cuDNN 9. Se instalan como paquetes de Python — ya están en
`requirements.txt` — y la aplicación registra sus DLL en el proceso al
arrancar, así que no hace falta instalar el CUDA Toolkit ni PyTorch:

```text
nvidia-cublas-cu12
nvidia-cudnn-cu12
```

Solo se necesitan drivers NVIDIA recientes. Comprueba que todo cuadra desde el
entorno virtual:

```powershell
cd backend
.\.venv\Scripts\Activate.ps1
python -c "import ctranslate2; print(ctranslate2.get_cuda_device_count())"
```

- `1` o más → se usará la GPU con `TRANSCRIPTION_DEVICE=auto`.
- `0` → se usará CPU automáticamente (mucho más lento: una clase de 90 minutos
  puede tardar horas con `large-v3`; en ese caso baja a `medium` o `small`).

`GET /api/v1/health` es la fuente de verdad: si `transcription.available` es
`false`, `transcription.detail` dice exactamente qué falta y cómo instalarlo.
Un `Library cublas64_12.dll is not found` significa que faltan esos paquetes;
la aplicación lo detecta al arrancar y **no** lanza la transcripción para que
no falle a mitad de una clase de dos horas.

Si tu GPU es muy reciente (Blackwell / RTX 50xx) y CTranslate2 no la reconoce,
actualiza los drivers y `pip install -U ctranslate2`, o fuerza
`TRANSCRIPTION_DEVICE=cpu` mientras tanto.

Consumo aproximado de VRAM con `float16`: `large-v3` ≈ 4–5 GB, `medium` ≈ 2 GB,
`small` ≈ 1 GB. Con menos VRAM, usa `TRANSCRIPTION_COMPUTE_TYPE=int8_float16`.

---

## Instalación

### Opción rápida

Git Bash:

```bash
./scripts/start.sh setup
```

PowerShell:

```powershell
.\scripts\start.ps1 -Mode setup
```

Ambos crean el entorno virtual, instalan backend y frontend, generan los `.env`
y comprueban el entorno. (`setup.ps1` sigue existiendo y hace lo mismo sin el
diagnóstico ni la instalación de herramientas del sistema.)

### Paso a paso

**1. Entorno virtual y dependencias del backend**

```powershell
cd backend
python -m venv .venv
```

> Si tienes el lanzador de Python instalado, `py -m venv .venv` es equivalente.

```powershell
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

Dependencias de desarrollo (pytest, ruff…):

```powershell
pip install -r requirements-dev.txt
```

> Si PowerShell bloquea la activación del entorno:
> `Set-ExecutionPolicy -Scope CurrentUser -ExecutionPolicy RemoteSigned`

**2. Dependencias del frontend**

```powershell
cd frontend
npm install
```

**3. (Opcional) Diarización de hablantes**

Solo si quieres detectar al profesor y filtrar a los alumnos. Son ~3 GB
(PyTorch con CUDA) y van en un archivo aparte para que el resto funcione sin
ellas:

```powershell
cd backend
.\.venv\Scripts\Activate.ps1
pip install -r requirements-diarization.txt
```

Después hace falta acceso al modelo en Hugging Face: ver
[Speaker diarization](#speaker-diarization).

**4. Archivos de configuración**

```powershell
Copy-Item backend\.env.example backend\.env
Copy-Item frontend\.env.example frontend\.env
```

---

## Configuración

Toda la configuración del backend está centralizada en
[`app/core/config.py`](backend/app/core/config.py) y se sobrescribe con
`backend/.env`. Nunca hay rutas, puertos ni nombres de modelo repartidos por el
código.

Variables principales:

| Variable                       | Por defecto      | Descripción                                        |
| ------------------------------ | ---------------- | -------------------------------------------------- |
| `APP_ENV`                      | `development`    | `development` / `production` / `test`              |
| `API_HOST` / `API_PORT`        | `127.0.0.1:8000` | Dirección del backend                              |
| `CORS_ORIGINS`                 | `localhost:5173` | Orígenes permitidos (lista CSV; nunca `*`)         |
| `DATA_DIR` y derivados         | `../data`        | Audio, transcripciones y temporales                |
| `MAX_UPLOAD_SIZE_MB`           | `2048`           | Tamaño máximo de subida                            |
| `ALLOWED_EXTENSIONS`           | `.mp3,.wav,.m4a,.mp4,.ogg` | Formatos admitidos                       |
| `WHISPER_MODEL`                | `large-v3`       | Modelo de Whisper por defecto                      |
| `WHISPER_AVAILABLE_MODELS`     | `tiny,…,large-v3,distil-large-v3` | Modelos que la interfaz ofrece al transcribir (se descargan al primer uso) |
| `TRANSCRIPTION_DEVICE`         | `auto`           | `cuda` / `cpu` / `auto`                            |
| `TRANSCRIPTION_COMPUTE_TYPE`   | `float16`        | Precisión en GPU                                   |
| `TRANSCRIPTION_LANGUAGE`       | *(vacío)*        | Vacío = detección automática (recomendado); un código impone ese idioma a todas las clases |
| `TRANSCRIPTION_MULTILINGUAL`   | `true`           | Detectar el idioma en cada tramo de voz: una grabación puede tener varios idiomas |
| `TRANSCRIPTION_LANGUAGE_SWITCH_PROBABILITY` | `0.6` | Confianza mínima para cambiar de idioma respecto al tramo anterior |
| `TRANSCRIPTION_LANGUAGE_WINDOW_SECONDS` | `30` | Bloques de habla agrupados hasta estos segundos para detectar el idioma |
| `TRANSCRIPTION_LANGUAGE_REFINE` | `true` | Junto a un cambio de idioma, volver a transcribir bloque a bloque para no perder la parte en el otro idioma |
| `KEEP_ORIGINAL_AUDIO`          | `true`           | Conservar la grabación al terminar bien            |
| `CLEANUP_ON_STARTUP`           | `true`           | Barrer restos de la ejecución anterior al arrancar |
| `TRASH_DIR`                    | `../data/trash`  | Papelera: lo que se elimina desde la interfaz se mueve aquí |
| `TRASH_RETENTION_DAYS`         | `30`             | Días hasta purgar la papelera al arrancar (`0` = solo a mano) |
| `CHAT_ENABLED`                 | `true`           | Activa el chat con la clase (necesita Ollama; ver [Chat con la clase](#chat-con-la-clase)) |
| `OLLAMA_BASE_URL`              | `http://127.0.0.1:11434` | Dónde escucha Ollama                                |
| `CHAT_MODEL`                   | `qwen3.5:9b`     | Modelo de Ollama que responde (cualquiera de `ollama list`) |
| `CHAT_THINK`                   | `false`          | Modo de razonamiento de los modelos que lo tienen; desactivado porque con una clase entera no llega a responder |
| `CHAT_CONTEXT_TOKENS`          | `65536`          | Ventana de contexto **máxima**; para cada clase se pide la más pequeña en la que cabe entera (8k, 16k, 32k, 64k) |
| `CHAT_MAX_RESPONSE_TOKENS`     | `1536`           | Longitud máxima de cada respuesta                           |
| `CHAT_KEEP_ALIVE`              | `10m`            | Tiempo que Ollama mantiene el modelo en memoria tras responder (`0` = lo descarga al acabar) |
| `SANITIZE_MAX_SIZE_MB`         | `25`             | Tamaño máximo del documento en el limpiador de marcas invisibles |
| `SANITIZE_MAX_ZIP_ENTRIES`     | `2000`           | Partes internas máximas de un `.docx`/`.odt` (defensa contra ZIP maliciosos) |
| `SANITIZE_MAX_EXPANDED_MB`     | `200`            | Tamaño máximo ya descomprimido de ese ZIP                   |
| `HF_TOKEN`                     | *(vacío)*        | Token de Hugging Face para descargar el modelo de diarización (secreto) |
| `DIARIZATION_ENABLED`          | `true`           | Activar la diarización si está instalada           |
| `DIARIZATION_MODEL`            | `pyannote/speaker-diarization-community-1` | Modelo de pyannote |
| `DIARIZATION_DEVICE`           | `auto`           | `cuda` / `cpu` / `auto` (lo decide PyTorch)         |
| `DOMINANT_SPEAKER_MIN_SHARE`   | `0.5`            | Participación mínima para dar por profesor al dominante |
| `DOMINANT_SPEAKER_MIN_MARGIN`  | `0.2`            | Margen mínimo sobre el segundo hablante             |
| `PROFESSOR_ONLY_DEFAULT`       | `true`           | Valor inicial de «Priorizar únicamente la voz principal» |
| `AUDIO_EDIT_MAX_CONCURRENT`    | `1`              | Operaciones de FFmpeg (dividir, unir, recortar, mejorar) a la vez |
| `AUDIO_EDIT_MAX_QUEUED`        | `4`              | Operaciones en espera antes de responder `409 AUDIO_EDIT_BUSY` |
| `AUDIO_STREAM_MAX_CONCURRENT`  | `3`              | Descargas convertidas al vuelo simultáneas (`503` si se supera) |
| `AUDIO_MIN_PART_SECONDS`       | `1.0`            | Tramo mínimo al dividir o recortar                 |
| `AUDIO_MAX_PARTS`              | `20`             | Partes máximas al dividir / tramos al recortar     |
| `AUDIO_MAX_MERGE_SOURCES`      | `10`             | Grabaciones máximas en una unión                   |
| `WAVEFORM_BUCKETS`             | `2000`           | Resolución de la forma de onda cacheada            |
| `DOWNLOAD_DEFAULT_BITRATE`     | `160k`           | Bitrate por defecto de las descargas convertidas   |

Cambiar de GPU a CPU **no requiere tocar código**:

```dotenv
TRANSCRIPTION_DEVICE=cpu
TRANSCRIPTION_CPU_COMPUTE_TYPE=int8
WHISPER_MODEL=medium
```

El frontend se configura con `frontend/.env` (`VITE_API_BASE_URL`,
`VITE_API_PREFIX`, `VITE_MAX_UPLOAD_SIZE_MB`, `VITE_JOB_POLL_INTERVAL_MS`).

---

## Ejecución

Lo más cómodo es `./scripts/start.sh` ([Inicio rápido](#inicio-rápido)), que
levanta las dos partes con un comando. A mano, en dos terminales:

**Backend** (terminal 1):

```powershell
cd backend
.\.venv\Scripts\Activate.ps1
uvicorn app.main:app --reload
```

- API: <http://localhost:8000>
- Documentación interactiva: <http://localhost:8000/docs>

**Frontend** (terminal 2):

```powershell
cd frontend
npm install
npm run dev
```

- Interfaz: <http://localhost:5173>

Atajos equivalentes:

```bash
./scripts/start.sh backend     # Git Bash
./scripts/start.sh frontend
```

```powershell
.\scripts\start.ps1 -Mode backend    # PowerShell (comprueba el entorno antes)
.\scripts\start.ps1 -Mode frontend
.\scripts\dev-backend.ps1            # arranque pelado, sin comprobaciones
.\scripts\dev-frontend.ps1
.\scripts\check-env.ps1              # diagnostico: Python, Node, FFmpeg, paquetes y GPU
```

> La primera transcripción descarga el modelo de Whisper (≈ 3 GB con
> `large-v3`). Es normal que tarde.

---

## API

Prefijo: `/api/v1`

| Método | Ruta                            | Descripción                                                  |
| ------ | ------------------------------- | ------------------------------------------------------------ |
| `GET`  | `/health`                       | Estado del servicio, FFmpeg, modelo, GPU y diarización       |
| `GET`  | `/subjects`                     | Asignaturas con su número de clases (`transcription_count`)  |
| `POST` | `/subjects`                     | Crea una asignatura (`name`, `description?`, `vocabulary?`); el id sale del nombre (`201`; `409` si ya existe una equivalente) |
| `GET`  | `/subjects/{id}`                | Detalle de una asignatura                                    |
| `PATCH` | `/subjects/{id}`               | Edita nombre, descripción o vocabulario (solo lo que se envía) |
| `DELETE` | `/subjects/{id}`              | Envía la asignatura **y todas sus clases** a la papelera, como un lote |
| `POST` | `/transcriptions`               | Sube una grabación: crea la **clase** (ficha) y, si `transcribe=true` (por defecto), encola su transcripción (`202`). Campos: `file`, `title`, `subject`, `lecture`, `professor_only`, `file_modified`, `transcribe`, `inbox`, `model`, `language` (`auto` por defecto: varios idiomas) |
| `GET`  | `/transcriptions`               | Biblioteca ordenada por fecha de la clase (`?subject=` filtra; `?inbox=true` muestra la bandeja) + trabajos vivos (`jobs`) |
| `GET`  | `/transcriptions/{id}`          | Detalle de la clase: ficha, `transcription_status`, transcripción activa (o `null`), `versions`, `job` en curso, `last_error` |
| `PATCH` | `/transcriptions/{id}`         | Edita título, asignatura, referencia o `inbox` (clasificar) y regenera los exports (`409` si aún se procesa) |
| `DELETE` | `/transcriptions/{id}`        | Envía la clase (grabación, ficha, versiones y exports) a la papelera |
| `POST` | `/transcriptions/{id}/transcribe` | Transcribe (o vuelve a transcribir) la clase (`202` con el trabajo; `{model?, professor_only?, language?}`; `409 OPERATION_CONFLICT` si ya tiene un trabajo; `422 UNKNOWN_LANGUAGE`) |
| `GET`  | `/transcriptions/{id}/versions` | Versiones de la transcripción (la activa primero)           |
| `POST` | `/transcriptions/{id}/versions/{vid}/activate` | Hace activa una versión guardada y regenera los exports |
| `GET`  | `/transcriptions/{id}/export`   | Exporta la activa (`?format=txt\|md\|json\|srt\|vtt&view=primary\|professor\|full`) |
| `GET`  | `/transcriptions/{id}/audio`    | Grabación original, con `Range` (seek) y sin cargarla en RAM (`?download=1` la descarga) |
| `GET`  | `/transcriptions/{id}/waveform` | Forma de onda (picos 0-1 por cubo), cacheada junto al audio |
| `GET`  | `/transcriptions/{id}/download` | Grabación convertida al vuelo (`?format=mp3\|wav\|ogg\|m4a&bitrate=128k`), en streaming |
| `GET`  | `/jobs`                         | Trabajos de este proceso (transcribir y operaciones)         |
| `GET`  | `/jobs/{id}`                    | Progreso de un trabajo (`kind`, `stage`, `progress`, `target_id`, `product_ids`, `error`) |
| `POST` | `/operations/split`             | Divide una grabación por N cortes en N+1 clases nuevas (`202`) |
| `POST` | `/operations/trim`              | Elimina tramos de una grabación → una clase nueva (`202`)    |
| `POST` | `/operations/merge`             | Une varias grabaciones en una (`202`)                        |
| `POST` | `/operations/enhance`           | Mejora el sonido (paso alto, ruido, sonoridad, silencios) → una clase nueva (`202`) |
| `GET`  | `/chat/status`                  | Estado del modelo de lenguaje local: si Ollama responde y tiene el modelo (`issue`: `disabled`, `unreachable`, `model_missing`) |
| `GET`  | `/transcriptions/{id}/chat`     | Conversación guardada de la clase (`messages`)               |
| `POST` | `/transcriptions/{id}/chat`     | Pregunta sobre la clase (`{message}`); la respuesta llega en streaming **NDJSON**: `status`, `start`, `delta`, y al final `done` o `error` (`503 CHAT_UNAVAILABLE` / `CHAT_MODEL_MISSING`, `409 CHAT_BUSY`) |
| `DELETE` | `/transcriptions/{id}/chat`   | Empieza una conversación nueva (`204`); no toca la transcripción |
| `GET`  | `/documents/capabilities`       | Formatos y limites del limpiador de marcas invisibles        |
| `POST` | `/documents/analyze`            | Informe de las marcas de un documento, **sin** modificarlo (`file` + opciones) |
| `POST` | `/documents/clean`              | Devuelve el documento limpio como descarga; el informe viaja en la cabecera `X-Sanitize-Report` (JSON percent-encoded) y la respuesta es `no-store`. No se guarda nada |
| `GET`  | `/trash`                        | Papelera: `entries` y `retention_days`                        |
| `POST` | `/trash/{entry_id}/restore`     | Restaura una entrada (`409` si ya existe algo con ese id)     |
| `DELETE` | `/trash/{entry_id}`           | Elimina definitivamente una entrada (`204`)                   |
| `DELETE` | `/trash`                      | Vacía la papelera (`204`)                                     |

Ejemplo de `GET /api/v1/health`:

```json
{
  "status": "ok",
  "service": "class-transcriber",
  "version": "0.2.0",
  "environment": "development",
  "ffmpeg": { "available": true, "detail": null, "version": "ffmpeg version 9.0.1..." },
  "transcription": {
    "available": true,
    "detail": null,
    "engine": "faster-whisper",
    "model": "large-v3",
    "requested_device": "auto",
    "resolved_device": "cuda",
    "compute_type": "float16",
    "gpu": {
      "available": true,
      "name": "NVIDIA GeForce RTX 5060 Laptop GPU",
      "device_count": 1
    },
    "fallback_reason": null
  }
}
```

Es el endpoint del que sale el bloque «Motor de transcripción» de la interfaz:
el nombre de la GPU nunca está escrito a mano en el frontend. Se obtiene con
`nvidia-smi` si está disponible, y su ausencia solo hace que falte el nombre
comercial, nunca que falle la aplicación.

Ejemplo de `GET /api/v1/jobs/{id}` durante una transcripción (el id del
trabajo **no** es el id de la clase; `target_id` apunta a ella):

```json
{
  "id": "81ec...",
  "kind": "transcribe",
  "target_id": "8cd7...",
  "status": "processing",
  "stage": "transcribing",
  "progress": 64.1,
  "processed_seconds": 3433.2,
  "duration_seconds": 5362.5,
  "processing_seconds": 187.4,
  "error": null,
  "transcription": null
}
```

Una operación de audio (`kind: "audio_edit"`) lleva `operation`
(`split|trim|merge|enhance`), `source_ids` y `product_ids` (las clases que
crea, generadas antes de arrancar FFmpeg) y recorre `preparing → editing →
postprocessing → saving` con el progreso real de FFmpeg.

Y si falla:

```json
{
  "status": "failed",
  "stage": "transcribing",
  "progress": 32.4,
  "error": { "code": "TRANSCRIPTION_FAILED", "message": "El motor de transcripcion fallo." }
}
```

El stack trace se queda siempre en los logs del backend.

Ejemplo de subida:

```powershell
curl.exe -X POST http://localhost:8000/api/v1/transcriptions `
  -F "file=@C:/ruta/clase_01.m4a" `
  -F "subject=machine_learning" `
  -F "lecture=Clase 07"
```

Devuelve `202 Accepted` con la clase creada y su trabajo (`job.id`); consulta
`GET /api/v1/jobs/{job.id}` hasta que sea `completed` y descarga el resultado:

```powershell
curl.exe "http://localhost:8000/api/v1/transcriptions/<id>/export?format=md" -o clase_01.md
```

Formato del Markdown exportado:

```markdown
# Clase 07

## 00:12:31

El problema que tenemos aquí es el overfitting...

## 00:12:48

Para evitarlo podemos utilizar regularization...
```

---

## Speaker diarization

### Qué hace

Antes de transcribir, la grabación completa pasa por
[pyannote.audio](https://github.com/pyannote/pyannote-audio) **en local** (el
audio nunca sale del equipo), que devuelve *quién habla y cuándo* con
identificadores anónimos: `SPEAKER_00`, `SPEAKER_01`... No se identifica a
nadie biométricamente ni se guardan nombres reales.

Después se transcribe con Faster-Whisper y se cruzan las marcas de tiempo: cada
segmento recibe el hablante con mayor solape temporal. **El audio no se corta
nunca** y **ningún segmento se borra**: solo se etiqueta con `speaker` y
`speaker_role` (`professor` / `other`).

### Cómo detectamos al profesor

Hipótesis: *el hablante con mayor tiempo acumulado de habla es el profesor*.
No cuenta cuántas veces interviene alguien, sino cuántos segundos suma.

```text
SPEAKER_00 → 68 min      SPEAKER_01 → 3 min      SPEAKER_02 → 1 min 40 s
dominant_speaker = SPEAKER_00      share = 0.82      margin = 0.78
```

Como es una heurística, solo se declara *confianza* si se cumplen los dos
umbrales de configuración:

- `DOMINANT_SPEAKER_MIN_SHARE` — participación mínima del dominante sobre el
  tiempo total de habla (por defecto 50 %);
- `DOMINANT_SPEAKER_MIN_MARGIN` — diferencia mínima con el segundo hablante
  (por defecto 20 puntos).

Con confianza, la aplicación genera además la vista **solo profesor**
(`professor.md`, `professor.txt`...), que es la que usa por defecto y la base
de los futuros apuntes. **Sin confianza** (clase muy participativa, dos
profesores, exposiciones de alumnos) no se filtra nada: se conserva la
transcripción completa y se marca `dominant_speaker_confident = false`.

Todo queda en la metadata de la clase:

```json
"diarization": {
  "status": "applied",
  "speaker_count": 4,
  "dominant_speaker": "SPEAKER_00",
  "dominant_speaker_share": 0.82,
  "dominant_speaker_margin": 0.72,
  "dominant_speaker_confident": true,
  "overlap_detected": true
}
```

### Limitaciones

- Es una heurística: puede equivocarse en clases con mucha participación o con
  varios docentes; por eso nunca destruye información.
- Una grabación mono no permite separar dos voces simultáneas. Si hay
  solapamiento se registra (`overlap_detected`) y se usa la versión exclusiva
  de pyannote para decidir a quién pertenece cada instante, pero no se garantiza
  una separación perfecta.
- Los segmentos de Whisper y los turnos de pyannote no coinciden exactamente en
  los bordes: un segmento que cruza dos hablantes se asigna al que más solapa.
- Añade tiempo de proceso (la diarización de una clase de 90 min ronda el
  minuto en GPU) y ~1 GB de VRAM mientras se ejecuta. Se libera antes de cargar
  Whisper para que ambos modelos no convivan en la GPU.
- Todavía no se decide si una pregunta de un alumno es relevante: `professor`
  significa *solo la voz dominante*. La unidad «pregunta + respuesta» llegará
  más adelante.

### Instalación del componente opcional

```powershell
cd backend
.\.venv\Scripts\Activate.ps1
pip install -r requirements-diarization.txt
```

Instala PyTorch con CUDA 12.8 (compatible con RTX 50xx y con el CTranslate2 de
Faster-Whisper) y `pyannote.audio`. Sin estas dependencias la aplicación
arranca y transcribe igual; `/health` → `diarization.available = false` y la
casilla de la interfaz aparece desactivada explicando por qué.

### Acceso al modelo (Hugging Face)

El modelo se descarga una sola vez y requiere aceptar sus condiciones:

1. Crea una cuenta en <https://huggingface.co> y acepta las condiciones en
   <https://huggingface.co/pyannote/speaker-diarization-community-1>.
2. Crea un token de lectura en <https://huggingface.co/settings/tokens>.
3. Ponlo en `backend/.env` (**nunca** en el código ni en Git; `.env` está en
   `.gitignore`):

   ```dotenv
   HF_TOKEN=hf_xxxxxxxxxxxxxxxxx
   DIARIZATION_ENABLED=true
   DIARIZATION_MODEL=pyannote/speaker-diarization-community-1
   ```

El token no se registra en logs ni se envía al frontend: `/health` solo dice
`token_configured: true`. Después de la primera descarga el modelo queda en la
caché local de Hugging Face y se ejecuta sin red.

---

## Biblioteca

Una **clase** es una grabación con su ficha y, opcionalmente, una o varias
transcripciones (una activa):

```text
data/audio/<id>/original.m4a              grabación tal y como se subió
data/audio/<id>/recording.json            ficha de la clase: título, asignatura, fecha, origen, bandeja
data/audio/<id>/waveform.json             forma de onda cacheada (regenerable)
data/transcripts/<id>/transcription.json  transcripción ACTIVA (todos los segmentos etiquetados)
data/transcripts/<id>/summary.json        ficha ligera para el listado
data/transcripts/<id>/full.{md,txt,srt,vtt}       vista completa
data/transcripts/<id>/professor.{md,txt,srt,vtt}  vista solo profesor (si hubo confianza)
data/transcripts/<id>/versions/<vid>/     otras versiones de la transcripción (otro modelo, otra fecha)
data/trash/<entrada>/manifest.json        papelera: qué era, de dónde salió y cuándo se borró
data/trash/<entrada>/{audio,transcripts}/ ...o subject/ si era una asignatura
```

- El identificador lo genera el servidor; el nombre del archivo y el título son
  solo metadatos (`title` opcional al subir; si falta, el nombre sin extensión).
- Al subir una clase **desde la página de una asignatura**, la asignatura ya
  viene elegida en el formulario (`/new?subject=<id>`); lo mismo desde la
  biblioteca filtrada por una asignatura.
- La **asignatura de una clase se puede cambiar en cualquier momento**: desde su
  página («Mover a asignatura») o, para varias a la vez, con «Mover a
  asignatura» en la biblioteca, que activa la selección múltiple. Solo cambia
  a qué asignatura pertenece: la grabación, la transcripción y sus versiones
  siguen igual (el vocabulario de la asignatura solo se aplica al transcribir).
- Una clase puede estar **sin transcribir** (subida con «solo guardar», producto
  de una operación o transcripción fallida): aparece en la biblioteca con esa
  insignia y el botón *Transcribir*. Transcribir de nuevo **conserva las
  versiones** anteriores; se puede volver a cualquiera desde el detalle.
- Las grabaciones subidas solo para operar van a la bandeja **«Grabaciones sin
  clasificar»** (`inbox`), fuera de la biblioteca y de los contadores, hasta
  que se clasifican (nombre + asignatura) desde su página.
- La biblioteca se reconstruye desde disco en cada arranque: cierra FastAPI,
  reinicia el ordenador y la clase sigue ahí. El registro de trabajos en memoria
  solo sirve para lo que está en curso. Las clases anteriores a `recording.json`
  se leen derivando la ficha de su transcripción; la ficha se escribe solo la
  primera vez que se editan, transcriben u operan.
- Un trabajo tiene **id propio** y nunca borra la grabación de una clase: si
  una transcripción falla, la clase queda «sin transcribir» con el error visible
  y se reintenta sin volver a subir. Una operación fallida solo limpia sus
  temporales y los productos a medio crear.
- Las transcripciones del layout anterior (`data/transcripts/<id>.json`) se
  migran automáticamente a su carpeta con un `rename` atómico; no se borra nada.
- Las clases se ordenan por **cuándo se dieron**, no por cuándo se subieron:
  `recorded_at` sale de los metadatos de la grabación (`creation_time`,
  `date`...); si no los hay, de la fecha de modificación del archivo en tu
  equipo (el navegador la envía al subir) y, en último caso, de la fecha de
  subida. No se edita: se deriva de la grabación una sola vez.
- Desde el detalle de una clase se puede **editar** el título, la asignatura y
  la referencia; los exports se regeneran con el título nuevo.
- **Nada se borra de golpe.** Eliminar una clase o una asignatura la mueve a
  `data/trash/` con una ficha. Desde *Ajustes › Papelera* se restaura o se
  elimina definitivamente; lo que lleve más de `TRASH_RETENTION_DAYS` días se
  purga al arrancar el backend. Si Windows tiene la grabación bloqueada (el
  reproductor), la API responde `409 STORAGE_BUSY` y no mueve nada a medias.
- El reproductor usa el `<audio>` nativo contra `/transcriptions/{id}/audio`,
  que sirve el archivo con soporte de `Range`: saltar al minuto 56 no descarga
  la grabación entera. Pulsar una marca de tiempo del texto salta el audio, y el
  segmento en reproducción se resalta. Debajo, la **forma de onda** (calculada
  una vez con FFmpeg a 4 kHz y cacheada) muestra la posición y permite saltar
  con un clic.

---

## Operaciones de audio

Desde el detalle de una clase (o de una grabación de la bandeja) se puede
**dividir**, **recortar tramos**, **unir con otras**, **mejorar el sonido** y
**descargar/convertir**. Son operaciones atómicas e independientes de la
transcripción: no transcriben por sí mismas (hay una casilla *Transcribir al
terminar*) y **nunca modifican la grabación de origen**. Cada resultado es una
clase nueva: al guardarlo se pregunta nombre y asignatura, o se deja en la
bandeja.

| Operación | Cómo se eligen los tiempos | Resultado |
| --------- | -------------------------- | --------- |
| Dividir   | Doble clic o arrastre en la forma de onda, «✂ cortar aquí» en un segmento de la transcripción, o escribiendo `hh:mm:ss.fff` | N+1 clases; sin recodificar (preciso al frame), o «corte exacto» a AAC |
| Recortar  | Tramos a eliminar con inicio/fin (onda, «Desde aquí»/«Hasta aquí» con el reproductor, o a mano) | Una clase con el resto, sin recodificar |
| Unir      | Selección y orden de grabaciones (biblioteca + bandeja) | Una clase; copia directa si los formatos coinciden, si no AAC |
| Mejorar   | Paso alto 80 Hz, reducción de ruido, normalización de sonoridad, acortar silencios | Una clase en AAC |
| Descargar | Original tal cual, o convertido al vuelo a MP3 / M4A / OGG / WAV | Descarga en streaming; no se guarda nada |

Si la fuente estaba transcrita, dividir, recortar, unir y mejorar (sin quitar
silencios) pueden **reaprovechar la transcripción**: el texto y sus tiempos se
recalculan sin volver a pasar por Whisper (cada segmento va al tramo donde cae
su punto medio; la vista «profesor» se hereda; al unir, los hablantes se
reetiquetan por parte). Acortar silencios cambia los tiempos, así que ese
producto queda sin transcribir salvo que se pida transcribirlo.

Cada producto guarda de dónde salió (`origin`: operación, fuentes, tramos,
trabajo) y su fecha de clase es la de la fuente más el desplazamiento del
tramo, de modo que se ordena junto a su clase original.

---

## Chat con la clase

En el detalle de una clase transcrita aparece el panel **Pregunta a la clase**:
escribes una pregunta (o pulsas una sugerencia: *Resumen por puntos*, *¿Qué se
acordó al final?*, *Tareas y fechas*, *Conceptos clave*) y un modelo de lenguaje
responde usando solo la transcripción de esa clase, que lee entera. Responde
con sus palabras y, si le pides varias cosas (tareas, tickets, acuerdos), con
una lista numerada. La respuesta se escribe según se genera y se puede
**detener**. No llena la respuesta de minutos: si quieres saber cuándo se dijo
algo, pregúntaselo («¿en qué minuto se habla de…?») y la marca de tiempo que dé
(`[12:34]`) es un botón que salta el reproductor a ese instante.

El modelo es **local**: lo sirve [Ollama](https://ollama.com) en tu equipo y la
transcripción no sale de él. La conversación se guarda con la clase
(`data/transcripts/<id>/chat.json`), así que sigue ahí al volver y viaja con
ella a la papelera.

### Puesta en marcha

Ollama no es un paquete de Python: se instala aparte, una vez.

```powershell
winget install Ollama.Ollama     # o el instalador de https://ollama.com/download
ollama pull qwen3.5:9b           # 6,6 GB; el modelo por defecto (CHAT_MODEL)
```

Ollama queda arrancado en segundo plano. *Ajustes → Chat con la clase* dice si
la aplicación lo ve y qué modelos hay descargados; si falta algo, el propio
panel del chat explica qué instalar en lugar de fallar.

Cualquier modelo de `ollama list` sirve cambiando `CHAT_MODEL`. Comparados con
la misma reunión de 56 minutos y la pregunta «¿qué tickets tenemos que crear?»
en una RTX 5060 de 8 GB:

| Modelo        | Disco  | VRAM (32k) | Respuesta | Qué tal responde |
| ------------- | ------ | ---------- | --------- | ---------------- |
| `qwen3.5:9b`  | 6,6 GB | ~6,3 GB, 24 % en CPU | ~25-35 s | Saca los tickets que de verdad se pidieron, con su explicación; se deja alguno |
| `gemma3:4b`   | 3,4 GB | ~4,3 GB, todo en GPU | ~5-20 s  | Buen formato, pero rellena con tickets que nadie pidió y se deja varios |

`qwen3.5:9b` es el valor por defecto. Si prefieres rapidez a precisión,
`ollama pull gemma3:4b` y `CHAT_MODEL=gemma3:4b`.

### Cómo lee la clase

El modelo recibe la **transcripción completa** (un párrafo por minuto, con su
marca de tiempo) y la pregunta. Para cada clase se pide a Ollama la ventana de
contexto más pequeña en la que cabe entera, hasta `CHAT_CONTEXT_TOKENS`, porque
el contexto cuesta VRAM. Tiempo hasta tener la respuesta completa, medido en
una RTX 5060 de 8 GB:

| Grabación          | Ventana | `qwen3.5:9b`                  | `gemma3:4b`       |
| ------------------ | ------- | ----------------------------- | ----------------- |
| Reunión de 56 min  | 32k     | ~30 s (24 % del modelo en CPU) | ~15-20 s (4,3 GB) |
| Clase de 111 min   | 32k     | ~30-35 s                      | ~25 s (4,3 GB)    |
| Clase de 261 min   | 64k     | ~2 min (37 % en CPU)          | ~30-40 s (5,0 GB) |

Con `gemma3:4b` la primera pregunta de cada clase es la lenta y las siguientes
tardan pocos segundos; con `qwen3.5:9b` casi todo el tiempo se va en escribir
la respuesta (~20 tokens/s), así que todas tardan parecido. Si Ollama tenía el
modelo descargado de memoria, o cambia de ventana, se suma la carga del modelo.

Solo si una grabación no cabe ni en la ventana máxima (muchas horas, o un
`CHAT_CONTEXT_TOKENS` pequeño por falta de VRAM) se recurre al plan B: la
primera pregunta trocea la clase y el modelo toma notas de cada tramo (el panel
muestra el progreso), se guardan, y cada pregunta lleva esas notas más los
fragmentos literales más relacionados con ella. **Da respuestas claramente
peores** que leerla entera: la primera versión del chat funcionaba así para
casi todo y respondía copiando trozos de la transcripción.

### Límites

- Sigue siendo un modelo local de tamaño medio: en listas de tareas o tickets
  **puede dejarse alguna cosa o añadir algo que solo se comentó**. Úsalo como
  borrador y contrástalo con la transcripción.
- **No cabe en la GPU junto a Whisper.** Antes de responder, el chat descarga
  Whisper si estaba residente y no hay ninguna transcripción en curso (la
  siguiente transcripción tarda ~10 s más en arrancar). Al revés no es
  automático: si vas a transcribir justo después de chatear, el modelo del chat
  sigue en memoria `CHAT_KEEP_ALIVE` (10 min); con `CHAT_KEEP_ALIVE=0` se
  libera al responder.
- Las respuestas van de una en una (`409 CHAT_BUSY` si ya hay otra en curso).

---

## Limpiador de documentos

Apartado **independiente** del resto de la aplicación (*Limpiador* en la barra
lateral): subes un documento, se le quitan las marcas invisibles y los
metadatos, y te lo descargas. No crea clases, no toca la biblioteca, no lanza
trabajos y **no guarda nada**: el documento se procesa en memoria y, cuando la
respuesta sale, en el servidor no queda copia (`Cache-Control: no-store`).

Dos pasos separados a propósito: *Solo analizar* dice qué hay dentro sin tocar
el fichero, y *Limpiar documento* lo devuelve ya limpio con el mismo informe.

### Qué se quita

| Familia | Ejemplos |
| ------- | -------- |
| Caracteres invisibles | Ancho cero (`U+200B`), uniones, selectores de variación (`U+FE0F`, hoy el canal de esteganografía más usado), bloque de etiquetas (`U+E0000`–`U+E007F`, que esconde ASCII entero e inyecciones de instrucciones), controles de dirección, guion opcional, no-caracteres y uso privado |
| Espacios especiales | No separable (`U+00A0`), finos, de media eme… pasan a espacio normal |
| Metadatos | Autor, empresa, programa generador, rutas locales, identificadores de sesión de edición (`w:rsid`), propiedades personalizadas y miniatura |
| Contenido oculto | Texto marcado como oculto (`w:vanish`), revisiones y texto borrado, comentarios, campos con instrucciones, anotaciones, JavaScript incrustado y ficheros adjuntos |
| En imágenes | EXIF (cámara, número de serie, fecha y coordenadas GPS), XMP, IPTC, los trozos de texto donde los generadores dejan la petición con la que dibujaron la imagen, la miniatura de antes del recorte, el manifiesto de credenciales de contenido (C2PA) y lo que venga pegado detrás del final del fichero |
| Opcional (apagado) | Puntuación tipográfica a ASCII, letras de otro alfabeto con forma latina y texto escrito en blanco |

**Blindaje del español**: las tildes, la eñe, los signos de apertura, las
comillas angulares, el punto volado de la ele geminada y los ordinales
voladitos **no los toca ninguna opción**. La raya de diálogo (`—`) y las
comillas curvas se detectan pero no se cambian salvo que se pida: en español
son correctas, y esa es justo la pifia habitual de las herramientas inglesas.
También se respeta el contexto: el ZWJ que une dos emoji, el selector que da
color a un símbolo y las etiquetas que forman la bandera de Escocia se quedan
donde están, porque sin ellos esos caracteres se rompen.

### Formatos

| Formato | Texto | Metadatos y oculto | Maquetación |
| ------- | ----- | ------------------ | ----------- |
| `.txt`, `.md`, `.csv`, `.json`, `.srt`, `.vtt` | Sí, completo | — | Se conserva |
| `.docx`, `.xlsx`, `.pptx` | Sí, completo | Sí, exhaustivo | Se conserva: se reescribe el XML dentro del ZIP, no se regenera el fichero |
| `.odt`, `.ods`, `.odp` | Sí, completo | Sí, exhaustivo | Se conserva |
| `.pdf` | Sí, si la fuente declara su codificación | Sí, exhaustivo | Se conserva |
| `.png`, `.jpg`, `.webp`, `.gif` | — (una imagen no tiene texto) | Sí, exhaustivo | **Los píxeles salen idénticos**: no se recomprime |
| `.svg` | Sí, completo | Sí, y además scripts y manejadores de eventos | Se conserva |

En PDF el texto no se reescribe: se **quitan los códigos** que dibujan un
carácter invisible. Un PDF no guarda párrafos, sino órdenes de dibujo con
posiciones absolutas y kerning ya calculado; quitar un glifo invisible no mueve
nada de sitio, mientras que sustituir un carácter por otro sí descuadraría la
línea. Para saber qué dibuja cada código se lee el `/ToUnicode` de la fuente
(las compuestas lo incrustan para que el texto se pueda copiar) o su
codificación estándar (`WinAnsi`, `MacRoman`...). Si una fuente no declara
ninguna de las dos, su texto se deja intacto y el informe lo dice: antes que
adivinar y corromper el documento, se avisa.

Además, en PDF se quitan los metadatos (Info y XMP, del documento y de cada
página), el texto dibujado en modo invisible, el contenido de las capas
opcionales apagadas, las anotaciones, el JavaScript y las acciones de apertura,
los ficheros incrustados y los objetos huérfanos de ediciones anteriores.

En las imágenes las marcas no están en los píxeles sino alrededor de ellos:
PNG, JPEG, WebP y GIF son contenedores, una secuencia de trozos con nombre de
los que solo unos pocos dibujan. Por eso **no se descodifica ni se vuelve a
comprimir la imagen**: se copian los trozos que dibujan y se tiran los demás,
así que los píxeles salen byte a byte iguales y no se pierde calidad. La
animación de un GIF y el perfil de color se conservan; el comentario, el EXIF
y el XMP, no.

Mención aparte para dos cosas que pasan desapercibidas: la **miniatura** que
el EXIF guarda puede ser la foto de antes de recortarla (se va con el EXIF), y
lo que esté **pegado detrás del final del fichero** no lo muestra ningún visor
pero viaja con la imagen, así que se corta.

El `.svg` es la imagen rara: es un documento XML, de modo que se limpia como
un texto (caracteres invisibles incluidos) y además pierde los `<script>`, los
manejadores `on*` que se ejecutarían al abrirlo en el navegador, los bloques
`<metadata>`, los comentarios y los elementos ocultos.

### Lo que NO hace

No elimina las marcas de agua **estadísticas** que algunos modelos de IA
incorporan en la elección de las palabras. No viven en caracteres ni en
metadatos: quitarlas exigiría reescribir el texto con otra IA, degradando el
contenido y sin garantía de resultado. Lo que sí hace es determinista y
verificable, y el informe dice exactamente qué había.

Límites: `SANITIZE_MAX_SIZE_MB` (25 MB por defecto), más defensas contra ZIP
preparados para agotar la memoria (`SANITIZE_MAX_ZIP_ENTRIES`,
`SANITIZE_MAX_EXPANDED_MB`) y comprobación de que el contenido corresponde de
verdad a la extensión que dice el nombre.

---

## Perfiles de asignatura

Las asignaturas se crean, editan y eliminan desde la aplicación (*Asignaturas*
en la barra lateral). Cada una es una carpeta en `subjects/`:

```
subjects/
├── example/            asignatura de ejemplo (se puede borrar como cualquier otra)
├── machine_learning/
│   ├── config.yaml     nombre, descripción, idiomas
│   └── vocabulary.txt  un término técnico por línea
└── redes/
    ├── config.yaml
    └── vocabulary.txt
```

El identificador (el nombre de la carpeta) lo genera el servidor a partir del
nombre («Sistemas de Comunicación» → `sistemas_de_comunicacion`); dos nombres
equivalentes son la misma asignatura y el segundo se rechaza. Dentro de cada
asignatura las clases se listan de la más reciente a la más antigua, y
eliminarla envía a la papelera la asignatura **y todas sus clases** como un
lote restaurable.

El vocabulario se inyecta como contexto léxico (`initial_prompt`) para que el
motor respete la grafía de los términos técnicos ingleses. `whisper_model` en
el `config.yaml` de una asignatura fija el modelo de sus clases (la elección
hecha al transcribir manda sobre él). Guía completa en
**[docs/subjects.md](docs/subjects.md)**.

---

## Estructura del proyecto

```text
class-transcriber/
├── backend/
│   ├── app/
│   │   ├── api/
│   │   │   ├── dependencies/       inyección de servicios en los endpoints
│   │   │   ├── routes/             health, subjects, transcriptions, jobs, operations, trash, documents
│   │   │   ├── error_handlers.py   excepción de dominio -> código HTTP
│   │   │   └── router.py           router versionado /api/v1
│   │   ├── core/                   config, logging, excepciones, contenedor
│   │   ├── models/                 dominio: Recording (ficha), Transcription, Job, Subject, Media
│   │   ├── schemas/                DTOs de la API
│   │   ├── services/
│   │   │   ├── audio/              FFmpeg (cortar, unir, mejorar, onda, streaming), validación, tramos
│   │   │   ├── transcription/      abstracción + Faster-Whisper + device
│   │   │   ├── diarization/        abstracción + pyannote, hablante dominante, asignación
│   │   │   ├── hardware/           GPU (CTranslate2 y PyTorch), runtime CUDA, ciclo de vida
│   │   │   ├── storage/            rutas por id, escritura atómica, limpieza
│   │   │   ├── library/            repositorio (fichas, versiones), servicio, alta de subidas, derivación de transcripciones
│   │   │   ├── postprocessing/     pipeline (V2: corrección de términos)
│   │   │   ├── export/             txt, md, json, srt, vtt (vistas profesor/completa)
│   │   │   ├── subjects/           perfiles de asignatura
│   │   │   ├── chat/               chat con la clase (proveedor Ollama, contexto, notas, conversacion)
│   │   │   ├── sanitize/           limpiador de marcas invisibles (texto, OOXML, ODF, PDF, imágenes, SVG)
│   │   │   └── jobs/               registro de trabajos, transcripción y operaciones de audio
│   │   ├── utils/                  marcas de tiempo, nombres de archivo
│   │   └── main.py                 creación de la app y arranque
│   ├── tests/                      pytest (api/ y services/)
│   ├── requirements.txt
│   ├── requirements-dev.txt
│   ├── pyproject.toml              configuración de ruff y pytest
│   └── .env.example
│
├── frontend/
│   ├── src/
│   │   ├── components/             Waveform, CutEditor, RangeEditor, MergePicker, diálogos, JobProgress…
│   │   ├── pages/                  biblioteca, detalle, nueva clase, bandeja, dividir, recortar, unir, asignaturas, limpiador, ajustes
│   │   ├── services/               api.ts, subjects.ts, transcriptions.ts, jobs.ts, operations.ts, trash.ts, documents.ts
│   │   ├── hooks/                  useSubjects, useInbox, useLibrary, useClassDetail, useJob, useWaveform…
│   │   ├── types/                  contratos de la API
│   │   ├── utils/                  validación y formateo
│   │   └── config/                 lectura de VITE_*
│   ├── package.json
│   └── .env.example
│
├── data/                           ignorado por git
│   ├── audio/<id>/                 original.* + recording.json (ficha) + waveform.json
│   ├── temp/<job_id>/              conversiones y productos a medio crear (se borran siempre)
│   ├── transcripts/<id>/           transcription.json activa + summary.json + exports + versions/
│   └── trash/<entrada>/            papelera restaurable
├── subjects/                       perfiles de asignatura
├── assets/transcriber.ico          icono del acceso directo (se genera solo)
├── scripts/
│   ├── start.ps1                   arranque todo-en-uno: comprueba, instala y lanza
│   ├── start.sh                    lo mismo para Git Bash
│   ├── diagnose.py                 diagnostico del entorno (solo biblioteca estandar)
│   ├── crear-acceso-directo.ps1    acceso directo del escritorio (+ make_icon.py)
│   └── *.ps1                       setup, dev-backend, dev-frontend, test, check-env
├── docs/                           architecture.md, subjects.md
├── .gitignore
├── LICENSE
└── README.md
```

> **Las grabaciones nunca se suben al repositorio:** `data/audio`,
> `data/temp` y `data/transcripts` están en `.gitignore` (solo se conservan sus
> `.gitkeep`).

---

## Tests y calidad

```powershell
cd backend
.\.venv\Scripts\Activate.ps1
python -m pytest          # tests
python -m ruff check .    # lint
python -m ruff format .   # formateo
```

```powershell
cd frontend
npm run build             # incluye typecheck con tsc
npm run lint
```

Todo de una vez:

```powershell
.\scripts\test.ps1
```

---

## Estado actual

**Funciona hoy:**

- Backend FastAPI con configuración centralizada, logging y CORS restringido.
- `GET /api/v1/health` con diagnóstico de FFmpeg, modelo, dispositivo y CUDA.
- Subida de `.mp3`, `.wav`, `.m4a`, `.mp4` y `.ogg` (Vorbis u Opus, como las notas de voz de
  WhatsApp) con validación de formato y tamaño. Al dividir, recortar o unir un `.ogg` el
  resultado se guarda en `.m4a`.
- Normalización de audio con FFmpeg (WAV mono 16 kHz) y limpieza de temporales.
- Transcripción con Faster-Whisper, selección automática de GPU/CPU y
  detección del nombre de la GPU vía `nvidia-smi` (con respaldo).
- **Progreso real 0-100 %** calculado a partir de los segundos de audio que va
  devolviendo el motor, con etapas (`preparing`, `transcribing`,
  `postprocessing`, `saving`), monotónico y sin llegar al 100 % antes de tiempo.
- Perfiles de asignatura leídos de `subjects/`.
- Exportación a `.txt`, `.md`, `.json`, `.srt` y `.vtt`.
- **Archivos organizados por trabajo** (`data/*/<job_id>/`), escritura atómica
  del resultado y limpieza garantizada: un trabajo fallido no deja nada, y al
  arrancar se barren los restos de la ejecución anterior.
- **Diarización opcional con pyannote** (local), detección del profesor por
  tiempo de habla con umbrales de confianza, asignación de hablante a cada
  segmento y vista «solo profesor» sin perder la completa.
- **Biblioteca persistente**: clases con grabación, documento, exports y
  metadatos (modelo, GPU, hablantes, métricas por fase); sobrevive a reinicios
  y migra el layout anterior sin borrar nada.
- Frontend como aplicación: navegación lateral, nueva clase, biblioteca con
  búsqueda y filtro por asignatura, detalle con reproductor nativo (velocidad,
  seek por `Range`), transcripción sincronizada con el audio y descargas por
  vista.
- **Asignaturas desde la interfaz**: crear, editar (nombre, descripción y
  vocabulario) y eliminar; cada asignatura lista sus clases de la más reciente
  a la más antigua según la fecha real de la grabación.
- **Edición y papelera**: renombrar una clase, cambiar su asignatura o su
  referencia (los exports se regeneran) y eliminar clases o asignaturas sin
  destruir nada: van a `data/trash/` y se restauran desde Ajustes hasta que
  caducan (30 días por defecto).
- **Tema claro y oscuro** con sistema de diseño propio (sin framework de CSS):
  sigue automáticamente al sistema operativo y puede forzarse desde la barra
  lateral o desde Ajustes; la elección se recuerda y se aplica antes del primer
  pintado, sin destello.
- **Operaciones de audio**: dividir (desde la onda, la transcripción o a
  mano), recortar tramos, unir, mejorar el sonido y descargar/convertir, con
  progreso real de FFmpeg, productos como clases nuevas (la fuente nunca se
  toca) y reaprovechamiento de la transcripción cuando la línea temporal se
  conserva.
- **Transcripción multilingüe**: una grabación puede cambiar de idioma (por
  ejemplo, español y después inglés). El idioma se detecta en cada tramo de
  voz, entre los idiomas de la asignatura, y cada segmento guarda el suyo; la
  vista, los exports Markdown y la biblioteca marcan los cambios de idioma.
  También se puede imponer un idioma a una clase.
- **Clases sin transcribir, bandeja y versiones**: subir sin transcribir,
  bandeja «Grabaciones sin clasificar», elegir el modelo de Whisper por clase
  (y por asignatura), volver a transcribir conservando versiones y activar
  cualquiera de ellas.
- Tests con pytest (modelos de ML simulados; FFmpeg real solo en los tests
  marcados `ffmpeg`, con audio sintético) y linting con ruff / oxlint.

**Pendiente para la siguiente iteración:**

- Prueba con una grabación real corta y después con una clase completa
  (diarización + transcripción).
- Unidad «pregunta de alumno + respuesta del profesor» para los apuntes.
- Corrección de terminología técnica en `services/postprocessing/`.
- Cancelar transcripciones en curso (`JobStatus.CANCELLED` ya está reservado).

---

## Roadmap

**V1 — Cimientos** *(actual)*

```text
Audio → Faster-Whisper → transcripción
```

**V2 — Calidad y entrega**

```text
Audio → transcripción → corrección técnica → exportación
```

Corrección de terminología por asignatura, puntuación y progreso real.

**V3 — Comprensión de la clase**

```text
Audio → transcripción → identificación de hablantes → apuntes automáticos
```

**V4 — Base de conocimiento**

```text
Todas las clases → base de conocimiento → búsqueda semántica → preguntas
```

```text
"¿Qué explicó el profesor sobre PCA?"

Clase 07
00:34:12 - 00:42:51
```

---

## Licencia

[MIT](LICENSE).
