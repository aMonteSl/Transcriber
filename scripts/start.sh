#!/usr/bin/env bash
#
# Class Transcriber - arranque para Git Bash.
#
#   ./scripts/start.sh              prepara todo y lanza backend + frontend
#   ./scripts/start.sh setup        solo prepara el entorno, no lanza nada
#   ./scripts/start.sh backend      solo el backend
#   ./scripts/start.sh frontend     solo el frontend
#
# Es idempotente: crea el venv, instala dependencias y genera los .env solo si
# hace falta. Las reinstalaciones se detectan comparando el hash de
# requirements*.txt y package-lock.json con el de la ultima instalacion.
#
# Variables opcionales:
#   API_PORT=8080 ./scripts/start.sh      puerto del backend (por defecto 8000)
#   FORCE_INSTALL=1 ./scripts/start.sh    reinstala aunque no haya cambios

set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
BACKEND_DIR="$ROOT_DIR/backend"
FRONTEND_DIR="$ROOT_DIR/frontend"
VENV_DIR="$BACKEND_DIR/.venv"

API_PORT="${API_PORT:-8000}"
FRONTEND_PORT=5173
FORCE_INSTALL="${FORCE_INSTALL:-0}"

BACKEND_PID=""
FRONTEND_PID=""

# --- Salida ------------------------------------------------------------------

if [ -t 1 ]; then
  C_INFO=$'\033[36m'; C_OK=$'\033[32m'; C_WARN=$'\033[33m'; C_ERR=$'\033[31m'; C_OFF=$'\033[0m'
else
  C_INFO=""; C_OK=""; C_WARN=""; C_ERR=""; C_OFF=""
fi

step() { printf '%s==>%s %s\n' "$C_INFO" "$C_OFF" "$1"; }
ok()   { printf '%s  ok%s %s\n' "$C_OK" "$C_OFF" "$1"; }
warn() { printf '%s  !!%s %s\n' "$C_WARN" "$C_OFF" "$1"; }
die()  { printf '%serror%s %s\n' "$C_ERR" "$C_OFF" "$1" >&2; exit 1; }

# --- Utilidades --------------------------------------------------------------

# Ruta al python del venv (Windows usa Scripts/, Linux y macOS usan bin/).
venv_python() {
  if [ -x "$VENV_DIR/Scripts/python.exe" ]; then
    printf '%s' "$VENV_DIR/Scripts/python.exe"
  else
    printf '%s' "$VENV_DIR/bin/python"
  fi
}

# Hash de los archivos indicados, para saber si hay que reinstalar.
hash_files() {
  cat "$@" 2>/dev/null | sha256sum | cut -d' ' -f1
}

# Copia <archivo>.example a <archivo> si el destino no existe.
ensure_env_file() {
  local target="$1"
  if [ -f "$target" ]; then
    return
  fi
  if [ -f "$target.example" ]; then
    cp "$target.example" "$target"
    ok "creado $(basename "$(dirname "$target")")/$(basename "$target")"
  fi
}

require_command() {
  command -v "$1" >/dev/null 2>&1 || die "no se encuentra '$1' en el PATH. $2"
}

# --- Preparacion del backend --------------------------------------------------

setup_backend() {
  step "Backend"
  require_command python "Instala Python 3.11 o superior."

  if [ ! -f "$(venv_python)" ]; then
    printf '     creando entorno virtual en backend/.venv...\n'
    python -m venv "$VENV_DIR" || die "no se pudo crear el entorno virtual."
    ok "entorno virtual creado"
  else
    ok "entorno virtual ya existe"
  fi

  local py stamp current
  py="$(venv_python)"
  stamp="$VENV_DIR/.requirements.sha256"
  current="$(hash_files "$BACKEND_DIR/requirements.txt" "$BACKEND_DIR/requirements-dev.txt")"

  if [ "$FORCE_INSTALL" != "1" ] && [ -f "$stamp" ] && [ "$(cat "$stamp")" = "$current" ]; then
    ok "dependencias de Python al dia"
  else
    printf '     instalando dependencias de Python (puede tardar)...\n'
    "$py" -m pip install --upgrade pip --quiet
    "$py" -m pip install -r "$BACKEND_DIR/requirements-dev.txt" --quiet \
      || die "fallo la instalacion de dependencias de Python."
    printf '%s' "$current" > "$stamp"
    ok "dependencias de Python instaladas"
  fi

  ensure_env_file "$BACKEND_DIR/.env"
}

