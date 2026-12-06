# Órdenes del kit del laboratorio L10 (el cuadro de mando narrativo de tu proyecto: la bala, la
# sensibilidad del what-if y el informe para la dirección). `make` sin nada las lista.
# Lee el kit del L3 por ruta (cámbiala en la orden si tu carpeta está en otro sitio): L3_KIT, solo
# su .env, la conexión a tu base. Tu definicion.yml (la del L12) la lee por la ruta de l10.yml.
# Ninguna orden escribe en tu base ni fuera de esta carpeta: todas leen en sesiones de solo
# lectura, y make bala, make sensibilidad y make informe escriben solo en salida/.
L3_KIT ?= ../l03-kit
# El puerto de make app (por omisión, el de l10.yml: 8051). Solo escucha en tu equipo.
PUERTO ?=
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
	@grep -E '^[a-z-]+:.*## ' Makefile | awk -F':.*## ' '{printf "  make %-13s %s\n", $$1, $$2}'

hay-kits:
	@if [ ! -f "$(L3_KIT)/.env" ]; then \
	  echo "FALLO no encuentro $(L3_KIT)/.env, el del kit del L3 (la conexión a tu base). Descomprime este kit junto a l03-kit o di dónde está: make $(or $(firstword $(MAKECMDGOALS)),comprobar) L3_KIT=\$$HOME/ruta/al/l03-kit" >&2; \
	  exit 2; \
	fi

comprobar: hay-kits ## Comprueba l10.yml, tus tres piezas, tu nota y que no hay secretos
	$(KIT_PY) comprobar_l10.py

bala: hay-kits ## Tu pieza bala con tus datos: escribe salida/scorecard.html
	$(KIT_PY) bala_kit.py

sensibilidad: hay-kits ## Tu pieza sensibilidad con tu what-if: escribe salida/sensibilidad.html
	$(KIT_PY) sensibilidad_kit.py

informe: hay-kits ## Tu pieza informe con tus datos: escribe salida/informe.md
	$(KIT_PY) informe_kit.py

app: hay-kits ## (Opcional) Tu cuadro en Dash, en 127.0.0.1 y el puerto de l10.yml o PUERTO
	$(KIT_PY) cuadro.py $(if $(PUERTO),--puerto $(PUERTO))

.PHONY: help hay-kits comprobar bala sensibilidad informe app
