"""IA de Atlántida Hoteles (capítulo 17): enriquecimiento de reseñas, imputación, previsión,
anomalías, segmentación y texto a SQL sobre la capa semántica. Los resultados van al esquema
ml; las métricas de evaluación, a ml.evaluacion_modelo y meta.modelo_ia."""

__version__ = "0.1.0"

# Aspectos de la experiencia que se extraen de las reseñas (contrato de ml.resena_aspecto).
ASPECTOS: tuple[str, ...] = (
    "limpieza",
    "ruido",
    "climatizacion",
    "comida",
    "personal",
    "ubicacion",
    "relacion_calidad_precio",
    "instalaciones",
)
# Polaridad en el almacén (smallint): negativa, neutra o positiva.
POLARIDAD: dict[str, int] = {"neg": -1, "neu": 0, "pos": 1}
