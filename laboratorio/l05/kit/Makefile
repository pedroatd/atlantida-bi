# Órdenes del kit del laboratorio L5 (orquestación de tu proyecto con Dagster). `make` sin nada
# las lista. Orquesta lo de dos kits vecinos, que lee por ruta (cámbialas en la orden si tus
# carpetas están en otro sitio): el del L3 (L3_KIT, su contrato.yml, su .env con la conexión y
# make cargar) y el del L4 (L4_KIT, el proyecto dbt y su .env con la sal).
L3_KIT ?= ../l03-kit
L4_KIT ?= ../l04-kit
# La interfaz de Dagster (make dagster): 3001, porque el 3000 es el de la plataforma del curso.
PUERTO ?= 3001
# Siempre las versiones exactas de uv.lock. Sin «?=» y con un nombre propio del kit, para que
# una variable PYTHON o DBT de tu entorno (la fijan conda, node-gyp…) no se salte uv.
KIT_PY = uv run --locked python
KIT_DBT = uv run --locked dbt
KIT_DAGSTER = uv run --locked dagster

# Una ruta que empieza por ~ y que el shell no ha expandido (zsh, el de macOS, no lo hace tras
# «=»): se cambia por tu carpeta personal, como haría bash. Mejor aún, escribe $HOME/….
casa = $(patsubst ~/%,$(HOME)/%,$(patsubst ~,$(HOME),$(1)))
# Absolutas: dbt se ejecuta desde la carpeta del L4 y Dagster desde esta.
override L3_KIT := $(abspath $(call casa,$(L3_KIT)))
override L4_KIT := $(abspath $(call casa,$(L4_KIT)))
# La conexión a tu base (PROYECTO_*) es la del kit del L3. La sal del L4 no se lee aquí: solo
# dbt_con_sal.sh la pone, en el proceso de dbt.
-include $(L3_KIT)/.env
export
export DAGSTER_HOME := $(CURDIR)/.dagster
export DBT_LOG_PATH := $(CURDIR)/logs
export DO_NOT_TRACK := 1

.DEFAULT_GOAL := help

help: ## Lista las órdenes del kit
	@grep -E '^[a-z-]+:.*## ' Makefile | awk -F':.*## ' '{printf "  make %-12s %s\n", $$1, $$2}'

hay-kits:
	@if [ ! -f "$(L3_KIT)/.env" ] || [ ! -f "$(L3_KIT)/contrato.yml" ]; then \
	  echo "FALLO no encuentro $(L3_KIT)/.env y contrato.yml, los del kit del L3 (tu base y tu contrato). Descomprime este kit junto a l03-kit o di dónde está: make $(or $(firstword $(MAKECMDGOALS)),comprobar) L3_KIT=\$$HOME/ruta/al/l03-kit" >&2; \
	  exit 2; \
	fi
	@if [ ! -f "$(L4_KIT)/dbt_project.yml" ]; then \
	  echo "FALLO no encuentro $(L4_KIT)/dbt_project.yml, el del kit del L4 (tu modelo dbt). Descomprime este kit junto a l04-kit o di dónde está: make $(or $(firstword $(MAKECMDGOALS)),comprobar) L4_KIT=\$$HOME/ruta/al/l04-kit" >&2; \
	  exit 2; \
	fi
	@if [ ! -f "$(L4_KIT)/models/staging/_fuentes.yml" ]; then \
	  echo "AVISO aún no hay $(L4_KIT)/models/staging/_fuentes.yml: ejecuta make fuentes en el kit del L4." >&2; \
	fi

# La frescura (FreshnessPolicy): la documentación de Dagster pide freshness.enabled para ver su
# estado; en 1.13.25 ya está activa por omisión, y aquí queda explícito por si eso cambia. Se
# añade si falta, también a un .dagster/ anterior.
dagster-home:
	@mkdir -p .dagster target
	@[ -f .dagster/dagster.yaml ] || printf 'telemetry:\n  enabled: false\n' > .dagster/dagster.yaml
	@grep -q '^freshness:' .dagster/dagster.yaml || printf 'freshness:\n  enabled: true\n' >> .dagster/dagster.yaml

# En una máquina cargada, dbt parse puede dejar modelos sin sus dependencias (el linaje de Dagster
# saldría cortado): el manifest se valida y, si sale incompleto, se repite una vez sin partial parse.
manifest: hay-kits dagster-home ## Lee tu modelo del L4 (dbt parse) y deja su manifest en target/
	$(KIT_DBT) parse --project-dir "$(L4_KIT)" --profiles-dir "$(L4_KIT)" --target-path "$(CURDIR)/target" --quiet
	@if ! falta="$$($(KIT_PY) comprobar_orquestacion.py --manifest-completo)"; then \
	  echo "AVISO manifest: $$falta; repito dbt parse" >&2; \
	  $(KIT_DBT) parse --project-dir "$(L4_KIT)" --profiles-dir "$(L4_KIT)" --target-path "$(CURDIR)/target" --quiet --no-partial-parse || exit 2; \
	  if ! falta="$$($(KIT_PY) comprobar_orquestacion.py --manifest-completo)"; then \
	    echo "FALLO manifest: $$falta dos veces: repite make manifest (si se repite, cierra programas: es una máquina cargada)" >&2; \
	    exit 2; \
	  fi; \
	fi
	@echo "Manifest del L4 en target/manifest.json."

dagster: manifest ## Abre la interfaz de Dagster en http://127.0.0.1:3001 (PUERTO=…); se sale con Ctrl+C
	$(KIT_DAGSTER) dev -f definiciones.py -h 127.0.0.1 -p $(PUERTO)

materializar: manifest ## Ejecuta el job de orquestacion.yml una vez, sin la interfaz
	$(KIT_PY) comprobar_orquestacion.py --materializar

comprobar: manifest ## Comprueba definiciones.py frente a orquestacion.yml y ejecuta el job dos veces
	$(KIT_PY) comprobar_orquestacion.py

.PHONY: help hay-kits dagster-home manifest dagster materializar comprobar
