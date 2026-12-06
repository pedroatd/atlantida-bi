# Atajos de la plataforma Atlántida. Ejecuta `make help`.
SHELL := /bin/bash
PROFILE ?= lite
COMPOSE = docker compose --profile $(PROFILE)
# Con todos los perfiles (para parar o borrar también el simulador, la API y Ollama, del perfil ai,
# aunque no se pase PROFILE=ai). Ninguna orden hace `$(TODOS) up` sin nombrar el servicio: activar
# un perfil aquí no arranca sus servicios.
TODOS = $(COMPOSE) --profile lite --profile ai --profile full --profile sim --profile vivo --profile servidor --profile elt --profile roles --profile informes
ELT_RUN = $(TODOS) run --rm -T
ARGS ?= build
METRICAS ?= revpar,adr,ocupacion
POR ?= anio
# make smoke de la edición del alumnado prueba también la API del profesor (scripts/smoke_alumno.sh);
# la edición completa prueba su simulador local (smoke_h03.sh) y no la usa.
SMOKE_API_PROFESOR := ./scripts/smoke_alumno.sh
# Revisión con la que se construye la imagen (etiqueta org.opencontainers.image.revision).
# -dirty también si hay ficheros nuevos sin añadir en el contexto de las imágenes (git describe no los ve)
export ATLANTIDA_REV := $(shell r=$$(git describe --always --dirty 2>/dev/null || echo desconocida); \
  if [ -n "$$(git status --porcelain --untracked-files=normal -- . ../pyproject.toml ../uv.lock 2>/dev/null | grep '^??')" ] \
  && ! echo "$$r" | grep -q -- '-dirty$$'; then r="$$r-dirty"; fi; echo "$$r")
.DEFAULT_GOAL := help

.env:
	cp .env.example .env
	chmod 600 .env
	@echo "Creado .env a partir de .env.example"
	@./scripts/sal_seudonimo.sh .env

# Una orden con dos líneas de ayuda sale una vez, en su sitio, con la última (la de una capa
# posterior, que amplía la de su capa).
help: ## Muestra esta ayuda
	@grep -E '^[a-zA-Z0-9_-]+:.*?## ' $(MAKEFILE_LIST) | awk 'BEGIN{FS=":.*?## "}{if(!($$1 in t))o[++n]=$$1; t[$$1]=$$2} END{for(i=1;i<=n;i++)printf "  %-13s %s\n",o[i],t[o[i]]}'

comprobar-env: .env
	@./scripts/completar_env.sh .env .env.example
	@./scripts/sal_seudonimo.sh .env

# Construye las imágenes atlantida-sim y atlantida-elt si no están al día (scripts/imagen.sh).
imagen: ## Construye las imágenes si han cambiado (FORZAR=1 para reconstruirlas siempre)
	@FORZAR="$(FORZAR)" COMPOSE_TODOS="$(TODOS)" ./scripts/imagen.sh

up: comprobar-env imagen ## Levanta la plataforma (PROFILE=lite|ai|full)
	$(COMPOSE) up -d pms-db dwh
	PROFILE=$(PROFILE) ./scripts/esperar_sanos.sh pms-db dwh
	@$(MAKE) --no-print-directory migrar
	@$(MAKE) --no-print-directory roles-pms
	$(COMPOSE) up -d
	PROFILE=$(PROFILE) ESPERA_MAX_SEGUNDOS=300 ./scripts/esperar_sanos.sh
	@$(MAKE) --no-print-directory superset-si-procede

# Por scripts/rol_pms.sh: si Docker pierde la salida de un contenedor tan breve, no espera siempre.
roles-pms: ## Crea o actualiza los roles de acceso al PMS de esta copia de la plataforma (idempotente; lo hace make up)
	@COMPOSE="$(TODOS)" ./scripts/rol_pms.sh pms-el-rol
	@COMPOSE="$(TODOS)" ./scripts/rol_pms.sh pms-reverse-rol >/dev/null

migrar: ## Aplica al DWH los esquemas, roles y permisos de esta versión (idempotente; lo hace make up)
	@$(COMPOSE) exec -T dwh bash -s < scripts/migrar_dwh.sh

down: ## Detiene la plataforma conservando los datos (reset los borra)
	$(TODOS) down

reset: ## Borra contenedores Y DATOS (pide confirmación)
	@read -p "Se borrarán todos los datos. ¿Seguro? [s/N] " r; case "$$r" in s|S|sí|Sí|si|Si|y|Y) ;; *) echo "Cancelado."; exit 1;; esac
	$(TODOS) down -v

ps: ## Estado de los servicios
	$(TODOS) ps -a

# Sin terminal (SQL por una tubería o un fichero: make psql-dwh < consulta.sql), exec -T.
SIN_TTY = $$([ -t 0 ] || echo -T)
psql-pms: ## Consola SQL del PMS (OLTP; también make psql-pms < consulta.sql)
	@set -a; [ -f .env ] && . ./.env; set +a; \
	$(COMPOSE) exec $(SIN_TTY) pms-db psql -U "$${PMS_USER:-pms}" -d "$${PMS_DB:-pms}"

psql-dwh: ## Consola SQL del DWH (OLAP; también make psql-dwh < consulta.sql)
	@set -a; [ -f .env ] && . ./.env; set +a; \
	$(COMPOSE) exec $(SIN_TTY) dwh psql -U "$${DWH_USER:-dwh_admin}" -d "$${DWH_DB:-dwh}"

smoke: ## Prueba de humo de los servicios que trae esta copia de la plataforma
	./scripts/smoke_h01.sh
	$(SMOKE_API_PROFESOR)
	./scripts/smoke_h04.sh
	./scripts/smoke_h05.sh
	./scripts/smoke_h06.sh
	./scripts/smoke_h07.sh


el: comprobar-env imagen roles-pms ## Carga el PMS y las fuentes externas en el DWH (ORIGEN=pms|api; REINICIAR=1 desde cero; SOLO=pms|externas)
	$(ELT_RUN) $(if $(ORIGEN),-e ORIGEN_PMS=$(ORIGEN),) elt atlantida-el cargar $(if $(REINICIAR),--reiniciar,) $(if $(SOLO),--solo $(SOLO),)

# Laboratorio L3: el tercer cargador (../laboratorio/l03/cargador/) y el comprobador del kit se
# ejecutan en el contenedor elt con ../laboratorio montado de solo lectura. DWH_LOADER_URL no
# lleva la contraseña: la toma libpq de PGPASSWORD.
L3_MONTAJE = -v $(abspath ../laboratorio):/laboratorio:ro
L3_LOADER = export PGPASSWORD="$$LOADER_PASSWORD" DWH_LOADER_URL="postgresql://loader@$$DWH_HOST:$$DWH_PORT_INTERNO/$$DWH_DB";

