/** Contratos de la API de Class Transcriber (deben reflejar app/schemas). */

/** Qué hace un trabajo: transcribir una clase u operar con el audio. */
export type JobKind = 'transcribe' | 'audio_edit';

/** Operación de audio de un trabajo `audio_edit`. */
export type AudioOperation = 'split' | 'trim' | 'merge' | 'enhance';

/** Ciclo de vida del trabajo. `completed`, `failed` y `cancelled` son terminales. */
export type JobStatus = 'queued' | 'processing' | 'completed' | 'failed' | 'cancelled';

/** Qué se está haciendo exactamente dentro del procesamiento. */
export type JobStage =
  | 'queued'
  | 'preparing'
  | 'diarizing'
  | 'detecting_speaker'
  | 'transcribing'
  | 'editing'
  | 'postprocessing'
  | 'saving'
  | 'completed'
  | 'failed';

export const TERMINAL_STATUSES: readonly JobStatus[] = ['completed', 'failed', 'cancelled'];

export function isTerminal(status: JobStatus): boolean {
  return TERMINAL_STATUSES.includes(status);
}

/** Papel anónimo de un hablante. Nunca nombres reales. */
export type SpeakerRole = 'professor' | 'other';

export type DiarizationStatus = 'disabled' | 'unavailable' | 'applied' | 'no_speech' | 'failed';

/** Qué segmentos mostrar o exportar. */
export type TranscriptView = 'primary' | 'professor' | 'full';

/** De dónde salió la fecha de una clase (ver backend `services/audio/metadata.py`). */
export type RecordedAtSource = 'audio_metadata' | 'file_modified' | 'upload' | 'derived';

/** Qué tiene la clase en cuanto a transcripción. */
export type TranscriptionStatus = 'untranscribed' | 'processing' | 'failed' | 'transcribed';

/** Formatos de descarga convertida de la grabación. */
export type DownloadFormat = 'mp3' | 'wav' | 'ogg' | 'm4a';

// -- Asignaturas ------------------------------------------------------------

export interface Subject {
  id: string;
  name: string;
  description: string | null;
  languages: string[];
  vocabulary_size: number;
  /** Términos completos (un elemento por línea de `vocabulary.txt`). */
  vocabulary: string[];
  /** Clases de la biblioteca asignadas a esta asignatura. */
  transcription_count: number;
}

export interface SubjectListResponse {
  subjects: Subject[];
}

export interface SubjectCreateInput {
  name: string;
  description?: string | null;
  vocabulary?: string[];
  languages?: string[];
}

/** Solo se envía lo que cambia; `description: null` la borra. */
export interface SubjectUpdateInput {
  name?: string;
  description?: string | null;
  vocabulary?: string[];
}

// -- Transcripciones --------------------------------------------------------

export interface TranscriptionSegment {
  index: number;
  start: number;
  end: number;
  text: string;
  speaker: string | null;
  speaker_role: SpeakerRole | null;
  detected_language: string | null;
  confidence: number | null;
}

export interface SpeakerStats {
  speaker: string;
  speaking_seconds: number;
  share: number;
  turns: number;
}

/** Análisis de hablantes de una clase. */
export interface DiarizationSummary {
  status: DiarizationStatus;
  enabled: boolean;
  professor_only_requested: boolean;
  engine: string | null;
  model: string | null;
  device: string | null;
  speaker_count: number;
  total_speech_seconds: number;
  speakers: SpeakerStats[];
  dominant_speaker: string | null;
  dominant_speaker_share: number | null;
  dominant_speaker_margin: number | null;
  dominant_speaker_confident: boolean;
  overlap_detected: boolean;
  professor_filter_active: boolean;
  processing_seconds: number | null;
  detail: string | null;
}

/** Cuánto de la transcripción está en un idioma. */
export interface LanguageShare {
  code: string;
  seconds: number;
  /** Fracción 0-1 del tiempo con idioma conocido. */
  share: number;
  segments: number;
}

/** Con qué se generó la transcripción. */
export interface ProcessingMetadata {
  engine: string;
  model: string;
  requested_device: string | null;
  resolved_device: string;
  compute_type: string;
  gpu_name: string | null;
  processing_seconds: number | null;
  /** Idioma impuesto; null = detección automática. */
  language_hint: string | null;
  /** El idioma se detectó en cada tramo (null en documentos antiguos). */
  multilingual: boolean | null;
  allowed_languages: string[];
}

export interface ProcessingMetrics {
  preparation_seconds: number | null;
  diarization_seconds: number | null;
  transcription_seconds: number | null;
  postprocessing_seconds: number | null;
  total_processing_seconds: number | null;
}

