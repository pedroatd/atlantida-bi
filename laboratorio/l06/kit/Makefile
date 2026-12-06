# Órdenes del kit del laboratorio L6 (calidad y gobierno de tu proyecto). `make` sin nada las
# lista. Lee tres kits vecinos por ruta (cámbialas en la orden si tus carpetas están en otro
# sitio): el del L3 (L3_KIT: su contrato.yml y su .env con la conexión), el del L4 (L4_KIT: tu
# proyecto dbt, que editas tú siguiendo el README) y, si está, el del L5 (L5_KIT: los crones de su
# orquestacion.yml). El kit no escribe en ninguna base ni en otro kit: solo make dev-prod lanza
# dbt, que construye en los esquemas dev_*.
L3_KIT ?= ../l03-kit
L4_KIT ?= ../l04-kit
L5_KIT ?= ../l05-kit
# Siempre las versiones exactas de uv.lock. Sin «?=» y con un nombre propio del kit, para que una
# variable PYTHON de tu entorno (la fijan conda, node-gyp…) no se salte uv.
KIT_PY = uv run --locked python

# Una ruta que empieza por ~ y que el shell no ha expandido (zsh, el de macOS, no lo hace tras
# «=»): se cambia por tu carpeta personal, como haría bash. Mejor aún, escribe $HOME/….
casa = $(patsubst ~/%,$(HOME)/%,$(patsubst ~,$(HOME),$(1)))
override L3_KIT := $(abspath $(call casa,$(L3_KIT)))
override L4_KIT := $(abspath $(call casa,$(L4_KIT)))
override L5_KIT := $(abspath $(call casa,$(L5_KIT)))
# La conexión a tu base (PROYECTO_*) es la del kit del L3. La sal del L4 no se lee aquí: solo
# make dev-prod la pone, en el proceso de dbt.
-include $(L3_KIT)/.env
export
export DO_NOT_TRACK := 1

.DEFAULT_GOAL := help

help: ## Lista las órdenes del kit
	@grep -E '^[a-z-]+:.*## ' Makefile | awk -F':.*## ' '{printf "  make %-10s %s\n", $$1, $$2}'

hay-kits:
	@if [ ! -f "$(L3_KIT)/.env" ] || [ ! -f "$(L3_KIT)/contrato.yml" ]; then \
	  echo "FALLO no encuentro $(L3_KIT)/.env y contrato.yml, los del kit del L3 (tu base y tu contrato). Descomprime este kit junto a l03-kit o di dónde está: make $(or $(firstword $(MAKECMDGOALS)),comprobar) L3_KIT=\$$HOME/ruta/al/l03-kit" >&2; \
	  exit 2; \
	fi
	@if [ ! -f "$(L4_KIT)/dbt_project.yml" ]; then \
	  echo "FALLO no encuentro $(L4_KIT)/dbt_project.yml, el del kit del L4 (tu proyecto dbt). Descomprime este kit junto a l04-kit o di dónde está: make $(or $(firstword $(MAKECMDGOALS)),comprobar) L4_KIT=\$$HOME/ruta/al/l04-kit" >&2; \
	  exit 2; \
	fi

comprobar: hay-kits ## Comprueba tu proyecto dbt del L4 frente a calidad.yml (solo lee)
	$(KIT_PY) comprobar_calidad.py

dev-prod: hay-kits ## Construye tu proyecto en dev_* y comprueba que prod no cambia
	$(KIT_PY) dev_prod.py

.PHONY: help hay-kits comprobar dev-prod
