# Nota del cuadro de mando: <tu proyecto>

Una página. Sustituye cada `<…>`; `nota_ejemplo.md` tiene una resuelta de otro dominio.
`make comprobar` busca las cuatro secciones de abajo, con su título, y que no les quede ningún
`<…>`. Es material para el proyecto final (L12, carpeta `cuadro-de-mando/`).

## Actor y decisión

<Quién mira el panel (su papel, no su nombre), con qué frecuencia y qué decisión concreta toma
con él: qué hace distinto según lo que ve. Por qué ese nivel (estratégico, táctico u operativo).>

## Diseño del panel

<Qué pregunta responde cada gráfico, por qué ese tipo (número, línea, barras o tabla) y por qué
ese orden de filas. Qué dejaste fuera y por qué. Qué kpi de tu capa semántica del L7 enseña.>

## RLS

<Tus respuestas, con tus tablas: ¿qué pasa con las filas que no son de ningún valor de la
dimensión (comunes a todos o sin valor)? ¿Cómo protegiste una tabla que no tiene la columna? ¿Por
qué el dueño de las tablas y un superusuario no se ven afectados, y qué cambia con FORCE ROW LEVEL
SECURITY? ¿Con qué rol se conecta tu herramienta de paneles y qué tendría que cambiar en esa
conexión para que la RLS sirva a cada usuario? ¿Dónde pondrías tu rls.sql para que persista
(make rls no deja nada) y que no lo borre la siguiente construcción de dbt?>

## Alerta

<Qué vigila, quién la recibe y qué hace al recibirla. El umbral y por qué, con el coste de cada
error: el de avisar sin motivo (falso positivo) y el de no avisar (falso negativo). Con qué
frecuencia esperas que salte, en cuántos de tus periodos cerrados saltaría (make alerta) y si
encaja con esa frecuencia o cansaría (fatiga).>
