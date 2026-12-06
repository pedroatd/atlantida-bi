#!/usr/bin/env bash
# $dc y $WS son varias palabras a propósito.
# shellcheck disable=SC2086
# Activa o detiene la automatización de Dagster (la usan make orquestar-activar y orquestar-parar).
#   automatizacion.sh activar sensor           el sensor reloj_simulado (simulador vivo)
#   automatizacion.sh activar planificaciones  las planificaciones (reloj real)
#   automatizacion.sh activar alertas          el sensor alertas_kpi (cierre del ciclo)
#   automatizacion.sh parar                    detiene los sensores y todas las planificaciones
#   automatizacion.sh parar alertas            detiene solo el sensor alertas_kpi
# O el sensor o las planificaciones de las cargas, nunca los dos: activar uno detiene el otro. La
# vigilancia horaria de las cargas (plan_vigilancia_horaria) y el sensor relanzar_cubiertos (lanza
# lo que se saltó porque lo cubría una corrida que después falló) se activan con cualquiera de los
# dos.
# El sensor de alertas es independiente de ambos: activarlo no detiene nada y activar el reloj o
# las planificaciones no lo detiene (simula salvo ACCION_ESCRIBIR_EN_PMS=1 en .env).
# Las órdenes usan el workspace: es la ubicación «atlantida» que leen la web y el daemon (con
# «-m módulo» dirían «Started» en otra ubicación y no se lanzaría nada). Al final se comprueba en
# esa ubicación que el estado quedó como se pidió.
set -euo pipefail
cd "$(dirname "$0")/.."
compose="${COMPOSE:-docker compose}"
WS="-w /opt/dagster/home/workspace.yaml"
VIGILANCIA=plan_vigilancia_horaria
SENSOR=reloj_simulado
RELANZA=relanzar_cubiertos
ALERTAS=alertas_kpi
USO="make orquestar-activar [QUE=sensor|planificaciones] | make orquestar-parar"
USO="make orquestar-activar [QUE=sensor|planificaciones|alertas] | make orquestar-parar [QUE=alertas]"

dc="$compose exec -T dagster-codigo"
nombres() { $dc dagster "$1" list $WS --name ${2:-} 2>/dev/null | tr -d '\r'; }
# ",alertas_kpi" si el sensor de alertas está activo (sigue estándolo tras activar otra cosa).
con_alertas() { if nombres sensor --running | grep -qx "$ALERTAS"; then echo ",$ALERTAS"; fi; }
comprobar() {
  echo "Estado en Dagster (Automation):"
  $dc atlantida-orq automatizacion --activos "$1"
}

# Las ramas de las alertas se repiten a propósito (ver la rama sin la capa de acción).
# shellcheck disable=SC2221,SC2222
case "${1:-} ${2:-}" in
  "activar sensor")
    for p in $(nombres schedule --running); do
      [ "$p" = "$VIGILANCIA" ] || $dc dagster schedule stop "$p" $WS
    done
    $dc dagster sensor start "$SENSOR" $WS
    $dc dagster sensor start "$RELANZA" $WS
    $dc dagster schedule start "$VIGILANCIA" $WS
    comprobar "$SENSOR,$RELANZA,$VIGILANCIA$(con_alertas)"
    ;;
  "activar planificaciones")
    for s in $(nombres sensor --running); do
      [ "$s" = "$ALERTAS" ] || [ "$s" = "$RELANZA" ] || $dc dagster sensor stop "$s" $WS
    done
    $dc dagster schedule start --start-all $WS
    $dc dagster sensor start "$RELANZA" $WS
    comprobar "$(nombres schedule | paste -sd, -),$RELANZA$(con_alertas)"
    ;;
  "activar alertas")
    $dc dagster sensor start alertas_kpi $WS
    comprobar "$ALERTAS,$(nombres sensor --running | paste -sd, -),$(nombres schedule --running | paste -sd, -)"
    ;;
  "parar alertas")
    # Solo el sensor de alertas: el reloj simulado y las planificaciones siguen como estaban.
    if nombres sensor --running | grep -qx "$ALERTAS"; then
      $dc dagster sensor stop "$ALERTAS" $WS
    fi
    sensores=$(nombres sensor --running | { grep -vx "$ALERTAS" || true; } | paste -sd, -)
    comprobar "$sensores,$(nombres schedule --running | paste -sd, -)"
    ;;
  # Sin la capa de acción (el sensor alertas_kpi no existe) se dice antes de tocar Dagster. Con
  # ella, las dos ramas de arriba ganan a esta, a propósito (SC2221/SC2222, arriba).
  "activar alertas"|"parar alertas")
    echo "«make orquestar-activar QUE=alertas» (y «orquestar-parar QUE=alertas») llega con el laboratorio L11." >&2
    exit 2
    ;;
  "parar "*)
    # Un tick de planificación puede cruzarse con la parada y dejar algo activo: se repite la
    # parada y la comprobación unas veces antes de dar el error.
    for intento in 1 2 3 4 5; do
      for s in $(nombres sensor --running); do $dc dagster sensor stop "$s" $WS; done
      for p in $(nombres schedule --running); do $dc dagster schedule stop "$p" $WS; done
      if comprobar ""; then break; fi
      [ "$intento" -lt 5 ] || { echo "ERROR: algo sigue activo tras $intento intentos." >&2; exit 1; }
      sleep 3
    done
    ;;
  *)
    echo "Uso: $USO" >&2
    exit 2
    ;;
esac
