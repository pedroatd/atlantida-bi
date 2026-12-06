"""Datos sintéticos de Rueda Libre, una red inventada de talleres de bicicletas.

Genera, con una semilla, la base operacional (sinteticos.sql), un lote de cambios posteriores
(cambios.sql) y la verdad del efecto sembrado (verdad.json), que no va a la base. Cubre dos
años, el periodo base (2030) y el evaluado (2031), con el efecto sembrado en el evaluado: así la
misma ventana un año antes está en los datos (diferencias en diferencias, antes y después).
Uso: python generar.py --semilla 7 --salida datos-sinteticos
"""

import argparse
import json
import random
from datetime import UTC, datetime, timedelta
from pathlib import Path

INICIO = datetime(2030, 1, 1, tzinfo=UTC)  # el periodo base y el evaluado de tus datos
DIAS = 730  # 2030 y 2031
CORTE = INICIO + timedelta(days=DIAS)  # lo de sinteticos.sql es anterior; los cambios, no
TALLERES = ["Centro", "Norte", "Puerto"]
TIPOS = {"pinchazo": 12.0, "frenos": 35.0, "cambio": 48.0, "revision": 60.0}  # importe base
NOMBRES = ["Ana", "Luis", "Marta", "Iván", "Nuria", "Pablo", "Sara", "Hugo", "Elena", "Raúl"]
APELLIDOS = ["Ejemplo", "Prueba", "Ficticio", "Inventado", "Muestra"]
# Efecto sembrado: desde esta fecha, el taller Centro avisa por SMS cuando la bici está lista,
# y la espera hasta la recogida se reduce un 40 %. Es la «verdad» que tu evaluación del L12
# debería recuperar.
EFECTO = {"taller": "Centro", "desde": "2031-07-01", "factor_espera": 0.6}


def sql(v):
    """Literal SQL de PostgreSQL."""
    if v is None:
        return "null"
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return repr(v)
    if isinstance(v, datetime):
        return f"'{v.isoformat()}'"
    return "'" + str(v).replace("'", "''") + "'"


def insert(tabla, filas):
    cols = list(filas[0])
    valores = ",\n".join("(" + ", ".join(sql(f[c]) for c in cols) + ")" for f in filas)
    return f"insert into {tabla} ({', '.join(cols)}) values\n{valores};\n"


def generar(semilla: int):
    rnd = random.Random(semilla)
    clientes, reparaciones = [], []
    for i in range(1, 401):
        alta = INICIO + timedelta(days=rnd.randrange(DIAS), hours=rnd.randrange(9, 20))
        nombre = f"{rnd.choice(NOMBRES)} {rnd.choice(APELLIDOS)}"
        clientes.append(
            {
                "cliente_id": i,
                "nombre": nombre,
                "correo": f"cliente{i}@correo.invalid",
                "alta_en": alta,
                "actualizado_en": alta,
            }
        )
    for dia in range(DIAS):
        fecha = INICIO + timedelta(days=dia)
        estacion = 1.0 + 0.5 * (
            fecha.month in (4, 5, 6, 7, 8, 9)
        )  # más bicis en primavera y verano
        semana = (
            1.6 if fecha.weekday() == 5 else (0.0 if fecha.weekday() == 6 else 1.0)
        )  # sábado sí, domingo cerrado
        for _ in range(rnd.randrange(int(6 * estacion * semana) + 1)):
            taller = rnd.choices(TALLERES, weights=[5, 3, 2])[0]
            tipo = rnd.choices(list(TIPOS), weights=[5, 3, 2, 1])[0]
            creado = fecha + timedelta(hours=rnd.randrange(9, 19), minutes=rnd.randrange(60))
            cliente = rnd.choice([c for c in clientes if c["alta_en"] <= creado] or clientes)
            terminado = creado + timedelta(hours=rnd.randrange(2, 72))
            espera = rnd.expovariate(1 / 4.0)  # días hasta recoger la bici
            aviso = taller == EFECTO["taller"] and creado >= datetime.fromisoformat(
                EFECTO["desde"]
            ).replace(tzinfo=UTC)
            if aviso:
                espera *= EFECTO["factor_espera"]
            recogido = terminado + timedelta(days=espera)
            estado = (
                "entregada"
                if recogido < CORTE
                else ("terminada" if terminado < CORTE else "abierta")
            )
            reparaciones.append(
                {
                    "reparacion_id": len(reparaciones) + 1,
                    "cliente_id": cliente["cliente_id"],
                    "taller": taller,
                    "tipo": tipo,
                    "estado": estado,
                    "importe": round(TIPOS[tipo] * rnd.uniform(0.8, 1.3), 2),
                    "aviso_sms": aviso,
                    "creado_en": creado,
                    "recogido_en": recogido if estado == "entregada" else None,
                    "actualizado_en": min(
                        recogido if estado == "entregada" else terminado,
                        CORTE - timedelta(minutes=1),
                    ),
                }
            )
    return clientes, reparaciones, rnd


