"""Pruebas de las tres piezas de la parte guiada del laboratorio L6: el esquema de las cargas
frente al contrato de la fuente (esquema.py), los datos personales en los marts (privacidad.py) y
el versionado de los KPI (versiones.py), todas en platform/orchestration/src/atlantida_orq/.

Pasan cuando la pieza está completa. Cada prueba es una función test_<pieza>_… con assert, sin
fixtures: las ejecuta make -C platform l6-comprobar (en el contenedor de la plataforma) y también
pytest. No leen datos ni bases de datos: los ejemplos son de «Huerta Común», una red de huertos
urbanos inventada (parcelas, socios, riegos y cosechas)."""

import hashlib

from atlantida_orq.esquema import ResultadoEsquema, comparar_esquema
from atlantida_orq.privacidad import (
    es_seudonimo,
    es_texto_corto,
    evaluar_privacidad,
    forma_de_contacto,
)
from atlantida_orq.versiones import Operacion, plan_versiones

PARCELA = ["parcela_id", "nombre", "superficie_m2", "huerto"]
TECNICAS = ["_dlt_id", "_dlt_load_id", "_loaded_at", "_origen"]
SOCIOS = "marts_huerta.dim_socio"
PERSONALES = frozenset({"email", "phone", "first_name"})


def _seudonimo(texto: str) -> str:
    return hashlib.sha256(texto.encode()).hexdigest()


def _error(funcion, *args) -> str | None:
    """El mensaje del ValueError que lanza la llamada, o None si no lanza ninguno."""
    try:
        funcion(*args)
    except ValueError as exc:
        return str(exc)
    return None


# --- esquema: las columnas de la tabla cargada frente al contrato de la fuente (cap. 15) ---------


def test_esquema_igual_al_contrato_pasa():
    r = comparar_esquema("raw_huerta.parcela", PARCELA, list(reversed(PARCELA)))
    assert isinstance(r, ResultadoEsquema)
    assert r.correcto is True, f"las mismas columnas (en otro orden) cumplen el contrato: {r}"
    assert r.severidad is None, f"sin fallo no hay severidad: {r.severidad!r}"
    assert r.faltan == () and r.sobran == (), r
    assert r.tabla == "raw_huerta.parcela"
    assert "raw_huerta.parcela" in r.descripcion, "la descripción nombra la tabla"


def test_esquema_falta_es_error_y_sobra_aviso():
    sin_superficie = [c for c in PARCELA if c != "superficie_m2"]
    r = comparar_esquema("raw_huerta.parcela", PARCELA, sin_superficie)
    assert r.correcto is False, "falta una columna del contrato: no se cumple"
    assert r.severidad == "ERROR", f"si falta una columna, ERROR; hay {r.severidad!r}"
    assert isinstance(r.faltan, tuple) and set(r.faltan) == {"superficie_m2"}, r.faltan
    assert r.sobran == (), r.sobran
    assert "superficie_m2" in r.descripcion, "la descripción nombra la columna que falta"
    r = comparar_esquema("raw_huerta.parcela", PARCELA, [*PARCELA, "riego_por_goteo"])
    assert r.correcto is False, "sobra una columna que el contrato no recoge: no se cumple"
    assert r.severidad == "WARN", f"si solo sobra una columna, WARN; hay {r.severidad!r}"
    assert isinstance(r.sobran, tuple) and set(r.sobran) == {"riego_por_goteo"}, r.sobran
    assert r.faltan == (), r.faltan
    assert "riego_por_goteo" in r.descripcion, "la descripción nombra la columna que sobra"


def test_esquema_falta_y_sobra_es_error():
    observadas = ["parcela_id", "nombre", "superficie", "huerto"]  # superficie_m2 renombrada
    r = comparar_esquema("raw_huerta.parcela", PARCELA, observadas)
    assert r.correcto is False
    assert r.severidad == "ERROR", f"con faltas y sobras a la vez, ERROR; hay {r.severidad!r}"
    assert set(r.faltan) == {"superficie_m2"} and set(r.sobran) == {"superficie"}, r
    assert "superficie_m2" in r.descripcion and "superficie" in r.descripcion


