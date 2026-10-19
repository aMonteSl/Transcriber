# Arquitectura

Este documento explica **por qué** el código está organizado como está. Para
instrucciones de uso, ver el [README](../README.md).

## Principio rector

Cada capa conoce solo la capa inmediatamente inferior, y la dirección de las
dependencias apunta siempre hacia el dominio:

```
HTTP  ─▶  app/api        rutas, validación de entrada, códigos de estado
          app/schemas    DTOs de entrada/salida (nunca se filtran al dominio)
              │
              ▼
          app/services   lógica de negocio (audio, transcripción, postproceso…)
              │
              ▼
          app/models     modelos de dominio Pydantic (Transcription, Job…)
              │
              ▼
          app/core       configuración, logging, excepciones, contenedor DI
```

Reglas que se mantienen a rajatabla:

1. **Los endpoints no contienen lógica de negocio.** Un endpoint valida, delega
   en un servicio y traduce el resultado a un esquema.
2. **Nadie ejecuta FFmpeg salvo `services/audio/ffmpeg.py`.**
3. **Nadie importa `faster_whisper` salvo su implementación concreta.** El resto
   del código depende de la clase abstracta `TranscriptionService`.
4. **Ningún módulo lee variables de entorno.** Todo pasa por `core/config.py`.
5. **Las excepciones de dominio no conocen HTTP.** El mapeo excepción → código
   ocurre en un único sitio: `api/error_handlers.py`.

## Flujo de una transcripción

```
POST /api/v1/transcriptions
        │
        ├─ RecordingIntakeService  extensión y asignatura (antes de escribir nada)
        │       ├─ AudioStorage    guarda la grabación en data/audio/<id>/ (streaming)
        │       ├─ ffprobe         un archivo sin audio se rechaza y se descarta
        │       └─ recording.json  la ficha de la CLASE (marcador de biblioteca)
        ├─ TranscriptionWorkflow   crea el job (id propio, target_id = clase)  ──▶ 202 ClassResponse
        │
        └─ (en segundo plano) TranscriptionWorkflow.run(job_id)
                │
                ├─ preparing        ffprobe + ffmpeg → data/temp/<job_id>/normalized.wav
                ├─ diarizing        pyannote (opcional)
                ├─ transcribing     TranscriptionService.transcribe(..., progress)
                ├─ postprocessing   PostProcessingPipeline.run
                ├─ saving           ficha → versión activa (la anterior a versions/) → exports
                └─ finally          CleanupService.cleanup_job(job_id, failed=...)  (solo temporales)
```

El cliente sondea `GET /api/v1/jobs/{job_id}` cada 1,5 s hasta que el estado
es terminal; el detalle de la clase (`GET /api/v1/transcriptions/{id}`) incluye
el trabajo en curso, la transcripción activa, las versiones y el último error.
`POST /api/v1/transcriptions/{id}/transcribe` lanza el mismo flujo sobre una
clase que ya existe (sin transcribir, fallida o para una versión nueva), con el
modelo de Whisper que se pida: `options.model` > `whisper_model` de la
asignatura > `WHISPER_MODEL`. El motor mantiene un solo modelo cargado y lo
sustituye cuando hace falta.

### Estados y etapas

Se separan dos conceptos para que la interfaz pueda decir *qué* está pasando sin
inventarse nada:

| `status`     | Significado                          |
| ------------ | ------------------------------------ |
| `queued`     | Creado, aún sin empezar              |
| `processing` | En curso                             |
| `completed`  | Terminado bien (**terminal**)        |
| `failed`     | Terminado con error (**terminal**)   |
| `cancelled`  | Reservado para cancelación manual    |

| `stage`             | Tramo de progreso | Qué hace                                   |
| ------------------- | ----------------- | ------------------------------------------ |
| `preparing`         | 0 – 5 %           | ffprobe y normalización a WAV              |
| `diarizing`         | 5 – 25 %          | pyannote (progreso por trozos de su hook)  |
| `detecting_speaker` | 25 – 27 %         | hablante dominante                         |
| `transcribing`      | 27 – 90 %         | segmentos del motor                        |
| `editing`           | 5 – 90 %          | FFmpeg en una operación de audio (`-progress`, por producto: `(i + r) / N`) |
| `postprocessing`    | 90 – 95 %         | hablante por segmento + limpieza del texto (o transcripción derivada + forma de onda) |
| `saving`            | 95 – 100 %        | documento atómico + exports (o confirmación de productos) |

