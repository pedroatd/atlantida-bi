"""Fuente única del modelo oficial de reseñas. Todo el que necesite su nombre (la columna
`modelo` de ml.resena_*, dbt, el semáforo, las órdenes) o el modelo en sí lo pide aquí, nunca
escribe el nombre a mano:

    from atlantida_ia.modelos import oficial
    o = oficial()          # o.nombre, o.aspectos, o.tono
    modelo = o.cargar()    # ModeloClasico (o ModeloHibrido si aspectos y tono difieren)

La elección sale del artefacto versionado de la validación cruzada (evaluacion/vc_resenas.json),
que regenera `python -m atlantida_ia.validacion_cruzada --escribir` con la regla de decisión
prerregistrada. `oficial_publicado` lee la ficha oficial vigente de meta.modelo_ia (la que se
usó para escribir en ml), por si hay que comprobar que coinciden."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from .rutas import evaluacion_dir

TAREA = "resenas"


def ruta_eleccion() -> Path:
    return evaluacion_dir() / "vc_resenas.json"


@dataclass(frozen=True)
class Oficial:
    nombre: str
    aspectos: str  # candidato que da menciones y polaridad de los aspectos
    tono: str  # candidato que da el tono

    def version(self, aumento: bool | None = None) -> str:
        """La versión del modelo oficial (la que tendría ``cargar()``) sin entrenarlo: la
        calibración del semáforo queda fijada a ella en atlantida.yml (version_modelo)."""
        from .clasico import AUMENTO_OFICIAL, RASGOS_LEXICO, version_hibrido, version_modelo
        from .corpus import huella_corpus

        aumento = AUMENTO_OFICIAL if aumento is None else aumento
        huella = huella_corpus(conjuntos=("entrenamiento",))  # como modelo_clasico
        aspectos = version_modelo(huella, aumento, RASGOS_LEXICO[self.aspectos])
        if self.tono == self.aspectos:
            return aspectos
        return version_hibrido(aspectos, version_modelo(huella, aumento, RASGOS_LEXICO[self.tono]))

    def cargar(self, carpeta: Path | None = None, aumento: bool | None = None):
        """El modelo entrenado (de la caché si ya existe)."""
        from .clasico import AUMENTO_OFICIAL, RASGOS_LEXICO, ModeloHibrido, modelo_clasico

        aumento = AUMENTO_OFICIAL if aumento is None else aumento
        aspectos = modelo_clasico(aumento, RASGOS_LEXICO[self.aspectos], carpeta)
        if self.tono == self.aspectos:
            return aspectos
        return ModeloHibrido(aspectos, modelo_clasico(aumento, RASGOS_LEXICO[self.tono], carpeta))


def oficial(ruta: Path | None = None) -> Oficial:
    e = json.loads((ruta or ruta_eleccion()).read_text(encoding="utf-8"))["eleccion"]
    return Oficial(e["nombre"], e["aspectos"], e["tono"])


def oficial_publicado(c, tarea: str = TAREA) -> tuple[str, str] | None:
    """(modelo, versión) de la ficha oficial vigente en meta.modelo_ia, o None si no hay."""
    return c.execute(
        "select modelo, version from meta.modelo_ia where tarea = %s and oficial "
        "order by registrado_en desc limit 1",
        (tarea,),
    ).fetchone()