el-estado: comprobar-env imagen ## Últimas cargas registradas en meta.carga (inicio en UTC, fuente, tabla, estado y filas)
	$(ELT_RUN) elt atlantida-el estado

l3-cargador: comprobar-env imagen ## L3 (opcional): ejecuta el tercer cargador, de la API a raw_lab (REINICIAR=1 vacía antes raw_lab)
	$(ELT_RUN) $(L3_MONTAJE) elt sh -c '$(L3_LOADER) exec python /laboratorio/l03/cargador/cargador.py $(if $(REINICIAR),--reiniciar,)'

l3-comprobar: comprobar-env imagen ## L3 (opcional): ejecuta dos veces el tercer cargador y comprueba su contrato frente a raw_pms
	$(ELT_RUN) $(L3_MONTAJE) elt sh -c '$(L3_LOADER) exec python /laboratorio/l03/kit/comprobar_carga.py --contrato-atlantida --dsn-variable DWH_LOADER_URL --esquema raw_lab --fuente lab3 --origen lab3 --referencia raw_pms --orden "python /laboratorio/l03/cargador/cargador.py"'

# Laboratorio L4: el comprobador de la parte guiada (../laboratorio/l04/comprobar.py) construye en
# el contenedor elt, con ../laboratorio montado de solo lectura, las piezas del modelo y sus
# pruebas, y resume cada pieza. La pieza viaja como variable de entorno: el shell no la interpreta.
# DBT_TARGET=prod (ENTORNO no se aplica): las piezas y sus padres se construyen y se prueban en
# los esquemas que llena make pipeline y que leen los marts, no en los dev_* de ENTORNO=dev.
# El proyecto dbt del clon (L4_DBT, de solo lectura en /clon/dbt) solo se compara con el de la
# imagen: si make imagen no pudo construirla, el comprobador avisa de que juzga la anterior.
L4_DBT = models macros seeds snapshots dbt_project.yml
L4_MONTAJE = -v $(abspath ../laboratorio):/laboratorio:ro $(foreach d,$(L4_DBT),-v $(abspath dbt/$(d)):/clon/dbt/$(d):ro)
l4-comprobar: export L4_PIEZA = $(PIEZA)
l4-comprobar: comprobar-env imagen ## L4: construye y prueba las piezas del modelo (PIEZA=dim_huesped: solo una) y dice OK, sin completar o FALLA
	$(ELT_RUN) -e DBT_TARGET=prod -e L4_PIEZA $(L4_MONTAJE) elt python /laboratorio/l04/comprobar.py --clon /clon/dbt

# Laboratorio L5: el comprobador de la parte guiada (../laboratorio/l05/comprobar.py) ejecuta las
# pruebas de las tres piezas de la orquestación sobre el código del clon: orchestration/ se monta de
# solo lectura en /orq, por delante del paquete de la imagen (PYTHONPATH), y los contratos se leen
# de /orq/contratos. Sin reconstruir la imagen (si es de una etapa anterior, lo dice) ni ejecutar
# cargas ni dbt (--no-deps: no arranca las bases de datos): usa el manifest de dbt que trae la
# imagen. La pieza viaja como variable de entorno.
L5_MONTAJE = -v $(abspath orchestration):/orq:ro -v $(abspath ../laboratorio):/laboratorio:ro
l5-comprobar: export L5_PIEZA = $(PIEZA)
l5-comprobar: comprobar-env ## L5: prueba las piezas de la orquestación (PIEZA=traductor|planes|reloj: solo una) y dice OK, sin completar o FALLA
	$(ELT_RUN) --no-deps -e PYTHONPATH=/orq/src -e PYTHONDONTWRITEBYTECODE=1 -e L5_PIEZA $(L5_MONTAJE) elt python /laboratorio/l05/comprobar.py

l5-nodo: export L5_NODO = $(NODO)
l5-nodo: comprobar-env ## L5: imprime un nodo del manifest de dbt de la imagen, lo que recibe el traductor (NODO=stg_pms__reservas)
	@$(ELT_RUN) --no-deps -e PYTHONPATH=/orq/src -e PYTHONDONTWRITEBYTECODE=1 -e L5_NODO $(L5_MONTAJE) elt python /laboratorio/l05/nodo.py

# Laboratorio L6: el comprobador de la parte guiada (../laboratorio/l06/comprobar.py) ejecuta las
# pruebas de las tres piezas de la capa gobierno sobre el código del clon, montado como en el L5,
# y revisa la forma de las pruebas de origen: dbt/pruebas y dbt/models se montan de solo lectura
# para leerlas. Sin reconstruir la imagen ni ejecutar cargas ni dbt. La pieza viaja como variable.
L6_MONTAJE = $(L5_MONTAJE) -v $(abspath dbt/pruebas):/dbt-pruebas:ro -v $(abspath dbt/models):/dbt-models:ro
l6-comprobar: export L6_PIEZA = $(PIEZA)
l6-comprobar: comprobar-env ## L6: prueba las piezas del gobierno (PIEZA=esquema|privacidad|versiones|origen: solo una) y dice OK, sin completar o FALLA
	$(ELT_RUN) --no-deps -e PYTHONPATH=/orq/src -e PYTHONDONTWRITEBYTECODE=1 -e L6_PIEZA $(L6_MONTAJE) elt python /laboratorio/l06/comprobar.py

# Laboratorio L7: el comprobador de la parte guiada (../laboratorio/l07/comprobar.py). PIEZA=lakehouse
# prueba el exportador sobre el código del clon, montado como en el L5, sin reconstruir la imagen ni
# arrancar las bases. metrica y vault (y todas, sin PIEZA) necesitan dbt y el almacén: reconstruyen
# la imagen si el árbol cambió y montan de solo lectura el proyecto dbt y la definición del clon, que
# el comprobador copia a un temporal y usa en vez de los de la imagen (si la imagen no se pudo
# reconstruir, lo avisa comparando el contenido montado con el de la imagen). La pieza viaja como
# variable.
L7_DBT = models macros pruebas seeds snapshots dbt_project.yml
L7_MONTAJE = $(L5_MONTAJE) $(foreach d,$(L7_DBT),-v $(abspath dbt/$(d)):/clon/dbt/$(d):ro) -v $(abspath definicion):/clon/definicion:ro
l7-comprobar: export L7_PIEZA = $(PIEZA)
l7-comprobar: comprobar-env $(if $(filter lakehouse,$(PIEZA)),,imagen) ## L7: comprueba las piezas (PIEZA=lakehouse|metrica|vault: solo una) y dice OK, sin completar o FALLA
ifeq ($(PIEZA),lakehouse)
	$(ELT_RUN) --no-deps -e PYTHONPATH=/orq/src -e PYTHONDONTWRITEBYTECODE=1 -e L7_PIEZA $(L5_MONTAJE) elt python /laboratorio/l07/comprobar.py