Si la diarización no se ejecuta (desactivada, no instalada o fallida) el
progreso salta del 5 % al 27 %: se omite un tramo, nunca se finge.

Un estado terminal **nunca** vuelve a `processing`: todas las transiciones del
modelo son no-ops sobre un trabajo terminado, así que un callback de progreso
tardío no puede resucitar un trabajo fallido.

### Progreso real

El motor sabe por qué segundo del audio va (`segment.end`); el orquestador sabe
cuánto pesa cada etapa. Nadie más participa:

```
FasterWhisper ──TranscriptionProgress──▶ _ProgressReporter ──▶ JobRegistry.advance ──▶ API
 (processed_seconds,                     (traduce ratio al        (acota, hace
  total_seconds)                          tramo 5-90 %)            monotónico)
```

El progreso se acota a `[0, 100]` y solo puede crecer (`max` con el valor
anterior). El 100 % lo fija **únicamente** `mark_completed`, de modo que un
trabajo al 100 % está siempre realmente terminado. Se registra una línea de log
cada 10 puntos, no un segmento.

### Por qué un trabajo en segundo plano

Una clase de 60–120 minutos tarda varios minutos en transcribirse incluso en
GPU. Devolverlo dentro de la petición HTTP provocaría timeouts en el proxy, en
el navegador o en ambos. El contrato asíncrono ya está fijado desde la V1 para
no romperlo después.

El registro de trabajos (`InMemoryJobRegistry`) vive en memoria: al reiniciar el
proceso se pierde el estado de los trabajos, pero **no** las transcripciones,
que se guardan como JSON en `data/transcripts/`. Cuando haga falta persistencia
real bastará con implementar `JobRegistry` sobre SQLite.

## Puntos de extensión

| Quiero…                          | Toco solo…                                                   |
| -------------------------------- | ------------------------------------------------------------ |
| Otro motor (WhisperX, NeMo, API) | Nueva clase `TranscriptionService` + `transcription/factory.py` |
| Corrección de terminología       | Nuevo `PostProcessor` añadido a `PostProcessingPipeline`      |
| Nuevo formato de exportación     | Nuevo `TranscriptionExporter` registrado en `ExportService`   |
| Persistencia de trabajos         | Nueva implementación de `JobRegistry`                         |
| Diarización de hablantes         | `TranscriptionSegment.speaker` ya existe; añadir un paso      |
| Cancelar trabajos                | `JobStatus.CANCELLED` ya existe como estado terminal          |
| Otra operación de audio          | Método en `FFmpegRunner` + rama en `AudioEditWorkflow` + ruta en `operations.py` |

El contenedor `core/container.py` es el *composition root*: es el único sitio
donde se decide qué implementación concreta se usa.

## Multilingüismo: varios idiomas en la misma grabación

Hay dos formas de mezclar idiomas en una clase:

1. **Dentro de la frase**: «aplicamos *gradient descent* y calculamos el
   *learning rate*». Whisper la resuelve solo: la frase es española y los
   términos ingleses se respetan gracias al vocabulario de la asignatura
   (`initial_prompt`).
2. **Por tramos**: la clase empieza en español y sigue en inglés (o se lee un
   texto en inglés). Aquí está el problema: Whisper escribe cada ventana en
   **un** idioma, el que indica un *token* al principio, y `faster-whisper`
   por defecto detecta ese idioma una sola vez con el principio del audio. Una
   clase que empieza en español sale con el tramo inglés **traducido** al
   español.

La tarea es siempre `transcribe`, **nunca** `translate`, y por defecto
(`TRANSCRIPTION_MULTILINGUAL=true`) la transcripción es multilingüe:

```
normalized.wav ─▶ VAD Silero (pausas >= 0,5 s) ─▶ bloques de habla
                                                     │
      primera pasada ◀── ventanas <= 30 s que empiezan y acaban en pausa
            │                (idioma detectado en cada ventana)
            ▼
   idioma de cada ventana (mayoría de sus segmentos)
            │
            ├─ sin cambios de idioma ─▶ listo (mismo coste que antes)
            │
            └─ ventanas junto a un cambio ─▶ refinado: bloque de habla a
                                              bloque de habla (los segmentos
                                              sustituyen a los de esas ventanas)
```

