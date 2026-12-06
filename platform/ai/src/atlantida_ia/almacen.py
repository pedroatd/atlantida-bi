"""Lectura de las reseñas pendientes y escritura de las clasificaciones en ml (rol ml_writer).

Una clasificación vale mientras coincidan dos huellas: la del texto (md5, calculada en
PostgreSQL, la misma que compara dbt) y la del modelo (su versión). Si cambia el texto o el
modelo, la reseña vuelve a estar pendiente. Escribe con COPY dentro de una transacción (borrar y
copiar): sin tablas temporales. En ml nunca se guarda el texto, solo su huella."""

from __future__ import annotations

import pandas as pd
import psycopg

from . import ASPECTOS, POLARIDAD

# Las reseñas que los modelos saben clasificar (solo español) y que siguen existiendo.
_CLASIFICABLES = "r.texto is not null and r.idioma = 'es'"


def leer_pendientes(
    c: psycopg.Connection, modelo: str, version: str, limite: int | None = None
) -> pd.DataFrame:
    """Reseñas en español sin clasificación de «modelo» para su texto y versión actuales. Con
    límite, las más recientes (los LLM solo clasifican una muestra)."""
    consulta = (
        "select r.resena_id, r.texto, md5(r.texto) as huella "
        "from staging.stg_pms__resenas r "
        "left join ml.resena_sentimiento s on s.review_id = r.resena_id and s.modelo = %s "
        "  and s.version_modelo = %s and s.huella_texto = md5(r.texto) "
        f"where {_CLASIFICABLES} and s.review_id is null "
        "order by r.publicada_en desc, r.resena_id desc"
    )
    params: tuple = (modelo, version)
    if limite is not None:
        consulta += " limit %s"
        params += (limite,)
    filas = c.execute(consulta, params).fetchall()
    return pd.DataFrame(filas, columns=["resena_id", "texto", "huella"])


def _real(x) -> float | None:
    """psycopg no adapta los tipos de numpy: todo número sale como float de Python (o None)."""
    return None if x is None or pd.isna(x) else float(x)


def escribir_clasificaciones(
    c: psycopg.Connection, modelo: str, version: str, df: pd.DataFrame
) -> int:
    """df: resena_id, huella, tono, tono_confianza?, <aspecto>, <aspecto>_confianza?,
    pii_redactada?. Sustituye lo que hubiera de «modelo» para esas reseñas."""
    if df.empty:
        return 0
    ids = [int(x) for x in df.resena_id]
    with c.transaction():
        c.execute(
            "delete from ml.resena_aspecto where modelo = %s and review_id = any(%s)", (modelo, ids)
        )
        c.execute(
            "delete from ml.resena_sentimiento where modelo = %s and review_id = any(%s)",
            (modelo, ids),
        )
        with c.cursor() as cur:
            with cur.copy(
                "copy ml.resena_sentimiento (review_id, modelo, version_modelo, huella_texto, "
                "sentimiento, confianza, pii_redactada) from stdin"
            ) as cp:
                for f in df.itertuples(index=False):
                    cp.write_row(
                        (
                            int(f.resena_id),
                            modelo,
                            version,
                            f.huella,
                            POLARIDAD[f.tono],
                            _real(getattr(f, "tono_confianza", None)),
                            int(getattr(f, "pii_redactada", 0) or 0),
                        )
                    )
            with cur.copy(
                "copy ml.resena_aspecto (review_id, aspecto, polaridad, modelo, huella_texto, "
                "version_modelo, confianza) from stdin"
            ) as cp:
                for f in df.itertuples(index=False):
                    for a in ASPECTOS:
                        valor = getattr(f, a)
                        if valor in POLARIDAD:
                            cp.write_row(
                                (
                                    int(f.resena_id),
                                    a,
                                    POLARIDAD[valor],
                                    modelo,
                                    f.huella,
                                    version,
                                    _real(getattr(f, f"{a}_confianza", None)),
                                )
                            )
    return len(df)


def borrar_huerfanas(c: psycopg.Connection) -> int:
    """Clasificaciones (de cualquier modelo) de reseñas que ya no existen, cuyo texto ha cambiado
    o que han dejado de ser clasificables (otro idioma). Devuelve las reseñas afectadas."""
    vigente = (
        "select 1 from staging.stg_pms__resenas r where r.resena_id = {t}.review_id "
        f"and md5(r.texto) = {{t}}.huella_texto and {_CLASIFICABLES}"
    )
    with c.transaction():
        n = c.execute(
            f"delete from ml.resena_sentimiento s where not exists ({vigente.format(t='s')})"
        ).rowcount
        c.execute(f"delete from ml.resena_aspecto a where not exists ({vigente.format(t='a')})")
    return n