else
	$(ELT_RUN) -e DBT_TARGET=prod -e PYTHONPATH=/orq/src -e PYTHONDONTWRITEBYTECODE=1 -e L7_PIEZA $(L7_MONTAJE) elt python /laboratorio/l07/comprobar.py
endif

# Laboratorio L8: el comprobador de la parte guiada (../laboratorio/l08/comprobar.py). Monta de solo
# lectura platform/ai del clon entero en /ia (código, conjunto fijo, conjunto propio, sinónimos y
# pruebas), por delante del paquete de la imagen (PYTHONPATH). PIEZA=anomalias o prevision ejecuta
# las pruebas de la pieza sobre el código del clon sin reconstruir la imagen ni arrancar las bases;
# texto_sql (y todas, sin PIEZA) necesita la capa semántica y el almacén: reconstruye la imagen si el
# árbol cambió. La pieza viaja como variable.
L8_MONTAJE_CODIGO = $(L5_MONTAJE) -v $(abspath ai):/ia:ro
l8-comprobar: export L8_PIEZA = $(PIEZA)
l8-comprobar: comprobar-env $(if $(filter anomalias prevision,$(PIEZA)),,imagen) ## L8: comprueba las piezas (PIEZA=anomalias|prevision|texto_sql: solo una) y dice OK, sin completar o FALLA
ifneq ($(filter anomalias prevision,$(PIEZA)),)
	$(ELT_RUN) --no-deps -e PYTHONPATH=/ia/src:/orq/src -e PYTHONDONTWRITEBYTECODE=1 -e L8_PIEZA $(L8_MONTAJE_CODIGO) elt python /laboratorio/l08/comprobar.py
else
	$(ELT_RUN) -e DBT_TARGET=prod -e PYTHONPATH=/ia/src:/orq/src -e PYTHONDONTWRITEBYTECODE=1 -e L8_PIEZA $(L8_MONTAJE_CODIGO) elt python /laboratorio/l08/comprobar.py
endif

# Laboratorio L9: el comprobador de la parte guiada (../laboratorio/l09/comprobar.py) en el
# contenedor elt, con el laboratorio, viz/superset y db/dwh del clon montados de solo lectura (lee
# paneles_propios.yml con el construir.py del clon y db/dwh/laboratorio/rls_hotel.sql). PIEZA=panel
# no arranca las bases; si su parte estática está bien, aplica y comprueba Superset en vivo
# (aplicar_superset.sh --comprobar y --medir como experiencia), con la salida a un temporal y solo
# su veredicto en pantalla. PIEZA=alerta ejecuta su consulta como bi_reader en solo lectura.
# PIEZA=rls usa el administrador del almacén, pasado por nombre desde .env (como psql-dwh), dentro
# de una transacción que se revierte. Sin PIEZA, las tres. La pieza viaja como variable.
L9_MONTAJE = -v $(abspath ../laboratorio):/laboratorio:ro -v $(abspath viz/superset):/viz:ro -v $(abspath db/dwh):/dwh:ro
L9_COMPROBAR = -e PYTHONDONTWRITEBYTECODE=1 -e L9_PIEZA $(L9_MONTAJE) elt python /laboratorio/l09/comprobar.py
L9_VIVO = estado=$$($(COMPOSE) ps --status running --format '{{.Health}}' superset 2>/dev/null); \
  if [ "$$estado" != healthy ]; then echo "Superset no está en marcha: make -C platform up"; exit 1; fi; \
  salida=$$(mktemp); trap 'rm -f "$$salida"' EXIT; \
  if COMPOSE="$(COMPOSE)" ./scripts/aplicar_superset.sh --comprobar >"$$salida" 2>&1; then \
    COMPOSE="$(COMPOSE)" ./scripts/aplicar_superset.sh --medir --como experiencia --limite 20 >>"$$salida" 2>&1; fi; \
  $(ELT_RUN) --no-deps -e PYTHONDONTWRITEBYTECODE=1 $(L9_MONTAJE) elt python /laboratorio/l09/comprobar.py --vivo <"$$salida"
l9-comprobar: export L9_PIEZA = $(PIEZA)
l9-comprobar: comprobar-env ## L9: comprueba las piezas (PIEZA=panel|rls|alerta: solo una) y dice OK, sin completar o FALLA
ifeq ($(PIEZA),panel)
	@$(ELT_RUN) --no-deps $(L9_COMPROBAR) && { $(L9_VIVO); }
else ifeq ($(PIEZA),alerta)
	@$(ELT_RUN) $(L9_COMPROBAR)
else ifeq ($(PIEZA),rls)
	@set -a; . ./.env; set +a; $(ELT_RUN) -e DWH_USER -e DWH_PASSWORD $(L9_COMPROBAR)
else ifneq ($(PIEZA),)
	@$(ELT_RUN) --no-deps $(L9_COMPROBAR)
else
	@r=0; $(MAKE) --no-print-directory l9-comprobar PIEZA=panel || r=1; \
	$(MAKE) --no-print-directory l9-comprobar PIEZA=rls || r=1; \
	$(MAKE) --no-print-directory l9-comprobar PIEZA=alerta || r=1; exit $$r
endif

# Laboratorio L10: el comprobador de la parte guiada (../laboratorio/l10/comprobar.py) en el
# contenedor dash, con el laboratorio y platform/viz/dash del clon montados de solo lectura y
# PYTHONPATH=/dash/src por delante del paquete de la imagen (no hace falta make dash). Cada pieza,
# en dos fases: sin arrancar las bases (--no-deps), sus marcas «# COMPLETA:» y sus pruebas con
# datos sintéticos; si da OK, con el almacén (--vivo), la pieza con los datos de la plataforma,
# como bi_reader (la variable que ya tiene el servicio dash). Sin PIEZA, las tres. La pieza viaja
# como variable.
L10_MONTAJE = -v $(abspath ../laboratorio):/laboratorio:ro -v $(abspath viz/dash):/dash:ro
L10_COMPROBAR = -e PYTHONPATH=/dash/src -e PYTHONDONTWRITEBYTECODE=1 -e L10_PIEZA $(L10_MONTAJE) dash python /laboratorio/l10/comprobar.py
l10-comprobar: export L10_PIEZA = $(PIEZA)
l10-comprobar: comprobar-env ## L10: comprueba las piezas (PIEZA=bala|sensibilidad|informe: solo una) y dice OK, sin completar o FALLA
ifneq ($(PIEZA),)
	@$(ELT_RUN) --no-deps $(L10_COMPROBAR) && $(ELT_RUN) $(L10_COMPROBAR) --vivo
