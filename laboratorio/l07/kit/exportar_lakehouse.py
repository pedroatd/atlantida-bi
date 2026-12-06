"""make lakehouse: exporta las tablas y vistas de los esquemas de tus marts (lakehouse.esquemas de
l7.yml) a Parquet y a un fichero de DuckDB, tu lakehouse ligero, en lakehouse/ de este kit:

    lakehouse/<esquema>/<tabla>.parquet   (compresión zstd)
    lakehouse/proyecto.duckdb             (una tabla "esquema"."tabla" por Parquet)

Usa la extensión postgres de DuckDB: DuckDB se conecta a tu base (ATTACH … READ_ONLY, con la sesión
de PostgreSQL también en solo lectura) y copia cada relación con COPY … TO … (FORMAT parquet). La
primera vez, DuckDB descarga esa extensión de Internet a .duckdb/extensiones de este kit (nunca
fuera de él); sin red, lo dice en una línea. Las columnas jsonb, json, interval y las listas
(ARRAY) salen como texto (col::text, calculado por PostgreSQL), con un AVISO por columna: así los
dos motores comparan lo mismo (make comparar). Un numeric sin precisión o con más de 38 dígitos
sale como DOUBLE, también con su AVISO: puede perder precisión.

Escribe primero en lakehouse.nuevo/ y solo al terminar sustituye lakehouse/: si algo falla a mitad,
la exportación anterior queda entera."""

from __future__ import annotations

import argparse
import os
import secrets as azar
import shutil
import sys
from pathlib import Path

from comprobar_l7 import (
    COMO_TEXTO,
    DUCKDB,
    EXTENSIONES,
    KIT,
    LAKEHOUSE,
    SOLO_LECTURA,
    Problema,
    _primera,
    avisos_de_tipos,
    columnas_pg,
    conectar,
    error_de_base,
    leer_l7,
    parametros_conexion,
    relaciones_pg,
    secretos,
    sin_secretos,
)

NUEVO = KIT / "lakehouse.nuevo"
VIEJO = KIT / "lakehouse.viejo"
# La conexión de DuckDB a tu base: de solo lectura en DuckDB (READ_ONLY) y en la sesión de
# PostgreSQL (options con default_transaction_read_only=on, en cadena_postgres).
ATTACH = "ATTACH '{cadena}' AS pg (TYPE postgres, READ_ONLY)"
REPOSITORIO: str | None = None  # el de extensiones de DuckDB; None: el oficial


def _literal(texto: str) -> str:
    return texto.replace("'", "''")


def _identificador(texto: str) -> str:
    return '"' + texto.replace('"', '""') + '"'


def cadena_postgres() -> str:
    """La cadena de libpq de tu base, con la sesión de solo lectura y una sal al azar (no la tuya)
    por si alguna vista de staging la pide."""
    p = parametros_conexion()
    opciones = f"{SOLO_LECTURA} -c proyecto.sal={azar.token_hex(16)}"
    partes = {**p, "connect_timeout": "10", "options": opciones}
    return " ".join(f"{k}='{_valor_libpq(v)}'" for k, v in partes.items())


def _valor_libpq(valor: str) -> str:
    """Un valor de una cadena de conexión de libpq, entre comillas simples: \\ y ' con \\."""
    return valor.replace("\\", "\\\\").replace("'", "\\'")


def extension_instalada(dk) -> bool:
    fila = dk.execute(
        "select installed from duckdb_extensions() where extension_name = 'postgres_scanner'"
    ).fetchone()
    return bool(fila and fila[0])


def limitar(dk) -> None:
    """Como la plataforma: DuckDB toma por omisión el 80 % de la RAM y todos los núcleos; en el
    portátil, 512MB y dos hilos bastan para exportar y no ahogan lo demás."""
    dk.execute("set memory_limit = '512MB'")
    dk.execute("set threads = 2")


def duckdb_con_postgres():
    """DuckDB en memoria con la extensión postgres (instalada en .duckdb/extensiones del kit) y tu
    base conectada como «pg», de solo lectura."""
    import duckdb

    dk = duckdb.connect(
        config={"autoinstall_known_extensions": False, "autoload_known_extensions": False}
    )
    EXTENSIONES.mkdir(parents=True, exist_ok=True)
    dk.execute(f"set extension_directory = '{_literal(os.fspath(EXTENSIONES))}'")
    limitar(dk)
    if REPOSITORIO:
        dk.execute(f"set custom_extension_repository = '{_literal(REPOSITORIO)}'")
    if not extension_instalada(dk):
        print(
            "Descargando la extensión postgres de DuckDB a .duckdb/extensiones (solo la primera "
            "vez; necesita red)…",
            flush=True,
        )
        try:
            dk.execute("install postgres")
        except duckdb.Error as exc:
            raise Problema(
                "no se pudo descargar la extensión postgres de DuckDB (¿sin red?): la primera vez "
                "make lakehouse la descarga a .duckdb/extensiones de este kit; conéctate a "
                f"Internet y vuelve a ejecutarlo ({type(exc).__name__})"
            ) from None
    dk.execute("load postgres")
    try:
        dk.execute(ATTACH.format(cadena=_literal(cadena_postgres())))
    except duckdb.Error as exc:
        texto = sin_secretos(_primera(exc), secretos())
        raise Problema(f"DuckDB no se conecta a tu base: {texto[:300]}") from None
    return dk