export interface AudioInfo {
  filename: string;
  media_type: string;
  duration_seconds: number;
  size_bytes: number;
}

export interface Transcription {
  id: string;
  /** Versión de la transcripción (null en documentos antiguos). */
  version_id: string | null;
  title: string;
  filename: string;
  original_filename: string | null;
  duration_seconds: number;
  created_at: string;
  started_at: string | null;
  completed_at: string | null;
  /** Cuándo se dio la clase; ordena la biblioteca. Null en documentos antiguos. */
  recorded_at: string | null;
  recorded_at_source: RecordedAtSource | null;
  /** Idioma dominante. */
  detected_language: string | null;
  /** Desglose por idioma, más hablado primero. Vacío en documentos antiguos. */
  languages: LanguageShare[];
  subject: string | null;
  lecture: string | null;
  processing: ProcessingMetadata;
  metrics: ProcessingMetrics | null;
  audio: AudioInfo | null;
  diarization: DiarizationSummary;
  has_professor_view: boolean;
  primary_view: 'professor' | 'full';
  segments: TranscriptionSegment[];
}

/** Error de un trabajo: código estable + mensaje. Nunca un stack trace. */
export interface JobError {
  code: string;
  message: string;
}

/** Un trabajo en segundo plano. Su `id` NO es el id de una clase. */
export interface Job {
  id: string;
  kind: JobKind;
  operation: AudioOperation | null;
  filename: string;
  title: string;
  status: JobStatus;
  stage: JobStage;
  subject: string | null;
  lecture: string | null;
  professor_only: boolean;
  model: string | null;
  /** Idioma impuesto; null = detección automática por tramo. */
  language: string | null;
  /** Clase sobre la que transcribe (`transcribe`). */
  target_id: string | null;
  /** Grabaciones de origen y productos (`audio_edit`). */
  source_ids: string[];
  product_ids: string[];
  options: Record<string, unknown>;
  created_at: string;
  started_at: string | null;
  completed_at: string | null;
  /** Porcentaje 0-100, monotónico. */
  progress: number;
  /** Segundos de audio ya procesados. */
  processed_seconds: number;
  duration_seconds: number | null;
  /** Segundos de reloj empleados en procesar. */
  processing_seconds: number | null;
  diarization: DiarizationSummary | null;
  error: JobError | null;
  transcription: Transcription | null;
}

/** Nombre histórico. */
export type TranscriptionJob = Job;

export interface JobListResponse {
  jobs: Job[];
}

/** De dónde salió una grabación. */
export interface RecordingOrigin {
  operation: 'upload' | AudioOperation;
  sources: string[];
  ranges: number[][];
  job_id: string | null;
  detail: string | null;
}

/** Una transcripción de la clase (activa o guardada). */
export interface Version {
  version_id: string;
  active: boolean;
  created_at: string;
  model: string;
  device: string;
  segment_count: number;
  diarization_status: DiarizationStatus;
  speaker_count: number;
  dominant_speaker_confident: boolean;
  detected_language: string | null;
  languages: string[];
}

export interface VersionListResponse {
  versions: Version[];
}

/** Ficha de una clase en la biblioteca (o en la bandeja). */
export interface LibrarySummary {
  id: string;
  title: string;
  original_filename: string | null;
  subject: string | null;
  lecture: string | null;
  created_at: string;
  recorded_at: string | null;
  recorded_at_source: RecordedAtSource | null;
  duration_seconds: number;
  inbox: boolean;
  origin: 'upload' | AudioOperation;
  transcription_status: TranscriptionStatus;
  version_count: number;
  /** Trabajo vivo sobre la clase, si lo hay. */
  job_id: string | null;
  last_error: JobError | null;
  completed_at: string | null;
  segment_count: number;
  model: string | null;
  device: string | null;
  detected_language: string | null;
  /** Idiomas presentes, más hablado primero. */
  languages: string[];
  diarization_status: DiarizationStatus;
  speaker_count: number;
  dominant_speaker: string | null;
  dominant_speaker_share: number | null;
  dominant_speaker_confident: boolean;
}

/** Nombre histórico. */
export type TranscriptionSummary = LibrarySummary;

export interface LibraryListResponse {
  transcriptions: LibrarySummary[];
  jobs: Job[];
}

/** Nombre histórico. */
export type TranscriptionListResponse = LibraryListResponse;

