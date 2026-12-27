"""Estados anuales de Yahoo: lectura, prioridad entre fuentes y uso en múltiplos y Fair Value. Datos ficticios."""

from datetime import timedelta
from decimal import Decimal as D
from types import SimpleNamespace

import pytest
from django.contrib.auth import get_user_model
from django.utils import timezone
from rest_framework.test import APIClient

from modules.core.models import ServerPreference
from modules.fundamentals import yahoo
from modules.fundamentals.models import FinancialYear, StatementCheck
from modules.fundamentals.multiples import for_instrument, fx_to, price_of
from modules.fundamentals.quality import _share_day
from modules.fundamentals.refresh import due, run_all, run_batch
from modules.fundamentals.services import import_financials
from modules.fundamentals.statements import fair_value_inputs, history
from modules.instruments.models import Instrument, InstrumentIdentifier
from modules.pricing.models import FxRate, MarketPrice
from modules.pricing.providers import ProviderError, ProviderRateLimit, YahooProvider

BASE = {
    "GrossProfit": 400, "CostOfRevenue": 600, "OperatingIncome": 200, "ReconciledDepreciation": 50,
    "NetIncomeCommonStockholders": 100, "OperatingCashFlow": 150, "CapitalExpenditure": -30, "TotalAssets": 1000,
    "CurrentAssets": 400, "CurrentLiabilities": 200, "TotalDebt": 300, "CashAndCashEquivalents": 100,
    "OrdinarySharesNumber": 50, "StockholdersEquity": 500,
}  # fmt: skip


def payload(years: dict, currency="USD") -> dict:
    """{cierre: {concepto: valor}} con la forma de la respuesta de Yahoo."""
    kinds = {k for values in years.values() for k in values}
    return {"timeseries": {"error": None, "result": [
        {"meta": {"type": [f"annual{k}"]}, f"annual{k}": [
            None if values.get(k) is None else {"asOfDate": end, "periodType": "12M", "currencyCode": currency,
                                                "reportedValue": {"raw": float(values[k])}}
            for end, values in years.items()
        ]} for k in kinds
    ]}}  # fmt: skip


class Fake:
    """Proveedor simulado: respuesta por símbolo; una excepción se lanza."""

    def __init__(self, answers, rates=None):
        self.answers, self.rates, self.asked = answers, rates or {}, []

    def fetch_statements(self, symbol, types):
        self.asked.append(symbol)
        answer = self.answers[symbol]
        if isinstance(answer, list):
            answer = answer.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer

    def fetch_usd_rate(self, currency):
        return D(str(self.rates[currency])), timezone.now()


def make(ticker, asset_class="STOCK", price="40", **extra):
    ins = Instrument.objects.create(
        name=ticker, market="US", currency="USD", asset_class=asset_class, **extra
    )
    InstrumentIdentifier.objects.create(instrument=ins, kind="TICKER", value=ticker)
    if price:
        MarketPrice.objects.create(
            instrument=ins, price=D(price), currency="USD", provider="T", observed_at=timezone.now()
        )
    return ins


# ------------------------------------------------------------------------------------------------ lectura
def test_los_ingresos_salen_de_utilidad_bruta_mas_costo():
    row = yahoo.annual_rows("aaa", payload({"2025-12-31": {**BASE, "OperatingRevenue": 1300}}))[0]
    assert (row["ticker"], row["revenue"], row["capex"], row["ebitda"]) == ("AAA", "1000", "30", "250")


def test_el_ingreso_operativo_solo_se_usa_si_coincide_en_otro_ejercicio():
    last = {**BASE, "CostOfRevenue": None, "OperatingRevenue": 1200}
    good = {"2025-12-31": last, "2024-12-31": {**BASE, "OperatingRevenue": 1000}}
    bad = {"2025-12-31": last, "2024-12-31": {**BASE, "OperatingRevenue": 1300}}
    assert yahoo.annual_rows("AAA", payload(good))[0]["revenue"] == "1200"
    assert "revenue" not in yahoo.annual_rows("AAA", payload(bad))[0]
    assert (
        "revenue" not in yahoo.annual_rows("AAA", payload({"2025-12-31": last}))[0]
    )  # sin con qué comprobar


