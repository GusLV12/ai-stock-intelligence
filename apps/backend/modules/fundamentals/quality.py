"""Calidad del negocio por ejercicio (plan 4.2 y 4.4). Funciones de solo lectura sobre los estados anuales.

* ROIC = utilidad de operación después de impuestos / capital invertido promedio.
  Capital invertido = capital contable + deuda total − efectivo. El impuesto es un supuesto fijo de 21 % (la tasa federal
  de EE. UU.), igual para todas: sirve para comparar, no es la tasa que pagó cada una. Una pérdida no recibe descuento.
  Si el capital invertido no llega al 10 % de los activos (mucho efectivo o capital negativo) no se calcula: saldría enorme
  sin significar nada. Si solo falta el del ejercicio anterior, se usa el del cierre.
* Efectivo sobre utilidad = flujo operativo / utilidad neta. Muy por debajo de 1, la utilidad no se está cobrando.
* Dilución = cambio en el número de acciones frente al ejercicio anterior, sin contar splits. Negativa: recompró.
* Crecimiento de la utilidad por acción y del flujo libre = cambio frente al ejercicio anterior. Si el anterior fue cero o
  negativo no hay porcentaje: pasar de perder a ganar no se puede expresar así.
* Años de deuda = (deuda total − efectivo) / EBITDA: cuánto tardaría en pagarla con todo lo que genera al operar. Cero si
  tiene más efectivo que deuda; vacío si debe y su EBITDA no es positivo. No resta inversiones de corto plazo, así que
  exagera la deuda de quien guarda ahí su dinero.
* Razón corriente = activo circulante / pasivo circulante: lo que tiene para pagar lo que vence en un año.

Un dato ausente deja la medida vacía. En un banco la deuda y el efectivo son su negocio: solo hay dilución y utilidad por acción.
"""

from datetime import date
from decimal import Decimal

from django.utils import timezone

from modules.technical.split_view import split_ratio

TAX = Decimal("0.21")
HALF = Decimal(2)
MIN_INVESTED = Decimal("0.10")  # parte de los activos


def _div(num, den):
    return None if num is None or den is None or den <= 0 else num / den


def _invested(y) -> Decimal | None:
    if None in (y.equity, y.total_debt, y.cash, y.total_assets):
        return None
    value = y.equity + y.total_debt - y.cash
    return value if value > 0 and value >= y.total_assets * MIN_INVESTED else None


def _roic(cur, prev) -> Decimal | None:
    now = _invested(cur)
    if now is None or cur.operating_income is None:
        return None
    before = _invested(prev) if prev else None
    income = cur.operating_income
    return (income * (1 - TAX) if income > 0 else income) / (now if before is None else (now + before) / HALF)


def _share_day(y) -> date:
    """Día en cuya base están las acciones: Yahoo las ajusta al descargarlas; en lo demás, al publicarse."""
    return (
        timezone.localdate(y.created_at) if y.source == "YAHOO_UNOFFICIAL" else y.published_at or y.period_end
    )


def _dilution(cur, prev) -> Decimal | None:
    if prev is None or not cur.shares_outstanding or not prev.shares_outstanding:
        return None
    start, end = _share_day(prev), _share_day(cur)
    factor = split_ratio(cur.instrument_id, start, end) if start < end else 1
    return cur.shares_outstanding / (prev.shares_outstanding * factor) - 1


def net_debt(y) -> Decimal | None:
    return None if y.total_debt is None or y.cash is None else y.total_debt - y.cash


def _debt_years(y) -> Decimal | None:
    owed = net_debt(y)
    return owed if owed is None else Decimal(0) if owed <= 0 else _div(owed, y.ebitda)


def _growth(now, before) -> Decimal | None:
    return None if now is None or before is None or before <= 0 else now / before - 1


def measures(cur, prev, bank: bool = False) -> dict:
    """Medidas del ejercicio `cur`. `prev` solo se usa si es el inmediato anterior y en la misma moneda."""
    if prev and (prev.fiscal_year != cur.fiscal_year - 1 or prev.currency != cur.currency):
        prev = None
    dilution = _dilution(cur, prev)
    income = _growth(cur.net_income, prev.net_income) if prev else None
    return {
        "gross_margin": None if bank else _div(cur.gross_profit, cur.revenue),
        "operating_margin": None if bank else _div(cur.operating_income, cur.revenue),
        "roic": None if bank else _roic(cur, prev),
        "cash_conversion": None if bank else _div(cur.cfo, cur.net_income),
        "debt_years": None if bank else _debt_years(cur),
        "current_ratio": None if bank else _div(cur.current_assets, cur.current_liabilities),
        "dilution": dilution,
        "eps_growth": None if income is None or dilution is None else (1 + income) / (1 + dilution) - 1,
        "fcf_growth": None if bank or prev is None else _growth(cur.free_cash_flow, prev.free_cash_flow),
    }
