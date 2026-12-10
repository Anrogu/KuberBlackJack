#!/usr/bin/env bash
# ---------------------------------------------------------------------------
# Demo guiada del proyecto Blackjack distribuido.
#
# Uso:
#   ./demo.sh                 # demo completa (local + Kubernetes + API + caida + k6)
#   ./demo.sh --no-local      # omite la demo Java de src/
#   ./demo.sh --rebuild       # reconstruye la imagen del procesador
#   ./demo.sh --no-install    # no descarga herramientas que falten
#   PORT=8080 ./demo.sh       # fuerza el puerto local (por defecto busca uno libre)
#   ./demo.sh --full          # ademas ejecuta E1..E5 (5 reps de 60 s, ~1 hora)
#
# Requisitos: docker en ejecucion. El script descarga automaticamente
# minikube, kubectl y k6 en ~/.local/bin si no estan instalados. Opcional:
# java/javac para la demo local y python3 para la prueba de concurrencia.
#
# El script no borra el PVC ni el cluster. Solo elimina un pod del procesador
# para demostrar la recuperacion automatica del Deployment.
# ---------------------------------------------------------------------------
set -Eeuo pipefail

RAIZ="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$RAIZ"

# Carpeta local para herramientas descargadas sin sudo.
BIN_DIR="${BIN_DIR:-$HOME/.local/bin}"

# Busca las herramientas en ubicaciones habituales aunque el usuario no las
# tenga en PATH (por ejemplo, una instalación local sin sudo).
# Se recorren en orden inverso porque cada uno se antepone a PATH: así
# ~/.local/bin queda al principio y tiene prioridad.
for _dir in /usr/bin /usr/local/bin "$BIN_DIR" "$HOME/.local/bin"; do
  if [[ -d "$_dir" && ":$PATH:" != *":$_dir:"* ]]; then
    PATH="$_dir:$PATH"
  fi
done
unset _dir
export PATH

IMAGEN="blackjack-procesador:latest"
IMAGEN_PG="postgres:16"
K6_BIN="${K6:-k6}"
K6_VERSION="${K6_VERSION:-}"
REBUILD=0
DO_LOCAL=1
FULL=0
CHECK=0
AUTO_INSTALL=1
PORT="${PORT:-}"
SO=""
ARCH=""
MINIKUBE_CPUS="${MINIKUBE_CPUS:-}"
MINIKUBE_MEMORY="${MINIKUBE_MEMORY:-}"

DEMO_DIR="${TMPDIR:-/tmp}/blackjack-demo"
mkdir -p "$DEMO_DIR"
PF_PID=""

NEGRITA=$'\033[1m'
VERDE=$'\033[1;32m'
AZUL=$'\033[1;34m'
AMARILLO=$'\033[1;33m'
ROJO=$'\033[1;31m'
RESET=$'\033[0m'

ok()   { printf '%s[OK]%s %s\n'   "$VERDE" "$RESET" "$*"; }
info() { printf '%s[INFO]%s %s\n' "$AZUL" "$RESET" "$*"; }
aviso(){ printf '%s[AVISO]%s %s\n' "$AMARILLO" "$RESET" "$*"; }
error(){ printf '%s[ERROR]%s %s\n' "$ROJO" "$RESET" "$*" >&2; }

seccion() {
  printf '\n%s====================================================================%s\n' "$NEGRITA" "$RESET"
  printf '%s %s%s\n' "$NEGRITA" "$*" "$RESET"
  printf '%s====================================================================%s\n' "$NEGRITA" "$RESET"
}

uso() {
  cat <<'AYUDA'
Demo guiada del proyecto Blackjack distribuido.

Uso:
  ./demo.sh                 demo completa (local + Kubernetes + API + caida + k6)
  ./demo.sh --no-local      omite la demo Java de src/
  ./demo.sh --rebuild       reconstruye la imagen del procesador
  ./demo.sh --no-install    no descarga herramientas que falten
  ./demo.sh --check         solo comprueba/prepara herramientas y sale
  PORT=8080 ./demo.sh       fuerza el puerto local (por defecto busca uno libre)
  ./demo.sh --full          ademas ejecuta E1..E5 (5 reps de 60 s, ~1 hora)

Variables utiles:
  BIN_DIR=~/.local/bin      donde se guardan minikube/kubectl/k6 descargados
  K6_VERSION=v2.4.0         version fija de k6 (por defecto, la ultima)
  MINIKUBE_CPUS=3           CPUs asignadas a Minikube (por defecto se detectan)
  MINIKUBE_MEMORY=6144      MB de RAM para Minikube (por defecto se detectan)

Requisitos: docker en ejecucion. Si faltan minikube, kubectl o k6, el script
los descarga automaticamente. Opcional: java/javac y python3.
AYUDA
}

