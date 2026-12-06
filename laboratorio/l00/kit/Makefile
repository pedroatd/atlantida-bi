# Órdenes del kit del laboratorio L0 (puesta en marcha). `make` sin nada las lista.
# diagnostico.sh también funciona sin make: sh diagnostico.sh

# Puertos que usa la plataforma en tu equipo (PostgreSQL del PMS y del almacén, Dash, Superset y
# Dagster): deben estar libres antes de levantarla.
PUERTOS ?= 5433,5434,8050,8088,3000

# Una ruta que empieza por ~ y que el shell no ha expandido (zsh, el de macOS, no lo hace tras
# «=»): se cambia por tu carpeta personal, como haría bash, y nunca se crea una carpeta «~».
casa = $(patsubst ~/%,$(HOME)/%,$(patsubst ~,$(HOME),$(1)))
override DESTINO := $(call casa,$(DESTINO))
override PROYECTO := $(call casa,$(PROYECTO))

.DEFAULT_GOAL := help

help: ## Lista las órdenes del kit
	@grep -E '^[a-z-]+:.*## ' Makefile | awk -F':.*## ' '{printf "  make %-11s %s\n", $$1, $$2}'

diagnostico: ## Comprueba tu equipo (Docker, herramientas, memoria, disco, puertos)
	@sh diagnostico.sh --puertos "$(PUERTOS)"

nuevo: ## Crea el repositorio de tu proyecto desde la plantilla: make nuevo DESTINO=../mi-proyecto
	@if [ -z "$(DESTINO)" ]; then echo "Uso: make nuevo DESTINO=../mi-proyecto" >&2; exit 2; fi
	@if [ -e "$(DESTINO)" ] && [ ! -d "$(DESTINO)" ]; then echo "ERROR: $(DESTINO) existe y no es una carpeta." >&2; exit 1; fi
	@# Solo se admite una carpeta vacía o con nada más que laboratorios/ (los kits de los
	@# laboratorios que ya hiciste, como el L3): la plantilla no trae esa carpeta y no la pisa.
	@if [ -d "$(DESTINO)" ] && { [ -n "$$(ls -A "$(DESTINO)" | grep -vx laboratorios)" ] || \
	  { [ -e "$(DESTINO)/laboratorios" ] && [ ! -d "$(DESTINO)/laboratorios" ]; }; }; then \
	  echo "ERROR: $(DESTINO) no está vacío; no se toca nada. Elige otra carpeta (o vacíala tú)." >&2; \
	  echo "  (Solo puede tener ya la carpeta laboratorios/ con los kits de los laboratorios.)" >&2; exit 1; fi
	@mkdir -p "$(DESTINO)" && cp -R plantilla/. "$(DESTINO)/"
	@git -C "$(DESTINO)" init -q -b main 2>/dev/null || { git -C "$(DESTINO)" init -q && git -C "$(DESTINO)" symbolic-ref HEAD refs/heads/main; }
	@echo "Creado $(DESTINO) (repositorio git en la rama main, sin commits)."
	@if [ -d "$(DESTINO)/laboratorios" ]; then echo "Se conserva $(DESTINO)/laboratorios/, con los kits que ya tenías."; fi
	@echo "Siguiente: completa proyecto.yml y ejecuta make comprobar PROYECTO=$(DESTINO)."

comprobar: ## Comprueba el repositorio de tu proyecto: make comprobar PROYECTO=../mi-proyecto
	@if [ -z "$(PROYECTO)" ]; then echo "Uso: make comprobar PROYECTO=../mi-proyecto" >&2; exit 2; fi
	uv run --locked python comprobar_proyecto.py "$(PROYECTO)"

.PHONY: help diagnostico nuevo comprobar