/** Detalle de una clase: ficha, estado, transcripción activa, versiones y trabajo. */
export interface ClassDetail {
  id: string;
  title: string;
  original_filename: string;
  subject: string | null;
  lecture: string | null;
  created_at: string;
  recorded_at: string | null;
  recorded_at_source: RecordedAtSource | null;
  duration_seconds: number;
  audio: AudioInfo | null;
  inbox: boolean;
  origin: RecordingOrigin;
  professor_only: boolean;
  transcription_status: TranscriptionStatus;
  transcription: Transcription | null;
  versions: Version[];
  /** Trabajo en curso sobre la clase, si lo hay. */
  job: Job | null;
  last_error: JobError | null;
}

/** Solo se envía lo que cambia; `subject: null` o `lecture: null` los vacían. */
export interface TranscriptionUpdateInput {
  title?: string;
  subject?: string | null;
  lecture?: string | null;
  /** `false` saca la grabación de la bandeja (clasificarla). */
  inbox?: boolean;
}

export interface TranscribeInput {
  model?: string | null;
  professorOnly?: boolean | null;
  /** null = automático (varios idiomas); un código impone ese idioma. */
  language?: string | null;
}

/** Forma de onda resumida: picos 0-1 por cubo. */
export interface Waveform {
  buckets: number;
  duration: number;
  sample_rate: number;
  peaks: number[];
}

// -- Operaciones de audio ----------------------------------------------------

/** Un tiempo: segundos o `hh:mm:ss[.fff]`. */
export type Timecode = string | number;

/** Cómo guardar un producto: nombre y asignatura (una clase nueva). */
export interface ProductInput {
  title: string;
  subject?: string | null;
}

interface OperationOptions {
  inbox?: boolean;
  transcribe_after?: boolean;
  model?: string | null;
}

export interface SplitInput extends OperationOptions {
  source: string;
  cuts: Timecode[];
  products?: ProductInput[];
  reuse_transcription?: boolean;
  exact?: boolean;
}

export interface TrimInput extends OperationOptions {
  source: string;
  remove: Timecode[][];
  product?: ProductInput;
  reuse_transcription?: boolean;
  exact?: boolean;
}

export interface MergeInput extends OperationOptions {
  sources: string[];
  product?: ProductInput;
  reuse_transcription?: boolean;
}

export interface EnhanceInput extends OperationOptions {
  source: string;
  normalize?: boolean;
  denoise?: boolean;
  highpass?: boolean;
  remove_silence?: boolean;
  product?: ProductInput;
  reuse_transcription?: boolean;
}

// -- Papelera ---------------------------------------------------------------

export type TrashKind = 'transcription' | 'subject';

export interface TrashEntry {
  entry_id: string;
  kind: TrashKind;
  /** Identificador original de la clase o de la asignatura. */
  id: string;
  title: string;
  subject: string | null;
  deleted_at: string;
  /** Null si la retención es 0 (solo se vacía a mano). */
  expires_at: string | null;
  /** Común a las entradas de un borrado en cascada (asignatura + clases). */
  batch_id: string | null;
  items: string[];
  size_bytes: number;
}

export interface TrashListResponse {
  entries: TrashEntry[];
  retention_days: number;
}

export interface SubjectDeleteResponse {
  trashed: TrashEntry[];
}

// -- Health / runtime -------------------------------------------------------

export interface GpuStatus {
  available: boolean;
  name: string | null;
  device_count: number;
  torch_installed: boolean;
  torch_cuda_available: boolean;
  torch_version: string | null;
}

/** Con qué hardware se va a transcribir realmente. */
export interface TranscriptionRuntime {
  available: boolean;
  detail: string | null;
  engine: string;
  /** Modelo por defecto (`WHISPER_MODEL`). */
  model: string;
  /** Modelos que se pueden elegir al transcribir (se descargan al primer uso). */
  available_models: string[];
  /** Modelo cargado en memoria ahora mismo. */
  loaded_model: string | null;
  /** Por defecto se detecta el idioma de cada tramo. */
  multilingual: boolean;
  /** `TRANSCRIPTION_LANGUAGE`: idioma impuesto a todas las clases. */
  forced_language: string | null;
  /** Lo que pide la configuración: auto | cuda | cpu. */
  requested_device: string;
  /** Lo que se usará de verdad: cuda | cpu. */
  resolved_device: string;
  compute_type: string;
  gpu_available: boolean;
  gpu: GpuStatus;
  fallback_reason: string | null;
}

export interface DiarizationRuntime {
  enabled: boolean;
  available: boolean;
  installed: boolean;
  token_configured: boolean;
  engine: string;
  model: string | null;
  requested_device: string | null;
  resolved_device: string | null;
  gpu_available: boolean;
  detail: string | null;
}

