"""Errores del cierre del ciclo: cada mensaje dice qué hacer."""


class ErrorAccion(Exception):
    """Error del cierre del ciclo (alertas, reverse ETL o impacto)."""


class ReverseEtlNoDisponible(ErrorAccion):
    """Con ORIGEN_PMS=api (la API del profesor es de solo lectura), tu PMS de prácticas no existe
    o no lleva su marca: el reverse ETL no tiene dónde escribir (make accion sale con 3)."""


class LoteRechazado(ErrorAccion):
    """Un lote que se salta porque su plan no se puede usar (la pieza del alumnado no está
    disponible o la guarda rechaza el plan): make accion sale con 1 (F14)."""


class PiezaNoDisponible(LoteRechazado):
    """Una pieza del laboratorio L11 (alerta, accion o impacto) está sin completar, falla o no se
    puede cargar: lo que la usa se salta (lote «saltada», fila «no_evaluable») con la nota de
    piezas.nota, que remite a make -C platform l11-comprobar PIEZA=<pieza>."""

    def __init__(self, pieza: str, motivo: str):
        from .piezas import nota

        self.pieza, self.motivo = pieza, motivo
        super().__init__(nota(pieza, motivo))


class PlanRechazado(LoteRechazado):
    """La guarda de la referencia (reverse_etl.validar_plan) rechaza el plan de un lote: no se
    escribe nada. Una línea por regla incumplida, sin hoteles, huéspedes ni cifras."""

    def __init__(self, problemas: list[str]):
        self.problemas = list(problemas)
        super().__init__(
            "la guarda del reverse ETL rechaza el plan y no escribe nada: "
            + "; ".join(self.problemas)
            + " (revisa la pieza accion: make -C platform l11-comprobar PIEZA=accion)"
        )


class SinRolReverse(ErrorAccion):
    """Falta PMS_REVERSE_USER o PMS_REVERSE_PASSWORD."""


class LoteDemasiadoGrande(ErrorAccion):
    """El lote supera el tope de filas (ACCION_MAX_FILAS): se detiene sin escribir."""


class EpocaDistinta(ErrorAccion):
    """El lote se escribió en otra siembra del PMS (época distinta): sus filas ya no existen."""


class LoteDesconocido(ErrorAccion):
    """No hay ningún lote con ese nombre en meta.accion_pms."""


class ErrorBase(ErrorAccion):
    """Un error de PostgreSQL a media acción (no un bloqueo): el lote se salta y make accion sale
    con 1, con lo que hay que revisar."""


class PmsOcupado(ErrorAccion):
    """El PMS no respondió a tiempo (lock_timeout o statement_timeout del reverse ETL)."""
