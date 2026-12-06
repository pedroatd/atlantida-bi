# Órdenes del kit del laboratorio L12 (proyecto final). `make` sin nada las lista.
# Con el kit en laboratorios/l12-kit de tu proyecto (el repositorio del L0), las rutas por omisión
# ya valen: tu proyecto es ../.. (ENTREGA), el kit del L0 está al lado, en ../l00-kit (L0_KIT), y tu
# clon de la plataforma, en ../../../atlantida-bi (PLATAFORMA). Si no, fíjalas en la orden:
#   make comprobar ENTREGA=$HOME/bi/mi-proyecto L0_KIT=$HOME/bi/l00-kit
ENTREGA ?= ../..
SOLO ?=
L0_KIT ?= ../l00-kit
# make ejemplo: dónde crear la entrega de ejemplo, de dónde leer la definición de Atlántida y de
# dónde descargar sus dos PDF (los del libro).
DESTINO ?= ../../../ejemplo-atlantida
PLATAFORMA ?= ../../../atlantida-bi
DESCARGAS ?= https://pedroatd.github.io/apuntes-bi/documentos/descargas

# make sinteticos: semilla y rutas dentro de tu proyecto (ENTREGA). Los SQL van a datos/, que git
# ignora (se regeneran con la semilla); verdad.json va a sinteticos/, que sí se entrega.
SEMILLA ?= 7
SALIDA ?= datos/sinteticos
VERDAD ?= sinteticos/verdad.json
# Sin GENERADOR, el de ejemplo del kit. Con GENERADOR=sinteticos/generar.py (desde tu proyecto,
# como SALIDA y VERDAD), el tuyo: acepta --semilla, --salida y --verdad, como el de ejemplo, y
# se ejecuta con el Python del kit (la biblioteca estándar y las dependencias de su uv.lock).
GENERADOR ?=
# Siempre las versiones exactas de uv.lock. Sin «?=» y con un nombre propio del kit, para que una
# variable PYTHON de tu entorno (la fijan conda, node-gyp…) no se salte uv.
KIT_PY = uv run --locked python
# Todo git del kit: sin las variables que eligen otro repositorio (las exporta un gancho de git,
# por ejemplo: GIT_DIR, GIT_WORK_TREE…), sin la configuración del sistema ni la de las variables
# GIT_CONFIG_*, y sin ejecutar nada de la configuración del repositorio (como comun.entorno_git).
GIT_KIT = env -u GIT_ALTERNATE_OBJECT_DIRECTORIES -u GIT_CEILING_DIRECTORIES -u GIT_COMMON_DIR \
  -u GIT_DIR -u GIT_GRAFT_FILE -u GIT_IMPLICIT_WORK_TREE -u GIT_INDEX_FILE \
  -u GIT_INTERNAL_SUPER_PREFIX -u GIT_NAMESPACE -u GIT_NO_REPLACE_OBJECTS \
  -u GIT_OBJECT_DIRECTORY -u GIT_PREFIX -u GIT_REPLACE_REF_BASE -u GIT_SHALLOW_FILE \
  -u GIT_WORK_TREE -u GIT_CONFIG -u GIT_CONFIG_COUNT -u GIT_CONFIG_PARAMETERS -u GIT_CONFIG_GLOBAL \
  GIT_CONFIG_NOSYSTEM=1 git -c core.fsmonitor=false -c core.hooksPath=/dev/null -c protocol.file.allow=never