export interface HealthResponse {
  status: 'ok' | 'degraded';
  service: string;
  version: string;
  environment: string;
  ffmpeg: { available: boolean; detail: string | null; version: string | null };
  transcription: TranscriptionRuntime;
  diarization: DiarizationRuntime;
}

/** Cuerpo de error devuelto por el backend. */
export interface ApiErrorBody {
  error: string;
  message: string;
  detail: string | null;
}

export type ExportFormat = 'txt' | 'md' | 'json' | 'srt' | 'vtt';

export interface CreateTranscriptionInput {
  file: File;
  title?: string;
  subject?: string;
  lecture?: string;
  professorOnly?: boolean;
  /** `File.lastModified` (ms desde epoch): pista para la fecha de la clase. */
  fileModified?: number;
  /** `false` solo guarda la grabación (sin transcribir). */
  transcribe?: boolean;
  /** Dejarla en la bandeja «Grabaciones sin clasificar». */
  inbox?: boolean;
  /** Modelo de Whisper para esta clase. */
  model?: string | null;
  /** null = automático (varios idiomas); un código impone ese idioma. */
  language?: string | null;
}

// -- Limpiador de marcas invisibles -------------------------------------------

/** Familia de marca que detecta el limpiador (códigos estables del backend). */
export type MarkKind =
  | 'zero_width'
  | 'variation_selector'
  | 'tag'
  | 'bidi_control'
  | 'soft_hyphen'
  | 'private_use'
  | 'noncharacter'
  | 'control'
  | 'exotic_space'
  | 'line_separator'
  | 'typography'
  | 'homoglyph'
  | 'styled_ascii'
  | 'metadata'
  | 'hidden_text'
  | 'white_text'
  | 'provenance'
  | 'appended_data'
  | 'annotation'
  | 'embedded_script';

/** Una familia encontrada en el documento, con ejemplos concretos. */
export interface SanitizeFinding {
  kind: MarkKind;
  count: number;
  samples: string[];
  /** `false` si solo se ha detectado (la opción correspondiente está apagada). */
  removed: boolean;
}

/** Informe de una limpieza o de un análisis. */
export interface SanitizeReport {
  filename: string;
  extension: string;
  size_bytes: number;
  cleaned_size_bytes: number | null;
  ruleset: string;
  total: number;
  removed: number;
  clean: boolean;
  findings: SanitizeFinding[];
  notes: string[];
}

/** Formatos y límites del limpiador, según el backend. */
export interface SanitizeCapabilities {
  extensions: string[];
  max_size_mb: number;
  ruleset: string;
  rewrites_text: string[];
}

/** Qué se limpia. Los valores por defecto los pone el backend. */
export interface SanitizeOptions {
  removeInvisible: boolean;
  normalizeSpaces: boolean;
  normalizePunctuation: boolean;
  normalizeHomoglyphs: boolean;
  stripMetadata: boolean;
  removeHiddenContent: boolean;
  removeWhiteText: boolean;
}

/** Documento limpio recibido en memoria (no se guarda en el servidor). */
export interface CleanedDocument {
  blob: Blob;
  filename: string;
  report: SanitizeReport;
}

// -- Chat sobre la transcripción ---------------------------------------------

export type ChatRole = 'user' | 'assistant';

export interface ChatMessage {
  id: string;
  role: ChatRole;
  content: string;
  created_at: string;
  /** Modelo que generó la respuesta (solo en mensajes del asistente). */
  model: string | null;
  /** La respuesta se cortó: el usuario la detuvo o falló a medias. */
  interrupted: boolean;
}

export interface ChatConversation {
  messages: ChatMessage[];
}

export type ChatIssue = 'disabled' | 'unreachable' | 'model_missing';

/** Estado del modelo de lenguaje local (Ollama). */
export interface ChatStatus {
  enabled: boolean;
  available: boolean;
  provider: string;
  base_url: string;
  model: string;
  model_installed: boolean;
  installed_models: string[];
  issue: ChatIssue | null;
  detail: string | null;
  context_tokens: number;
}

/** Eventos del stream NDJSON de una respuesta (ver `api/routes/chat.py`). */
export type ChatEvent =
  | { type: 'status'; stage: string; current: number; total: number; message: string }
  | { type: 'start'; mode: 'full' | 'digest'; model: string }
  | { type: 'delta'; text: string }
  | { type: 'done'; user_message: ChatMessage; message: ChatMessage | null }
  | { type: 'error'; error: string; message: string; detail: string | null; saved: boolean };
