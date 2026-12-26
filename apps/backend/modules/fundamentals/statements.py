"""Estados anuales listos para mostrarse: los números de la ficha y los datos que se copian a Fair Value."""

from decimal import Decimal

from .multiples import comparables, fx_to, price_of, shares_today
from .quality import measures
from .services import latest_years

YEARS = 5


def history(instrument) -> list[dict]:
    """Un renglón por ejercicio, del más reciente al más antiguo, en la moneda en que informa la empresa."""
    years = latest_years(instrument)[: YEARS + 1]
    bank = instrument.sector_kind == "bank"
    return [
        {
            "fiscal_year": y.fiscal_year,
            "period_end": y.period_end,
            "currency": y.currency,
            "source": y.source,
            "revenue": y.revenue,
            "net_income": y.net_income,
            "free_cash_flow": y.free_cash_flow,
            "net_debt": None if y.total_debt is None or y.cash is None else y.total_debt - y.cash,
            **measures(y, before, bank),
        }
        for y, before in zip(years, [*years[1:], None], strict=False)
    ][:YEARS]


def _yearly_growth(years, value) -> dict | None:
    """Cambio anual compuesto entre el ejercicio más antiguo y el más reciente con ese dato, ambos positivos."""
    seen = [
        (y.fiscal_year, value(y)) for y in years if y.currency == years[0].currency and value(y) is not None
    ]
    if len(seen) < 2 or seen[0][0] != years[0].fiscal_year or seen[0][1] <= 0 or seen[-1][1] <= 0:
        return None
    span = seen[0][0] - seen[-1][0]
    rate = float(seen[0][1] / seen[-1][1]) ** (1 / span) - 1
    return {"pct": f"{rate * 100:.1f}", "from": seen[-1][0], "to": seen[0][0]}


def fair_value_inputs(instrument) -> dict:
    """Solo datos publicados, en la moneda del precio y por acción cotizada (o por ADR). No propone supuestos."""
    years = latest_years(instrument)[:YEARS]
    if instrument.asset_class not in ("STOCK", "ADR") or not years:
        return {"reason": "Sin estados financieros cargados."}
    fy, price = years[0], price_of(instrument)
    if price is None:
        return {"reason": "Sin precio guardado."}
    fx = fx_to(fy.currency, price[1])
    if fx is None:
        return {"reason": f"Sus estados están en {fy.currency} y falta un tipo de cambio reciente."}
    shares, notes = shares_today(fy, price[2]), []
    if instrument.asset_class == "ADR":
        shares = shares / fy.adr_ratio if shares and fy.adr_ratio else None
        if shares is None:
            notes.append("Falta cuántas acciones representa cada ADR.")
    if fy.currency != price[1]:
        notes.append(
            f"Convertido de {fy.currency} a {price[1]} con el tipo de cambio del {fx[1].isoformat()}."
        )

    def money(value):
        return None if value is None else str((value / fx[0]).quantize(Decimal(1)))

    bank, fcf = instrument.sector_kind == "bank", fy.free_cash_flow
    if bank:
        notes.append("Es un banco: el flujo de caja libre no sirve para valorarlo.")
    elif fcf is not None and fcf <= 0:
        notes.append("Su flujo de caja libre fue negativo: el DCF no parte de él.")
    eps = None
    if shares and fy.net_income is not None and fy.net_income > 0:
        eps = str((fy.net_income / fx[0] / shares).quantize(Decimal("0.0001")))
    else:
        notes.append("Sin utilidad por acción positiva no hay P/E.")
    ticker = instrument.identifiers.filter(kind="TICKER").values_list("value", flat=True).first() or ""
    peers = [
        {"ticker": r["ticker"], "pe": r["pe"]} for r in comparables(instrument, ticker)["rows"] if r.get("pe")
    ]
    return {
        "reason": None,
        "fiscal_year": fy.fiscal_year,
        "period_end": fy.period_end,
        "source": fy.source,
        "currency": price[1],
        "fcff_base": money(fcf) if not bank and fcf is not None and fcf > 0 else None,
        "net_debt": None if bank or fy.total_debt is None or fy.cash is None else money(fy.total_debt - fy.cash),
        "diluted_shares": str(shares.quantize(Decimal(1))) if shares else None,
        "eps": eps,
        "peers": peers,
        "revenue_growth": _yearly_growth(years, lambda y: y.revenue),
        "fcf_growth": None if bank else _yearly_growth(years, lambda y: y.free_cash_flow),
        "notes": notes,
    }  # fmt: skip
