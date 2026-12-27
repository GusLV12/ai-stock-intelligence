"""Todos los ejercicios juntos (plan 14.5.7): resultado de cada año, pérdidas que quedan por restar y si el usuario ya
lo marcó como declarado. Es REFERENCIA: no calcula el impuesto ni sabe qué se presentó.

* Las cifras salen de `average_cost.py` (ventas, en pesos y con costo actualizado) y de `dividend_tax.py`.
* Una pérdida de acciones se resta de las ganancias de acciones de los diez ejercicios siguientes, primero la más vieja y
  siempre que se pueda: el art. 129 de la LISR quita el derecho sobre lo que se pudo restar y no se restó.
* La ley permite actualizar esas pérdidas con el INPC. Aquí van sin actualizar, así que la cifra real puede ser algo mayor.
* Lo que va aparte (`tax_class.py`: los fondos, mientras el usuario no marque otra cosa) no suma ni resta con las acciones.

Si a un año le falta un dato no tiene cifra, y las pérdidas de los años siguientes dejan de ser evaluables."""

from decimal import Decimal

from django.db import transaction
from django.utils import timezone
from rest_framework import serializers
from rest_framework.response import Response
from rest_framework.views import APIView

from .average_cost import METHOD, average_cost_year
from .dividend_tax import dividend_tax
from .fiscal import MX, ZERO, active_years
from .tax_class import SHARES
from .tax_year_models import TaxYearRecord
from .year_end import _total

CARRY_YEARS = 10
FIGURES = ("shares_mxn", "funds_mxn", "dividends_mxn")


def _public(value):
    """El dinero viaja como texto: un número de JSON perdería centavos."""
    if isinstance(value, dict):
        return {k: _public(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_public(v) for v in value]
    return f"{value:f}" if isinstance(value, Decimal) else value


def _today():
    return timezone.now().astimezone(MX).date()


def _figures(user, year, months) -> dict:
    sold = average_cost_year(user, year)["rows"]
    shares = [r for r in sold if r["rule"] == SHARES]
    funds = [r for r in sold if r["rule"] != SHARES]
    cobrado = [m["net_mxn"] for m in months if m["year"] == year]
    return {
        "year": year,
        "shares": len(shares),
        "shares_mxn": _total(shares),
        "funds": len(funds),
        "funds_mxn": _total(funds),
        "dividends_mxn": None if None in cobrado else sum(cobrado, ZERO),
        "estimated": sum(1 for r in sold if r["estimated"]),
    }


def _carry(rows) -> None:
    """Añade a cada año, en orden, las pérdidas anteriores que resta, lo que queda de ganancia y las que siguen vivas."""
    alive, known = [], True  # [año, importe pendiente]
    for row in rows:
        result = row["shares_mxn"]
        known = known and result is not None
        row |= {"used_mxn": None, "after_mxn": None, "left": None}
        if not known:
            continue
        alive = [loss for loss in alive if row["year"] - loss[0] <= CARRY_YEARS]
        gain, used = max(result, ZERO), ZERO
        for loss in alive:
            part = min(loss[1], gain - used)
            loss[1] -= part
            used += part
        alive = [loss for loss in alive if loss[1] > 0]
        if result < 0:
            alive.append([row["year"], -result])
        row |= {
            "used_mxn": used,
            "after_mxn": result - used if result > 0 else result,
            "left": [{"year": y, "mxn": amount, "until": y + CARRY_YEARS} for y, amount in alive],
        }


def _latest(user) -> dict:
    """La última marca de cada ejercicio."""
    out = {}
    for record in TaxYearRecord.objects.filter(user=user):
        out.setdefault(record.year, record)
    return out


def _changes(record, row) -> list[dict]:
    out = []
    for key in FIGURES:
        was, now = Decimal(record.figures[key]), row[key]
        if now is None or was != now:
            out.append({"figure": key, "was": was, "now": now})
    return out


def tax_years(user, today=None) -> dict:
    today = today or _today()
    marks = _latest(user)
    declared = {year for year, record in marks.items() if record.declared}
    months = dividend_tax(user, today)["rows"]
    rows = [_figures(user, y, months) for y in sorted({*active_years(user), *declared})]
    _carry(rows)
    for row in rows:
        record = marks.get(row["year"])
        marked = record is not None and record.declared
        row |= {
            "current": row["year"] >= today.year,
            "declared_at": record.created_at if marked else None,
            "changes": _changes(record, row) if marked else [],
        }
    return {"rows": rows, "left": rows[-1]["left"] if rows else []}


def changed_years(user, today) -> list[dict]:
    """Los ejercicios declarados cuyas cifras ya no son las que se guardaron. Sin marcas no calcula nada."""
    if not any(record.declared for record in _latest(user).values()):
        return []
    return [r for r in tax_years(user, today)["rows"] if r["changes"]]


def undeclared_year(user, today) -> int | None:
    """El ejercicio anterior, si tuvo ventas o dividendos y no está marcado como declarado."""
    record = _latest(user).get(today.year - 1)
    if today.year - 1 not in active_years(user) or (record and record.declared):
        return None
    return today.year - 1


@transaction.atomic
def mark(user, year: int, declared: bool, today=None) -> None:
    row = next((r for r in tax_years(user, today)["rows"] if r["year"] == year), None)
    if row is None:
        raise serializers.ValidationError({"detail": f"No hay ventas ni dividendos en {year}."})
    if not declared:
        if row["declared_at"] is None:
            raise serializers.ValidationError({"detail": f"{year} no está marcado como declarado."})
        TaxYearRecord.objects.create(user=user, year=year, declared=False)
        return
    if row["current"]:
        raise serializers.ValidationError({"detail": f"{year} todavía no termina."})
    if any(row[key] is None for key in FIGURES):
        raise serializers.ValidationError(
            {"detail": f"A {year} le falta un tipo de cambio o INPC. Tráelo antes de marcarlo."}
        )
    if row["declared_at"] is None or row["changes"]:  # marcarlo dos veces igual no añade nada
        figures = {key: str(row[key]) for key in FIGURES} | {"method": METHOD}
        TaxYearRecord.objects.create(user=user, year=year, declared=True, figures=figures)


class TaxYearsView(APIView):
    def get(self, request):
        return Response(_public(tax_years(request.user)))


class TaxYearMarkView(APIView):
    def post(self, request, year):
        declared = request.data.get("declared") if isinstance(request.data, dict) else None
        if not isinstance(declared, bool):
            raise serializers.ValidationError({"declared": "Debe ser verdadero o falso."})
        mark(request.user, year, declared)
        return Response(_public(tax_years(request.user)))