- **Detección por ventana.** `services/transcription/languages.py` envuelve el
  modelo de CTranslate2 (`LanguageTracker`) e intercepta `detect_language`:
  restringe la elección a los `languages` de la asignatura (renormalizando),
  mantiene el idioma anterior si el nuevo no llega a
  `TRANSCRIPTION_LANGUAGE_SWITCH_PROBABILITY`, y recuerda el idioma vigente.
  El generador de `faster-whisper` entrega los segmentos de una ventana justo
  después de detectar su idioma, así que cada segmento recibe el suyo al
  consumirse.
- **Ventanas en pausas, no cada 30 s.** Cortar a ciegas mete en la misma
  ventana el final de un idioma y el principio del otro: medio minuto de
  español acaba etiquetado como inglés. Con `clip_timestamps` las ventanas son
  bloques de habla agrupados hasta `TRANSCRIPTION_LANGUAGE_WINDOW_SECONDS`.
- **Refinado** (`TRANSCRIPTION_LANGUAGE_REFINE`). Si una ventana contiene los
  dos idiomas, Whisper escribe el mayoritario y el otro desaparece. Solo las
  ventanas vecinas de un cambio se vuelven a transcribir bloque de habla a
  bloque de habla, sin agrupar (dos frases cortas en idiomas distintos no
  deben compartir bloque); los bloques de menos de 2 s se unen al vecino
  porque sin contexto Whisper se inventa «Thank you». Transcribir *toda* la
  clase así cuesta el triple y empeora el español; hacerlo solo en las
  fronteras añade unos segundos por cambio de idioma.
- **Idioma impuesto.** Si se elige un idioma al transcribir (o se configura
  `TRANSCRIPTION_LANGUAGE`), no hay detección: toda la grabación en ese idioma.
  Sin VAD (`TRANSCRIPTION_VAD_FILTER=false`) la detección es cada 30 s.
- **En el documento.** Cada `TranscriptionSegment.detected_language` lleva su
  idioma; `Transcription.languages` (desglose por segundos) y
  `detected_language` (el dominante) se recalculan desde los segmentos al
  construir el documento, de modo que un tramo recortado solo en inglés dice
  `en`. Al unir clases antiguas (sin idioma por segmento) cada segmento hereda
  el idioma de su documento. `metadata.multilingual`, `language_hint` y
  `allowed_languages` dicen cómo se transcribió.
- **Límite conocido.** El cambio de idioma necesita una pausa (≥ 0,5 s) para
  caer entre dos bloques. Una frase en otro idioma pegada sin pausa a la
  anterior, o una cita corta dentro de una frase, queda en el bloque del idioma
  mayoritario y se transcribe (o traduce) en él.

Medido con `small` en CPU (clase real de 5 min en español, y 2,5 min con un
tramo en inglés entre dos en español separados por pausas de 0,7 s):

| Estrategia | Clase en español | Clip mixto |
| ---------- | ---------------- | ---------- |
| Antes: un idioma para todo | 70 s, similitud 0,848 | inglés traducido al español |
| Ventanas fijas de 30 s | 73 s, 0,848 | 25 s de español etiquetados como inglés; 11 s perdidos |
| Cada bloque de habla por separado | 215 s, 0,795 | correcto, con texto inventado en bloques cortos |
| **Bloques ≤ 30 s + refinado en fronteras** | **75 s, 0,854** | **correcto, nada perdido** (+15 s) |

## Frontend

```
src/config/env.ts      única lectura de import.meta.env
src/config/theme.ts    preferencia de tema (localStorage + prefers-color-scheme)
src/services/api.ts    única llamada a fetch (+ ApiError)
src/services/*.ts      un módulo por recurso de la API
src/hooks/*.ts         estado y ciclo de vida (carga, sondeo, cancelación, tema)
src/components/*.tsx   componentes presentacionales
src/components/icons.tsx  iconos SVG en línea (sin librería de iconos)
src/pages/*.tsx        composición de la pantalla
src/types/api.ts       contratos que reflejan app/schemas del backend
src/styles/*.css       sistema de diseño (ver más abajo)
```

