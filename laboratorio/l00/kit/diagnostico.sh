#!/bin/sh
# Diagnóstico del equipo para el curso (laboratorio L0). Una línea por comprobación:
#
#   OK|AVISO|FALLO <qué>: <detalle o qué hacer>
#
# Comprueba todo aunque algo falle y sale con 1 si hay algún FALLO (0 si no). Solo necesita sh:
# funciona aunque falten make o uv, que son precisamente dos de las cosas que comprueba.
#
# Uso: sh diagnostico.sh [--puertos 5433,5434,8050,8088,3000]
#
# DIAGNOSTICO_DIR (por omisión, el directorio actual) es donde vas a trabajar: se mira su disco
# libre y, en WSL2, si está bajo /mnt/. DIAGNOSTICO_RAIZ_PROC (por omisión, /proc) es de dónde se
# leen meminfo y version; las pruebas del kit lo cambian para simular otro equipo.

PUERTOS=5433,5434,8050,8088,3000
while [ $# -gt 0 ]; do
  case "$1" in
    --puertos)
      [ $# -ge 2 ] || { echo "Uso: sh diagnostico.sh --puertos 5433,5434,..." >&2; exit 2; }
      PUERTOS=$2; shift 2 ;;
    --puertos=*) PUERTOS=${1#--puertos=}; shift ;;
    -h|--help) sed -n '2,13p' "$0"; exit 0 ;;
    *) echo "Uso: sh diagnostico.sh [--puertos 5433,5434,...]" >&2; exit 2 ;;
  esac
done
PROC=${DIAGNOSTICO_RAIZ_PROC:-/proc}
DIR=${DIAGNOSTICO_DIR:-$(pwd)}
FALLOS=0

ok() { printf 'OK %s: %s\n' "$1" "$2"; }
aviso() { printf 'AVISO %s: %s\n' "$1" "$2"; }
fallo() { printf 'FALLO %s: %s\n' "$1" "$2"; FALLOS=$((FALLOS + 1)); }
hay() { command -v "$1" >/dev/null 2>&1; }

# Ejecuta una orden con un límite de tiempo si hay `timeout` (un daemon colgado no para el resto);
# en macOS, `gtimeout` si están las coreutils de GNU (brew install coreutils).
con_limite() {
  if hay timeout; then timeout 20 "$@"
  elif hay gtimeout; then gtimeout 20 "$@"
  else "$@"; fi
}
# En WSL2 (el núcleo de Linux de Microsoft), lo que hay que hacer a veces se hace en Windows.
en_wsl() { grep -qi microsoft "$PROC/version" 2>/dev/null; }

# --- Docker y Docker Compose v2 ---
if ! hay docker; then
  fallo docker "no está instalado o no está en el PATH; instala Docker Desktop (en Windows, con la integración WSL2 activada para tu distribución en Settings > Resources > WSL integration) o Docker Engine"
  fallo "docker compose" "necesita docker (ver la línea anterior)"
else
  if v=$(con_limite docker info --format '{{.ServerVersion}}' 2>/dev/null) && [ -n "$v" ]; then
    ok docker "el daemon responde (versión $v)"
  else
    fallo docker "el daemon no responde; arranca Docker Desktop (o, con Docker Engine en Linux, sudo systemctl start docker) y comprueba que tu usuario puede usarlo: docker info"
  fi
  if c=$(con_limite docker compose version --short 2>/dev/null) && [ -n "$c" ]; then
    c=${c#v}
    case "$c" in
      [2-9].*|[1-9][0-9]*.*) ok "docker compose" "v$c" ;;
      *) fallo "docker compose" "versión $c; hace falta la v2 o posterior (docker compose, sin guion)" ;;
    esac
  elif hay docker-compose; then
    fallo "docker compose" "solo está docker-compose (la v1, con guion), que no sirve; actualiza Docker Desktop o instala el plugin docker-compose-plugin"
  else
    fallo "docker compose" "no está el plugin compose; actualiza Docker Desktop o instala docker-compose-plugin"
  fi