# --- Preparacion del frontend -------------------------------------------------

setup_frontend() {
  step "Frontend"
  require_command npm "Instala Node.js 20 o superior."

  local stamp current
  stamp="$FRONTEND_DIR/node_modules/.install.sha256"
  current="$(hash_files "$FRONTEND_DIR/package.json" "$FRONTEND_DIR/package-lock.json")"

  if [ "$FORCE_INSTALL" != "1" ] && [ -d "$FRONTEND_DIR/node_modules" ] \
     && [ -f "$stamp" ] && [ "$(cat "$stamp")" = "$current" ]; then
    ok "dependencias de Node al dia"
  else
    printf '     instalando dependencias de Node...\n'
    (cd "$FRONTEND_DIR" && npm install) || die "fallo 'npm install'."
    printf '%s' "$current" > "$stamp"
    ok "dependencias de Node instaladas"
  fi

  ensure_env_file "$FRONTEND_DIR/.env"
}

# --- Comprobaciones -----------------------------------------------------------

check_ffmpeg() {
  if command -v ffmpeg >/dev/null 2>&1; then
    ok "ffmpeg disponible"
  else
    warn "ffmpeg NO esta instalado: la API arrancara, pero no podra procesar audio."
    warn "instalalo con:  winget install Gyan.FFmpeg   (y abre una terminal nueva)"
  fi
}

# Informe completo: paquetes que faltan, GPU y archivos que el sistema bloquea
# (en Windows, el Control de aplicaciones puede impedir cargar el motor aunque
# este instalado). No detiene el arranque: la API funciona sin transcribir.
check_environment() {
  local py
  py="$(venv_python)"
  [ -x "$py" ] || return 0
  if ! "$py" "$ROOT_DIR/scripts/diagnose.py"; then
    warn "hay cosas que revisar (arriba). En Windows puedes usar: scripts\start.ps1 -Mode setup"
  fi
}

port_in_use() {
  netstat -ano 2>/dev/null | grep -Eq "[:.]$1[[:space:]].*LISTEN"
}

# Primer puerto libre a partir del indicado (hasta 20 intentos).
# Que el puerto este ocupado no es motivo para no arrancar: casi siempre es una
# ventana anterior de la propia aplicacion o un servidor de otro proyecto.
find_free_port() {
  local candidate="$1"
  local limit=$(( $1 + 20 ))
  while [ "$candidate" -lt "$limit" ] && [ "$candidate" -le 65535 ]; do
    if ! port_in_use "$candidate"; then
      printf '%s' "$candidate"
      return 0
    fi
    candidate=$(( candidate + 1 ))
  done
  return 1
}

# PID (de Windows) que escucha en el puerto indicado, si lo hay.
listener_pid() {
  netstat -ano 2>/dev/null \
    | grep -E "[:.]$1[[:space:]].*LISTEN" \
    | awk '{print $NF}' \
    | head -n 1
}

# --- Arranque -----------------------------------------------------------------

# En Git Bash, `kill` sobre el trabajo de bash no siempre alcanza al proceso
# nativo de Windows (uvicorn.exe, node.exe), asi que se remata el arbol de
# procesos por el puerto que dejamos ocupado. Solo se llega aqui tras haber
# comprobado que el puerto estaba libre antes de arrancar, de modo que quien
# escucha es nuestro propio servidor.
kill_listener_on_port() {
  command -v taskkill >/dev/null 2>&1 || return 0
  local pid
  pid="$(listener_pid "$1")"
  if [ -n "$pid" ]; then
    taskkill //F //T //PID "$pid" >/dev/null 2>&1 || true
  fi
}

