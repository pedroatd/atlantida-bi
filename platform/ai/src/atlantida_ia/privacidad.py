"""Lo único que decide qué texto sale hacia un LLM (local o externo). Las reseñas y las
preguntas son texto libre y pueden traer datos personales: se redactan antes de enviarlas
(minimización, RGPD art. 5.1.c) y se comprueba que no lleven ningún secreto del entorno (claves,
tokens, la sal de los seudónimos). Si queda un secreto, no se envía nada.

La redacción es heurística (expresiones regulares y una lista corta de nombres de pila): reduce el
riesgo, no lo elimina. Su recall y su precisión se miden con un conjunto sintético
(datos/privacidad_casos.csv) y se publican en ml.evaluacion_modelo (tarea «privacidad»). Por eso,
además, el modelo oficial es local y la API externa solo se usa si se pide expresamente."""

from __future__ import annotations

import functools
import os
import re
import unicodedata
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path

import pandas as pd
from atlantida_el.secretos import enmascarar

from .evaluacion import Metrica
from .rutas import paquete_datos

# Nombres de pila frecuentes en España (lista corta y pública): se redactan en minúscula detrás de
# un cargo. Los ambiguos con palabras comunes (rosa, pilar, luz…) solo cuentan en mayúscula y a
# mitad de frase. El resto de nombres viene del nomenclátor (datos/nomenclator_nombres.csv).
NOMBRES = (
    "ana antonio alberto alejandro alicia andrea ángel carlos carmen cristina daniel david diego "
    "elena enrique eva fernando francisco javier jesús jorge josé juan julia laura lucía luis "
    "manuel marcos maría marta miguel mónica nuria pablo paula pedro raúl ricardo roberto sara "
    "sergio sofía susana teresa tomás victoria"
).split()
AMBIGUOS = "rosa pilar luz sol mar dolores rocío ángeles concepción consuelo".split()
# Palabras que nunca se toman por un nombre del nomenclátor (sí con un cargo o un tratamiento
# delante): palabras gramaticales, meses y días (frecuentes en las preguntas).
COMUNES = set(
    "el la lo los las un una uno unos unas del al de a en con sin por para y e o u ni que pero "
    "mas más muy todo toda todos todas nada nadie algo este esta ese esa eso aquel aquella yo tú "
    "él ella ellos ellas nos vos le les se su sus mi mis tu tus van ha han es son era fue ser hay "
    "como cuando donde desde durante hasta entre sobre tras ante bajo según so don doña san santa "
    "santo bien mal sí no ya aún solo gran buen dejan dan "
    "enero febrero marzo abril mayo junio julio agosto septiembre setiembre octubre noviembre "
    "diciembre lunes martes miércoles jueves viernes sábado domingo navidad pascua".split()
)
_MAY = "A-ZÁÉÍÓÚÑÜ"
_MIN = "a-záéíóúñüç"
_CAP = rf"[{_MAY}][{_MIN}]+(?:-[{_MAY}][{_MIN}]+)?"
_PARTICULA = r"(?:de\s+la|de\s+las|de\s+los|del|de)\s+"
_CARGOS = (
    r"recepcionista|camarer[oa]|botones|gerente|director(?:a)?|chef|cociner[oa]|socorrista|"
    r"animador(?:a)?|limpiador(?:a)?|conserje|maître|guía|masajista|encargad[oa]|"
    r"jef[ea] de (?:sala|cocina|recepción)|porter[oa]|azafat[oa]|monitor(?:a)?"
)
_AREAS = (
    r"recepci[oó]n|cocina|bar|sala|spa|animaci[oó]n|limpieza|pisos|mantenimiento|piscina|"
    r"restaurante|conserjer[ií]a|reservas"
)
# Disparadores: cargo, tratamiento, «me llamo», «soy», «atendidos por», «nos atendió» delante, o
# «de recepción», «del bar»… detrás. El grupo «n» es el nombre (los apellidos se añaden después).


