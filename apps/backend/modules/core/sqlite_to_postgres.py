"""Pasa el contenido de un archivo SQLite a la base PostgreSQL configurada y comprueba, celda por celda, que quedó igual.

El archivo SQLite se abre en modo de lectura. Los datos van en bloque (COPY) y en una sola transacción: si se corta, la
base de destino queda vacía y se puede repetir."""

import json
import sqlite3
from collections import Counter
from contextlib import closing
from datetime import UTC, date, datetime, time
from decimal import Context, Decimal
from pathlib import Path
from uuid import UUID

from django.apps import apps
from django.core.management.color import no_style
from django.db import connection, transaction

# Django las llena por su cuenta en cada base; las sesiones no se pasan: hay que volver a entrar.
SKIP = {"django_migrations", "django_session", "django_content_type", "auth_permission"}
# Apuntan a los números de esas tablas, que cambian de una base a otra.
LINKED = {"content_type_id", "permission_id"}


class TransferError(Exception):
    pass


class NotEmpty(TransferError):
    pass


def _utc(v):
    v = datetime.fromisoformat(v) if isinstance(v, str) else v
    return v.replace(tzinfo=UTC) if v.tzinfo is None else v.astimezone(UTC)


# SQLite guarda los decimales como número binario: se leen con 15 cifras y los decimales de la columna, igual que Django.
FLOAT = Context(prec=15)


def _decimal(scale):
    def convert(v):
        v = FLOAT.create_decimal_from_float(v) if isinstance(v, float) else Decimal(v)
        return (
            v if scale is None else v.quantize(Decimal(1).scaleb(-scale), context=Context(prec=60))
        ).normalize()

    return convert


NORMALIZE = {
    "timestamptz": _utc,
    "date": lambda v: date.fromisoformat(v) if isinstance(v, str) else v,
    "time": lambda v: time.fromisoformat(v) if isinstance(v, str) else v,
    "uuid": lambda v: v if isinstance(v, UUID) else UUID(v),
    "bool": bool,
    "jsonb": lambda v: json.dumps(json.loads(v) if isinstance(v, str) else v, sort_keys=True),
}


def _clean(rows, rules):
    for row in rows:
        yield tuple(v if v is None or f is None else f(v) for v, f in zip(row, rules, strict=True))


def _open(path):
    path = Path(path)
    if connection.vendor != "postgresql":
        raise TransferError("La base configurada no es PostgreSQL.")
    if not path.is_file():
        raise TransferError(f"No existe {path.name}.")
    return closing(sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True))


def _tables(source, cur):
    """Tablas por pasar, con sus columnas y cómo leer cada una. Las dos bases deben tener las mismas."""
    q = connection.ops.quote_name
    found = source.execute("SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'")
    local = {name for (name,) in found}
    cur.execute(
        "SELECT table_name, column_name, udt_name, numeric_scale FROM information_schema.columns"
        " WHERE table_schema = current_schema() ORDER BY table_name, ordinal_position"
    )
    remote = {}
    for table, name, kind, scale in cur.fetchall():
        rule = _decimal(scale) if kind == "numeric" else NORMALIZE.get(kind)
        remote.setdefault(table, []).append((name, rule))
    if missing := sorted(local ^ remote.keys()):
        raise TransferError(
            f"Las bases no tienen las mismas tablas: {', '.join(missing)}. Falta migrar una de las dos."
        )
    for table in sorted(local - SKIP):
        names, rules = zip(*remote[table], strict=True)
        if {c[1] for c in source.execute(f"PRAGMA table_info({q(table)})")} != set(names):
            raise TransferError(f"Las columnas de {table} no coinciden. Falta migrar una de las dos bases.")
        yield table, ", ".join(map(q, names)), names, rules


def load(path) -> int:
    q, total = connection.ops.quote_name, 0
    with _open(path) as source, transaction.atomic(), connection.cursor() as cur:
        tables = list(_tables(source, cur))
        for table, _, names, _ in tables:
            cur.execute(f"SELECT EXISTS (SELECT 1 FROM {q(table)})")  # nosec B608
            if cur.fetchone()[0]:
                raise NotEmpty("La base de destino ya tiene datos.")
            if LINKED & set(names) and source.execute(f"SELECT 1 FROM {q(table)} LIMIT 1").fetchone():  # nosec B608
                raise TransferError(
                    f"{table} tiene permisos o bitácora del administrador: eso no se sabe pasar."
                )
        for table, columns, _, rules in tables:
            rows = source.execute(f"SELECT {columns} FROM {q(table)}")  # nosec B608
            with cur.copy(f"COPY {q(table)} ({columns}) FROM STDIN") as copy:
                for row in _clean(rows, rules):
                    copy.write_row(row)
                    total += 1
        for sql in connection.ops.sequence_reset_sql(no_style(), apps.get_models(include_auto_created=True)):
            cur.execute(sql)
    return total


def compare(path) -> tuple[int, int]:
    """Tablas y filas comparadas; falla con el nombre de las que no coincidan. Solo lee."""
    q, wrong, total = connection.ops.quote_name, [], 0
    with _open(path) as source, connection.cursor() as cur:
        tables = list(_tables(source, cur))
        for table, columns, _, rules in tables:
            query = f"SELECT {columns} FROM {q(table)}"  # nosec B608
            cur.execute(query)
            there = Counter(_clean(cur.fetchall(), rules))
            total += there.total()
            here = Counter(_clean(source.execute(query), rules))
            if there != here:
                wrong.append(
                    f"{table} (de {here.total()} filas de SQLite faltan {(here - there).total()};"
                    f" sobran {(there - here).total()})"
                )
    if wrong:
        raise TransferError(
            f"No coinciden: {', '.join(wrong)}. Una fila modificada cuenta como faltante y sobrante."
        )
    return len(tables), total