`App.tsx` solo enruta. Ningún componente llama a `fetch` ni construye URLs del
backend.

### Sistema de diseño

Sin framework de CSS: cuatro hojas con una responsabilidad cada una, importadas
desde `index.css`.

| Archivo          | Contenido                                                     |
| ---------------- | ------------------------------------------------------------- |
| `tokens.css`     | color, espaciado, radios, sombras y tipografía (claro/oscuro)  |
| `base.css`       | reset, tipografía base, foco visible, scrollbars, `.page`      |
| `components.css` | panel, botón, campo, insignia, aviso, progreso, dropzone...    |
| `app.css`        | barra lateral, biblioteca, detalle, reproductor, transcripción |

**Ningún color se escribe en un componente**: todo sale de una variable CSS, que
es lo que permite cambiar de tema sin tocar el marcado.

### Tema claro / oscuro

Tres preferencias: `system` (por defecto), `light` y `dark`. La elección se
guarda en `localStorage` y se refleja en `data-theme` del `<html>`:

- `system` → se quita el atributo y manda `prefers-color-scheme` (CSS puro), de
  modo que la aplicación cambia sola si el sistema cambia mientras está abierta
  (`matchMedia`);
- `light` / `dark` → se fija el atributo y gana sobre el sistema.

Dos detalles que importan:

1. Un script en línea en `index.html` aplica el tema guardado **antes del primer
   pintado**. Sin él, abrir en oscuro produce un destello blanco. Es la única
   duplicación deliberada de `config/theme.ts`, porque debe correr antes del
   bundle.
2. `color-scheme` acompaña siempre al tema, así los controles nativos (el
   `<audio>` del reproductor, los `select`, las barras de scroll) se pintan
   acordes y no aparecen widgets blancos sobre fondo oscuro.

El estado del tema vive en un almacén de módulo leído con `useSyncExternalStore`
y no en `useState`: el selector aparece en la barra lateral y en Ajustes, y dos
`useState` independientes se desincronizarían.


## Archivos, errores y limpieza

### Organización por trabajo

```
data/audio/<id>/original.m4a          grabación tal y como se subió
data/audio/<id>/recording.json        ficha de la clase (marcador de biblioteca)
data/audio/<id>/waveform.json         forma de onda cacheada (regenerable)
data/temp/<job_id>/normalized.wav     conversiones intermedias de un trabajo
data/temp/<job_id>/products/<pid>/    productos de una operación antes de confirmarse
data/transcripts/<id>/                transcripción activa, ficha ligera y exports
data/transcripts/<id>/versions/<vid>/ otras versiones (documento + ficha ligera)
data/trash/<entry_id>/                papelera: manifest.json + audio/ + transcripts/ (o subject/)
```

El nombre original del archivo es **metadato**, nunca un identificador: dos
clases pueden llamarse `clase.mp3`. **El id del trabajo no es el id de la
clase**: un trabajo apunta a su clase (`target_id`) o a sus fuentes y productos
(`source_ids`, `product_ids`) y solo escribe en `data/temp/<job_id>/`, así que
limpiarlo nunca puede tocar la grabación de una clase existente.

### Guardas de borrado

`services/storage/paths.py` es la única puerta entre un identificador y el
sistema de archivos:

1. `validate_job_id()` rechaza rutas, separadores y `..` **antes** de construir
   ninguna ruta. Nunca se acepta una ruta que venga de fuera.
2. `ensure_within(base, candidate)` compara rutas ya resueltas antes de
   cualquier borrado, y `remove_tree` se niega además a borrar el propio
   directorio raíz.
3. `move_tree(source, destination, source_root=..., destination_root=...)` es
   la única forma de mover directorios (a la papelera y de vuelta): comprueba
   ambas raíces, nunca fusiona ni sobrescribe un destino que ya existe y, si
   Windows tiene un archivo bloqueado (el reproductor del navegador), reintenta
   y acaba con `STORAGE_BUSY` sin haber movido nada.

No existe ningún `shutil.rmtree(path)` sobre una ruta arbitraria; el único que
hay está detrás de esas dos comprobaciones.

