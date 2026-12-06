# Órdenes del kit del laboratorio L9 (el cuadro de mando de tu proyecto: un panel por actor, la
# seguridad a nivel de fila y una alerta). `make` sin nada las lista.
# Lee dos kits vecinos por ruta (cámbialas en la orden si tus carpetas están en otro sitio): el del
# L3 (L3_KIT: solo su .env, la conexión a tu base) y, si está, el del L4 (L4_KIT: solo los nombres
# de las métricas de su capa semántica, models/semantic/, para avisar de un kpi que no está).
# Ninguna orden escribe fuera de esta carpeta. Todas leen en sesiones de solo lectura, salvo make
# rls, que aplica tu rls.sql dentro de una transacción que siempre se revierte y comprueba después
# que no queda nada en tu base.
L3_KIT ?= ../l03-kit
L4_KIT ?= ../l04-kit
# Siempre las versiones exactas de uv.lock. Sin «?=» y con un nombre propio del kit, para que una
# variable PYTHON de tu entorno (la fijan conda, node-gyp…) no se salte uv.
KIT_PY = uv run --locked python

# Una ruta que empieza por ~ y que el shell no ha expandido (zsh, el de macOS, no lo hace tras
# «=»): se cambia por tu carpeta personal, como haría bash. Mejor aún, escribe $HOME/….
casa = $(patsubst ~/%,$(HOME)/%,$(patsubst ~,$(HOME),$(1)))
override L3_KIT := $(abspath $(call casa,$(L3_KIT)))
override L4_KIT := $(abspath $(call casa,$(L4_KIT)))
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

comprobar: hay-kits ## Comprueba l9.yml, las tres partes, tu nota y que no hay secretos
	$(KIT_PY) comprobar_l9.py

panel: hay-kits ## Comprueba tu panel.yml y ejecuta sus consultas en solo lectura
	$(KIT_PY) panel_kit.py

rls: hay-kits ## Aplica tu rls.sql en una transacción que se revierte y mira qué ve cada rol
	$(KIT_PY) rls_kit.py

alerta: hay-kits ## Evalúa tu alerta.yml con el último dato y en tus periodos cerrados
	$(KIT_PY) alerta_kit.py

.PHONY: help hay-kits comprobar panel rls alerta