def test_lo_que_no_se_entiende_se_omite_y_sin_estados_se_dice():
    data = payload({"2025-12-31": {**BASE, "TotalDebt": -5, "OrdinarySharesNumber": 0}})
    data["timeseries"]["result"] += [None, {"annualTotalAssets": [{"asOfDate": "x"}]}]
    row = yahoo.annual_rows("AAA", data)[0]
    assert "total_debt" not in row and "shares_outstanding" not in row and row["total_assets"] == "1000"
    with pytest.raises(yahoo.NoStatements):
        yahoo.annual_rows("AAA", payload({}))
    with pytest.raises(ProviderError):
        yahoo.annual_rows("AAA", {"otra": 1})


def test_solo_se_envia_el_simbolo_y_se_prueba_el_segundo_servidor():
    seen = []

    def http(url, headers):
        seen.append(url)
        if "query2" in url:
            raise ProviderError("caído", transient=True)
        return {"ok": 1}

    provider = YahooProvider(http=http, sleep=lambda _: None)
    assert provider.fetch_statements("BRK.B", ("annualTotalAssets",)) == {"ok": 1}
    assert len(seen) == 2 and "/BRK-B?type=annualTotalAssets&" in seen[1]


# ------------------------------------------------------------------------------------------- actualización
@pytest.mark.django_db
def test_se_guardan_una_vez_y_no_se_vuelve_a_preguntar_hasta_un_mes_despues():
    ins, fake = make("AAA"), Fake({"AAA": payload({"2025-12-31": BASE, "2024-12-31": BASE})})
    make("OCULTA", research_only=True)
    make("FONDO", asset_class="ETF")
    assert run_batch(10, provider=fake) == {"done": 1, "stopped": None, "retry_after": 0, "remaining": 0}
    assert run_batch(10, provider=fake)["done"] == 0 and fake.asked == ["AAA"]
    StatementCheck.objects.update(checked_at=timezone.now() - timedelta(days=31))
    assert run_batch(10, provider=fake)["done"] == 1
    assert FinancialYear.objects.filter(instrument=ins).count() == 2  # sin cambios no hay versión nueva


@pytest.mark.django_db
def test_yahoo_no_reemplaza_lo_que_viene_de_otra_fuente():
    ins = make("AAA")
    import_financials(
        [{"ticker": "AAA", "fiscal_year": 2025, "period_end": "2025-12-31", "revenue": "7"}], "CSV"
    )
    run_batch(10, provider=Fake({"AAA": payload({"2025-12-31": BASE, "2024-12-31": BASE})}))
    assert [(r["fiscal_year"], r["source"], r["revenue"]) for r in history(ins)] == [
        (2025, "CSV", D(7)), (2024, "YAHOO_UNOFFICIAL", D(1000)),
    ]  # fmt: skip


@pytest.mark.django_db
def test_sin_estados_se_guarda_el_motivo_y_una_caida_no_cuenta_como_consulta():
    a, b = make("AAA"), make("BBB")
    out = run_batch(10, provider=Fake({"AAA": payload({}), "BBB": ProviderError("caído", transient=True)}))
    assert (out["done"], out["stopped"], out["remaining"]) == (1, "caído", 1)
    assert "no tiene estados" in for_instrument(a, "AAA")["reason"] and list(due()) == [b]


@pytest.mark.django_db
def test_el_trabajo_en_segundo_plano_espera_cuando_se_acaba_el_limite():
    make("AAA")
    waits, limit = [], ProviderRateLimit("límite", 12)
    out = run_all(Fake({"AAA": [limit, payload({"2025-12-31": BASE})]}), sleep=waits.append)
    assert (out["done"], out["remaining"], waits) == (1, 0, [13])


@pytest.mark.django_db
def test_con_yahoo_apagado_no_se_consulta(monkeypatch):
    monkeypatch.delenv("SEC_CONTACT", raising=False)
    make("AAA")
    ServerPreference.objects.create(name="YAHOO_FALLBACK", value="0")
    fake = Fake({})
    out = run_batch(10, provider=fake)
    assert "desactivado" in out["stopped"] and out["remaining"] == 1 and fake.asked == []