### Qué pasa cuando algo falla

```python
try:
    ...procesamiento...
except ClassTranscriberError as exc:
    log.error(..., exc_info=True)   # stack trace SOLO al log
    job.mark_failed(exc.code, exc.message)
except Exception:
    log.exception(...)
    job.mark_failed("INTERNAL_ERROR", "...")   # nunca se filtra el mensaje interno
finally:
    cleanup.cleanup_job(job_id, failed=failed)
```

El trabajo conserva la etapa y el progreso donde falló (útil para diagnosticar),
y el cliente recibe `{"code": ..., "message": ...}`: un código estable del
contrato y un mensaje legible, nunca una traza.

| Desenlace          | `data/temp/<job_id>/` | grabación de la clase   | productos de la operación                  |
| ------------------ | --------------------- | ----------------------- | ------------------------------------------ |
| Correcto           | se borra              | se conserva<sup>1</sup> | confirmados (ficha escrita la última)      |
| Transcripción fallida | se borra           | **se conserva**: la clase queda «sin transcribir» con el error visible | — |
| Operación fallida  | se borra              | **se conserva** (la fuente nunca se toca) | se descartan, incluidos los ya confirmados por ese mismo trabajo |

<sup>1</sup> Política configurable con `KEEP_ORIGINAL_AUDIO`. `discard_recording`
(subida rechazada a medias) y la limpieza de un trabajo se niegan a borrar
cualquier id que ya tenga ficha o transcripción.

### Escrituras atómicas

El JSON final se escribe en `<id>.json.tmp`, se hace `fsync` y solo entonces
`os.replace()`, que es atómico dentro del mismo volumen. El archivo final o no
existe o está completo: **nunca** truncado con pinta de válido. Si el proceso
muere antes del rename queda un `.tmp`, que la limpieza de arranque borra.

### Reinicio del backend

El registro de trabajos vive en memoria, así que al arrancar **no existe ningún
trabajo en curso** por definición. `CleanupService.cleanup_orphans()`:

- vacía `data/temp/` por completo (incluidos los productos a medio crear);
- pone en cuarentena (`data/temp/orphans/`, un arranque) `data/audio/<id>/`
  cuando **no** es una clase de la biblioteca: sin `recording.json` y sin
  ninguna transcripción (activa o en `versions/`);
- borra los `*.tmp` / `*.part` de `data/transcripts/` y las carpetas de
  transcripción sin ningún `transcription.json`.

Solo toca carpetas cuyo nombre es un identificador de trabajo válido: un archivo
que el usuario deje ahí a mano no se toca. **No se reanuda nada** y una
transcripción parcial nunca se da por buena.

La decisión de borrar se toma **solo por la presencia** de los marcadores
(`recording.json` o algún `transcription.json`), nunca por si se consiguen
interpretar: un cambio de esquema no puede convertirse en una pérdida de
datos. Un documento o una ficha ilegibles se omiten de la biblioteca con un
aviso y se dejan donde están.

### Papelera

Eliminar desde la interfaz nunca destruye. `TrashService` mueve la clase
(`data/audio/<id>/` y `data/transcripts/<id>/`) o la asignatura
(`subjects/<id>/`) a `data/trash/<entry_id>/` junto con un `manifest.json` que
dice qué era, de dónde salió, cuándo se borró y a qué lote pertenece
(`batch_id`: una asignatura y sus clases se borran y se restauran juntas).
Mover es un `rename` dentro del mismo volumen: instantáneo y sin copiar
gigabytes. Si un movimiento falla a medias se deshace lo ya movido: la
biblioteca nunca queda con una clase sin audio o sin documento.

Restaurar mueve de vuelta solo si el destino sigue libre (`409
TRASH_RESTORE_CONFLICT` si se volvió a crear algo con ese identificador).
`purge_expired()` corre en el arranque y elimina las entradas que superan
`TRASH_RETENTION_DAYS` (`0` = nunca automáticamente). La limpieza de arranque
(`cleanup_orphans`) no entra en `data/trash/`: solo recorre `audio/`, `temp/` y
`transcripts/`. Una entrada sin ficha legible, o cuya ficha lleve
identificadores manipulados, se ignora con un aviso y no se toca.

## Operaciones de audio