else
	@r=0; $(MAKE) --no-print-directory l10-comprobar PIEZA=bala || r=1; \
	$(MAKE) --no-print-directory l10-comprobar PIEZA=sensibilidad || r=1; \
	$(MAKE) --no-print-directory l10-comprobar PIEZA=informe || r=1; exit $$r
endif

# Laboratorio L11: el comprobador de la parte guiada (../laboratorio/l11/comprobar.py) en el
# contenedor elt, con el laboratorio y platform/accion del clon montados de solo lectura y
# PYTHONPATH=/accion/src por delante del paquete de la imagen (no hace falta reconstruirla). Cada
# pieza, en dos fases: sin arrancar las bases (--no-deps), sus marcas «# COMPLETA:» y sus pruebas
# con datos sintéticos (alerta revisa además alertas_propias.yml); si da OK, con el almacén
# (--vivo), la pieza con los datos de la plataforma, como bi_reader, y tu PMS de prácticas en
# solo lectura (las variables que ya tiene el servicio elt). Nunca escribe. Sin PIEZA, las tres.
# La pieza viaja como variable.
L11_MONTAJE = -v $(abspath ../laboratorio):/laboratorio:ro -v $(abspath accion):/accion:ro
L11_COMPROBAR = -e PYTHONPATH=/accion/src -e PYTHONDONTWRITEBYTECODE=1 -e L11_PIEZA $(L11_MONTAJE) elt python /laboratorio/l11/comprobar.py
l11-comprobar: export L11_PIEZA = $(PIEZA)
l11-comprobar: comprobar-env ## L11: comprueba las piezas (PIEZA=alerta|accion|impacto: solo una) y dice OK, sin completar o FALLA
ifneq ($(PIEZA),)
	@$(ELT_RUN) --no-deps $(L11_COMPROBAR) && $(ELT_RUN) $(L11_COMPROBAR) --vivo
else
	@r=0; $(MAKE) --no-print-directory l11-comprobar PIEZA=alerta || r=1; \
	$(MAKE) --no-print-directory l11-comprobar PIEZA=accion || r=1; \
	$(MAKE) --no-print-directory l11-comprobar PIEZA=impacto || r=1; exit $$r
endif

ENTORNO ?= prod
# make pipeline: carga y almacén; con la capa de IA, también las reseñas (la última definición manda).
PIPELINE = atlantida-dbt pipeline
PIPELINE = atlantida-ia pipeline

dbt: comprobar-env imagen ## Ejecuta dbt en el DWH (ARGS="build"; ENTORNO=dev para probar en los esquemas dev_*)
	$(if $(filter-out prod dev,$(ENTORNO)),$(error ENTORNO debe ser prod o dev),)
	$(ELT_RUN) -e DBT_TARGET=$(ENTORNO) $(if $(MOTOR_EL),-e MOTOR_EL=$(MOTOR_EL),) elt atlantida-dbt dbt $(ARGS)

pipeline: comprobar-env imagen roles-pms ## Carga incremental y almacén, y reseñas si hay IA (repetible sin duplicar; ORIGEN=pms|api; REINICIAR=1)
	$(ELT_RUN) -e DBT_TARGET=prod $(if $(ORIGEN),-e ORIGEN_PMS=$(ORIGEN),) elt $(PIPELINE) $(if $(REINICIAR),--reiniciar,)
	@$(MAKE) --no-print-directory superset-si-procede


superset: comprobar-env ## Aplica los paneles de Superset como código (paneles.yml; lo hacen up, pipeline e historico)
	@COMPOSE="$(COMPOSE)" ./scripts/aplicar_superset.sh

# Superset sano: aplica (si aún faltan marts, aplicar.py lo dice, retira lo que salió de
# paneles.yml y sale con 0; con 1 si esa retirada falla). Con el almacén parado sale con 1, porque
# Superset guarda ahí sus metadatos y la retirada falla: lo dice y basta repetir make superset
# cuando el almacén responda. Parado, arrancando o
# enfermo: lo dice y sigue con 0, sin hacer fallar a up, pipeline ni historico. Solo falla si
# Superset está sano y la aplicación o la retirada no se completan (error de la API o de
# seguridad): lo anterior (datos cargados) queda hecho y basta repetir make superset.
superset-si-procede:
	@estado=$$($(COMPOSE) ps --status running --format '{{.Health}}' superset 2>/dev/null); \
	case "$$estado" in \
	  healthy) $(MAKE) --no-print-directory superset || { \
	    echo "Los datos están cargados; solo falló aplicar los paneles de Superset: corrige la causa y repite make superset." >&2; \
	    exit 1; } ;; \
	  "") echo "Superset no está en marcha (make up): los paneles se aplicarán al arrancarlo." ;; \
	  unhealthy) echo "AVISO: Superset no está sano (docker compose logs superset); cuando lo esté, aplica los paneles con make superset." ;; \
	  *) echo "Superset aún está arrancando ($$estado): aplica los paneles con make superset cuando esté sano." ;; \
	esac

# Dash (la aplicación de la dirección): la imagen instala el paquete sin modo editable, así que lo
# que cambias en platform/viz/dash no llega a la aplicación hasta reconstruirla. make dash
# reconstruye solo la imagen de Dash (con tu código, aunque no esté confirmado) y reinicia el
# servicio; make l10-comprobar no la necesita (monta tu código). La última línea dice si Dash
# cambió: compose solo recrea el contenedor si la imagen es otra. BUILDX_NO_DEFAULT_ATTESTATIONS=1
# quita la atestación de procedencia, que cambia en cada construcción y, con el almacén de
# containerd, cambiaría el ID de una imagen sin cambios.
dash: comprobar-env ## Reconstruye Dash con tu código y lo reinicia: hace falta tras cambiar una pieza (l10-comprobar no la necesita: monta tu código)
	@antes=$$($(COMPOSE) ps -q dash 2>/dev/null || true); \
	FORZAR="$(FORZAR)" COMPOSE_TODOS="$(TODOS)" BUILDX_NO_DEFAULT_ATTESTATIONS=1 IMAGEN_SOLO=dash ./scripts/imagen.sh || exit $$?; \
	$(COMPOSE) up -d --wait dash || exit $$?; \
	if [ -n "$$antes" ] && [ "$$antes" = "$$($(COMPOSE) ps -q dash 2>/dev/null)" ]; then \
	  echo "Dash al día, sin reconstruir: ya tenía tu código (si cambiaste una pieza, guarda el fichero y repite make dash)."; \
	else \
	  echo "Dash reconstruido con tu código y reiniciado: recarga la página."; \
	fi