fi

# --- Herramientas ---
if hay make; then
  ok make "$(make --version 2>/dev/null | head -n 1)"
else
  fallo make "no está; en Ubuntu (también en WSL2): sudo apt install make"
fi
if hay git; then
  ok git "$(git --version 2>/dev/null | head -n 1)"
else
  fallo git "no está; en Ubuntu (también en WSL2): sudo apt install git"
fi
if hay uv; then
  ok uv "$(uv --version 2>/dev/null | head -n 1)"
else
  fallo uv "no está; instálalo con: curl -LsSf https://astral.sh/uv/install.sh | sh (y cierra y vuelve a abrir la terminal, o la pestaña de Ubuntu, para que la encuentre)"
fi
if hay openssl; then
  ok openssl "$(openssl version 2>/dev/null | head -n 1)"
else
  aviso openssl "no está; los kits generan las contraseñas con Python en su lugar (o: sudo apt install openssl)"
fi

# --- Memoria (MemTotal en KiB; en macOS, sin /proc, hw.memsize en bytes) ---
kib=$(awk '/^MemTotal:/ { print $2; exit }' "$PROC/meminfo" 2>/dev/null)
if [ -z "$kib" ] && hay sysctl; then
  bytes=$(sysctl -n hw.memsize 2>/dev/null)
  case "$bytes" in ''|*[!0-9]*) ;; *) kib=$((bytes / 1024)) ;; esac
fi
como_subir=""
if en_wsl; then
  como_subir=" (en WSL2, Linux ve por omisión la mitad de la memoria de Windows: crea en Windows, con el Bloc de notas, el fichero %UserProfile%\\.wslconfig con dos líneas, [wsl2] y memory=8GB, y después ejecuta wsl --shutdown en PowerShell, que cierra WSL y Docker Desktop)"
fi
case "$kib" in
  ''|*[!0-9]*)
    aviso memoria "no se pudo medir ($PROC/meminfo ni sysctl hw.memsize); el perfil lite pide 8 GB y el full, 16 GB" ;;
  *)
    gb=$(( (kib + 512 * 1024) / 1024 / 1024 ))
    if [ "$kib" -lt $((8 * 1024 * 1024 - 256 * 1024)) ]; then
      aviso memoria "$gb GB; el perfil lite pide 8 GB y el full, 16 GB$como_subir"
    elif [ "$kib" -lt $((16 * 1024 * 1024 - 512 * 1024)) ]; then
      ok memoria "$gb GB; basta para el perfil lite, el full pide 16 GB"
    else
      ok memoria "$gb GB; basta también para el perfil full (16 GB)"
    fi ;;
esac

# --- Disco libre donde vas a trabajar (df -P: la cuarta columna, en KiB) ---
libre=$(df -Pk "$DIR" 2>/dev/null | awk 'NR == 2 { print $4 }')
case "$libre" in
  ''|*[!0-9]*)
    aviso disco "no se pudo medir el espacio libre en $DIR" ;;
  *)
    gb=$((libre / 1024 / 1024))
    if [ "$libre" -lt $((5 * 1024 * 1024)) ]; then
      fallo disco "$gb GB libres en $DIR; hacen falta al menos 5 GB (mejor 15): libera espacio o trabaja en otro disco"
    elif [ "$libre" -lt $((15 * 1024 * 1024)) ]; then
      aviso disco "$gb GB libres en $DIR; bastan para empezar, pero el curso completo pide unos 15 GB"
    else
      ok disco "$gb GB libres en $DIR"
    fi ;;
esac