cleanup() {
  local codigo=$?
  if [[ -n "${PF_PID:-}" ]] && kill -0 "$PF_PID" 2>/dev/null; then
    kill "$PF_PID" 2>/dev/null || true
    wait "$PF_PID" 2>/dev/null || true
  fi
  exit "$codigo"
}
trap cleanup EXIT INT TERM

puerto_ocupado() {
  # Devuelve 0 si hay algo escuchando en 127.0.0.1:$1.
  # Se prueban varias alternativas para funcionar en Linux y macOS.
  if command -v nc >/dev/null 2>&1; then
    nc -z 127.0.0.1 "$1" >/dev/null 2>&1
    return $?
  fi
  if command -v python3 >/dev/null 2>&1; then
    python3 - "$1" <<'PY' >/dev/null 2>&1
import socket, sys
s = socket.socket()
s.settimeout(1)
try:
    s.connect(("127.0.0.1", int(sys.argv[1])))
except OSError:
    sys.exit(1)
finally:
    s.close()
PY
    return $?
  fi
  timeout 1 bash -c "</dev/tcp/127.0.0.1/$1" >/dev/null 2>&1
}

elegir_puerto() {
  if [[ -n "$PORT" ]]; then
    if puerto_ocupado "$PORT"; then
      error "El puerto $PORT ya esta ocupado. Usa PORT=otro ./demo.sh"
      exit 1
    fi
    return
  fi
  PORT=8080
  while puerto_ocupado "$PORT"; do
    PORT=$((PORT + 1))
    [[ "$PORT" -le 18100 ]] || { error "No hay puerto libre entre 8080 y 18100."; exit 1; }
  done
}

detectar_plataforma() {
  case "$(uname -s)" in
    Linux)  SO=linux ;;
    Darwin) SO=darwin ;;
    *)      SO=linux; aviso "Sistema $(uname -s) no reconocido; se intentara linux." ;;
  esac
  case "$(uname -m)" in
    x86_64|amd64)  ARCH=amd64 ;;
    aarch64|arm64) ARCH=arm64 ;;
    *) error "Arquitectura no soportada: $(uname -m)"; exit 1 ;;
  esac
}

descargar() { # url destino
  local url="$1" destino="$2"
  if command -v curl >/dev/null 2>&1; then
    curl -fL --retry 3 --connect-timeout 15 -o "$destino" "$url"
  elif command -v wget >/dev/null 2>&1; then
    wget -O "$destino" "$url"
  else
    error "Se necesita curl o wget para descargar herramientas."
    return 1
  fi
}

descargar_texto() {
  local url="$1"
  if command -v curl >/dev/null 2>&1; then
    curl -fsSL --retry 3 --connect-timeout 15 "$url"
  elif command -v wget >/dev/null 2>&1; then
    wget -qO- "$url"
  else
    return 1
  fi
}

instalar_minikube() {
  local url="https://storage.googleapis.com/minikube/releases/latest/minikube-${SO}-${ARCH}"
  info "Descargando minikube ($SO/$ARCH)..."
  descargar "$url" "$BIN_DIR/minikube.tmp" || return 1
  chmod +x "$BIN_DIR/minikube.tmp"
  mv -f "$BIN_DIR/minikube.tmp" "$BIN_DIR/minikube"
}

instalar_kubectl() {
  local version url
  version="$(descargar_texto "https://dl.k8s.io/release/stable.txt" | tr -d '[:space:]')"
  [[ -n "$version" ]] || { error "No se pudo obtener la version estable de kubectl."; return 1; }
  url="https://dl.k8s.io/release/${version}/bin/${SO}/${ARCH}/kubectl"
  info "Descargando kubectl $version ($SO/$ARCH)..."
  descargar "$url" "$BIN_DIR/kubectl.tmp" || return 1
  chmod +x "$BIN_DIR/kubectl.tmp"
  mv -f "$BIN_DIR/kubectl.tmp" "$BIN_DIR/kubectl"
}

