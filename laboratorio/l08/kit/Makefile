# Órdenes del kit del laboratorio L8 (IA aplicada a tu proyecto: un detector de anomalías, un
# método de previsión y el conjunto de evaluación de tu texto a SQL). `make` sin nada las lista.
# Lee tres kits vecinos por ruta (cámbialas en la orden si tus carpetas están en otro sitio): el del
# L3 (L3_KIT: solo su .env, la conexión a tu base), el del L4 (L4_KIT: tu proyecto dbt, con la capa
# semántica del L7) y, si está, el del L7 (L7_KIT: solo para avisar si falta la capa semántica).
# Ninguna orden escribe en tu base ni fuera de esta carpeta: solo target/ (copias temporales del
# proyecto del L4 para dbt y MetricFlow, que se borran al terminar).
L3_KIT ?= ../l03-kit
L4_KIT ?= ../l04-kit
L7_KIT ?= ../l07-kit
# Siempre las versiones exactas de uv.lock. Sin «?=» y con un nombre propio del kit, para que una
# variable PYTHON de tu entorno (la fijan conda, node-gyp…) no se salte uv.
KIT_PY = uv run --locked python

# Una ruta que empieza por ~ y que el shell no ha expandido (zsh, el de macOS, no lo hace tras
# «=»): se cambia por tu carpeta personal, como haría bash. Mejor aún, escribe $HOME/….
casa = $(patsubst ~/%,$(HOME)/%,$(patsubst ~,$(HOME),$(1)))
override L3_KIT := $(abspath $(call casa,$(L3_KIT)))
override L4_KIT := $(abspath $(call casa,$(L4_KIT)))
override L7_KIT := $(abspath $(call casa,$(L7_KIT)))
# La conexión a tu base (PROYECTO_*) es la del kit del L3. La sal del L4 no se lee.
-include $(L3_KIT)/.env
export
export DO_NOT_TRACK := 1

.DEFAULT_GOAL := help

help: ## Lista las órdenes del kit
	@grep -E '^[a-z-]+:.*## ' Makefile | awk -F':.*## ' '{printf "  make %-10s %s\n", $$1, $$2}'

hay-kits:
	@if [ ! -f "$(L3_KIT)/.env" ]; then \
	  echo "FALLO no encuentro $(L3_KIT)/.env, el del kit del L3 (la conexión a tu base). Descomprime este kit junto a l03-kit o di dónde está: make $(or $(firstword $(MAKECMDGOALS)),comprobar) L3_KIT=\$$HOME/ruta/al/l03-kit" >&2; \
	  exit 2; \
	fi
	@if [ ! -f "$(L4_KIT)/dbt_project.yml" ]; then \
	  echo "FALLO no encuentro $(L4_KIT)/dbt_project.yml, el del kit del L4 (tu proyecto dbt). Descomprime este kit junto a l04-kit o di dónde está: make $(or $(firstword $(MAKECMDGOALS)),comprobar) L4_KIT=\$$HOME/ruta/al/l04-kit" >&2; \
	  exit 2; \
	fi

comprobar: hay-kits ## Comprueba l8.yml, las tres partes, tu nota y que no hay secretos (solo lee)
	$(KIT_PY) comprobar_l8.py

anomalias: hay-kits ## Evalúa tu detector.py por inyección de picos sobre tu serie
	$(KIT_PY) evaluar_detector.py

prevision: hay-kits ## Backtest de tu metodo.py frente al estacional ingenuo
	$(KIT_PY) backtest.py

texto-sql: hay-kits ## Valida tu conjunto de evaluación de texto a SQL (MetricFlow frente a tu sql)
	$(KIT_PY) texto_sql_kit.py

.PHONY: help hay-kits comprobar anomalias prevision texto-sql