# --- WSL2: la carpeta de trabajo, en el disco de Linux ---
if en_wsl; then
  case "$DIR" in
    /mnt/*) aviso ruta "$DIR está en el disco de Windows (/mnt/…): ahí todo va más lento y chmod no tiene efecto; trabaja en tu carpeta de Linux, p. ej. ~/bi (cd ~ && mkdir -p bi)" ;;
    *) ok ruta "$DIR está en el disco de Linux de WSL2" ;;
  esac
else
  ok ruta "$DIR"
fi

# --- Puertos que usa la plataforma ---
# Falla (y los puertos quedan «sin comprobar», nunca «libres») si ninguna orden funciona: en
# macOS, por ejemplo, netstat no admite -l.
escuchando() {
  if hay ss && salida=$(ss -ltnH 2>/dev/null); then
    printf '%s\n' "$salida"
  elif hay ss && salida=$(ss -ltn 2>/dev/null); then
    printf '%s\n' "$salida" | awk 'NR > 1'
  elif hay netstat && salida=$(netstat -ltn 2>/dev/null); then
    printf '%s\n' "$salida" | awk 'NR > 2'
  elif hay lsof && salida=$(lsof -nP -iTCP -sTCP:LISTEN 2>/dev/null); then
    # macOS: la dirección (127.0.0.1:5433, *:5433) es la novena columna; aquí, la cuarta.
    printf '%s\n' "$salida" | awk 'NR > 1 { print "- - - " $9 }'
  else
    return 1
  fi
}
# Quién usa un puerto, si se puede saber sin privilegios: el contenedor de Docker que lo publica
# (docker ps) o el programa que escucha (ss -p solo ve los de tu usuario). Vacío si no se sabe.
contenedor_en() {
  hay docker || return 0
  con_limite docker ps --format '{{.Names}} {{.Ports}}' 2>/dev/null \
    | awk -v p="$1" '{ for (i = 2; i <= NF; i++) if (index($i, ":" p "->")) { print $1; exit } }'
}
programa_en() {
  hay ss || return 0
  ss -ltnpH 2>/dev/null | awk -v p="$1" '{ n = split($4, a, ":"); if (a[n] == p && match($0, /users:\(\("[^"]+"/)) { print substr($0, RSTART + 9, RLENGTH - 10); exit } }'
}
if lista=$(escuchando); then
  for p in $(printf '%s\n' "$PUERTOS" | tr ',' ' '); do
    case "$p" in ''|*[!0-9]*) aviso "puerto $p" "no es un número de puerto"; continue ;; esac
    if printf '%s\n' "$lista" | awk -v p="$p" '{ n = split($4, a, ":"); if (a[n] == p) hallado = 1 } END { exit !hallado }'; then
      c=$(contenedor_en "$p")
      prog=$(programa_en "$p")
      if [ -n "$c" ]; then
        aviso "puerto $p" "lo usa el contenedor $c: si es tu plataforma o tu kit, está bien; si no, páralo (docker stop $c)"
      elif [ "$prog" = docker-proxy ] || [ "$prog" = com.docker.backend ]; then
        aviso "puerto $p" "lo usa un contenedor de Docker (míralo con docker ps): si es tu plataforma o tu kit, está bien"
      elif [ -n "$prog" ]; then
        fallo "puerto $p" "ocupado por el programa $prog; páralo o cambia el puerto en la configuración de la plataforma"
      else
        fallo "puerto $p" "ocupado por otro programa (¿otro PostgreSQL?; sudo ss -ltnp dice cuál); páralo o cambia el puerto en la configuración de la plataforma"
      fi
    elif en_wsl; then
      ok "puerto $p" "libre en Linux (desde WSL2 no se ven los programas de Windows: compruébalo en PowerShell con netstat -ano | findstr :$p)"
    else
      ok "puerto $p" "libre"
    fi
  done
else
  aviso puertos "no se pudo comprobar si $PUERTOS están libres (faltan ss, netstat y lsof, o no responden como en Linux); en macOS: lsof -nP -iTCP -sTCP:LISTEN"
fi

[ "$FALLOS" -eq 0 ]