cleanup() {
  trap - INT TERM EXIT
  for pid in "$BACKEND_PID" "$FRONTEND_PID"; do
    if [ -n "$pid" ] && kill -0 "$pid" 2>/dev/null; then
      kill "$pid" 2>/dev/null || true
    fi
  done
  sleep 1
  if [ -n "$BACKEND_PID" ]; then kill_listener_on_port "$API_PORT"; fi
  if [ -n "$FRONTEND_PID" ]; then kill_listener_on_port "$FRONTEND_PORT"; fi
  wait 2>/dev/null || true
  printf '\n%sServidores detenidos.%s\n' "$C_INFO" "$C_OFF"
}

start_backend() {
  local chosen
  if ! chosen="$(find_free_port "$API_PORT")"; then
    die "no hay ningun puerto libre entre $API_PORT y $(( API_PORT + 19 ))."
  fi
  if [ "$chosen" != "$API_PORT" ]; then
    warn "el puerto $API_PORT esta ocupado: el backend arranca en el $chosen."
    API_PORT="$chosen"
  fi
  # El frontend tiene su URL de la API en frontend/.env, que apunta al puerto
  # de siempre. Si el backend ha acabado en otro, se le pasa por el entorno:
  # Vite da prioridad a las variables VITE_* del proceso.
  export VITE_API_BASE_URL="http://localhost:$API_PORT"
  step "Arrancando backend en http://localhost:$API_PORT"
  (cd "$BACKEND_DIR" && exec "$(venv_python)" -m uvicorn app.main:app --reload \
      --host 127.0.0.1 --port "$API_PORT") &
  BACKEND_PID=$!
}

start_frontend() {
  local chosen
  if ! chosen="$(find_free_port "$FRONTEND_PORT")"; then
    die "no hay ningun puerto libre entre $FRONTEND_PORT y $(( FRONTEND_PORT + 19 ))."
  fi
  if [ "$chosen" != "$FRONTEND_PORT" ]; then
    warn "el puerto $FRONTEND_PORT esta ocupado: el frontend arranca en el $chosen."
    FRONTEND_PORT="$chosen"
  fi
  step "Arrancando frontend en http://localhost:$FRONTEND_PORT"
  # Con --strictPort Vite no cambia de puerto por su cuenta, que nos dejaria
  # anunciando una direccion equivocada; el puerto libre ya lo hemos elegido.
  (cd "$FRONTEND_DIR" && exec npm run dev -- --port "$FRONTEND_PORT" --strictPort) &
  FRONTEND_PID=$!
}

# --- Main ---------------------------------------------------------------------

main() {
  local mode="${1:-all}"

  case "$mode" in
    setup)
      setup_backend
      setup_frontend
      check_ffmpeg
      check_environment
      printf '\n%sEntorno listo.%s Lanza el proyecto con: ./scripts/start.sh\n' "$C_OK" "$C_OFF"
      ;;
    backend)
      setup_backend
      check_ffmpeg
      trap cleanup INT TERM EXIT
      start_backend
      wait
      ;;
    frontend)
      setup_frontend
      trap cleanup INT TERM EXIT
      start_frontend
      wait
      ;;
    all)
      setup_backend
      setup_frontend
      check_ffmpeg
      trap cleanup INT TERM EXIT
      start_backend
      start_frontend
      printf '\n%sTodo en marcha.%s Abre http://localhost:%s  (Ctrl+C para parar)\n\n' \
        "$C_OK" "$C_OFF" "$FRONTEND_PORT"
      wait
      ;;
    -h|--help|help)
      awk 'NR>2 && /^#/ { sub(/^# ?/, ""); print; next } NR>2 { exit }' "${BASH_SOURCE[0]}"
      ;;
    *)
      die "modo desconocido: '$mode'. Usa: setup | backend | frontend | (vacio para todo)"
      ;;
  esac
}

main "$@"