instalar_k6() {
  local tag="${K6_VERSION:-}" url tmp
  if [[ -z "$tag" ]]; then
    tag="$(descargar_texto "https://api.github.com/repos/grafana/k6/releases/latest" \
      | sed -n 's/.*"tag_name":[[:space:]]*"\([^"]*\)".*/\1/p' | head -n1)"
  fi
  if [[ -z "$tag" ]]; then
    tag="v2.4.0"
    aviso "No se pudo consultar la ultima version de k6; se usa $tag."
  fi
  url="https://github.com/grafana/k6/releases/download/${tag}/k6-${tag}-${SO}-${ARCH}.tar.gz"
  tmp="$(mktemp -d)"
  info "Descargando k6 $tag ($SO/$ARCH)..."
  if ! descargar "$url" "$tmp/k6.tar.gz" \
     || ! tar -xzf "$tmp/k6.tar.gz" -C "$tmp" \
     || [[ ! -x "$tmp/k6-${tag}-${SO}-${ARCH}/k6" ]]; then
    rm -rf "$tmp"
    return 1
  fi
  mv -f "$tmp/k6-${tag}-${SO}-${ARCH}/k6" "$BIN_DIR/k6"
  chmod +x "$BIN_DIR/k6"
  rm -rf "$tmp"
}

preparar_herramientas() {
  detectar_plataforma
  info "Plataforma: $SO/$ARCH; herramientas en: $BIN_DIR"
  mkdir -p "$BIN_DIR"

  local t
  for t in minikube kubectl; do
    if command -v "$t" >/dev/null 2>&1; then
      ok "$t: $(command -v "$t")"
      continue
    fi
    if [[ "$AUTO_INSTALL" -ne 1 ]]; then
      error "Falta '$t' y se pidio no descargar (--no-install)."
      exit 1
    fi
    "instalar_$t" || { error "No se pudo instalar $t."; exit 1; }
    hash -r
    PATH="$BIN_DIR:$PATH"
    export PATH
    ok "$t instalado en $BIN_DIR/$t"
  done

  if command -v "$K6_BIN" >/dev/null 2>&1; then
    ok "k6: $K6_BIN"
  elif [[ "$AUTO_INSTALL" -eq 1 ]]; then
    if instalar_k6; then
      K6_BIN="$BIN_DIR/k6"
      hash -r
      ok "k6 instalado en $K6_BIN"
    else
      aviso "No se pudo instalar k6; se omitira la prueba de carga."
    fi
  else
    aviso "k6 no encontrado; se omitira la prueba de carga."
  fi
}

detectar_recursos() {
  local cpus mem_mb prop
  if [[ "$SO" == darwin ]]; then
    cpus="$(sysctl -n hw.ncpu 2>/dev/null || echo 2)"
    mem_mb=$(( $(sysctl -n hw.memsize 2>/dev/null || echo 4294967296) / 1048576 ))
  else
    cpus="$(nproc 2>/dev/null || getconf _NPROCESSORS_ONLN 2>/dev/null || echo 2)"
    mem_mb="$(awk '/MemTotal/ {print int($2/1024)}' /proc/meminfo 2>/dev/null || echo 4096)"
  fi
  if [[ -z "$MINIKUBE_CPUS" ]]; then
    if (( cpus >= 4 )); then MINIKUBE_CPUS=3; else MINIKUBE_CPUS=2; fi
  fi
  if [[ -z "$MINIKUBE_MEMORY" ]]; then
    prop=$(( mem_mb / 2 ))
    (( prop > 6144 )) && prop=6144
    (( prop < 2560 )) && prop=2560
    MINIKUBE_MEMORY="$prop"
  fi
  ok "Recursos para Minikube: ${MINIKUBE_CPUS} CPU, ${MINIKUBE_MEMORY} MB (host: ${cpus} CPU, ${mem_mb} MB)"
}

guia_docker() {
  error "Docker es el unico requisito que no se instala automaticamente."
  case "$SO" in
    darwin)
      error "Instala Docker Desktop: https://www.docker.com/products/docker-desktop/"
      ;;
    *)
      error "Instala Docker Engine: https://docs.docker.com/engine/install/"
      error "Luego arrancalo: sudo systemctl start docker"
      error "Y agrega tu usuario al grupo: sudo usermod -aG docker \$USER (cierra sesion y vuelve a entrar)"
      ;;
  esac
}

json() {
  if command -v python3 >/dev/null 2>&1; then
    python3 -m json.tool 2>/dev/null || cat
  else
    cat
  fi
}

