#!/bin/sh
# dbt con la sal de los seudónimos en la conexión, solo para el proceso de dbt (como `make dbt`
# en el kit del L4). Dagster lo lanza en lugar de dbt (DbtCliResource,
# dbt_executable): la sal sale del .env del kit del L4 (L4_KIT, por omisión ../l04-kit) y va en
# PGOPTIONS, que libpq lee al conectar, y en DBT_ENV_SECRET_SAL, que dbt borra de sus registros.
# Nunca se escribe en el SQL, en definiciones.py ni en el entorno de Dagster.
set -eu
# dagster-dbt pregunta «dbt --version» en cada corrida, y dbt tarda segundos en contestar porque
# consulta en internet la última versión: se contesta con la instalada, sin red.
if [ "$*" = "--version" ]; then
  exec python -c 'from importlib.metadata import version; print("Core:\n  - installed:", version("dbt-core"))'
fi
aqui=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
l4=${L4_KIT:-../l04-kit}
case $l4 in
  "~") l4=$HOME ;;
  "~/"*) l4=$HOME/${l4#"~/"} ;;
esac
case $l4 in
  /*) ;;
  *) l4=$aqui/$l4 ;;
esac
sal=$(sed -n 's/^PROYECTO_SAL=//p' "$l4/.env" 2>/dev/null | tail -n 1 | tr -d '\r')
case " $* " in
  *" build "* | *" run "* | *" snapshot "* | *" retry "*)
    if [ -z "$sal" ]; then
      echo "dbt_con_sal.sh: no encuentro PROYECTO_SAL en $l4/.env: ejecuta make sal en el kit del L4 (o fija L4_KIT=ruta/al/l04-kit)" >&2
      exit 2
    fi
    ;;
esac
if [ -n "$sal" ]; then
  PGOPTIONS="-c proyecto.sal=$sal"
  DBT_ENV_SECRET_SAL=$sal
  export PGOPTIONS DBT_ENV_SECRET_SAL
fi
exec dbt "$@"
