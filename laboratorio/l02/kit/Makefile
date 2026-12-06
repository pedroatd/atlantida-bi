# Órdenes del kit del laboratorio L2 (fuentes externas). `make` sin nada las lista.
# Rutas a lo que este kit lee o escribe (cámbialas en la orden si tus carpetas están en otro
# sitio): el kit del L3, donde van tus CSV, y la carpeta de las instantáneas.
L3_KIT ?= ../l03-kit
DATOS ?= $(L3_KIT)/datos
# El catálogo y la carpeta que contiene externas/ (la de este kit).
FUENTES ?= fuentes.yml
RAIZ ?= .
# Siempre las versiones exactas de uv.lock. Sin «?=» y con un nombre propio del kit, para que
# una variable PYTHON de tu entorno (la fijan conda, node-gyp…) no se salte uv.
KIT_PY = uv run --locked python
# Descarga solo esta fuente (su «nombre» en fuentes.yml); vacío: todas.
FUENTE ?=

# La cobertura se mide con DATOS si existe o si lo has dado tú en la orden.
DATOS_DADO := $(filter command line environment,$(origin DATOS))
# Una ruta que empieza por ~ y que el shell no ha expandido (zsh, el de macOS, no lo hace tras
# «=»): se cambia por tu carpeta personal, como haría bash. Mejor aún, escribe $HOME/….
casa = $(patsubst ~/%,$(HOME)/%,$(patsubst ~,$(HOME),$(1)))
override L3_KIT := $(call casa,$(L3_KIT))
override DATOS := $(call casa,$(DATOS))
override FUENTES := $(call casa,$(FUENTES))
override RAIZ := $(call casa,$(RAIZ))
DATOS_OPCION = $(if $(or $(wildcard $(DATOS)),$(DATOS_DADO)),--datos "$(DATOS)")

.DEFAULT_GOAL := help

help: ## Lista las órdenes del kit
	@grep -E '^[a-z0-9-]+:.*## ' Makefile | awk -F':.*## ' '{printf "  make %-12s %s\n", $$1, $$2}'

descargar: ## Descarga (con red) las fuentes de fuentes.yml, o solo FUENTE=…, a externas/
	$(KIT_PY) descargar.py --fuentes "$(FUENTES)" --raiz "$(RAIZ)" $(if $(FUENTE),--fuente "$(FUENTE)")

reconstruir: ## Rehace externas/*.csv desde lo crudo, sin red
	$(KIT_PY) descargar.py --fuentes "$(FUENTES)" --raiz "$(RAIZ)" --reconstruir

comprobar: ## Comprueba catálogo, huellas, claves y la cobertura de cada unión con DATOS
	$(KIT_PY) comprobar_fuentes.py --fuentes "$(FUENTES)" --raiz "$(RAIZ)" $(DATOS_OPCION)

a-l3: ## Comprueba y copia el CSV de cada fuente del catálogo a $(L3_KIT)/datos/ext_<nombre>.csv
	@if [ ! -d "$(L3_KIT)" ]; then \
	  echo "FALLO no existe la carpeta L3_KIT=$(L3_KIT): fija L3_KIT=ruta/al/kit/del/L3 (make a-l3 L3_KIT=…)" >&2; exit 1; fi
	$(KIT_PY) comprobar_fuentes.py --fuentes "$(FUENTES)" --raiz "$(RAIZ)" $(DATOS_OPCION) --a-l3 "$(L3_KIT)"

.PHONY: help descargar reconstruir comprobar a-l3
