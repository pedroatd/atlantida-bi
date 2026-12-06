"""Pieza 2 del laboratorio L6: ningún dato personal en claro en los marts.

Los marts son lo que leen los consumidores (bi_reader): ahí un dato personal solo puede llegar
seudonimizado, y lo que no hace falta no llega (cap. 16, seudonimización y minimización). El
asset check sin_datos_personales (checks_gobierno.py) toma, como bi_reader, una muestra de cada
columna de cada mart y llama a evaluar_privacidad con los tipos de las columnas, las muestras y
el contrato de privacidad (platform/orchestration/contratos/privacidad.yml: «personales» y
«texto_libre»). Lo que falta son las cuatro funciones de abajo. Sus reglas:

- seudónimo: 64 caracteres hexadecimales en minúsculas (un sha256 en hexadecimal, como los de la
  macro seudonimo de dbt);
- forma de contacto: un correo (algo@dominio.tld) o un teléfono, en cualquier parte del valor.
  Teléfono: de 9 a 15 cifras, que pueden ir con +, espacios, puntos, guiones o paréntesis. No son
  teléfonos las fechas (con su hora o sin ella), los importes con decimales ni un número pegado
  por delante a una letra o a un guion (la cola de una clave como «PARC-2023-000045»). Varios
  números separados por espacios se miran también por tramos: un teléfono dentro cuenta;
- texto corto: una columna de tipo character varying, character o text (dbt construye los marts
  con text) cuya longitud máxima declarada es de 255 o menos, o cuya longitud media en la
  muestra es de 64 o menos. Cualquier otro tipo no es texto;
- evaluar_privacidad falla si una columna con nombre de «personales» (sin distinguir mayúsculas)
  guarda algo que no es un seudónimo, o si una columna de texto corto tiene valores con forma de
  contacto. El texto libre (largo) queda fuera salvo que texto_libre lo pida: una nota puede citar
  un teléfono sin que la columna sea un dato personal.

La descripción nombra esquema.tabla.columna y cuántos valores de la muestra fallan; nunca el
valor, ni en la descripción ni en los metadatos.

Mientras una función tenga su marca «COMPLETA», lanza NotImplementedError: las definiciones
cargan y el check aparece en aviso «sin completar: completa …», y fallan las pruebas de la pieza
(make -C platform l6-comprobar PIEZA=privacidad). Al completar cada una, borra su marca."""

from __future__ import annotations

import re  # noqa: F401 (para tus expresiones regulares)
from collections.abc import Mapping, Sequence

from .calidad import Resultado

NOMBRE = "sin_datos_personales"
TIPOS_TEXTO = ("character varying", "character", "text")


def forma_de_contacto(valor: str) -> bool:
    """True si el valor tiene, en cualquier parte, forma de correo o de teléfono."""
    # COMPLETA: ¿qué forma tiene un correo y cuál un teléfono, con sus separadores? ¿Qué se
    # parece a un teléfono sin serlo (fechas, decimales)? ¿Qué pasa si hay varios números juntos
    # en el mismo valor? Las pruebas de la pieza traen ejemplos de los dos lados.
    raise NotImplementedError(
        "completa privacidad.forma_de_contacto (laboratorio L6, pieza privacidad)"
    )


def es_seudonimo(valor: str) -> bool:
    """True si el valor es un seudónimo: 64 caracteres hexadecimales en minúsculas."""
    # COMPLETA: ¿qué longitud debe tener el valor? ¿Qué caracteres admite, y cómo te aseguras de
    # que ninguno se escape de la comprobación?
    raise NotImplementedError("completa privacidad.es_seudonimo (laboratorio L6, pieza privacidad)")


def es_texto_corto(tipo: str, longitud_max: int | None, media_muestra: float) -> bool:
    # COMPLETA: ¿qué tipos de columna pueden contener texto corto? ¿En qué te fijas si el
    # esquema declara una longitud y en qué si no la declara? Los umbrales están en el docstring.
    raise NotImplementedError(
        "completa privacidad.es_texto_corto (laboratorio L6, pieza privacidad)"
    )


def evaluar_privacidad(
    tabla: str,
    columnas: Mapping[str, tuple[str, int | None]],
    muestras: Mapping[str, Sequence[str]],
    personales: frozenset[str],
    texto_libre: bool = False,
) -> Resultado:
    """tabla: «esquema.tabla»; columnas: nombre → (tipo de information_schema, longitud máxima);
    muestras: nombre → valores no nulos de la muestra, como texto."""
    # COMPLETA: ¿qué comprobación corresponde a cada clase de columna y cuándo entra el texto
    # libre? ¿Qué puede contar el resultado sin enseñar nunca un valor de la muestra?
    raise NotImplementedError(
        "completa privacidad.evaluar_privacidad (laboratorio L6, pieza privacidad)"
    )