def test_esquema_ignora_columnas_tecnicas():
    r = comparar_esquema("raw_huerta.parcela", PARCELA, [*PARCELA, *TECNICAS])
    assert r.correcto is True, (
        f"las columnas técnicas de la carga (las que empiezan por «_») no cuentan: {r}"
    )
    assert r.sobran == (), f"no son columnas de más: {r.sobran}"
    # Tampoco cuentan si el contrato las nombra y la tabla no las tiene.
    r = comparar_esquema("raw_huerta.parcela", [*PARCELA, "_origen"], PARCELA)
    assert r.correcto is True and r.faltan == (), r


def test_esquema_tabla_sin_cargar_explica():
    r = comparar_esquema("raw_huerta.riego", ["riego_id", "parcela_id", "litros"], None)
    assert r.correcto is True, "una tabla aún sin cargar no incumple el contrato"
    assert r.severidad is None and r.faltan == () and r.sobran == (), r
    assert "sin cargar" in r.descripcion, f"la descripción lo dice: {r.descripcion!r}"
    assert "raw_huerta.riego" in r.descripcion


# --- privacidad: ningún dato personal en claro en los marts (cap. 16) ----------------------------


def test_privacidad_detecta_correo_y_telefono():
    contactos = [
        "socia@huerta.example",
        "Escribe a riego.norte@huertacomun.example",
        "612345678",
        "+34 922 123 456",
        "612 345 678",
        "(922) 12-34-56",
        "Llama al 612 34 56 78 antes de regar",
        # Varios números seguidos: el teléfono de dentro no se pierde.
        "612345678 922123456",
        "38001 612345678 20",
        "612 345 678 922 123 456",
    ]
    no_detectados = [v for v in contactos if forma_de_contacto(v) is not True]
    assert not no_detectados, f"tienen forma de correo o de teléfono: {no_detectados}"


def test_privacidad_fecha_o_clave_no_son_telefono():
    otros = [
        "2024-01-01 10:00:00",
        "2024-05-01T08:30:00",
        "2024-01-01 - 2024-03-31",
        "1234567.89",
        "1.250,75",
        "PARC-2023-000045",
        "Huerta Norte",
        "Parcela 12, bancal 3",
        "12345678",  # 8 cifras: pocas para un teléfono
        _seudonimo("socia-0042"),
        "a" * 64,
    ]
    detectados = [v for v in otros if forma_de_contacto(v) is not False]
    assert not detectados, (
        f"no son correos ni teléfonos (fechas, importes, claves, texto): {detectados}"
    )


def test_privacidad_seudonimo_no_es_dato_en_claro():
    s = _seudonimo("socia-0042")
    assert es_seudonimo(s) is True, "64 hexadecimales en minúsculas: un seudónimo"
    for v in (s.upper(), s[:-1], s + "0", "socia@huerta.example", "g" * 64, ""):
        assert es_seudonimo(v) is False, f"no es un seudónimo: {v[:20]!r}…"
    columnas = {"socio_id": ("integer", None), "email": ("text", None), "huerto": ("text", None)}
    muestras = {
        "socio_id": ["1", "2"],
        "email": [s, _seudonimo("socio-0043")],
        "huerto": ["Huerta Norte", "Huerta Sur"],
    }
    r = evaluar_privacidad(SOCIOS, columnas, muestras, PERSONALES)
    assert r.correcto is True, (
        f"una columna con nombre de dato personal que solo guarda seudónimos cumple: "
        f"{r.descripcion}"
    )


