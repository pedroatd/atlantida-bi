# Órdenes del kit del laboratorio L11 (el cierre del ciclo en tu proyecto: tu alerta y su fatiga,
# la acción con su destino de prácticas y la medida de su impacto). `make` sin nada las lista.
# Lee el kit del L3 por ruta (cámbiala en la orden si tu carpeta está en otro sitio): L3_KIT, solo
# su .env, la conexión a tu base. Tu definicion.yml (la del L12) la lee por la ruta de l11.yml.
# Ninguna orden escribe en tu base ni fuera de esta carpeta: todas leen en sesiones de solo
# lectura, y make alerta, make accion y make impacto escriben solo en salida/ (el destino de
# prácticas es salida/destino.sqlite, un fichero de esta carpeta).
L3_KIT ?= ../l03-kit
# make accion y make revertir solo escriben en el destino de prácticas con ESCRIBIR=1.
ESCRIBIR ?=
# El lote que deshace make revertir (lo dice make accion-estado).
LOTE ?=
# OLVIDAR=1: make revertir marca como obsoleto un lote de otra época del destino.
OLVIDAR ?=
# Siempre las versiones exactas de uv.lock. Sin «?=» y con un nombre propio del kit, para que una
# variable PYTHON de tu entorno (la fijan conda, node-gyp…) no se salte uv.
KIT_PY = uv run --locked python

# Una ruta que empieza por ~ y que el shell no ha expandido (zsh, el de macOS, no lo hace tras
# «=»): se cambia por tu carpeta personal, como haría bash. Mejor aún, escribe $HOME/….
casa = $(patsubst ~/%,$(HOME)/%,$(patsubst ~,$(HOME),$(1)))
override L3_KIT := $(abspath $(call casa,$(L3_KIT)))
# La conexión a tu base (PROYECTO_*) es la del kit del L3.
-include $(L3_KIT)/.env
export
export DO_NOT_TRACK := 1

.DEFAULT_GOAL := help

help: ## Lista las órdenes del kit
	@grep -E '^[a-z-]+:.*## ' Makefile | awk -F':.*## ' '{printf "  make %-14s %s\n", $$1, $$2}'

hay-kits:
	@if [ ! -f "$(L3_KIT)/.env" ]; then \
	  echo "FALLO no encuentro $(L3_KIT)/.env, el del kit del L3 (la conexión a tu base). Descomprime este kit junto a l03-kit o di dónde está: make $(or $(firstword $(MAKECMDGOALS)),comprobar) L3_KIT=\$$HOME/ruta/al/l03-kit" >&2; \
	  exit 2; \
	fi

comprobar: hay-kits ## Comprueba l11.yml, tus tres piezas, tu nota y que no hay secretos
	$(KIT_PY) comprobar_l11.py

alerta: hay-kits ## Tu regla en cada mes cerrado: escribe salida/historial.csv y su fatiga
	$(KIT_PY) alerta_kit.py

accion: hay-kits ## El lote de tu acción (simulado; ESCRIBIR=1 lo escribe en el destino de prácticas)
	$(KIT_PY) accion_kit.py plan $(if $(filter 1,$(ESCRIBIR)),--escribir)

accion-estado: hay-kits ## Los lotes de tu destino de prácticas y su estado
	$(KIT_PY) accion_kit.py estado

revertir: hay-kits ## Deshace un lote: make revertir LOTE=… ESCRIBIR=1 (OLVIDAR=1, otra época)
	$(KIT_PY) accion_kit.py revertir --lote "$(LOTE)" $(if $(filter 1,$(ESCRIBIR)),--escribir) $(if $(filter 1,$(OLVIDAR)),--olvidar)

destino-nuevo: hay-kits ## Vacía tu destino de prácticas y empieza otra época (con ESCRIBIR=1)
	$(KIT_PY) accion_kit.py nuevo $(if $(filter 1,$(ESCRIBIR)),--escribir)

impacto: hay-kits ## El impacto de tu acción con placebos: escribe salida/impacto.md
	$(KIT_PY) impacto_kit.py

.PHONY: help hay-kits comprobar alerta accion accion-estado revertir destino-nuevo impacto