# Perfil informes (opcional; make up no lo arranca; antes, make up): redis y mailpit se descargan
# la primera vez.
informes: comprobar-env ## Alertas e informes de Superset: Celery, Redis y correo local en Mailpit, en el puerto MAILPIT_PORT de .env (la orden da su dirección; ~0,5 GB más)
	$(COMPOSE) --profile informes up -d --wait redis mailpit superset-worker superset-beat
	@$(MAKE) --no-print-directory superset
	@$(COMPOSE) --profile informes port mailpit 8025 | sed 's|^|Alertas e informes en marcha: los correos se leen en Mailpit, http://|'

informes-parar: ## Detiene el perfil informes (alertas e informes de Superset)
	-$(COMPOSE) --profile informes stop superset-worker superset-beat redis mailpit

semantica: comprobar-env imagen ## Capa semántica (METRICAS=revpar,adr POR=anio|mes|dia HOTEL=1 por hotel DESDE=AAAA-MM-DD HASTA=AAAA-MM-DD EXPLICAR=1 muestra el SQL)
	$(ELT_RUN) -e DBT_TARGET=prod elt atlantida-dbt semantica --metricas $(METRICAS) --por $(POR)$(if $(HOTEL), --por-hotel,)$(if $(DESDE), --desde $(DESDE),)$(if $(HASTA), --hasta $(HASTA),)$(if $(EXPLICAR), --explicar,)

fuentes: ## Actualiza las instantáneas de fuentes externas (requiere Internet; AEMET_API_KEY opcional)
	@set -a; [ -f .env ] && . ./.env; set +a; cd .. && uv run atlantida-fuentes actualizar $(if $(FUENTE),--fuente $(FUENTE),)

AIRBYTE_CHART ?= 2.3.0

airbyte-instalar: ## Perfil full: instala abctl (versión fijada) y Airbyte en un Kubernetes local (≥ 16 GB de RAM)
	./el/airbyte/instalar_abctl.sh
	./el/airbyte/.bin/abctl local install --chart-version $(AIRBYTE_CHART) --low-resource-mode
	@echo "Copia a AIRBYTE_CLIENT_ID y AIRBYTE_CLIENT_SECRET de .env lo que muestra: ./el/airbyte/.bin/abctl local credentials"

airbyte-configurar: comprobar-env ## Perfil full: aplica la configuración de Airbyte como código (CDC del PMS al DWH)
	@nodo=$$(docker ps --filter name=airbyte-abctl-control-plane --format '{{.Names}}' | head -1); \
	[ -n "$$nodo" ] || { echo "Airbyte no está instalado (make airbyte-instalar)."; exit 1; }; \
	red=$$(docker inspect atlantida-pms-db-1 --format '{{range $$k, $$v := .NetworkSettings.Networks}}{{$$k}}{{end}}'); \
	docker network connect $$red $$nodo 2>/dev/null || true; \
	pms=$$(docker inspect atlantida-pms-db-1 --format "{{(index .NetworkSettings.Networks \"$$red\").IPAddress}}"); \
	dwh=$$(docker inspect atlantida-dwh-1 --format "{{(index .NetworkSettings.Networks \"$$red\").IPAddress}}"); \
	set -a; . ./.env; set +a; cd .. && AIRBYTE_PMS_HOST=$$pms AIRBYTE_DWH_HOST=$$dwh uv run atlantida-el airbyte aplicar

airbyte-sincronizar: comprobar-env ## Perfil full: lanza una sincronización de Airbyte (del PMS al DWH)
	@red=$$(docker inspect atlantida-pms-db-1 --format '{{range $$k, $$v := .NetworkSettings.Networks}}{{$$k}}{{end}}'); \
	pms=$$(docker inspect atlantida-pms-db-1 --format "{{(index .NetworkSettings.Networks \"$$red\").IPAddress}}"); \
	dwh=$$(docker inspect atlantida-dwh-1 --format "{{(index .NetworkSettings.Networks \"$$red\").IPAddress}}"); \
	set -a; . ./.env; set +a; cd .. && AIRBYTE_PMS_HOST=$$pms AIRBYTE_DWH_HOST=$$dwh uv run atlantida-el airbyte sincronizar

airbyte-quitar-ranura: comprobar-env ## Perfil full: borra la ranura de replicación (si no, el PMS acumula WAL; CONFIG=… la de ese fichero)
	@set -a; . ./.env; $(if $(CONFIG),[ -f $(KIT_L3)/.env ] && . $(KIT_L3)/.env;,) set +a; cd .. && uv run atlantida-el airbyte quitar-ranura $(if $(CONFIG),--config $(abspath $(CONFIG)),)

# Airbyte con otra configuración como código (CONFIG): la parte opcional del L3 carga con CDC la
# base proyecto_origen del kit (../laboratorio/l03/kit/airbyte.yml) en su base proyecto. Las
# direcciones AIRBYTE_ORIGEN_HOST y AIRBYTE_DESTINO_HOST son las de la base del kit en su red.
KIT_L3 = $(abspath ../laboratorio/l03/kit)
CONFIG ?=
airbyte-proyecto: comprobar-env ## Perfil full: aplica CONFIG (por omisión, la del kit del L3: CDC de proyecto_origen a proyecto)
	@nodo=$$(docker ps --filter name=airbyte-abctl-control-plane --format '{{.Names}}' | head -1); \
	[ -n "$$nodo" ] || { echo "Airbyte no está instalado (make airbyte-instalar)."; exit 1; }; \
	proyecto=$$(sed -n 's/^COMPOSE_PROJECT_NAME=//p' $(KIT_L3)/.env 2>/dev/null | tail -n1); \
	base=$$(docker ps --filter label=com.docker.compose.project=$${proyecto:-l03-proyecto} --filter label=com.docker.compose.service=base --format '{{.Names}}' | head -1); \
	[ -n "$$base" ] || { echo "La base del kit del L3 no está levantada (make base en laboratorio/l03/kit)."; exit 1; }; \
	red=$$(docker inspect $$base --format '{{range $$k, $$v := .NetworkSettings.Networks}}{{$$k}}{{end}}'); \
	docker network connect $$red $$nodo 2>/dev/null || true; \
	ip=$$(docker inspect $$base --format "{{(index .NetworkSettings.Networks \"$$red\").IPAddress}}"); \
	set -a; . ./.env; [ -f $(KIT_L3)/.env ] && . $(KIT_L3)/.env; set +a; cd .. && AIRBYTE_ORIGEN_HOST=$$ip AIRBYTE_DESTINO_HOST=$$ip uv run atlantida-el airbyte aplicar --config $(abspath $(or $(CONFIG),$(KIT_L3)/airbyte.yml))

