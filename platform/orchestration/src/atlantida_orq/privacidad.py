"""Seudonimización y minimización en los marts (capítulo 16): ningún dato personal en claro en
lo que lee bi_reader.

Sobre una muestra de cada columna de un mart:

- una columna cuyo nombre es de un dato personal (contratos/privacidad.yml, «personales») solo
  puede guardar seudónimos: 64 caracteres hexadecimales, como los de la macro seudonimo de dbt;
- en una columna de texto corto, ningún valor puede tener forma de contacto (un correo o un
  teléfono). Texto corto: character varying, character o text con longitud máxima declarada de
  255 o menos, o con una longitud media de la muestra de 64 o menos;
- el texto libre (largo) queda fuera, salvo que «texto_libre» lo pida: una reseña o un comentario
  pueden citar un teléfono sin que la columna sea un dato personal.

La descripción nombra esquema, tabla, columna y recuento; nunca el valor."""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence

from .calidad import Resultado

NOMBRE = "sin_datos_personales"
TIPOS_TEXTO = ("character varying", "character", "text")
_CORREO = re.compile(r"[\w.+-]+@[\w-]+(\.[\w-]+)+")
# Un teléfono suelto: no la cola de un código como «ABC-2024-000123».
_TELEFONO = re.compile(r"(?<![\w-])\+?\(?\d[\d ().-]{7,}\d(?![\w-])")
_SEUDONIMO = re.compile(r"[0-9a-f]{64}")
_FECHA = re.compile(r"\d{4}-\d{2}-\d{2}([ T]\d{2}:\d{2}(:\d{2})?)?")  # no es un teléfono
_DECIMAL = re.compile(r"\d+[.,]\d+")  # un importe tampoco


def _es_telefono(texto: str) -> bool:
    texto = texto.strip()
    return not _DECIMAL.fullmatch(texto) and 9 <= sum(ch.isdigit() for ch in texto) <= 15


def forma_de_contacto(valor: str) -> bool:
    """Un correo (algo@dominio.tld) o un teléfono (de 9 a 15 cifras, con +, espacios, puntos,
    guiones o paréntesis) en cualquier parte del valor. Varios números separados por espacios
    («612345678 922123456») se miran también por tramos: un teléfono dentro cuenta.

    No cuentan como teléfonos las fechas, los importes con decimales (tampoco un teléfono escrito
    con un solo punto o una sola coma, como «612.345678») ni un número pegado a una letra o a un
    guion por delante («ABC-2024-000123», pero tampoco «tel-612345678»): es el precio de no
    confundir los códigos con teléfonos."""
    if _CORREO.search(valor):
        return True
    for m in _TELEFONO.finditer(_FECHA.sub(" ", valor)):
        if _es_telefono(m.group()):
            return True
        trozos = m.group().split()
        if sum(ch.isdigit() for ch in m.group()) > 15 and len(trozos) > 1:
            # Varios números seguidos: cada tramo de trozos contiguos, por si dentro hay uno. Un
            # tramo deja de crecer al pasar de 15 cifras, así que el coste es lineal.
            cifras = [sum(ch.isdigit() for ch in t) for t in trozos]
            for i in range(len(trozos)):
                total = 0
                for j in range(i, len(trozos)):
                    total += cifras[j]
                    if total > 15:
                        break
                    if total >= 9 and _es_telefono(" ".join(trozos[i : j + 1])):
                        return True
    return False


def es_seudonimo(valor: str) -> bool:
    """64 caracteres hexadecimales en minúsculas (un sha256 en hexadecimal)."""
    return _SEUDONIMO.fullmatch(valor) is not None


def es_texto_corto(tipo: str, longitud_max: int | None, media_muestra: float) -> bool:
    if tipo not in TIPOS_TEXTO:
        return False
    return (longitud_max is not None and longitud_max <= 255) or media_muestra <= 64


def evaluar_privacidad(
    tabla: str,
    columnas: Mapping[str, tuple[str, int | None]],
    muestras: Mapping[str, Sequence[str]],
    personales: frozenset[str],
    texto_libre: bool = False,
) -> Resultado:
    """tabla: «esquema.tabla»; columnas: nombre → (tipo de information_schema, longitud máxima);
    muestras: nombre → valores no nulos de la muestra, como texto."""
    problemas: list[str] = []
    revisadas = 0
    for col, (tipo, longitud) in columnas.items():
        valores = list(muestras.get(col, ()))
        if col.lower() in personales:
            revisadas += 1
            n = sum(not es_seudonimo(v) for v in valores)
            if n:
                problemas.append(
                    f"{tabla}.{col}: {n} de {len(valores)} valores de la muestra no son "
                    "seudónimos (la columna tiene nombre de dato personal)"
                )
            continue
        if tipo not in TIPOS_TEXTO or not valores:
            continue
        media = sum(len(v) for v in valores) / len(valores)
        if not (texto_libre or es_texto_corto(tipo, longitud, media)):
            continue
        revisadas += 1
        n = sum(forma_de_contacto(v) for v in valores)
        if n:
            problemas.append(
                f"{tabla}.{col}: {n} de {len(valores)} valores de la muestra tienen forma de "
                "correo o de teléfono"
            )
    meta = {"columnas_revisadas": revisadas, "columnas_con_datos_en_claro": len(problemas)}
    if problemas:
        return Resultado(NOMBRE, False, f"{'; '.join(problemas)}.", meta)
    return Resultado(
        NOMBRE,
        True,
        f"{tabla}: ningún dato personal en claro en las {revisadas} columnas revisadas.",
        meta,
    )
