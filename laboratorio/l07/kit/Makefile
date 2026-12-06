# Órdenes del kit del laboratorio L7 (capa semántica, lakehouse ligero y Data Vault de tu
# proyecto). `make` sin nada las lista. Lee tres kits vecinos por ruta (cámbialas en la orden si
# tus carpetas están en otro sitio): el del L3 (L3_KIT: solo su .env, la conexión a tu base), el
# del L4 (L4_KIT: tu proyecto dbt, que editas tú siguiendo el README) y, si está, el del L6
# (L6_KIT: make vault construye en su destino dev). El kit solo escribe en su carpeta (target/,
# logs/, lakehouse/ y .duckdb/) y, con make vault, en los esquemas dev_… de tu vault.
L3_KIT ?= ../l03-kit
L4_KIT ?= ../l04-kit
L6_KIT ?= ../l06-kit
# Siempre las versiones exactas de uv.lock. Sin «?=» y con un nombre propio del kit, para que una
# variable PYTHON de tu entorno (la fijan conda, node-gyp…) no se salte uv.
KIT_PY = uv run --locked python
# make consultar: qué métricas (separadas por comas) y por qué periodo (dia, mes o anio).
METRICAS ?=
POR ?= mes

# Una ruta que empieza por ~ y que el shell no ha expandido (zsh, el de macOS, no lo hace tras
# «=»): se cambia por tu carpeta personal, como haría bash. Mejor aún, escribe $HOME/….
casa = $(patsubst ~/%,$(HOME)/%,$(patsubst ~,$(HOME),$(1)))
override L3_KIT := $(abspath $(call casa,$(L3_KIT)))
override L4_KIT := $(abspath $(call casa,$(L4_KIT)))
override L6_KIT := $(abspath $(call casa,$(L6_KIT)))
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

comprobar: hay-kits ## Comprueba tu capa semántica, tu lakehouse y tu vault frente a l7.yml (solo lee)
	$(KIT_PY) comprobar_l7.py

consultar: hay-kits ## Consulta métricas a MetricFlow: make consultar METRICAS=una,otra POR=dia|mes|anio
	$(KIT_PY) comprobar_l7.py --consultar "$(METRICAS)" --por "$(POR)"

lakehouse: hay-kits ## Exporta tus marts a lakehouse/ (Parquet y proyecto.duckdb)
	$(KIT_PY) exportar_lakehouse.py

comparar: hay-kits ## Ejecuta cada consulta de consultas/ en PostgreSQL y en DuckDB y las compara
	$(KIT_PY) comparar_motores.py

vault: hay-kits ## Construye tu vault dos veces en dev y comprueba que la segunda no añade filas
	$(KIT_PY) idempotencia_vault.py

.PHONY: help hay-kits comprobar consultar lakehouse comparar vault