@functools.cache
def _disparado() -> re.Pattern:
    """En minúscula solo cuentan los nombres de la lista corta y los del personal del caso."""
    personal = cargar_nomenclator().query("origen == 'personal'").nombre.str.casefold()
    minus = "|".join(sorted(set(NOMBRES) | set(personal), key=len, reverse=True))
    return re.compile(
        rf"(?:\b(?i:{_CARGOS})\s+|(?<!\w)(?:Sra|Srta|Sr|Dña|Dª|D\.ª|D)\.?\s*"
        rf"|\b(?i:señora|señorita|señor|doña|don)\s+|\b(?i:me\s+llamo)\s+|\bsoy\s+(?=[{_MAY}])"
        rf"|\b(?i:atendid[oa]s?\s+por|nos\s+atendi[oó])\s+"
        # «a nombre de», con o sin tratamiento detrás («a nombre de Sr. Domínguez»).
        rf"|\b(?i:a\s+nombre\s+de)\s+(?:(?:Sra|Srta|Sr|Dña|Dª|D\.ª|D)\.?\s*"
        rf"|(?i:señora|señorita|señor|doña|don)\s+)?)"
        rf"(?P<n>(?:{_PARTICULA})?{_CAP}|(?i:{minus})\b)"
        rf"|(?<=[{_MIN},] )(?P<p>{_CAP}|(?i:{minus})\b)(?=\s+(?:de|del)\s+(?i:{_AREAS})\b)"
    )


_PALABRA = re.compile(r"(?<![\w\[])[^\W\d_]+(?:-[^\W\d_]+)?")
_APELLIDO = re.compile(rf"\s+(?:{_PARTICULA})?({_CAP})\b")
_MESES = (
    "enero|febrero|marzo|abril|mayo|junio|julio|agosto|septiembre|setiembre|octubre|noviembre|"
    "diciembre"
)
# Matrícula española (desde 2000): cuatro cifras y tres consonantes. Un año seguido de un código
# de hotel («2025 MSP») no es una matrícula.
_CONSONANTES = "BCDFGHJKLMNPRSTVWXYZ"


@functools.cache
def _matricula() -> re.Pattern:
    from atlantida_def import cargar_definicion

    codigos = "|".join(h.codigo for h in cargar_definicion().hoteles)
    return re.compile(rf"\b\d{{4}}[\s-]?(?!(?:{codigos})\b)[{_CONSONANTES}]{{3}}\b")