JOB ?= pipeline_diario

orquestar: comprobar-env ## Lanza un job de Dagster por la cola (JOB=pipeline_diario|compset_semanal|cierre_mensual) y espera el resultado
	$(COMPOSE) exec -T -e DAGSTER_URL_PUBLICA=http://localhost:$(or $(DAGSTER_PORT),$(shell sed -n 's/^DAGSTER_PORT=//p' .env 2>/dev/null | head -n1),3000) dagster-codigo atlantida-orq lanzar --job $(JOB) --esperar

orquestar-ui: orquestar ## Igual que orquestar (la corrida se ve en la interfaz de Dagster, puerto 3000)

QUE ?= sensor

orquestar-activar: comprobar-env ## Activa en Dagster el sensor del reloj simulado (QUE=sensor) o las planificaciones (QUE=planificaciones)
	@COMPOSE="$(COMPOSE)" ./scripts/automatizacion.sh activar $(QUE)

ia: comprobar-env imagen ## IA: reseñas, imputación, previsión, anomalías y segmentación (sin LLM en lite; lo dice)
	$(ELT_RUN) -e DBT_TARGET=prod elt atlantida-ia todo

ia-modo: comprobar-env imagen ## Qué modo de IA se usaría (con o sin LLM) y por qué
	$(ELT_RUN) elt atlantida-ia modo

ia-modelo: comprobar-env ## Perfil ai: descarga el modelo de Ollama (OLLAMA_MODEL) y comprueba su digest
	@[ "$(PROFILE)" = ai ] || { echo "Usa PROFILE=ai (make up PROFILE=ai antes)."; exit 1; }
	@set -a; . ./.env; set +a; $(COMPOSE) exec -T ollama ollama pull "$${OLLAMA_MODEL:-qwen2.5:0.5b}"
	$(ELT_RUN) elt atlantida-ia modo

PREGUNTAS ?=
# Con PREGUNTAS=<fichero de ai/evaluacion> (laboratorio L8) evalúa ese conjunto propio con los
# sinónimos del clon, de solo lectura, y no publica nada. El nombre viaja como variable de entorno
# (como PREGUNTA): el shell nunca lo interpreta; con «/» o «..» se rechaza antes de arrancar nada.
# (los prerrequisitos heredan la variable exportada: se comprueba antes de comprobar-env e imagen).
ia-evaluar: export PREGUNTAS_L8 = $(if $(findstring /,$(PREGUNTAS))$(findstring ..,$(PREGUNTAS)),$(error PREGUNTAS: solo el nombre de un fichero de platform/ai/evaluacion, sin «/» ni «..»),$(PREGUNTAS))
ia-evaluar: comprobar-env imagen ## Evalúa el texto a SQL (y el LLM, si lo hay) y publica las métricas (PREGUNTAS=fichero: conjunto propio, sin publicar)
	$(if $(PREGUNTAS_L8),$(ELT_RUN) -e DBT_TARGET=prod -e IA_SINONIMOS=/clon/sinonimos.yml -v $(abspath ai/evaluacion):/clon/evaluacion:ro -v $(abspath ai/src/atlantida_ia/sinonimos.yml):/clon/sinonimos.yml:ro elt atlantida-ia evaluar-texto-sql --preguntas "/clon/evaluacion/$$PREGUNTAS_L8",$(ELT_RUN) -e DBT_TARGET=prod elt atlantida-ia evaluar-texto-sql)

P ?=
# La pregunta viaja como variable de entorno (export de make): el shell nunca la interpreta, así que
# comillas, $(...) o ; en el texto no ejecutan nada.
preguntar: export PREGUNTA = $(P)
preguntar: comprobar-env imagen ## Pregunta de negocio en lenguaje natural (P="¿Cuál fue el RevPAR por hotel en 2025?")
	@[ -n "$$PREGUNTA" ] || { echo 'Uso: make preguntar P="¿Cuál fue el RevPAR por hotel en 2025?"'; exit 1; }
	$(ELT_RUN) -e DBT_TARGET=prod -e PREGUNTA elt atlantida-ia preguntar --desde-entorno

MES ?=
# El mes viaja como variable de entorno (como LOTE): el texto no se interpreta en el shell.
alertas accion: export MES_ALERTAS = $(MES)
alertas: comprobar-env imagen ## Evalúa las alertas de atlantida.yml y las registra en meta.alerta (MES=AAAA-MM: un mes cerrado)
	$(ELT_RUN) elt atlantida-accion alertas $(if $(MES),--mes "$$MES_ALERTAS",)

accion: comprobar-env imagen roles-pms ## Alertas y su acción de reverse ETL en tu PMS (con ORIGEN_PMS=api, tu PMS de prácticas; simulada; ESCRIBIR=1 para escribir; MES=AAAA-MM)
	$(ELT_RUN) elt atlantida-accion aplicar $(if $(ESCRIBIR),--escribir,) $(if $(MES),--mes "$$MES_ALERTAS",)

LOTE ?=
# El lote viaja como variable de entorno (export de make): el shell lo pasa entre comillas sin
# interpretarlo, así que comillas, $$(...) o ; en el texto no ejecutan nada.
revertir: export LOTE_REVERTIR = $(LOTE)
revertir: comprobar-env imagen ## Revierte un lote del reverse ETL (LOTE=<lote de make accion-estado>; ESCRIBIR=1; OLVIDAR=1 tras una resiembra)
	@[ -n "$$LOTE_REVERTIR" ] || { echo 'Uso: make revertir LOTE=<lote de make accion-estado> ESCRIBIR=1'; exit 1; }
	$(ELT_RUN) elt atlantida-accion revertir --lote "$$LOTE_REVERTIR" $(if $(ESCRIBIR),--escribir,) $(if $(OLVIDAR),--olvidar,)

accion-estado: comprobar-env imagen ## Lotes que el reverse ETL ha escrito en el PMS
	$(ELT_RUN) elt atlantida-accion estado

impacto: comprobar-env imagen ## Mide el impacto de las acciones (antes/después, control, DiD) en meta.accion_evaluacion
	$(ELT_RUN) -e DBT_TARGET=prod elt atlantida-accion impacto