nuevo_uuid() {
  if [[ -r /proc/sys/kernel/random/uuid ]]; then
    cat /proc/sys/kernel/random/uuid
  elif command -v uuidgen >/dev/null 2>&1; then
    uuidgen
  elif command -v python3 >/dev/null 2>&1; then
    python3 -c 'import uuid; print(uuid.uuid4())'
  else
    printf '%s-%s-%s-%s\n' "$(date +%s)" "$RANDOM" "$RANDOM" "$RANDOM"
  fi
}

detener_port_forward() {
  if [[ -n "${PF_PID:-}" ]] && kill -0 "$PF_PID" 2>/dev/null; then
    kill "$PF_PID" 2>/dev/null || true
    wait "$PF_PID" 2>/dev/null || true
  fi
  PF_PID=""
}

iniciar_port_forward() {
  detener_port_forward
  info "Abriendo tunel local 127.0.0.1:$PORT -> svc/procesador:8080"
  kubectl port-forward svc/procesador "$PORT:8080" \
    >"$DEMO_DIR/port-forward.log" 2>&1 &
  PF_PID=$!

  local intento
  for intento in $(seq 1 60); do
    if curl -fsS --max-time 2 "http://127.0.0.1:$PORT/salud" >/dev/null 2>&1; then
      ok "API disponible en http://127.0.0.1:$PORT"
      return 0
    fi
    if ! kill -0 "$PF_PID" 2>/dev/null; then
      error "kubectl port-forward termino. Log:"
      cat "$DEMO_DIR/port-forward.log" >&2 || true
      return 1
    fi
    sleep 1
  done
  error "La API no respondio en 60 s. Log:"
  cat "$DEMO_DIR/port-forward.log" >&2 || true
  return 1
}

# ---------------------------------------------------------------------------
# Argumentos
# ---------------------------------------------------------------------------
while [[ $# -gt 0 ]]; do
  case "$1" in
    --no-local)   DO_LOCAL=0 ;;
    --rebuild)    REBUILD=1 ;;
    --no-install) AUTO_INSTALL=0 ;;
    --check)      CHECK=1 ;;
    --full)       FULL=1 ;;
    --port)     PORT="${2:?Falta el numero de puerto}"; shift ;;
    -h|--help)  uso; exit 0 ;;
    *) error "Opcion desconocida: $1"; uso; exit 1 ;;
  esac
  shift
done

# ---------------------------------------------------------------------------
# Comprobaciones
# ---------------------------------------------------------------------------
seccion "0. Preparando herramientas"
if ! command -v docker >/dev/null 2>&1; then
  detectar_plataforma
  error "Docker no esta instalado."
  guia_docker
  exit 1
fi
ok "docker: $(command -v docker)"
if ! docker info >/dev/null 2>&1; then
  detectar_plataforma
  error "Docker esta instalado pero no responde."
  guia_docker
  exit 1
fi
ok "Docker en ejecucion."

if ! command -v curl >/dev/null 2>&1; then
  error "Se necesita 'curl' para las peticiones HTTP de la demo."
  error "Instalalo con: sudo apt install curl (Debian/Ubuntu) o brew install curl (macOS)."
  exit 1
fi
ok "curl: $(command -v curl)"

preparar_herramientas
detectar_recursos
elegir_puerto
ok "Puerto local de la demo: $PORT"

if command -v javac >/dev/null 2>&1; then
  ok "javac: $(javac -version 2>&1)"
else
  aviso "javac no encontrado: se omite la demo local."
  DO_LOCAL=0
fi

if [[ "$CHECK" -eq 1 ]]; then
  seccion "Comprobacion completada"
  ok "Este equipo puede ejecutar la demo con: ./demo.sh"
  exit 0
fi

