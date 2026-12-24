"""El mismo rendimiento medido en pesos y después de la inflación de México (plan 7.3 y 7.6).

Cada movimiento se convierte con el FIX de Banxico de su día (o el último anterior) y se lleva a pesos del final con el
INPC de su mes. El FIX es una referencia: no es el tipo de cambio que aplicó el broker. No es la ganancia fiscal.
Si falta un dato no hay cifra: nunca se sustituye por otra.
"""

from bisect import bisect_right
from datetime import timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

from modules.pricing.models import FxRate, PriceIndex

MX = ZoneInfo("America/Mexico_City")
FIX_GAP = 7  # días que puede tener el último FIX: cubre fines de semana y asuetos
ZERO = Decimal(0)


def in_pesos(flows: list, gain: Decimal, money_return) -> dict:
    """`flows`: [(día, importe)] en USD, negativo lo que se aportó y con el valor final al cierre; suman `gain`."""
    end = flows[-1][0]
    fix = {
        observed.astimezone(MX).date(): rate
        for observed, rate in FxRate.objects.filter(
            base="USD", quote="MXN", provider="BANXICO_FIX"
        ).values_list("observed_at", "rate")
    }
    known = sorted(fix)

    def rate(day):
        i = bisect_right(known, day)
        return fix[known[i - 1]] if i and (day - known[i - 1]).days <= FIX_GAP else None

    inpc = dict(PriceIndex.objects.values_list("month", "value"))
    days = sorted({day for day, _ in flows})
    out = {
        "missing_fix": [d for d in days if rate(d) is None],
        "missing_inpc": sorted({d.replace(day=1) for d in days} - set(inpc)),
        "gain": None, "fx_effect": None, "money_pct": None,
        "real_gain": None, "real_money_pct": None, "inflation_pct": None,
    }  # fmt: skip
    if out["missing_fix"]:
        return out
    pesos = [(day, amount * rate(day)) for day, amount in flows]
    total = sum((amount for _, amount in pesos), ZERO)
    out["gain"] = f"{total:.2f}"
    # Lo que ganaron las acciones, al tipo de cambio final; el resto lo puso o lo quitó el movimiento del peso.
    out["fx_effect"] = f"{total - gain * rate(end):.2f}"
    out["money_pct"] = money_return([(d, float(a)) for d, a in pesos])
    if not out["missing_inpc"]:
        last = inpc[end.replace(day=1)]
        real = [(day, amount * last / inpc[day.replace(day=1)]) for day, amount in pesos]
        out["real_gain"] = f"{sum((a for _, a in real), ZERO):.2f}"
        out["real_money_pct"] = money_return([(d, float(a)) for d, a in real])
        out["inflation_pct"] = f"{(last / inpc[days[0].replace(day=1)] - 1) * 100:.2f}"
    return out


def missing_range(block: dict) -> tuple[list, list]:
    """Días de FIX (con margen para el último anterior) y meses de INPC que hay que pedir a Banxico."""
    days, months = block["missing_fix"], block["missing_inpc"]
    return ([days[0] - timedelta(days=FIX_GAP), days[-1]] if days else []), months