_PATRONES = [
    ("correo", re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")),
    ("url", re.compile(r"https?://\S+|www\.\S+")),
    (
        "fecha_nacimiento",
        re.compile(
            r"(?i:\b(?:nac[ií]\w*(?:\s+el)?|fecha\s+de\s+nacimiento|f\.\s*nac\.?)[\s:]*)"
            rf"(\d{{1,2}}[/.-]\d{{1,2}}[/.-]\d{{2,4}}|\d{{1,2}}\s+de\s+(?i:{_MESES})\s+de\s+\d{{4}})"
        ),
    ),
    ("matricula", None),  # _matricula(): necesita los códigos de hotel de atlantida.yml
    ("iban", re.compile(r"\b[A-Z]{2}\d{2}(?:\s?[A-Z0-9]{4}){3,7}(?:\s?[A-Z0-9]{1,3})?\b")),
    ("tarjeta", re.compile(r"\b(?:\d{4}[ -]?){3}\d{4}\b")),
    (
        "pasaporte",
        re.compile(
            r"(?i:\bpasaporte\b[\s:nº°.]*)([A-Z]{3}\d{6}|[A-Z0-9]{6,9})\b|\b[A-Z]{3}\d{6}\b"
        ),
    ),
    (
        # DNI y NIE con o sin puntos, con espacio, guion o nada antes de la letra, en mayúscula o
        # minúscula y pegados a cualquier signo (ver _sustituir_documento).
        "documento",
        re.compile(
            # Delante, cualquier cosa salvo una letra o una cifra (también «nº12345678Z»).
            r"(?<![^\W_ºª])(?P<num>\d{2}\.?\d{3}\.?\d{3}|[XYZxyz][\s-]?\d{7})(?P<sep>[\s-]?)"
            r"(?P<letra>[A-HJ-NP-TV-Za-hj-np-tv-z])\b"
        ),
    ),
    (
        "telefono",
        re.compile(
            r"(?<![\w+])(?:\+|00)\d{1,3}\s?\(\d{1,4}\)\s?\d(?:[ .-]?\d){5,10}(?!\w)"
            r"|(?<![\w+])(?:\+|00)?\d(?:[ .-]?\d){8,13}(?!\w)"
        ),
    ),
    ("nombre", None),  # _redactar_nombres
    ("habitacion", re.compile(r"\bhabitaci[oó]n\s+(?:n[.º°o]*\s*)?(\d{2,4})\b", re.IGNORECASE)),
]
CLASES = tuple(c for c, _ in _PATRONES)


_LETRAS_DNI = "TRWAGMYFPDXBNJZSQVHLCKE"


def _letra_de_control(numero: str) -> str:
    """Letra de control del DNI o NIE (X, Y, Z valen 0, 1, 2)."""
    cifras = re.sub(r"[\s.-]", "", numero).upper()
    cifras = str("XYZ".index(cifras[0])) + cifras[1:] if cifras[0] in "XYZ" else cifras
    return _LETRAS_DNI[int(cifras) % 23]


def _sustituir_documento(m: re.Match) -> str:
    """Siempre se redacta el número. La letra va con él salvo un caso: minúscula tras un espacio
    y distinta de la letra de control, que casi siempre es la palabra siguiente («HX-99812734 a
    la llegada»: sin esto, la redacción se comía la «a»)."""
    letra, sep = m.group("letra"), m.group("sep")
    if sep.isspace() and letra.islower() and letra.upper() != _letra_de_control(m.group("num")):
        return f"[DOCUMENTO]{sep}{letra}"
    return "[DOCUMENTO]"


# Cadenas de conexión: URL de bases de datos o colas (con o sin credenciales), cualquier URL con
# usuario y clave («esquema://usuario:clave@…») y cadenas libpq con «password=».
_CONEXION = re.compile(
    r"(?i:\b(?:jdbc:)?(?:postgres(?:ql)?|mysql|mariadb|mssql|sqlserver|oracle|sqlite|mongodb|"
    r"redis|rediss|amqps?|clickhouse|snowflake|duckdb)(?:\+[\w-]+)?://)"
    r"|\b[a-zA-Z][\w+.-]*://[^\s/@:]*:[^\s/@]+@"
    r"|(?i:\bpassword\s*=\s*\S)"
)


class FugaDeDatos(RuntimeError):
    """El texto que iba a salir hacia un LLM contiene un secreto del entorno o una cadena de
    conexión: no se envía. El mensaje nunca incluye el texto ni el secreto."""


@dataclass(frozen=True)
class Redaccion:
    texto: str
    recuentos: dict[str, int] = field(default_factory=dict)

    @property
    def total(self) -> int:
        return sum(self.recuentos.values())


def cargar_nomenclator(ruta: Path | None = None) -> pd.DataFrame:
    """Nombres de pila que puede escribir el simulador (personal de las reseñas y huéspedes) con
    su origen y su uso: «siempre» (en mayúscula en cualquier sitio), «ambiguo» (también es una
    palabra común: solo en mayúscula a mitad de frase) o «excluido» (lugar, mes o palabra
    gramatical: solo con un cargo o un tratamiento delante)."""
    return pd.read_csv(ruta or paquete_datos() / "nomenclator_nombres.csv", keep_default_na=False)


def construir_nomenclator(
    personal: Iterable[str],
    huespedes: Iterable[str],
    vocabulario: Iterable[str],
    lugares: Iterable[str],
) -> pd.DataFrame:
    """Clasifica cada nombre por su primera palabra: excluido si es un lugar del caso, un mes, un
    día o una palabra gramatical (o no parece un nombre); ambiguo si aparece en minúscula en las
    reseñas (``vocabulario``) o en AMBIGUOS; siempre en otro caso."""
    vocab = {v.casefold() for v in vocabulario} | set(AMBIGUOS)
    excluidos = {w.casefold() for w in lugares} | COMUNES
    personal = set(personal)
    filas = []
    for nombre in sorted(personal | set(huespedes)):
        primera = re.split(r"[\s]", nombre)[0].casefold()
        if (
            not re.fullmatch(r"[^\W\d_]+(?:[- '][^\W\d_]+)*", nombre)
            or len(primera) < 3
            or primera in excluidos
        ):
            uso = "excluido"
        elif primera in vocab and nombre not in personal:
            uso = "ambiguo"
        else:
            uso = "siempre"
        filas.append((nombre, "personal" if nombre in personal else "huesped", uso))
    return pd.DataFrame(filas, columns=["nombre", "origen", "uso"])


@functools.cache
def _usos() -> dict[str, str]:
    """Uso de cada primera palabra del nomenclátor (y de la lista corta, siempre)."""
    usos = {n.capitalize(): "siempre" for n in NOMBRES} | {
        a.capitalize(): "ambiguo" for a in AMBIGUOS
    }
    orden = {"excluido": 0, "ambiguo": 1, "siempre": 2}
    for nombre, uso in cargar_nomenclator()[["nombre", "uso"]].itertuples(index=False):
        primera = nombre.split()[0]
        if primera in usos and orden[usos[primera]] < orden[uso]:
            continue
        usos[primera] = uso
    for c in COMUNES:
        usos.pop(c.capitalize(), None)
    return usos


def _a_mitad_de_frase(texto: str, inicio: int) -> bool:
    return (
        inicio >= 2
        and texto[inicio - 1] == " "
        and bool(re.match(rf"[{_MIN},]", texto[inicio - 2]))
    )


def _con_apellidos(texto: str, fin: int) -> int:
    """Extiende el nombre con hasta tres palabras en mayúscula (segundo nombre y apellidos, con
    partículas «de», «de la», «del»…), sin pasar por un mes, un lugar o una palabra común."""
    for _ in range(3):
        m = _APELLIDO.match(texto, fin)
        if not m or m.group(1).casefold() in COMUNES or _usos().get(m.group(1)) == "excluido":
            break
        fin = m.end()
    return fin


def _redactar_nombres(texto: str, recuentos: dict[str, int]) -> str:
    tramos = []
    for m in _disparado().finditer(texto):
        g = "n" if m.group("n") else "p"
        tramos.append((m.start(g), _con_apellidos(texto, m.end(g))))
    usos = _usos()
    for m in _PALABRA.finditer(texto):
        palabra = m.group(0)
        uso = usos.get(palabra) if palabra[0].isupper() else None
        if uso == "siempre" or (uso == "ambiguo" and _a_mitad_de_frase(texto, m.start())):
            tramos.append((m.start(), _con_apellidos(texto, m.end())))
    unidos: list[list[int]] = []
    for inicio, fin in sorted(tramos):
        if unidos and inicio <= unidos[-1][1]:
            unidos[-1][1] = max(unidos[-1][1], fin)
        else:
            unidos.append([inicio, fin])
    for inicio, fin in reversed(unidos):
        texto = texto[:inicio] + "[NOMBRE]" + texto[fin:]
    if unidos:
        recuentos["nombre"] = recuentos.get("nombre", 0) + len(unidos)
    return texto


# «ª» y «º» se protegen de NFKC (los convertiría en «a» y «o» y cambiaría el texto del usuario).
_PROTEGIDOS = {"ª": "\ue000", "º": "\ue001"}


def _nfkc(texto: str) -> str:
    texto = texto.translate(str.maketrans(_PROTEGIDOS))
    texto = unicodedata.normalize("NFKC", texto)
    return texto.translate(str.maketrans({v: k for k, v in _PROTEGIDOS.items()}))


def redactar(texto: str) -> Redaccion:
    """Normaliza el texto (NFKC: letras y cifras de ancho completo, ligaduras…) y sustituye cada
    dato personal por su clase entre corchetes."""
    texto = _nfkc(texto)
    recuentos: dict[str, int] = {}
    for clase, patron in _PATRONES:
        if clase == "nombre":
            texto = _redactar_nombres(texto, recuentos)
            continue
        if clase == "matricula":
            patron = _matricula()
        if clase == "documento":

            def contar_documento(m: re.Match) -> str:
                recuentos["documento"] = recuentos.get("documento", 0) + 1
                return _sustituir_documento(m)

            texto = patron.sub(contar_documento, texto)
            continue

        def sustituir(m: re.Match, clase=clase) -> str:
            recuentos[clase] = recuentos.get(clase, 0) + 1
            grupo = next((i for i in range(1, (m.lastindex or 0) + 1) if m.group(i)), None)
            if grupo:  # solo el dato (el número), no «pasaporte» ni «habitación»
                inicio, fin = m.span(grupo)
                return (
                    m.group(0)[: inicio - m.start()]
                    + f"[{clase.upper()}]"
                    + m.group(0)[fin - m.start() :]
                )
            return f"[{clase.upper()}]"

        texto = patron.sub(sustituir, texto)
    return Redaccion(texto, recuentos)


def _plano(texto: str) -> str:
    """Forma para comparar secretos: NFKC, sin mayúsculas, sin espacios ni caracteres invisibles."""
    texto = unicodedata.normalize("NFKC", texto).casefold()
    return "".join(c for c in texto if not c.isspace() and unicodedata.category(c) != "Cf")


def comprobar_sin_secretos(texto: str, entorno: Mapping[str, str] = os.environ) -> None:
    """Coincidencia exacta y, además, sin distinguir mayúsculas, espacios, caracteres invisibles
    ni formas Unicode equivalentes (no detecta secretos codificados, p. ej. en base64)."""
    plano = _plano(texto)
    if (
        enmascarar(texto, entorno) != texto
        or enmascarar(plano, {k: _plano(v) for k, v in entorno.items()}) != plano
    ):
        raise FugaDeDatos(
            "El texto para el LLM contiene el valor de una variable secreta del entorno (clave, "
            "token o sal): no se envía."
        )
    if _CONEXION.search(unicodedata.normalize("NFKC", texto)):
        raise FugaDeDatos("El texto para el LLM contiene una cadena de conexión: no se envía.")


def preparar_para_llm(texto: str, entorno: Mapping[str, str] = os.environ) -> Redaccion:
    """Comprueba el original (la redacción podría trocear un secreto con forma de teléfono o de
    correo) y el resultado; solo devuelve el texto redactado."""
    comprobar_sin_secretos(texto, entorno)
    r = redactar(texto)
    comprobar_sin_secretos(r.texto, entorno)
    return r


def cargar_casos(ruta: Path | None = None) -> pd.DataFrame:
    return pd.read_csv(ruta or paquete_datos() / "privacidad_casos.csv", keep_default_na=False)


def evaluar_redactor(
    casos: pd.DataFrame | None = None,
    corpus: Iterable[str] | None = None,
    nomenclator: pd.DataFrame | None = None,
) -> list[Metrica]:
    """Métricas de la tarea «privacidad»: recall y precisión en el conjunto sintético (por
    clase) y, en el corpus de reseñas del curso, el recall de los nombres del personal que
    escribe el simulador y la proporción de reseñas en las que se redacta algo más (falsos
    positivos). Además, el recall sobre todos los nombres del nomenclátor en una frase tipo."""
    casos = cargar_casos() if casos is None else casos
    if corpus is None:
        from .corpus import CONJUNTOS, cargar_corpus

        corpus = pd.concat([cargar_corpus(c).texto for c in CONJUNTOS])
    nomenclator = cargar_nomenclator() if nomenclator is None else nomenclator
    positivos = casos[casos.clase != "ninguna"]
    negativos = casos[casos.clase == "ninguna"]
    acierto = positivos.apply(
        lambda f: f.dato not in (r := redactar(f.texto)).texto and r.recuentos.get(f.clase, 0) >= 1,
        axis=1,
    )
    tocados = negativos.texto.map(lambda t: redactar(t).total > 0)
    # Límites conocidos (clase «limite_…»): no se detectan, pero cuentan en el recall total.
    detectables = ~positivos.clase.str.startswith("limite_")
    salida = [
        Metrica("recall_total", "total", float(acierto.mean()), len(positivos)),
        Metrica(
            "recall_detectables",
            "total",
            float(acierto[detectables].mean()),
            int(detectables.sum()),
        ),
    ]
    for clase, g in acierto.groupby(positivos.clase):
        salida.append(Metrica(f"recall_{clase}", "total", float(g.mean()), len(g)))
    redactados = int(acierto.sum()) + int(tocados.sum())
    salida.append(
        Metrica(
            "precision",
            "total",
            float(acierto.sum() / redactados) if redactados else 1.0,
            redactados,
        )
    )
    salida.append(
        Metrica(
            "falsos_positivos",
            "total",
            float(tocados.mean()) if len(tocados) else 0.0,
            len(negativos),
        )
    )
    salida += _metricas_corpus(list(corpus), nomenclator)
    return salida


def _metricas_corpus(textos: list[str], nomenclator: pd.DataFrame) -> list[Metrica]:
    personal = sorted(nomenclator.query("origen == 'personal'").nombre, key=len, reverse=True)
    patron = re.compile(r"\b(?:" + "|".join(map(re.escape, personal)) + r")\b", re.IGNORECASE)
    ocurrencias = quedan = falsos = 0
    for t in textos:
        ocurrencias += len(patron.findall(t))
        quedan += len(patron.findall(redactar(t).texto))
        falsos += redactar(patron.sub("", t)).total > 0
    nombres = list(nomenclator.nombre)
    redactados = sum(n not in redactar(f"Gracias a {n} por todo.").texto for n in nombres)
    return [
        Metrica(
            "recall_nombres_corpus",
            "total",
            1 - quedan / ocurrencias if ocurrencias else 1.0,
            ocurrencias,
        ),
        Metrica(
            "falsos_positivos_corpus", "total", falsos / len(textos) if textos else 0.0, len(textos)
        ),
        Metrica(
            "recall_nombres_simulador",
            "total",
            redactados / len(nombres) if nombres else 1.0,
            len(nombres),
        ),
    ]