REGLA ?=
# Sin mes ni ámbito: solo la regla, tal como está en alertas_propias.yml (viaja como variable de
# entorno, como LOTE).
alertas-historial: export REGLA_HISTORIAL = $(REGLA)
alertas-historial: comprobar-env imagen ## Paso 3 del L11: cuántas veces salta tu regla de alertas_propias.yml en los meses cerrados y su fatiga (REGLA=<id>; solo «salta en k de n»)
	@[ -n "$$REGLA_HISTORIAL" ] || { echo 'Uso: make alertas-historial REGLA=<id de una regla de alertas_propias.yml>'; exit 1; }
	$(ELT_RUN) elt atlantida-accion historial --regla "$$REGLA_HISTORIAL"

accion-ejercicio: comprobar-env imagen roles-pms ## Paso 4 del L11: un lote de A1 forzado para practicar el reverse ETL en tu PMS de prácticas (simulado; ESCRIBIR=1 para escribir); no es una alerta ni cuenta en el impacto
	$(ELT_RUN) elt atlantida-accion ejercicio $(if $(ESCRIBIR),--escribir,)

# ORIGEN_PMS, PMS_PRACTICAS_DB y PMS_DB de la línea de órdenes mandan sobre platform/.env, como en
# docker compose y en las demás órdenes: se guardan antes de leer el .env y se reponen después.
ENV_PRACTICAS = for v in ORIGEN_PMS PMS_PRACTICAS_DB PMS_DB; do [ -z "$${!v+x}" ] || declare "l11_$$v=$${!v}"; done; \
	set -a; [ -f .env ] && . ./.env; \
	for v in ORIGEN_PMS PMS_PRACTICAS_DB PMS_DB; do w=l11_$$v; [ -z "$${!w+x}" ] || declare "$$v=$${!w}"; done; set +a; \
	PMS_PRACTICAS_DB=$$(echo $${PMS_PRACTICAS_DB:-pms_practicas});
# Las guardas del PMS de prácticas (practicas.py) antes de conectar con nada: con ORIGEN_PMS=pms
# solo con FORZAR=1; el nombre casa con ^pms_practicas(_[a-z0-9]+)?$ y no es PMS_DB.
GUARDA_PRACTICAS = o=$$(echo "$${ORIGEN_PMS:-pms}" | tr -d ' ' | tr '[:upper:]' '[:lower:]'); \
	case "$$o" in pms|api) ;; *) echo "ERROR: ORIGEN_PMS debe ser pms o api: corrígelo en platform/.env o en la línea de órdenes." >&2; exit 1;; esac; \
	if [ "$$o" = pms ] && [ -z "$(FORZAR)" ]; then echo "ERROR: Tienes un PMS local (ORIGEN_PMS=pms): el reverse ETL escribe en él y no necesitas un PMS de prácticas. Si de verdad quieres uno aparte, añade FORZAR=1 (nunca toca PMS_DB)." >&2; exit 1; fi; \
	if ! [[ "$$PMS_PRACTICAS_DB" =~ ^pms_practicas(_[a-z0-9]+)?$$ ]]; then echo "ERROR: PMS_PRACTICAS_DB no es un nombre de PMS de prácticas: usa pms_practicas (o pms_practicas_<sufijo>, en minúsculas y cifras) en platform/.env o en la línea de órdenes." >&2; exit 1; fi; \
	if [ "$$PMS_PRACTICAS_DB" = "$$(echo $${PMS_DB:-pms})" ]; then echo "ERROR: PMS_PRACTICAS_DB no puede ser PMS_DB: el PMS de prácticas es una base aparte. Usa pms_practicas en platform/.env." >&2; exit 1; fi;

# El DDL viaja por la entrada (como migrar_dwh.sh); el rol pms_reverse y su RLS, con el mismo guion
# que en el PMS completo, en la base de prácticas (PMS_REVERSE_DB solo aquí, nunca en .env).
# La guarda va como requisito antes de roles-pms (M1 de la T12): una orden rechazada no pone al
# día ningún rol ni imprime «Rol … listo»; la receta la repite (sin coste) por si se usa -o.
guarda-practicas:
	@$(ENV_PRACTICAS) $(GUARDA_PRACTICAS) true

pms-practicas: comprobar-env guarda-practicas imagen roles-pms ## Crea tu PMS de prácticas para el reverse ETL desde la copia del PMS en el almacén (tras make pipeline; rehacerlo pide OLVIDAR=1 al revertir lotes antiguos)
	@$(ENV_PRACTICAS) $(GUARDA_PRACTICAS) \
	$(ELT_RUN) elt atlantida-accion pms-practicas --ddl - $(if $(FORZAR),--forzar,) < db/pms-practicas/00-practicas.sql && COMPOSE="$(TODOS)" PMS_REVERSE_DB=$${PMS_PRACTICAS_DB:-pms_practicas} ./scripts/rol_pms.sh pms-reverse-rol >/dev/null

# La consola solo se abre en una base que lleve la marca de prácticas (la consulta no lee la entrada).
psql-pms-practicas: ## Consola SQL de tu PMS de prácticas (también make psql-pms-practicas < consulta.sql)
	@$(ENV_PRACTICAS) $(GUARDA_PRACTICAS) \
	m=$$($(COMPOSE) exec -T pms-db psql -U "$${PMS_USER:-pms}" -d "$$PMS_PRACTICAS_DB" -tAqc "select count(*) from practicas.marca where epoca like 'practicas:%'" </dev/null 2>/dev/null | tr -d '[:space:]'); \
	if ! [[ "$$m" =~ ^[1-9][0-9]*$$ ]]; then echo "ERROR: PMS_PRACTICAS_DB no es un PMS de prácticas con su marca (o no existe, o la plataforma no está levantada): no abro su consola. Créalo con make pms-practicas (tras make up y make pipeline)." >&2; exit 1; fi; \
	$(COMPOSE) exec $(SIN_TTY) pms-db psql -U "$${PMS_USER:-pms}" -d "$${PMS_PRACTICAS_DB:-pms_practicas}"

orquestar-parar: comprobar-env ## Detiene en Dagster el sensor del reloj simulado y todas las planificaciones
	@COMPOSE="$(COMPOSE)" ./scripts/automatizacion.sh parar $(if $(filter alertas,$(QUE)),alertas,)

# Con las alertas, su sensor (la ayuda de make help es la última línea de cada orden).
orquestar-activar: ## Activa en Dagster el sensor del reloj simulado (QUE=sensor), las planificaciones (QUE=planificaciones) o el sensor de alertas (QUE=alertas)
orquestar-parar: ## Detiene en Dagster los sensores (reloj y alertas) y todas las planificaciones (QUE=alertas: solo el de alertas)

gobierno: comprobar-env imagen ## Publica en meta el diccionario de datos, los propietarios y las versiones de KPI
	$(ELT_RUN) elt atlantida-orq gobierno