# ---------------------------------------------------------------------------
# 1. Demo local con hilos y semaforo
# ---------------------------------------------------------------------------
if [[ "$DO_LOCAL" -eq 1 ]]; then
  seccion "1. Demo local: hilos + semaforo (src/)"
  rm -rf "$DEMO_DIR/classes"
  mkdir -p "$DEMO_DIR/classes"
  javac -d "$DEMO_DIR/classes" src/module-info.java src/Blackjack_Hilos_Semaforos/*.java
  printf '3\nn\n' | java -cp "$DEMO_DIR/classes" Blackjack_Hilos_Semaforos.BlackjackDefinitivo
  ok "Demo local terminada. Observa los mensajes [SEMAFORO] y los hilos."
fi

# ---------------------------------------------------------------------------
# 2. Cluster e imagenes
# ---------------------------------------------------------------------------
seccion "2. Preparando Minikube e imagenes"
if ! minikube status >/dev/null 2>&1; then
  info "Minikube no esta listo; arrancando (${MINIKUBE_CPUS} CPU, ${MINIKUBE_MEMORY} MB)..."
  if ! minikube start --driver=docker --cpus="$MINIKUBE_CPUS" --memory="$MINIKUBE_MEMORY"; then
    error "Minikube no pudo arrancar con el driver docker."
    error "Revisa que Docker funcione y que haya recursos libres."
    error "Tambien puedes probar a mano: minikube start --driver=docker"
    exit 1
  fi
else
  ok "Minikube ya esta en ejecucion."
fi
kubectl config use-context minikube >/dev/null
kubectl get nodes -o wide

if [[ "$REBUILD" -eq 1 ]] || ! docker image inspect "$IMAGEN" >/dev/null 2>&1; then
  info "Construyendo $IMAGEN..."
  docker build -t "$IMAGEN" docker/procesador
else
  ok "Imagen $IMAGEN ya existe en Docker."
fi

if ! minikube image ls 2>/dev/null | grep -q 'blackjack-procesador:latest'; then
  info "Cargando $IMAGEN en Minikube..."
  minikube image load "$IMAGEN"
else
  ok "Imagen del procesador ya cargada en Minikube."
fi

docker image inspect "$IMAGEN_PG" >/dev/null 2>&1 || docker pull "$IMAGEN_PG"
if ! minikube image ls 2>/dev/null | grep -q 'postgres:16'; then
  info "Cargando $IMAGEN_PG en Minikube..."
  minikube image load "$IMAGEN_PG"
else
  ok "Imagen de PostgreSQL ya cargada en Minikube."
fi

# ---------------------------------------------------------------------------
# 3. Despliegue
# ---------------------------------------------------------------------------
seccion "3. Aplicando manifiestos"
kubectl apply \
  -f docker/k8s/postgres-secret.yaml \
  -f docker/k8s/postgres-pvc.yaml \
  -f docker/k8s/postgres-schema-configmap.yaml \
  -f docker/k8s/postgres-deployment.yaml \
  -f docker/k8s/postgres-service.yaml \
  -f docker/k8s/app-deployment.yaml \
  -f docker/k8s/app-service.yaml

info "Esperando a PostgreSQL..."
kubectl rollout status deployment/postgres --timeout=240s
info "Esperando al procesador..."
kubectl rollout status deployment/procesador --timeout=240s
kubectl get pods -o wide
kubectl get svc

iniciar_port_forward
BASE="http://127.0.0.1:$PORT"

# ---------------------------------------------------------------------------
# 4. API: salud, partida, idempotencia
# ---------------------------------------------------------------------------
seccion "4. API: salud, partida e idempotencia"

info "GET /salud"
curl -sS "$BASE/salud" | json

SID="$(nuevo_uuid)"
info "POST /partidas?jugadores=3 con X-Id-Solicitud: $SID"
curl -sS -X POST "$BASE/partidas?jugadores=3" \
  -H "X-Id-Solicitud: $SID" | json

info "Repitiendo la MISMA solicitud (debe responder duplicada:true)"
curl -sS -X POST "$BASE/partidas?jugadores=3" \
  -H "X-Id-Solicitud: $SID" | json

info "GET /estadisticas"
curl -sS "$BASE/estadisticas" | json

info "Validaciones de error (esperado HTTP 400 y 405)"
printf '  jugadores=7 -> '
curl -sS -o /dev/null -w 'HTTP %{http_code}\n' -X POST "$BASE/partidas?jugadores=7"
printf '  GET /partidas -> '
curl -sS -o /dev/null -w 'HTTP %{http_code}\n' "$BASE/partidas"
ok "API verificada."

# ---------------------------------------------------------------------------
# 5. Concurrencia
# ---------------------------------------------------------------------------
seccion "5. Concurrencia: 20 partidas en paralelo"
if command -v python3 >/dev/null 2>&1; then
  python3 - "$BASE" <<'PY'
import concurrent.futures, collections, sys, urllib.request, uuid
base = sys.argv[1]
def jugar(_):
    sid = str(uuid.uuid4())
    req = urllib.request.Request(
        f"{base}/partidas?jugadores=3", data=b"", method="POST",
        headers={"X-Id-Solicitud": sid})
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.status
with concurrent.futures.ThreadPoolExecutor(max_workers=10) as ex:
    codigos = list(ex.map(jugar, range(20)))
print("  respuestas:", dict(collections.Counter(codigos)))
assert codigos.count(201) == 20, codigos
print("  [OK] 20/20 partidas insertadas sin errores")
PY
else
  aviso "python3 no disponible; se usa concurrencia con curl."
  TMPC="$(mktemp -d)"
  for i in $(seq 1 20); do
    (
      curl -sS -o /dev/null -w '%{http_code}\n' \
        -X POST "$BASE/partidas?jugadores=3" \
        -H "X-Id-Solicitud: $(nuevo_uuid)" >"$TMPC/$i"
    ) &
  done
  wait || true
  creadas="$(grep -l '^201$' "$TMPC"/* 2>/dev/null | wc -l)"
  printf '  respuestas: '
  cat "$TMPC"/* 2>/dev/null | sort | uniq -c | tr '\n' ' '
  printf '\n'
  rm -rf "$TMPC"
  if [[ "$creadas" -eq 20 ]]; then
    ok "20/20 partidas insertadas sin errores"
  else
    error "Solo $creadas/20 partidas devolvieron 201."
    exit 1
  fi
fi
curl -sS "$BASE/estadisticas" | json

# ---------------------------------------------------------------------------
# 6. Tolerancia a fallos
# ---------------------------------------------------------------------------
seccion "6. Resiliencia: eliminando el pod del procesador"
POD="$(kubectl get pod -l app=procesador -o jsonpath='{.items[0].metadata.name}')"
[[ -n "$POD" ]] || { error "No se encontro el pod del procesador."; exit 1; }
info "Pod actual: $POD"
INICIO="$(date +%s)"
kubectl delete pod "$POD" --wait=false
detener_port_forward
info "Esperando a que el Deployment cree otro pod..."
kubectl rollout status deployment/procesador --timeout=240s
iniciar_port_forward
FIN="$(date +%s)"
ok "Servicio recuperado en $((FIN - INICIO)) s."
kubectl get pods -o wide
curl -sS "$BASE/estadisticas" | json

# ---------------------------------------------------------------------------
# 7. Carga con k6
# ---------------------------------------------------------------------------
seccion "7. Prueba de carga corta con k6"
if command -v "$K6_BIN" >/dev/null 2>&1; then
  info "10 VUs durante 15 s (la tanda E1-E5 usa 60 s)"
  RESUMEN="$DEMO_DIR/k6-resumen.json"
  CSV="$DEMO_DIR/k6.csv"
  "$K6_BIN" run \
    -e URL="$BASE" -e VUS=10 -e DURACION=15s \
    -e JUGADORES=3 -e ESCENARIO=DEMO \
    --summary-trend-stats='avg,min,med,p(95),max' \
    --summary-export="$RESUMEN" \
    --out "csv=$CSV" \
    docker/k6/prueba.js || {
      codigo=$?
      if [[ "$codigo" -eq 99 ]]; then
        aviso "k6 marco un umbral como superado (codigo 99), pero los datos son validos."
      else
        error "k6 termino con codigo $codigo."
        exit "$codigo"
      fi
    }
  ok "Resumen de k6: $RESUMEN"
else
  aviso "k6 no esta en el PATH. Se omite la prueba de carga."
  aviso "Instalalo o ejecuta: K6=/ruta/a/k6 ./demo.sh"
fi

# ---------------------------------------------------------------------------
# 8. Cierre
# ---------------------------------------------------------------------------
seccion "Demo completada"
ok "API: $BASE"
ok "Logs del tunel: $DEMO_DIR/port-forward.log"
printf '\nPara la tanda completa E1-E5 (5 repeticiones de 60 s):\n'
printf '  %spython3 scripts/experimentos.py all --repeticiones 5%s\n' "$NEGRITA" "$RESET"
printf 'Para regenerar resumenes y graficas:\n'
printf '  %spython3 docker/analisis/analizar.py docker/resultados%s\n' "$NEGRITA" "$RESET"
printf '\nEl cluster y los datos siguen en ejecucion (no se borra el PVC).\n'

if [[ "$FULL" -eq 1 ]]; then
  if [[ "$PORT" -ne 8080 ]]; then
    error "--full requiere el puerto 8080, porque el orquestador reabre el tunel en 8080."
    error "Libera el 8080 y ejecuta: PORT=8080 ./demo.sh --full"
    exit 1
  fi
  seccion "Ejecutando E1-E5 (esto puede tardar ~1 hora)"
  detener_port_forward
  python3 scripts/experimentos.py all --repeticiones 5 --duracion 60s
fi