`AudioEditWorkflow` (`services/jobs/audio_edit_workflow.py`) ejecuta dividir,
recortar, unir y mejorar como trabajos `audio_edit`:

```
POST /operations/{split|trim|merge|enhance}
        │
        ├─ LibraryService.ensure_operable   la fuente existe, conserva su audio y no tiene trabajos vivos
        ├─ services/audio/ranges.py         tiempos (`hh:mm:ss.fff` o segundos), cortes y tramos validados
        ├─ cola acotada                     AUDIO_EDIT_MAX_QUEUED → 409 AUDIO_EDIT_BUSY   ──▶ 202 JobResponse
        │
        └─ (en segundo plano, con un semáforo AUDIO_EDIT_MAX_CONCURRENT)
                ├─ preparing        ffprobe de las fuentes; se revalidan los tramos con la duración real
                ├─ editing          FFmpegRunner.cut / keep_ranges / concat / enhance → data/temp/<job_id>/products/<pid>/
                ├─ postprocessing   ffprobe del producto, transcripción derivada (pura), forma de onda
                └─ saving           por producto: move_tree a data/audio/<pid>/ → versión activa + exports → recording.json
```

Reglas que no se negocian:

- **La fuente solo se lee.** Nunca se renombra, se mueve ni se escribe en su
  carpeta. Los productos tienen ids nuevos (`uuid4`), generados antes de
  arrancar FFmpeg, y se construyen en `data/temp/`.
- **La ficha se escribe la última.** Hasta que existe, un producto a medias es
  un huérfano para la limpieza de arranque. Si falla el producto *k*, se
  deshacen todos los de ese trabajo (ids nuevos: seguro) y el trabajo queda
  fallido con su error.
- **FFmpeg solo en `ffmpeg.py`.** Prefijo común `-hide_banner -loglevel error
  -nostdin -y`, solo la pista de audio (`-map 0:a:0 -vn -sn -dn`), progreso
  real con `-progress pipe:1` leído en un hilo, `stderr` drenado en otro
  (las tuberías de Windows son pequeñas). Cortar sin recodificar es preciso al
  frame (mp3 ≈ 26 ms, AAC ≈ 21 ms; wav se recodifica a PCM, sin pérdida y
  exacto); en mp3 el `-ss` va después de `-i` porque su índice es aproximado.
  Unir copia el flujo si códec, frecuencia, canales, contenedor y perfil AAC
  coinciden; si no, recodifica a AAC. Mejorar encadena `highpass`, `afftdn`,
  `loudnorm` (+ `aresample`, porque emite 192 kHz) y `silenceremove`.
- **Derivar antes que transcribir.** `services/library/derive.py` (puro)
  recorta, reparte o une la transcripción de la fuente: cada segmento va al
  tramo donde cae su punto medio, los tiempos se rebasan al producto, las
  estadísticas de hablantes se recalculan pero el veredicto de «profesor» se
  hereda, y al unir los hablantes se reetiquetan `P{i}:SPEAKER_xx`. La fecha de
  la clase del producto es la de la fuente más el desplazamiento
  (`recorded_at_source = derived`).
- **Descargas en streaming.** `transcode_stream` escribe en `pipe:1`;
  `FFmpegStreamingResponse` espera el primer trozo antes de responder (nunca
  un `200` vacío) y cierra el proceso en el `finally` de `__call__`, tanto si
  la descarga termina como si el cliente desconecta. Un semáforo limita las
  descargas simultáneas (`503`).

## Diarización y detección del profesor

```
services/diarization/
├── base.py              DiarizationService (contrato) + DisabledDiarizationService
├── pyannote_service.py  PyannoteDiarizationService: carga por trabajo, waveform en memoria,
│                        hook de progreso, adaptador de salida 3.x/4.x, release()
├── dominant.py          DominantSpeakerDetector: tiempo acumulado, share, margen, confianza
└── assignment.py        SpeakerAssigner: segmento → hablante por solape (o turno cercano)
```

Orden dentro del trabajo, y por qué:

1. **Diarizar el audio completo antes de transcribir.** Nunca se corta el
   audio: la asociación se hace después cruzando marcas de tiempo, así que un
   error de diarización jamás destruye texto.