# Una ruta que empieza por ~ y que el shell no ha expandido (zsh, el de macOS, no lo hace tras
# «=»): se cambia por tu carpeta personal, como haría bash. Mejor aún, escribe $HOME/….
casa = $(patsubst ~/%,$(HOME)/%,$(patsubst ~,$(HOME),$(1)))
override ENTREGA := $(call casa,$(ENTREGA))
override L0_KIT := $(call casa,$(L0_KIT))
override DESTINO := $(call casa,$(DESTINO))
override PLATAFORMA := $(call casa,$(PLATAFORMA))
override SALIDA := $(call casa,$(SALIDA))
override VERDAD := $(call casa,$(VERDAD))
override GENERADOR := $(call casa,$(GENERADOR))
# SALIDA, VERDAD y GENERADOR se leen desde tu proyecto, salvo que sean rutas absolutas. Una ruta relativa con
# «..» saldría de tu proyecto: no se acepta.
en_entrega = $(if $(filter /%,$(1)),$(1),$(ENTREGA)/$(1))
define sin_subir
for v in "SALIDA=$(SALIDA)" "VERDAD=$(VERDAD)" "GENERADOR=$(GENERADOR)"; do \
  r="$${v#*=}"; \
  case "$$r" in /*) ;; *) case "/$$r/" in */../*) \
    echo "FALLO $(1): $$v sale de tu proyecto (..): usa una ruta dentro de ENTREGA o una ruta absoluta" >&2; \
    exit 1;; esac;; esac; \
done
endef

# Solo se escribe en tu proyecto: la raíz de un repositorio git con proyecto.yml (el del L0). Con
# el kit fuera de laboratorios/, ENTREGA=../.. sería otra carpeta (tu carpeta personal, por
# ejemplo), y no se toca. Ninguna orden del kit borra nada.
define es_proyecto
if [ ! -f "$(ENTREGA)/proyecto.yml" ]; then motivo="sin proyecto.yml"; \
elif [ "$$($(GIT_KIT) -C "$(ENTREGA)" rev-parse --show-toplevel 2>/dev/null)" != "$$(cd "$(ENTREGA)" && pwd -P)" ]; then \
  motivo="no es la raíz de un repositorio git"; \
else motivo=; fi; \
if [ -n "$$motivo" ]; then \
  echo "FALLO $(1): ENTREGA=$(ENTREGA) no es tu proyecto ($$motivo): mueve el kit a laboratorios/ o fija ENTREGA=ruta/a/tu-proyecto" >&2; \
  exit 1; \
fi
endef

# Un enlace simbólico de tu proyecto podría llevar lo que escribe el kit fuera de él. Con la carpeta
# $(1) (una ruta absoluta, que puede no existir aún) y la raíz real de tu proyecto en $$raiz, deja
# en $$fuera el motivo si la carpeta, o la parte de ella que ya existe, queda fuera; si no, vacío.
define fuera_de
d=$(1); \
while [ ! -e "$$d" ] && [ ! -L "$$d" ]; do d="$$(dirname "$$d")"; done; \
real="$$(cd -P "$$d" 2>/dev/null && pwd -P)"; \
case "$$real/" in "$$raiz"/*) fuera=;; *) fuera="pasa por un enlace simbólico que sale de tu proyecto (o está roto)";; esac
endef

# Con el kit usado desde tu clon de la plataforma (su copia en laboratorio/l12/kit), las rutas por
# omisión caen dentro del clon. Con el nombre de una variable en $(2), da un AVISO (no cambia el
# código de salida) si su ruta, resuelta como la parte que ya existe más el resto, está dentro de
# un clon (la primera raíz git que tiene platform/definicion/atlantida.yml, subiendo de repositorio
# en repositorio desde esa parte: un repositorio anidado en el clon no lo esconde; para si la raíz
# de arriba no está por encima, como C:/ en Git Bash para Windows, o tras 64); también si es su
# raíz, salvo con $(3)=dentro (PLATAFORMA: la raíz del clon es lo esperado). Con $(3)=fallo
# (DESTINO de make ejemplo, que crea un repositorio git: anidado en el clon, rompería su
# git add -A), da un FALLO y deja fallo=1 para que la receta pare sin escribir nada.
define en_clon
d="$($(2))"; resto=; \
while [ ! -e "$$d" ] && [ ! -L "$$d" ]; do resto="/$$(basename "$$d")$$resto"; d="$$(dirname "$$d")"; done; \
real="$$(cd -P "$$d" 2>/dev/null && pwd -P)"; \
clon=; n=0; top="$$($(GIT_KIT) -C "$${real:-/nada}" rev-parse --show-toplevel 2>/dev/null)"; \
while [ -n "$$top" ] && [ "$$n" -lt 64 ]; do \
  if [ -f "$$top/platform/definicion/atlantida.yml" ]; then clon="$$top"; break; fi; \
  [ "$$top" = / ] && break; \
  arriba="$$($(GIT_KIT) -C "$$(dirname "$$top")" rev-parse --show-toplevel 2>/dev/null)"; \
  case "$$top" in "$${arriba%/}"/?*) ;; *) break;; esac; \
  top="$$arriba"; n=$$((n+1)); \
done; \
ruta="$${real%/}$$resto"; \
if [ -n "$$real" ] && [ -n "$$clon" ] && [ -f "$$clon/platform/definicion/atlantida.yml" ] \
  && { [ "$(3)" != dentro ] || [ "$${ruta:-/}" != "$$clon" ]; }; then \
  if [ "$(3)" = fallo ]; then \
    echo "FALLO $(1): $(2)=$${ruta:-/} está dentro de tu clon de la plataforma ($$clon): fija $(2)=<una carpeta fuera del clon>" >&2; \
    fallo=1; \
  else \
    echo "AVISO $(1): $(2)=$${ruta:-/} está dentro de tu clon de la plataforma ($$clon): usa el kit descargado en laboratorios/ de tu proyecto" >&2; \
  fi; \
fi; true
endef

.DEFAULT_GOAL := help

help: ## Lista las órdenes del kit
	@grep -E '^[a-z-]+:.*## ' Makefile | awk -F':.*## ' '{printf "  make %-11s %s\n", $$1, $$2}'

comprobar: ## Comprueba tu entrega (ENTREGA=../.., SOLO=grupo, L0_KIT=../l00-kit)
	@$(call en_clon,comprobar,ENTREGA)
	@$(KIT_PY) comprobar_entrega.py "$(ENTREGA)" --l0-kit "$(L0_KIT)" $(if $(SOLO),--solo "$(SOLO)")

preparar: ## Copia a tu proyecto lo que le falte de plantilla/ (entrega.yml…), sin pisar nada
	@$(call en_clon,preparar,ENTREGA)
	@$(call es_proyecto,preparar)
	@raiz="$$(cd "$(ENTREGA)" && pwd -P)"; cd plantilla && find . -type f | LC_ALL=C sort | \
	  { mal=; while IFS= read -r f; do \
	    r="$${f#./}"; \
	    $(call fuera_de,"$$raiz/$$(dirname "$$r")"); \
	    if [ -L "$$raiz/$$r" ] && [ ! -e "$$raiz/$$r" ]; then fuera="es un enlace simbólico roto"; fi; \
	    if [ -n "$$fuera" ]; then \
	      echo "FALLO preparar: no copio $$r: $$fuera; cópialo a mano desde plantilla/ del kit, si lo necesitas" >&2; mal=1; \
	    elif [ -e "$$raiz/$$r" ]; then echo "se conserva $$r"; \
	    else mkdir -p "$$raiz/$$(dirname "$$r")" && cp "$$f" "$$raiz/$$r" && echo "copiado $$r" || exit 1; fi; \
	  done; [ -z "$$mal" ]; }
	@echo "Siguiente: sustituye cada COMPLETA, grupo a grupo: make comprobar SOLO=preguntas, después SOLO=definicion…"

ejemplo: ## Crea la entrega de ejemplo de Atlántida en DESTINO (../../../ejemplo-atlantida)
	@fallo=; $(call en_clon,ejemplo,DESTINO,fallo); $(call en_clon,ejemplo,PLATAFORMA,dentro); \
	if [ -n "$$fallo" ]; then \
	  if [ ! -f "$(PLATAFORMA)/platform/definicion/atlantida.yml" ]; then \
	    echo "FALLO ejemplo: no encuentro $(PLATAFORMA)/platform/definicion/atlantida.yml (la definición de Atlántida de tu clon de la plataforma): fija PLATAFORMA=ruta/a/atlantida-bi y DESTINO=<una carpeta fuera del clon>" >&2; \
	  fi; \
	  exit 1; \
	fi
	@if [ -e "$(DESTINO)" ] && { [ ! -d "$(DESTINO)" ] || [ -n "$$(ls -A "$(DESTINO)")" ]; }; then \
	  echo "FALLO ejemplo: DESTINO=$(DESTINO) ya existe y no está vacío: no se toca nada; elige otra carpeta con DESTINO=…" >&2; \
	  exit 1; \
	fi
	@if [ ! -d ejemplo-atlantida ]; then \
	  echo "FALLO ejemplo: falta la carpeta ejemplo-atlantida/ del kit: vuelve a descomprimir l12-kit.zip" >&2; \
	  exit 1; \
	fi
	@if [ ! -f "$(PLATAFORMA)/platform/definicion/atlantida.yml" ]; then \
	  echo "FALLO ejemplo: no encuentro $(PLATAFORMA)/platform/definicion/atlantida.yml (la definición de Atlántida de tu clon de la plataforma): fija PLATAFORMA=ruta/a/atlantida-bi" >&2; \
	  exit 1; \
	fi
	@mkdir -p "$(DESTINO)" && cp -R ejemplo-atlantida/. "$(DESTINO)/"
	@mkdir -p "$(DESTINO)/definicion" "$(DESTINO)/documento" "$(DESTINO)/transparencias"
	@cp "$(PLATAFORMA)/platform/definicion/atlantida.yml" "$(DESTINO)/definicion/definicion.yml"
	@$(GIT_KIT) -C "$(DESTINO)" init -q -b main 2>/dev/null || { $(GIT_KIT) -C "$(DESTINO)" init -q && $(GIT_KIT) -C "$(DESTINO)" symbolic-ref HEAD refs/heads/main; }
	@faltan=; \
	for pdf in documento/ejemplo-entrega-atlantida.pdf transparencias/ejemplo-transparencias-atlantida.pdf; do \
	  curl -fsSL "$(DESCARGAS)/$${pdf#*/}" -o "$(DESTINO)/$$pdf" || faltan="$$faltan $${pdf#*/}"; \
	done; \
	$(GIT_KIT) -C "$(DESTINO)" add -A; \
	if [ -n "$$faltan" ]; then \
	  echo "FALLO ejemplo: no he podido descargar$$faltan de $(DESCARGAS) (¿sin red?): cópialos desde el libro (Documentos descargables) a $(DESTINO)/documento/ y $(DESTINO)/transparencias/, sustituyendo lo que haya, y después: git -C \"$(DESTINO)\" add -A" >&2; \
	  exit 1; \
	fi
	@echo "Creado $(DESTINO): repositorio git en la rama main, con todo añadido y sin commits."
	@echo "Siguiente: make comprobar ENTREGA=$(DESTINO)"

sinteticos: ## Genera los sintéticos en tu proyecto (SEMILLA=7, GENERADOR=el de ejemplo): SQL y verdad.json
	@$(call es_proyecto,sinteticos)
	@$(call sin_subir,sinteticos)
	@raiz="$$(cd "$(ENTREGA)" && pwd -P)"; \
	for v in "SALIDA=$(SALIDA)" "VERDAD=$(VERDAD)"; do \
	  r="$${v#*=}"; \
	  case "$$r" in /*) continue;; esac; \
	  if [ "$${v%%=*}" = SALIDA ]; then $(call fuera_de,"$$raiz/$$r"); \
	  else $(call fuera_de,"$$(dirname "$$raiz/$$r")"); [ -L "$$raiz/$$r" ] && fuera="es un enlace simbólico"; fi; \
	  if [ -n "$$fuera" ]; then \
	    echo "FALLO sinteticos: $$v $$fuera: usa una carpeta normal dentro de tu proyecto, o una ruta absoluta" >&2; \
	    exit 1; \
	  fi; \
	done
	@gen="$(if $(GENERADOR),$(call en_entrega,$(GENERADOR)),ejemplo/generar_sinteticos.py)"; \
	if [ ! -f "$$gen" ]; then \
	  echo "FALLO sinteticos: GENERADOR=$(GENERADOR) no existe en tu proyecto: da la ruta de tu generador desde la raíz de tu proyecto (por ejemplo, GENERADOR=sinteticos/generar.py)" >&2; \
	  exit 1; \
	fi; \
	if [ -e "$(call en_entrega,$(VERDAD))" ]; then \
	  echo "Se sustituye $(VERDAD), que ya existía: lo vuelve a escribir $$gen."; \
	fi; \
	$(KIT_PY) "$$gen" --semilla $(SEMILLA) --salida "$(call en_entrega,$(SALIDA))" --verdad "$(call en_entrega,$(VERDAD))" || exit 1; \
	if [ ! -f "$(call en_entrega,$(VERDAD))" ]; then \
	  echo "FALLO sinteticos: $$gen no ha escrito $(VERDAD): tu generador tiene que escribir verdad.json en la ruta de --verdad" >&2; \
	  exit 1; \
	fi

.PHONY: help comprobar preparar ejemplo sinteticos