@pytest.mark.django_db
def test_la_api_actualiza_por_partes(monkeypatch):
    monkeypatch.delenv("SEC_CONTACT", raising=False)
    names = [f"T{i}" for i in range(6)]
    for name in names:
        make(name)
    fake = Fake({n: payload({"2025-12-31": BASE}) for n in names})
    monkeypatch.setattr("modules.fundamentals.refresh.YahooProvider", lambda: fake)
    url = "/api/v1/fundamentals/multiples/refresh"
    assert APIClient().post(url, {"auto": True}, format="json").status_code in (401, 403)
    client = APIClient()
    client.force_authenticate(get_user_model().objects.create_user("u"))
    first = client.post(url, {"auto": True}, format="json").json()
    assert (first["done"], first["remaining"]) == (4, 2)
    assert client.post(url, {"auto": True}, format="json").json()["remaining"] == 0
    assert client.post(url, {}, format="json").status_code == 400
    assert client.post(url, {"since": "2026-01-01T00:00:00"}, format="json").status_code == 400
    # El reloj de Windows puede dar la misma hora a la última consulta y al botón.
    StatementCheck.objects.update(checked_at=timezone.now() - timedelta(minutes=1))
    since = timezone.now().isoformat()  # el botón los pide todos otra vez, y termina
    assert [client.post(url, {"since": since}, format="json").json()["remaining"] for _ in range(2)] == [2, 0]
    ServerPreference.objects.create(name="MARKET_AUTO_REFRESH", value="0")
    StatementCheck.objects.all().delete()
    assert client.post(url, {"auto": True}, format="json").json()["remaining"] == 0 and len(fake.asked) == 12


# ------------------------------------------------------------------------------------------------- uso
@pytest.mark.django_db
def test_un_adr_en_otra_moneda_se_convierte_y_sin_tipo_de_cambio_no_se_inventa():
    ins = make("TSM", asset_class="ADR", price="100")
    data = {"2025-12-31": {**BASE, "OrdinarySharesNumber": 500, "NetIncomeCommonStockholders": 10000}}
    run_batch(10, provider=Fake({"TSM": payload(data, "TWD")}, {"TWD": 30}))
    row = for_instrument(ins, "TSM")
    # 500 ordinarias = 100 ADR; a 100 USD valen 10,000 USD = 300,000 TWD; entre 10,000 de utilidad, 30
    assert (row["pe"], row["market_cap"], row["currency"]) == ("30.00", "10000", "USD") and "TWD" in row[
        "note"
    ]
    inputs = fair_value_inputs(ins)
    assert (inputs["diluted_shares"], inputs["eps"], inputs["fcff_base"]) == ("100", "3.3333", "4")
    FxRate.objects.update(observed_at=timezone.now() - timedelta(days=11))
    row = for_instrument(ins, "TSM")
    assert row["pe"] is None and row["roe"] is not None and "falta un tipo de cambio" in row["note"]
    assert "TWD" in fair_value_inputs(ins)["reason"]


@pytest.mark.django_db
def test_un_split_posterior_a_la_descarga_ajusta_las_acciones():
    from modules.technical.models import TechnicalClose

    ins = make("AAA", price=None)
    run_batch(10, provider=Fake({"AAA": payload({"2025-12-31": BASE})}))
    today = timezone.localdate()
    FinancialYear.objects.update(created_at=timezone.now() - timedelta(days=5))
    for back in range(10, 0, -1):  # 2 a 1 hace dos días: 40 pasa a 20
        close = D(40) if back > 2 else D(20)
        TechnicalClose.objects.create(
            instrument=ins, date=today - timedelta(days=back), close=close, adj_close=D(20), currency="USD", provider="Y"
        )  # fmt: skip
    assert for_instrument(ins, "AAA")["pe"] == "20.00"  # 100 acciones × 20 ÷ 100, no 10


