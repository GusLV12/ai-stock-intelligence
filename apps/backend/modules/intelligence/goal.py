"""Meta de inversión: a dónde llegaría la cartera de hoy con una aportación mensual y un rendimiento SUPUESTO.

Funciones puras con Decimal. Cada mes el saldo crece a la tasa mensual equivalente a la anual y al cierre entra la
aportación. Son escenarios: el rendimiento real sube y baja, y aquí es constante. No incluye impuestos ni comisiones.
"""

from datetime import date
from decimal import Decimal, localcontext

ZERO = Decimal(0)
ONE = Decimal(1)
HUNDRED = Decimal(100)
MAX_MONTHS = 600  # 50 años
MAX_RATE = Decimal(100)  # más allá de 100 % anual no se busca: no es un supuesto útil
PREC = 40


def months_between(start: date, end: date) -> int:
    return (end.year - start.year) * 12 + end.month - start.month


def add_months(day: date, months: int) -> date:
    years, month = divmod(day.month - 1 + months, 12)
    return date(day.year + years, month + 1, 1)


def _monthly_factor(annual_pct: Decimal) -> Decimal:
    return ((ONE + annual_pct / HUNDRED).ln() / 12).exp()


def _factors(annual_pct: Decimal, months: int) -> tuple[Decimal, Decimal]:
    """(crecimiento de lo que ya hay, valor final de aportar 1 cada fin de mes)."""
    factor = _monthly_factor(annual_pct) if annual_pct else ONE
    growth = factor**months
    return growth, Decimal(months) if factor == ONE else (growth - ONE) / (factor - ONE)


def future_value(start: Decimal, monthly: Decimal, annual_pct: Decimal, months: int) -> Decimal:
    growth, annuity = _factors(annual_pct, months)
    return start * growth + monthly * annuity


def monthly_needed(start: Decimal, target: Decimal, annual_pct: Decimal, months: int) -> Decimal:
    """Aportación con la que se llega justo a la meta; cero si lo que ya hay alcanza."""
    growth, annuity = _factors(annual_pct, months)
    return max((target - start * growth) / annuity, ZERO)


def months_to_reach(start: Decimal, monthly: Decimal, annual_pct: Decimal, target: Decimal) -> int | None:
    """Primer mes en que el saldo alcanza la meta; None si no lo hace en 50 años."""
    factor, value = _monthly_factor(annual_pct) if annual_pct else ONE, start
    for month in range(MAX_MONTHS + 1):
        if value >= target:
            return month
        value = value * factor + monthly
    return None


def rate_needed(start: Decimal, monthly: Decimal, target: Decimal, months: int) -> Decimal | None:
    """Rendimiento anual (%) constante con el que se llega a la meta. Cero si basta con lo aportado; None si pasa de 100 %."""
    low, high = ZERO, MAX_RATE
    if future_value(start, monthly, low, months) >= target:
        return ZERO
    if future_value(start, monthly, high, months) < target:
        return None
    while high - low > Decimal("0.0001"):
        middle = (low + high) / 2
        if future_value(start, monthly, middle, months) < target:
            low = middle
        else:
            high = middle
    return high


def project(
    *,
    start: Decimal,
    target: Decimal,
    monthly: Decimal,
    today: date,
    target_month: date,
    rates: dict[str, Decimal],
    inflation: Decimal | None = None,
) -> dict:
    """Escenarios de `rates` ({nombre: % anual}) entre este mes y el de la meta, todo en una sola moneda."""
    months = months_between(today, target_month)
    if not 1 <= months <= MAX_MONTHS:
        raise ValueError("La fecha de la meta debe estar entre el próximo mes y dentro de 50 años.")
    with localcontext() as ctx:
        ctx.prec = PREC
        paid = monthly * months
        prices = _factors(inflation, months)[0] if inflation is not None else None
        scenarios = []
        for name, pct in rates.items():
            final = future_value(start, monthly, pct, months)
            reached = months_to_reach(start, monthly, pct, target)
            scenarios.append(
                {
                    "name": name,
                    "annual_pct": pct,
                    "final": final,
                    "growth": final - start - paid,
                    "difference": final - target,
                    "reaches": final >= target,
                    "reached_month": None if reached is None else add_months(today, reached),
                    "monthly_needed": monthly_needed(start, target, pct, months),
                    "final_today": None if prices is None else final / prices,
                }
            )
        marks = sorted({*range(12, months, 12), months})
        return {
            "months": months,
            "start": start,
            "contributed": paid,
            "progress_pct": min(start / target * 100, HUNDRED),
            "rate_needed_pct": rate_needed(start, monthly, target, months),
            "target_today": None if prices is None else target / prices,
            "scenarios": scenarios,
            "path": [
                {
                    "month": add_months(today, m),
                    "paid": start + monthly * m,
                    "values": {name: future_value(start, monthly, pct, m) for name, pct in rates.items()},
                }
                for m in marks
            ],
        }