def exportar_relacion(dk, con, esquema: str, tabla: str, carpeta: Path) -> list[str]:
    """Copia una relación a carpeta/<esquema>/<tabla>.parquet; devuelve los avisos de sus
    columnas que no salen con su tipo (como texto, col::text, o un numeric como DOUBLE)."""
    cols = columnas_pg(con, esquema, tabla)
    lista = []
    for columna, tipo, _ in cols:
        if tipo in COMO_TEXTO:
            lista.append(f"{_identificador(columna)}::text as {_identificador(columna)}")
        else:
            lista.append(_identificador(columna))
    consulta = f"select {', '.join(lista)} from {_identificador(esquema)}.{_identificador(tabla)}"
    destino = carpeta / esquema / f"{tabla}.parquet"
    destino.parent.mkdir(parents=True, exist_ok=True)
    dk.execute(
        f"copy (select * from postgres_query('pg', '{_literal(consulta)}')) "
        f"to '{_literal(os.fspath(destino))}' (format parquet, compression zstd)"
    )
    return avisos_de_tipos(f"{esquema}.{tabla}", cols)


def crear_duckdb(carpeta: Path, relaciones: list[tuple[str, str]]) -> Path:
    """proyecto.duckdb con una tabla "esquema"."tabla" por Parquet de la carpeta."""
    import duckdb

    ruta = carpeta / DUCKDB.name
    with duckdb.connect(os.fspath(ruta)) as dk:
        limitar(dk)
        for esquema, tabla in relaciones:
            parquet = carpeta / esquema / f"{tabla}.parquet"
            dk.execute(f"create schema if not exists {_identificador(esquema)}")
            dk.execute(
                f"create table {_identificador(esquema)}.{_identificador(tabla)} as "
                f"select * from read_parquet('{_literal(os.fspath(parquet))}')"
            )
    return ruta


def recuperar(destino: Path = LAKEHOUSE, viejo: Path = VIEJO) -> None:
    """Si una exportación se cortó tras apartar la anterior (lakehouse.viejo/) y antes de poner
    la nueva, vuelve a poner la anterior en su sitio."""
    if viejo.exists() and not destino.exists():
        viejo.rename(destino)


def sustituir(nuevo: Path = NUEVO, destino: Path = LAKEHOUSE, viejo: Path = VIEJO) -> None:
    """Pone la exportación nueva en su sitio: la anterior se aparta y se borra al final."""
    recuperar(destino, viejo)
    if viejo.exists():
        shutil.rmtree(viejo)
    if destino.exists():
        destino.rename(viejo)
    nuevo.rename(destino)
    if viejo.exists():
        shutil.rmtree(viejo)


def exportar(esquemas: tuple[str, ...]) -> tuple[list[tuple[str, str]], list[str]]:
    """La exportación entera; devuelve las relaciones y los avisos de tipos."""
    recuperar()  # una exportación anterior cortada entre los dos cambios de nombre
    if NUEVO.exists():
        shutil.rmtree(NUEVO)  # lo que dejó una exportación interrumpida
    try:
        with conectar() as con:
            relaciones = relaciones_pg(con, esquemas)
            if not relaciones:
                raise Problema(
                    f"los esquemas {', '.join(esquemas)} (lakehouse.esquemas de l7.yml) no tienen "
                    "tablas ni vistas en tu base: ¿make dbt en el kit del L4?"
                )
            dk = duckdb_con_postgres()
            try:
                avisos = []
                for esquema, tabla in relaciones:
                    avisos += exportar_relacion(dk, con, esquema, tabla, NUEVO)
            finally:
                dk.close()
        crear_duckdb(NUEVO, relaciones)
        sustituir()
    except BaseException:
        if NUEVO.exists():
            shutil.rmtree(NUEVO)
        raise
    return relaciones, avisos


def main(argv: list[str] | None = None) -> int:
    import duckdb
    import psycopg

    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--l7", type=Path, default=KIT / "l7.yml")
    args = ap.parse_args(argv)
    l7, problemas = leer_l7(args.l7)
    if l7 is None:
        for p in problemas:
            print(p)
        print("FALLO lakehouse: completa antes l7.yml (lakehouse.esquemas)")
        return 1
    try:
        relaciones, avisos = exportar(l7.esquemas)
    except Problema as exc:
        print(f"FALLO lakehouse: {exc}")
        return 1
    except psycopg.Error as exc:
        print(f"FALLO lakehouse: {error_de_base(exc)}")
        return 1
    except duckdb.Error as exc:
        texto = sin_secretos(_primera(exc), secretos())
        print(f"FALLO lakehouse: DuckDB ha fallado al exportar: {texto[:300]}")
        return 1
    for a in avisos:
        print(f"AVISO lakehouse: {a}")
    print(
        f"OK lakehouse: {len(relaciones)} relaciones de {', '.join(l7.esquemas)} en "
        f"lakehouse/<esquema>/<tabla>.parquet (zstd) y en lakehouse/{DUCKDB.name}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