@pytest.mark.django_db
def test_datos_para_fair_value():
    ins = make("AAA")
    old = {**BASE, "GrossProfit": 210, "CostOfRevenue": 40, "OperatingCashFlow": 60}
    run_batch(10, provider=Fake({"AAA": payload({"2025-12-31": BASE, "2023-12-31": old})}))
    data = fair_value_inputs(ins)
    assert {k: data[k] for k in ("fcff_base", "net_debt", "diluted_shares", "eps")} == {
        "fcff_base": "120", "net_debt": "200", "diluted_shares": "50", "eps": "2.0000",
    }  # fmt: skip
    assert data["revenue_growth"] == {"pct": "100.0", "from": 2023, "to": 2025}  # de 250 a 1,000 en dos años
    assert data["net_income_growth"] == {"pct": "0.0", "from": 2023, "to": 2025}
    assert (data["price"]["value"], data["price"]["provider"]) == price_of(ins)[::3]
    assert data["bank"] is False and data["metrics"]["p_fcf"] == "2.4000"  # 120 entre 50
    assert D(data["book_value"]) == FinancialYear.objects.get(fiscal_year=2025).equity / 50
    ins.sector_kind = "bank"
    ins.save()
    bank = fair_value_inputs(ins)
    assert bank["fcff_base"] is None and bank["bank"] is True
    assert set(bank["metrics"]) == {"pe", "p_b"} and bank["roe"][0]["year"] == 2025


@pytest.mark.django_db
def test_perdidas_y_flujo_negativo_no_se_copian():
    ins = make("AAA")
    loss = {**BASE, "NetIncomeCommonStockholders": -10, "OperatingCashFlow": -5}
    run_batch(10, provider=Fake({"AAA": payload({"2025-12-31": loss})}))
    data = fair_value_inputs(ins)
    assert data["fcff_base"] is None and data["eps"] is None and len(data["notes"]) == 2
    client = APIClient()
    client.force_authenticate(get_user_model().objects.create_user("u"))
    assert client.get(f"/api/v1/fundamentals/{ins.id}/fair-value-inputs").json()["fcff_base"] is None
    assert client.get("/api/v1/fundamentals/99999/fair-value-inputs").status_code == 404


@pytest.mark.django_db
def test_no_pagar_dividendos_no_es_lo_mismo_que_no_saberlo():
    from modules.technical.models import TechnicalClose

    ins = make("AAA", price="20")
    run_batch(10, provider=Fake({"AAA": payload({"2025-12-31": BASE})}))
    assert fair_value_inputs(ins)["dividend_12m"] is None  # sin un año de cierres no se sabe
    today = timezone.localdate()
    TechnicalClose.objects.bulk_create(
        TechnicalClose(
            instrument=ins, date=today - timedelta(days=back), close=D(20), adj_close=D(20), currency="USD", provider="Y"
        )
        for back in range(380)
    )  # fmt: skip
    assert D(fair_value_inputs(ins)["dividend_12m"]) == 0


@pytest.mark.django_db
def test_las_fechas_son_las_de_mexico_a_cualquier_hora():
    """A las 8 p. m. de México ya es el día siguiente en UTC."""
    night = timezone.localtime().replace(hour=20, minute=0) - timedelta(days=11)
    rate = FxRate.objects.create(base="USD", quote="TWD", rate=30, provider="T", observed_at=night)
    assert fx_to("TWD", "USD") is None
    rate.observed_at = night + timedelta(days=1)
    rate.save()
    assert fx_to("TWD", "USD") == (30, timezone.localdate() - timedelta(days=10))
    year = SimpleNamespace(source="YAHOO_UNOFFICIAL", created_at=night)
    assert _share_day(year) == timezone.localdate() - timedelta(days=11)


# ------------------------------------------------------------------------------------------------- últimos 12 meses
def with_trailing(base: dict, end: str, flows: dict, sheets: dict, currency="USD") -> dict:
    """Añade a la respuesta anual los últimos 12 meses y los balances trimestrales."""

    def block(kind, points, period):
        return {kind: [{"asOfDate": d, "periodType": period, "currencyCode": currency,
                        "reportedValue": {"raw": float(v)}} for d, v in points]}  # fmt: skip

    result = [block(f"trailing{k}", [(end, v)], "TTM") for k, v in flows.items()]
    kinds = {k for values in sheets.values() for k in values}
    result += [block(f"quarterly{k}", [(d, v[k]) for d, v in sheets.items() if k in v], "3M") for k in kinds]
    return {"timeseries": {"error": None, "result": base["timeseries"]["result"] + result}}


def ago(days):
    return (timezone.localdate() - timedelta(days=days)).isoformat()


FLOWS = {"GrossProfit": 900, "CostOfRevenue": 1100, "OperatingIncome": 450, "ReconciledDepreciation": 50,
         "NetIncomeCommonStockholders": 250, "OperatingCashFlow": 300, "CapitalExpenditure": -100}  # fmt: skip
