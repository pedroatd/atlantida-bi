# Órdenes del kit del laboratorio L1 (exploración de datos). `make` sin nada las lista.
# Rutas a lo que este kit lee (cámbialas en la orden si tus carpetas están en otro sitio):
# el kit del L3 (su .env, su contrato.yml y sus datos/) y tu clon de la plataforma del curso.
# Por omisión, las de la organización del L0: ~/bi/atlantida-bi (el clon) y
# ~/bi/mi-proyecto/laboratorios/lNN-kit/ (los kits, vecinos entre sí).
L3_KIT ?= ../l03-kit
DATOS ?= $(L3_KIT)/datos
PLATAFORMA ?= ../../../atlantida-bi
ESQUEMA ?= raw_pms
# Porcentaje de páginas de las tablas grandes con el que se calculan sus estadísticas (vacío:
# tablas enteras en make perfil y el 5 % en make perfil-atlantida, cuyas tablas son grandes;
# MUESTRA=100 las lee enteras). Columnas personales de más, separadas por comas:
# columna o tabla.columna.
MUESTRA ?=
PERSONALES ?=
HALLAZGOS ?= hallazgos.yml

# Una ruta que empieza por ~ y que el shell no ha expandido (zsh, el de macOS, no lo hace tras
# «=»): se cambia por tu carpeta personal, como haría bash. Mejor aún, escribe $HOME/….
casa = $(patsubst ~/%,$(HOME)/%,$(patsubst ~,$(HOME),$(1)))
override L3_KIT := $(call casa,$(L3_KIT))
override DATOS := $(call casa,$(DATOS))
override PLATAFORMA := $(call casa,$(PLATAFORMA))
CONTRATO_OPCION = $(if $(wildcard $(L3_KIT)/contrato.yml),--contrato "$(L3_KIT)/contrato.yml")

PERSONALES_OPCION = $(if $(PERSONALES),--personales "$(PERSONALES)")
OPCIONES = $(if $(MUESTRA),--muestra "$(MUESTRA)") $(PERSONALES_OPCION)

.DEFAULT_GOAL := help

help: ## Lista las órdenes del kit
	@grep -E '^[a-z-]+:.*## ' Makefile | awk -F':.*## ' '{printf "  make %-20s %s\n", $$1, $$2}'

perfil: ## Perfila tus CSV (DATOS) y, si hay base del L3, proyecto_origen y proyecto.raw
	@if [ ! -d "$(L3_KIT)" ] && [ ! -d "$(DATOS)" ]; then \
	  echo "FALLO no existe la carpeta L3_KIT=$(L3_KIT) ni DATOS=$(DATOS): fija L3_KIT=ruta/al/kit/del/L3 (make perfil L3_KIT=…) o DATOS=carpeta/con/tus/csv" >&2; exit 1; fi
	uv run --locked python perfilar.py --l3-kit "$(L3_KIT)" --datos "$(DATOS)" $(OPCIONES) --salida perfil

perfil-atlantida: ## Perfila el esquema ESQUEMA (raw_pms) del almacén de tu clon (PLATAFORMA)
	@if [ ! -f "$(PLATAFORMA)/platform/.env" ]; then \
	  echo "FALLO no hay $(PLATAFORMA)/platform/.env: fija PLATAFORMA=ruta/a/tu/clon de la plataforma (make perfil-atlantida PLATAFORMA=…)" >&2; exit 1; fi
	uv run --locked python perfilar.py --plataforma "$(PLATAFORMA)" --esquema "$(ESQUEMA)" --muestra "$(or $(MUESTRA),5)" $(PERSONALES_OPCION) --salida perfil-atlantida

diccionario: ## Genera el esqueleto de diccionario.yml desde perfil/ (nunca pisa el tuyo)
	uv run --locked python diccionario.py --perfil perfil/perfil.json --salida diccionario.yml

comprobar: ## Comprueba diccionario.yml y hallazgos.yml contra perfil/ (y el contrato del L3)
	uv run --locked python comprobar_diccionario.py --perfil perfil/perfil.json --diccionario diccionario.yml --hallazgos hallazgos.yml $(CONTRATO_OPCION)

comprobar-hallazgos: ## Comprueba solo el formato de unos hallazgos: make comprobar-hallazgos HALLAZGOS=…
	uv run --locked python comprobar_diccionario.py --solo-hallazgos "$(HALLAZGOS)"

.PHONY: help perfil perfil-atlantida diccionario comprobar comprobar-hallazgos