def test_privacidad_columna_personal_en_claro_falla():
    columnas = {"socio_id": ("integer", None), "phone": ("character varying", 20)}
    muestras = {"socio_id": ["1", "2", "3"], "phone": [_seudonimo("x"), "Ana", "Luis"]}
    r = evaluar_privacidad(SOCIOS, columnas, muestras, PERSONALES)
    assert r.correcto is False, "phone es un dato personal: solo puede guardar seudónimos"
    assert f"{SOCIOS}.phone" in r.descripcion, (
        f"la descripción nombra esquema.tabla.columna: {r.descripcion!r}"
    )
    assert "2" in r.descripcion, f"y cuántos valores de la muestra fallan: {r.descripcion!r}"


def test_privacidad_nunca_muestra_el_valor():
    correo, telefono, nombre = "socia@huerta.example", "+34 922 123 456", "Valentina"
    columnas = {
        "contacto": ("character varying", 80),
        "first_name": ("text", None),
        "huerto": ("text", None),
    }
    muestras = {
        "contacto": [correo, telefono, "sin contacto"],
        "first_name": [nombre],
        "huerto": ["Huerta Norte"],
    }
    r = evaluar_privacidad(SOCIOS, columnas, muestras, PERSONALES)
    assert r.correcto is False
    assert f"{SOCIOS}.contacto" in r.descripcion and f"{SOCIOS}.first_name" in r.descripcion
    texto = r.descripcion + repr(r.metadatos)
    for valor in (correo, "huerta.example", telefono, "922 123 456", nombre):
        assert valor not in texto, "la descripción y los metadatos nunca muestran el valor"


def test_privacidad_texto_corto():
    cortos = [
        ("character varying", 80, 200.0),  # longitud declarada ≤ 255
        ("character varying", 255, 300.0),
        ("character varying", None, 30.0),  # sin longitud: media de la muestra ≤ 64
        ("character", 2, 2.0),
        ("text", None, 64.0),  # dbt construye los marts con columnas text
    ]
    largos = [
        ("character varying", 1000, 300.0),
        ("character varying", None, 300.0),
        ("text", None, 64.5),
        ("integer", None, 3.0),  # no es texto
        ("date", None, 10.0),
    ]
    assert [c for c in cortos if es_texto_corto(*c) is not True] == [], "texto corto"
    assert [c for c in largos if es_texto_corto(*c) is not False] == [], "no es texto corto"


def test_privacidad_texto_libre_fuera_por_omision():
    nota = (
        "La parcela 12 necesita riego cada dos días en verano; si hay dudas, la coordinadora "
        "del huerto atiende en el 612 345 678 por las tardes."
    )
    columnas = {"comentario": ("text", None), "huerto": ("character varying", 60)}
    muestras = {"comentario": [nota, nota + " Gracias."], "huerto": ["Huerta Norte"]}
    r = evaluar_privacidad("marts_huerta.fct_riego", columnas, muestras, PERSONALES)
    assert r.correcto is True, (
        f"el texto libre (largo) queda fuera por omisión, aunque cite un teléfono: {r.descripcion}"
    )
    r = evaluar_privacidad("marts_huerta.fct_riego", columnas, muestras, PERSONALES, True)
    assert r.correcto is False, "con texto_libre, también se revisa el texto largo"
    assert "marts_huerta.fct_riego.comentario" in r.descripcion
    # El texto corto se revisa siempre.
    columnas = {"aviso": ("character varying", 40)}
    r = evaluar_privacidad("marts_huerta.fct_riego", columnas, {"aviso": ["612345678"]}, PERSONALES)
    assert r.correcto is False, "un teléfono en una columna de texto corto es un dato en claro"


# --- versiones: qué filas de meta.kpi_version abrir, cerrar o reabrir (cap. 16) ------------------


