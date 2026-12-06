# Superset 6.1 de Atlántida: la imagen oficial (por digest: la etiqueta se reconstruye) + el
# driver de PostgreSQL (la imagen lean no lo trae) + la configuración y «Superset como código».
# Superset exige SQLAlchemy < 2 y pandas < 2.2: vive en su imagen y nunca en el uv.lock del
# workspace. Contexto de construcción: la raíz del repositorio (ver .dockerignore).
FROM apache/superset:6.1.0-py312@sha256:477b16cf3c28bf573e6686605564bf1c680b5febac50c036d49566f5e59c4ca9
USER root
RUN uv pip install --no-cache --python /app/.venv/bin/python psycopg2-binary==2.9.13
# Paquete de idioma español: la imagen trae las traducciones sin compilar (solo messages.po) y la
# interfaz se quedaba en inglés; idioma.py escribe messages.json (navegador) y messages.mo.
COPY platform/viz/superset/idioma.py /tmp/idioma.py
# idioma.py cambia también los textos fijos de los ficheros estáticos (N/A, paginación, 404).
RUN /app/.venv/bin/python /tmp/idioma.py /app/superset/translations/es/LC_MESSAGES /app/superset/static/assets && rm /tmp/idioma.py
COPY platform/viz/superset/superset_config.py /app/pythonpath/superset_config.py
COPY platform/viz/superset/construir.py platform/viz/superset/sql_prohibido.py platform/viz/superset/aplicar.py platform/viz/superset/arrancar.sh platform/viz/superset/paneles.yml /app/atlantida/
COPY platform/viz/superset/generado/semantica.yml /app/atlantida/generado/semantica.yml
# La paleta de la plataforma viaja con la capa (copia de la del libro, que no sale en la edición
# del alumnado; tests/test_capas.py comprueba que son iguales).
COPY platform/viz/superset/paleta.json /app/atlantida/paleta.json
RUN chmod 0755 /app/atlantida/arrancar.sh && chown -R superset:superset /app/atlantida
USER superset
ENV SUPERSET_CONFIG_PATH=/app/pythonpath/superset_config.py SUPERSET_LOAD_EXAMPLES=no \
    SERVER_WORKER_AMOUNT=1 SERVER_THREADS_AMOUNT=8 GUNICORN_TIMEOUT=70
ARG REV=desconocida
LABEL org.opencontainers.image.revision=$REV