def cambios(reparaciones, rnd):
    """Lo que pasa después del corte: recogidas, reparaciones nuevas y altas erróneas borradas."""
    lineas, ahora = [], CORTE + timedelta(days=3)
    for r in [r for r in reparaciones if r["estado"] != "entregada"]:
        lineas.append(
            f"update reparacion set estado = 'entregada', recogido_en = {sql(ahora)}, "
            f"actualizado_en = {sql(ahora)} where reparacion_id = {r['reparacion_id']};"
        )
    lineas.append(
        "update cliente set correo = 'cliente1.nuevo@correo.invalid', "
        f"actualizado_en = {sql(ahora)} "
        "where cliente_id = 1;"
    )
    for r in rnd.sample(reparaciones, 3):
        lineas.append(f"delete from reparacion where reparacion_id = {r['reparacion_id']};")
    nuevo = max(r["reparacion_id"] for r in reparaciones) + 1
    lineas.append(
        "insert into reparacion (reparacion_id, cliente_id, taller, tipo, estado, importe, "
        "aviso_sms, creado_en, recogido_en, actualizado_en) values "
        f"({nuevo}, 1, 'Norte', 'frenos', 'abierta', 35.0, "
        f"false, {sql(ahora)}, null, {sql(ahora)});"
    )
    return "\n".join(lineas) + "\n"


ESQUEMA = """create table cliente (
  cliente_id     integer primary key,
  nombre         text not null,
  correo         text not null,
  alta_en        timestamptz not null,
  actualizado_en timestamptz not null    -- última modificación: el cursor de la carga incremental
);
create table reparacion (
  reparacion_id  integer primary key,
  cliente_id     integer not null references cliente,
  taller         text not null,
  tipo           text not null,
  estado         text not null,          -- abierta, terminada, entregada
  importe        numeric(8, 2) not null,
  aviso_sms      boolean not null,
  creado_en      timestamptz not null,
  recogido_en    timestamptz,            -- nulo hasta que se recoge la bici
  actualizado_en timestamptz not null
);
"""


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--semilla", type=int, default=7)
    ap.add_argument("--salida", type=Path, default=Path("datos-sinteticos"))
    ap.add_argument("--verdad", type=Path, default=Path("sinteticos/verdad.json"))
    args = ap.parse_args()
    args.salida.mkdir(parents=True, exist_ok=True)
    args.verdad.parent.mkdir(parents=True, exist_ok=True)
    clientes, reparaciones, rnd = generar(args.semilla)
    (args.salida / "sinteticos.sql").write_text(
        ESQUEMA + insert("cliente", clientes) + insert("reparacion", reparaciones), encoding="utf-8"
    )
    (args.salida / "cambios.sql").write_text(cambios(reparaciones, rnd), encoding="utf-8")
    args.verdad.write_text(
        json.dumps({"semilla": args.semilla, "efecto": EFECTO}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    print(f"{len(clientes)} clientes y {len(reparaciones)} reparaciones en {args.salida}/")


if __name__ == "__main__":
    main()