def test_versiones_kpi_nuevo_se_abre():
    huellas = {"cosecha_por_m2": "h-cos", "litros_por_parcela": "h-lit"}
    assert plan_versiones(huellas, {}, {}, "1.0.0", None) == [
        Operacion("abrir", "cosecha_por_m2"),
        Operacion("abrir", "litros_por_parcela"),
    ], "la primera publicación abre una fila por KPI, en el orden del documento"
    vigentes = {"cosecha_por_m2": ("h-cos", "1.0.0")}
    assert plan_versiones(huellas, vigentes, {}, "1.1.0", "1.0.0") == [
        Operacion("abrir", "litros_por_parcela")
    ], "un KPI cuya huella no ha cambiado no se toca; el nuevo se abre"


def test_versiones_cambio_con_version_nueva_cierra_y_abre():
    vigentes = {"cosecha_por_m2": ("h-cos", "1.0.0"), "socios_activos": ("h-soc", "1.0.0")}
    huellas = {"cosecha_por_m2": "h-cos-2", "socios_activos": "h-soc"}
    assert plan_versiones(huellas, vigentes, {}, "1.1.0", "1.0.0") == [
        Operacion("cerrar", "cosecha_por_m2"),
        Operacion("abrir", "cosecha_por_m2"),
    ], "un KPI cambiado con versión nueva cierra su fila vigente y abre otra"


def test_versiones_cambio_sin_version_falla():
    vigentes = {"cosecha_por_m2": ("h-cos", "1.0.0")}
    error = _error(plan_versiones, {"cosecha_por_m2": "h-cos-2"}, vigentes, {}, "1.0.0", "1.0.0")
    assert error is not None, "un cambio sin versión nueva del documento se rechaza (ValueError)"
    assert "cosecha_por_m2" in error, f"el mensaje nombra el KPI: {error!r}"
    # Una fila (KPI, versión) existente nunca se reescribe con otra huella.
    error = _error(plan_versiones, {"cosecha_por_m2": "h-cos-3"}, {}, {"cosecha_por_m2": "h-cos"},
                   "2.0.0", "2.0.0")  # fmt: skip
    assert error is not None and "cosecha_por_m2" in error, error


def test_versiones_retirado_se_cierra():
    vigentes = {
        "socios_activos": ("h-soc", "1.0.0"),
        "cosecha_por_m2": ("h-cos", "1.0.0"),
        "bancales_libres": ("h-ban", "1.0.0"),
    }
    plan = plan_versiones({"cosecha_por_m2": "h-cos"}, vigentes, {}, "1.1.0", "1.0.0")
    assert plan == [
        Operacion("cerrar", "bancales_libres"),
        Operacion("cerrar", "socios_activos"),
    ], "los KPI retirados del documento se cierran, por orden alfabético"


def test_versiones_reintroducido_se_reabre():
    registradas = {"socios_activos": "h-soc"}
    assert plan_versiones({"socios_activos": "h-soc"}, {}, registradas, "2.0.0", "2.0.0") == [
        Operacion("reabrir", "socios_activos")
    ], "retirado y reintroducido igual con la misma versión: se reabre su fila"
    error = _error(plan_versiones, {"socios_activos": "h-soc-2"}, {}, registradas, "2.0.0",
                   "2.0.0")  # fmt: skip
    assert error is not None, "reintroducido distinto con la misma versión: se rechaza"


def test_versiones_version_anterior_falla():
    vigentes = {"cosecha_por_m2": ("h-cos", "1.10.0")}
    error = _error(plan_versiones, {"cosecha_por_m2": "h-cos"}, vigentes, {}, "1.9.0", "1.10.0")
    assert error is not None, (
        "publicar una versión anterior a la ya publicada se rechaza: 1.9.0 < 1.10.0 (semver, no "
        "orden de texto)"
    )
    assert "1.9.0" in error and "1.10.0" in error, f"el mensaje da las dos versiones: {error!r}"
    assert plan_versiones({"cosecha_por_m2": "h-cos"}, vigentes, {}, "1.11.0", "1.10.0") == []