lakehouse: comprobar-env imagen ## Exporta los marts a Parquet y DuckDB y los copia a platform/lakehouse/actual
	$(ELT_RUN) elt atlantida-orq exportar
	@mkdir -p lakehouse
	$(ELT_RUN) --user "$$(id -u):$$(id -g)" -v "$(CURDIR)/lakehouse:/salida" elt atlantida-orq copiar-lakehouse --origen /datos/lakehouse/actual --destino /salida
	@echo "Lakehouse en platform/lakehouse/actual (atlantida.duckdb y parquet/)."

OM_INGESTA ?= docker.getcollate.io/openmetadata/ingestion:2.0.4

docs: comprobar-env imagen ## Documentación de dbt (catálogo y linaje) en platform/lakehouse/docs/index.html
	$(ELT_RUN) elt sh -c 'atlantida-dbt dbt docs generate --static && \
	  cp target/catalog.json "$$DBT_ESTADO_PROD"/ && mkdir -p /datos/lakehouse/docs && \
	  cp target/static_index.html /datos/lakehouse/docs/index.html'
	@mkdir -p lakehouse
	$(ELT_RUN) --user "$$(id -u):$$(id -g)" -v "$(CURDIR)/lakehouse:/salida" elt \
	  sh -c 'rm -rf /salida/docs && cp -r /datos/lakehouse/docs /salida/'
	@echo "Documentación de dbt en platform/lakehouse/docs/index.html (ábrela en el navegador)."

openmetadata-instalar: ## Perfil full: instala OpenMetadata 2.0.4 (quickstart verificado; >= 8 GB de RAM libres)
	./catalogo/openmetadata/instalar.sh

openmetadata-ingestar: comprobar-env ## Perfil full: el DWH y dbt en OpenMetadata (antes: make docs y OPENMETADATA_JWT)
	@set -a; . ./.env; set +a; \
	[ -n "$$OPENMETADATA_JWT" ] || { echo "Falta OPENMETADATA_JWT en .env (token del ingestion-bot de OpenMetadata)."; exit 1; }; \
	red=$$(docker inspect "$$($(COMPOSE) ps -q dwh)" --format '{{range $$k, $$v := .NetworkSettings.Networks}}{{$$k}}{{end}}'); \
	for flujo in ingesta_dwh ingesta_dbt; do \
	  docker run --rm --network "$$red" --add-host host.docker.internal:host-gateway \
	    -e BI_READER_PASSWORD -e DWH_DB -e OPENMETADATA_URL -e OPENMETADATA_JWT \
	    -v "$(CURDIR)/catalogo/openmetadata:/config:ro" -v "$${COMPOSE_PROJECT_NAME}_dbt-estado:/datos/estado:ro" \
	    --entrypoint metadata $(OM_INGESTA) ingest -c /config/$$flujo.yml || exit 1; \
	done

openmetadata-quitar: ## Perfil full: detiene OpenMetadata (conserva sus datos)
	docker compose -p atlantida-om -f catalogo/openmetadata/.om/docker-compose.yml down

.PHONY: help comprobar-env imagen up migrar down reset ps psql-pms psql-dwh smoke roles-pms el
.PHONY: fuentes
.PHONY: dbt pipeline docs
.PHONY: semantica
.PHONY: superset superset-si-procede
.PHONY: dash
.PHONY: informes informes-parar
.PHONY: el-estado l3-cargador l3-comprobar
.PHONY: l4-comprobar
.PHONY: l5-comprobar l5-nodo
.PHONY: l6-comprobar
.PHONY: l7-comprobar
.PHONY: l8-comprobar
.PHONY: l9-comprobar
.PHONY: l10-comprobar
.PHONY: l11-comprobar
.PHONY: airbyte-instalar airbyte-configurar airbyte-sincronizar airbyte-quitar-ranura airbyte-proyecto
.PHONY: orquestar orquestar-ui orquestar-activar orquestar-parar
.PHONY: gobierno
.PHONY: lakehouse
.PHONY: openmetadata-instalar openmetadata-ingestar openmetadata-quitar
.PHONY: ia ia-modo ia-modelo ia-evaluar preguntar
.PHONY: alertas accion revertir accion-estado impacto pms-practicas psql-pms-practicas
.PHONY: alertas-historial accion-ejercicio guarda-practicas

# Órdenes de capas que esta copia no tiene (la edición del alumnado llega por etapas): de quién es
# o con qué laboratorio llega. En la edición completa existen todas y esta regla no se usa con
# ellas; con una orden que no existe en ninguna edición, make sigue fallando.
ORDENES_DE_CAPA := seed:profesor reseed:profesor vivo:profesor vivo-parar:profesor servir:profesor \
  servir-parar:profesor historico:profesor servidor-up:profesor servidor-certificado:profesor servidor-parar:profesor \
  servidor-estado:profesor servidor-copia:profesor dbt:L4 pipeline:L4 semantica:L7 docs:L4 lakehouse:L7 \
  orquestar:L5 orquestar-ui:L5 orquestar-activar:L5 orquestar-parar:L5 gobierno:L6 ia:L8 ia-modo:L8 \
  ia-modelo:L8 ia-evaluar:L8 preguntar:L8 superset:L9 informes:L9 informes-parar:L9 alertas:L11 \
  accion:L11 accion-estado:L11 revertir:L11 impacto:L11 airbyte-instalar:L3 airbyte-configurar:L3 \
  airbyte-sincronizar:L3 airbyte-quitar-ranura:L3 airbyte-proyecto:L3 el-estado:L3 l3-cargador:L3 \
  l3-comprobar:L3 l4-comprobar:L4 l5-comprobar:L5 l5-nodo:L5 l6-comprobar:L6 openmetadata-instalar:L6 \
  openmetadata-ingestar:L6 openmetadata-quitar:L6 l7-comprobar:L7 l8-comprobar:L8 l9-comprobar:L9 dash:L10 l10-comprobar:L10 alertas-historial:L11 accion-ejercicio:L11 pms-practicas:L11 psql-pms-practicas:L11 l11-comprobar:L11
.DEFAULT:
	@d=$$(printf '%s\n' $(ORDENES_DE_CAPA) | sed -n 's/^$@://p'); \
	case "$$d" in \
	  "") echo "make: no hay ninguna orden «$@» (make help)"; exit 2;; \
	  profesor) echo "«make $@» es del profesor: tus datos de Atlántida llegan de su API (ORIGEN_PMS=api; ver platform/el/README.md)."; exit 2;; \
	  *) echo "«make $@» llega con el laboratorio $$d."; exit 2;; \
	esac