SHEET = {
    "TotalDebt": 300,
    "CashAndCashEquivalents": 100,
    "StockholdersEquity": 700,
    "OrdinarySharesNumber": 50,
}


@pytest.mark.django_db
def test_los_multiplos_de_hoy_usan_los_ultimos_doce_meses():
    ins = make("AAA")  # 40 por título
    sheets = {ago(60): SHEET, ago(425): {**SHEET, "StockholdersEquity": 300}}
    fake = Fake({"AAA": with_trailing(payload({ago(330): BASE}), ago(60), FLOWS, sheets)})
    run_batch(10, provider=fake)
    row = for_instrument(ins, "AAA")
    assert row["pe"] == "20.00"  # el ejercicio no cambia: 2000 / 100
    recent = row["recent"]
    assert (recent["basis"], recent["period_end"].isoformat()) == ("TTM", ago(60))
    # 2000 de valor de mercado; EV 2200; EBITDA 500; flujo libre 200; capital promedio 500
    assert (recent["pe"], recent["ps"], recent["p_fcf"], recent["ev_ebitda"]) == (
        "8.00",
        "1.00",
        "10.00",
        "4.40",
    )
    assert (recent["roe"], recent["net_margin"], recent["net_debt_ebitda"]) == ("50.00", "12.50", "0.40")


@pytest.mark.django_db
def test_sin_doce_meses_utiles_vale_el_ejercicio():
    def basis(ticker, answer):
        ins = make(ticker)
        run_batch(10, provider=Fake({ticker: answer}))
        return for_instrument(ins, ticker)["recent"]["basis"]

    year = payload({ago(330): BASE})
    assert basis("AAA", year) == "YEAR"
    assert basis("BBB", with_trailing(payload({ago(60): BASE}), ago(55), FLOWS, {ago(55): SHEET})) == "YEAR"
    assert (
        basis("CCC", with_trailing(payload({ago(700): BASE}), ago(300), FLOWS, {ago(300): SHEET})) == "YEAR"
    )
    assert basis("DDD", with_trailing(year, ago(60), FLOWS, {ago(300): SHEET})) == "YEAR"  # balance muy viejo
    assert basis("EEE", with_trailing(year, ago(60), FLOWS, {})) == "YEAR"
    assert basis("FFF", with_trailing(year, ago(60), {"GrossProfit": 1}, {ago(60): SHEET})) == "YEAR"
    # Un balance en otra moneda no se mezcla con los resultados.
    mixed = with_trailing(year, ago(60), FLOWS, {})
    mixed["timeseries"]["result"] += with_trailing(payload({}), ago(60), {}, {ago(60): SHEET}, "EUR")[
        "timeseries"
    ]["result"]
    assert basis("GGG", mixed) == "YEAR"


@pytest.mark.django_db
def test_una_consulta_anterior_sin_doce_meses_se_repite_una_vez():
    ins = make("AAA")
    StatementCheck.objects.create(instrument=ins, checked_at=timezone.now())
    assert list(due()) == [ins]
    run_batch(10, provider=Fake({"AAA": payload({ago(330): BASE})}))
    assert list(due()) == []


def test_los_ingresos_de_doce_meses_solo_se_usan_si_se_comprueban():
    flows = {"NetIncomeCommonStockholders": 250, "OperatingRevenue": 1950}
    without = with_trailing(payload({ago(330): BASE}), ago(60), flows, {ago(60): SHEET})
    assert yahoo.trailing_figures(without)["revenue"] is None
    checked = with_trailing(
        payload({ago(330): {**BASE, "OperatingRevenue": 1000}}), ago(60), flows, {ago(60): SHEET}
    )
    assert yahoo.trailing_figures(checked)["revenue"] == 1950


@pytest.mark.django_db
def test_un_split_despues_de_descargar_los_doce_meses_ajusta_las_acciones(monkeypatch):
    ins = make("AAA")
    fake = Fake({"AAA": with_trailing(payload({ago(330): BASE}), ago(60), FLOWS, {ago(60): SHEET})})
    run_batch(10, provider=fake)
    monkeypatch.setattr("modules.fundamentals.multiples.split_ratio", lambda *a: D(2))
    assert for_instrument(ins, "AAA")["recent"]["pe"] == "16.00"