2. **Liberar pyannote antes de cargar Whisper.** `ModelLifecycle` serializa el
   uso de la GPU (un lock) y vacía la caché de CUDA entre modelos; en una GPU
   de portátil no caben `large-v3` y el pipeline de pyannote a la vez.
3. **Asignar hablantes en el postprocesado**, con la versión *exclusiva* de la
   diarización cuando el motor la ofrece (un hablante por instante), y marcar
   `overlap_detected` si hubo voces simultáneas.
4. **Etiquetar, no filtrar.** El documento guarda todos los segmentos con
   `speaker` y `speaker_role`. La vista «profesor» es una proyección
   (`Transcription.segments_for(view)`) que solo existe cuando
   `dominant_speaker_confident` es verdadero; los exports `professor.*` se
   escriben además de los `full.*`, nunca en su lugar.

La diarización **no puede tumbar una clase**: si no está instalada, falta el
token o falla en ejecución, el trabajo continúa sin ella y
`diarization.status` (`unavailable` / `failed`) explica qué pasó, sin stack
traces. El token de Hugging Face es un `SecretStr`: no aparece en logs, en
`repr` ni en `/health` (que solo dice `token_configured`).

Los dos runtimes de GPU se detectan por separado (`GpuInfo.available` para
CTranslate2, `GpuInfo.torch_cuda_available` para PyTorch): que Faster-Whisper
vea la GPU no garantiza que PyTorch esté bien instalado, y viceversa.

## Biblioteca

`JobRegistry` (memoria) y `TranscriptionRepository` (disco) son cosas
distintas: el primero es lo que está pasando ahora; el segundo, lo que existe.
`LibraryService.get_class` junta los dos: la ficha y la transcripción activa
salen del repositorio y el trabajo vivo (o el último error) del registro, de
modo que el detalle de una clase dice «sin transcribir», «procesando», «error»
o «transcrita» sin que el frontend tenga que cruzar nada.

`FileSystemTranscriptionRepository` lee `data/audio/<id>/recording.json` (la
ficha: fuente de verdad del título, la asignatura, la fecha y el origen) y
`data/transcripts/<id>/` (la transcripción activa, con un `summary.json` para
que el listado no parsee miles de segmentos, y `versions/<vid>/` con las demás).
Las clases anteriores a la ficha se leen derivándola de su transcripción sin
escribir nada; la ficha se materializa en la primera edición, transcripción u
operación. Activar una versión son dos `os.replace` (la activa baja a
`versions/`, la elegida sube) y una regeneración de exports. Los `<id>.json`
del layout más antiguo se migran con un `os.replace` (atómico) la primera vez
que se listan.

El endpoint de audio recibe únicamente un identificador: la ruta la resuelve el
repositorio dentro de `AUDIO_DIR`, se rechaza cualquier identificador con
separadores o `..`, y un symlink que apunte fuera del directorio no se sirve.
`FileResponse` de Starlette responde a `Range` con `206` sin cargar el archivo
en memoria, que es lo que permite al `<audio>` del navegador saltar de minuto.

La biblioteca se ordena por **la fecha de la clase** (`recorded_at`), no por la
de subida. `services/audio/metadata.py` la resuelve una sola vez al terminar el
trabajo: metadatos del contenedor (`creation_time`, `date`,
`com.apple.quicktime.creationdate`...) → fecha de modificación del archivo en
el equipo del usuario (`File.lastModified`, que el navegador envía como
`file_modified`) → fecha de subida. Las fechas implausibles (los «epoch»
1904/1970 de MP4, o futuras) se descartan. Los documentos anteriores a este
campo no lo tienen y ordenan por `created_at`.

Editar y borrar pasan por `LibraryService`, que coordina todo lo que toca una
sola operación: el documento y su ficha, los exports (se regeneran, porque el
título va en sus cabeceras), la copia en memoria del registro de trabajos (se
sincroniza o se olvida para que el detalle no resucite datos antiguos), la
papelera y las asignaturas. Borrar una asignatura envía sus clases a la
papelera como un lote y se rechaza con `409 SUBJECT_IN_USE` si un trabajo en
curso la referencia; editar o borrar una clase que aún se procesa responde
`409 TRANSCRIPTION_NOT_READY`.
