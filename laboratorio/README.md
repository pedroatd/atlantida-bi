# Laboratorios: kits para tu proyecto

Cada laboratorio del libro trabaja primero sobre la plataforma de Atlántida Hoteles y después pide
transferir lo aprendido a **tu propio proyecto**. Esta carpeta guarda los kits de esa transferencia:
cada uno es autónomo (no importa el código de la plataforma; el del L1 puede, además, perfilar tu clon de Atlántida si se lo indicas), trae plantillas con huecos que
completas tú y pruebas que te dicen cuándo has terminado. La solución de tu proyecto no está en
ningún kit: la construyes tú.

- [`l00/kit/`](l00/kit/README.md), **L0 · Puesta en marcha**: el diagnóstico de tu equipo y el
  repositorio de tu proyecto, con su ficha (`proyecto.yml`).
- [`l01/kit/`](l01/kit/README.md), **L1 · Explorar los datos**: el perfil de tus datos de origen,
  su diccionario de datos y tus hallazgos de calidad.
- [`l02/kit/`](l02/kit/README.md), **L2 · Fuentes externas**: el catálogo de tus fuentes externas,
  sus instantáneas versionadas y su paso al kit del L3.
- [`l03/kit/`](l03/kit/README.md), **L3 · Carga en crudo**: una base nueva y la carga en crudo
  (con dlt) de tus ficheros y de tu base operacional.


- [`l04/kit/`](l04/kit/README.md), **L4 · Modelo dimensional**: con dbt, sobre la carga del L3,
  *staging* con los datos personales seudonimizados, la historia SCD2 y tus dimensiones y hechos.



- [`l05/kit/`](l05/kit/README.md), **L5 · Orquestación**: con Dagster, la carga del L3 y el
  modelo del L4 como un solo grafo de assets, con su job, su planificación, reintentos y la
  vigilancia de *marts*.


- [`l06/kit/`](l06/kit/README.md), **L6 · Calidad y gobierno**: en tu proyecto dbt del L4,
  pruebas de las claves y de tus reglas, frescura de las fuentes, contratos de los *marts*, el
  esquema `meta` (propietarios y diccionario), la privacidad fuera de `raw` y los destinos `dev` y
  `prod`.


- [`l07/kit/`](l07/kit/README.md), **L7 · Capa semántica, lakehouse y Data Vault**: en tu
  proyecto dbt del L4, la *time spine*, los modelos semánticos y las métricas de tus KPI
  (MetricFlow), tus *marts* exportados a Parquet y DuckDB con consultas que dan lo mismo en los
  dos motores, y un *hub* y un satélite de Data Vault incrementales.


- [`l08/kit/`](l08/kit/README.md), **L8 · IA aplicada**: sobre una serie de tu proyecto, un
  detector de anomalías evaluado por inyección y un método de previsión evaluado con un
  *backtest* frente al estacional ingenuo; el conjunto de evaluación de un texto a SQL sobre tu
  capa semántica del L7, con doble referencia; y tu nota con las fichas, la base jurídica y la
  clasificación por el Reglamento de IA.


- [`l09/kit/`](l09/kit/README.md), **L9 · Cuadro de mando**: el panel de un actor de tu
  proyecto como código, con las reglas de diseño y sus consultas en solo lectura; la seguridad a
  nivel de fila sobre la dimensión que elijas, comprobada rol a rol en una transacción que se
  revierte; una alerta evaluada sobre tus periodos cerrados; y tu nota con el actor y la
  decisión, el diseño, la RLS y el umbral.


- [`l10/kit/`](l10/kit/README.md), **L10 · Cuadro de mando narrativo**: en tu proyecto, con las
  mismas piezas que la parte guiada, la bala de cada criterio principal en las unidades de su
  KPI, la sensibilidad de tu *what-if* a su supuesto y las cautelas del informe para la
  dirección; y tu nota con el actor, el supuesto y la idea principal del informe.


- [`l11/kit/`](l11/kit/README.md), **L11 · Cierre del ciclo**: en tu proyecto, con las mismas
  piezas que la parte guiada, tu regla de alerta en cada mes cerrado y su fatiga; el lote de tu
  acción, escrito y revertido en un destino de prácticas dentro del kit; y el impacto de tu
  acción con su tendencia previa, sus placebos y sus solapes, listo para la evaluación del L12;
  y tu nota con el margen, la reversión, el impacto y Goodhart.



- [`l12/kit/`](l12/kit/README.md), **L12 · Proyecto final**: la entrega de tu proyecto
  (`entrega.yml`, la definición, los resultados y la evaluación de tus acciones), su comprobación
  por grupos y la entrega de ejemplo.

El libro enlaza cada kit como descarga (`lNN-kit.zip`, con el número del laboratorio); también
puedes copiar la carpeta.
