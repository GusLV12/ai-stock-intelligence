import math
import random
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal as D

import pytest
from django.contrib.auth import get_user_model
from django.utils import timezone
from rest_framework.test import APIClient

from modules.accounts.models import InvestmentAccount
from modules.imports.models import PositionSnapshot
from modules.instruments.models import Instrument, InstrumentIdentifier
from modules.portfolio.services import record_buy
from modules.pricing.history_models import DailyClose
from modules.pricing.services import record_price
from modules.technical.models import TechnicalClose

from . import risk, risk_api

START = date(2025, 1, 1)


def bars(returns_, start_price=100.0, start=START):
    p, out = start_price, [(start, start_price)]
    for i, r in enumerate(returns_, start=1):
        p *= 1 + r
        out.append((start + timedelta(days=i), p))
    return out


def test_retornos_y_caida_maxima_ejemplo_manual():
    b = [(START + timedelta(days=i), p) for i, p in enumerate([100.0, 120.0, 90.0, 110.0])]
    assert [round(r, 6) for _, r in risk.returns(b)] == [0.2, -0.25, round(110 / 90 - 1, 6)]
    assert risk.max_drawdown(b) == pytest.approx(-0.25)  # de 120 a 90
    assert risk.max_drawdown([(START, 1.0), (START + timedelta(days=1), 2.0)]) == 0.0


def test_volatilidad_anualizada_de_una_serie_alterna_conocida():
    r = [0.01, -0.01] * 40  # media ~0, desviación muestral conocida
    res = risk.analyze({"A": bars(r)})
    expected = math.sqrt(sum((x - 0) ** 2 for x in r) / (len(r) - 1)) * math.sqrt(252)
    assert res["assets"]["A"]["annualized_volatility"] == pytest.approx(expected, rel=1e-3)
    assert res["assets"]["A"]["observations"] == 80


def test_correlacion_perfecta_inversa_y_sin_variacion():
    rng = random.Random(1)
    base = [rng.uniform(-0.02, 0.02) for _ in range(100)]
    series = {"A": bars(base), "B": bars(base), "C": bars([-x for x in base])}
    m = risk.analyze(series)["correlation_matrix"]
    assert m["A"]["B"] == pytest.approx(1.0, abs=1e-6) and m["A"]["C"] == pytest.approx(-1.0, abs=1e-3)
    assert m["A"]["A"] == 1.0
    plano = risk.analyze({"A": bars(base), "P": bars([0.0] * 100)})["correlation_matrix"]
    assert plano["A"]["P"] is None  # serie constante: correlación indefinida, no 0


def test_historial_insuficiente_se_omite_con_motivo():
    res = risk.analyze({"A": bars([0.01] * 5), "B": bars([0.01, -0.01] * 40)})
    assert "A" in res["skipped"] and "insuficiente" in res["skipped"]["A"] and "B" in res["assets"]
    assert any("sin historial suficiente" in w.lower() for w in res["warnings"])


def test_poca_superposicion_no_correlaciona():
    a = bars([0.01, -0.01] * 40, start=START)
    b = bars([0.02, -0.02] * 40, start=START + timedelta(days=70))  # fechas casi disjuntas
    assert risk.analyze({"A": a, "B": b})["correlation_matrix"]["A"]["B"] is None


def test_la_diversificacion_reduce_la_volatilidad_del_portafolio():
    rng = random.Random(7)
    a = [rng.uniform(-0.02, 0.02) for _ in range(150)]
    b = [rng.uniform(-0.02, 0.02) for _ in range(150)]  # independiente de A
    res = risk.analyze({"A": bars(a), "B": bars(b)}, {"A": 0.5, "B": 0.5})
    p = res["portfolio"]
    assert (
        p["annualized_volatility"] < p["weighted_average_asset_volatility"]
        and p["diversification_benefit"] > 0
    )
    assert p["covered_share_of_invested"] == pytest.approx(1.0)


def test_el_efectivo_aporta_volatilidad_cero_y_la_cobertura_parcial_se_avisa():
    r = [0.01, -0.01] * 40
    con = risk.analyze({"A": bars(r)}, {"A": 0.5, "CASH": 0.5})["portfolio"]
    solo = risk.analyze({"A": bars(r)}, {"A": 1.0})["portfolio"]
    assert con["annualized_volatility"] == pytest.approx(solo["annualized_volatility"] * 0.5, rel=1e-6)
    parcial = risk.analyze({"A": bars(r)}, {"A": 0.3, "SIN": 0.7})
    assert any("cubren 30%" in w for w in parcial["warnings"])


def test_beta_de_una_serie_que_dobla_al_indice():
    rng = random.Random(5)
    index = [rng.uniform(-0.02, 0.02) for _ in range(120)]
    res = risk.analyze(
        {"A": bars([2 * x for x in index]), "I": bars(index)},
        {"A": 0.5, "I": 0.25, "CASH": 0.25},
        bars(index),
    )
    assert res["assets"]["A"]["beta"] == pytest.approx(2.0, rel=1e-6)
    assert res["assets"]["I"]["beta"] == pytest.approx(1.0, rel=1e-6)
    assert res["portfolio"]["beta"] == pytest.approx(1.25, rel=1e-6)  # 0.5·2 + 0.25·1 + efectivo


def test_beta_no_evaluable_sin_indice_o_con_un_indice_plano():
    r = [0.01, -0.01] * 40
    assert risk.analyze({"A": bars(r)}, {"A": 1.0})["portfolio"]["beta"] is None
    assert risk.analyze({"A": bars(r)}, {"A": 1.0}, bars([0.0] * 80))["portfolio"]["beta"] is None
    assert risk.analyze({"A": bars(r)}, {"A": 1.0}, bars(r[:40]))["portfolio"]["beta"] is None


def test_perdida_diaria_con_un_ejemplo_calculado_a_mano():
    # 100 días: el peor 5 % son −10, −8, −6, −4 y −2 %. VaR = 2 %; promedio de los cinco = 6 %.
    r = [0.001] * 95 + [-0.10, -0.08, -0.06, -0.04, -0.02]
    loss = risk.analyze({"A": bars(r)}, {"A": 1.0})["portfolio"]["daily_losses"]
    assert loss["tail_days"] == 5
    assert loss["var_95"] == pytest.approx(0.02) and loss["expected_shortfall_95"] == pytest.approx(0.06)
    assert loss["worst_day"]["return"] == pytest.approx(-0.10)
    assert loss["worst_day"]["date"] == START + timedelta(days=96)


def test_perdida_diaria_exige_cien_dias_y_nunca_es_negativa():
    corta = risk.analyze({"A": bars([0.01, -0.01] * 40)}, {"A": 1.0})
    assert corta["portfolio"]["daily_losses"] is None
    assert any("hacen falta 100" in w for w in corta["warnings"])
    sube = risk.analyze({"A": bars([0.01] * 120)}, {"A": 1.0})["portfolio"]["daily_losses"]
    assert sube["var_95"] == 0.0 and sube["expected_shortfall_95"] == 0.0


def test_caida_de_la_cartera_con_un_ejemplo_calculado_a_mano():
    # 1 → 1.10 → 0.88 (−20 %) → 1.10 (recupera) → 0.99 (−10 %) y sin cambios después.
    r = [0.10, -0.20, 0.25, -0.10] + [0.0] * 60
    fall = risk.analyze({"A": bars(r)}, {"A": 1.0})["portfolio"]["worst_fall"]
    assert fall["value"] == pytest.approx(-0.20)
    assert (fall["peak_date"], fall["trough_date"], fall["recovered_date"]) == tuple(
        START + timedelta(days=d) for d in (1, 2, 3)
    )


def test_caida_desde_el_primer_dia_sin_recuperar_y_serie_que_solo_sube():
    baja = risk.analyze({"A": bars([-0.5] + [0.0] * 70)}, {"A": 0.5, "CASH": 0.5})["portfolio"]["worst_fall"]
    assert baja["value"] == pytest.approx(-0.25)  # la mitad es efectivo
    assert baja["peak_date"] == START and baja["recovered_date"] is None
    sube = risk.analyze({"A": bars([0.01] * 70)}, {"A": 1.0})["portfolio"]["worst_fall"]
    assert sube == {"value": 0.0, "peak_date": None, "trough_date": None, "recovered_date": None}


def test_parte_del_riesgo_suma_uno_y_no_es_el_peso():
    rng = random.Random(9)
    base = [rng.uniform(-0.02, 0.02) for _ in range(120)]
    series = {"A": bars(base), "B": bars([3 * x for x in base]), "C": bars([-x for x in base])}
    p = risk.analyze(series, {"A": 0.4, "B": 0.4, "C": 0.1, "CASH": 0.1})["portfolio"]["risk_shares"]
    # Se mueven juntas: 0.4 + 1.2 − 0.1 = 1.5 veces la serie base.
    assert sum(p.values()) == pytest.approx(1.0) and list(p) == ["B", "A", "C"]
    assert p["B"] == pytest.approx(1.2 / 1.5, rel=1e-6) and p["C"] == pytest.approx(-0.1 / 1.5, rel=1e-6)
    quieta = risk.analyze({"A": bars([0.0] * 80)}, {"A": 1.0})["portfolio"]
    assert quieta["risk_shares"] is None


def test_siempre_avisa_que_es_historico():
    assert "no son una predicción" in risk.analyze({"A": bars([0.01, -0.01] * 40)})["warnings"][0]


# ---------- historial de Yahoo y refresco ----------

NOW = datetime(2026, 11, 14, 18, 0, tzinfo=UTC)


def yahoo_history(days=70, price=100.0, hoy=True):
    stamps, closes = [], []
    base = int(datetime(2026, 11, 14, 14, 30, tzinfo=UTC).timestamp())
    for i in range(days):
        stamps.append(base - (days - 1 - i) * 86400)
        closes.append(price + i * 0.5)
    if hoy:
        pass
    return {"chart": {"result": [{"meta": {"currency": "USD", "gmtoffset": -18000},
                                  "timestamp": stamps, "indicators": {"quote": [{"close": closes}]}}], "error": None}}  # fmt: skip


def provider(response):
    from modules.pricing.providers import YahooProvider
    from modules.pricing.test_fallback import fake_http

    return YahooProvider(http=fake_http(response), sleep=lambda s: None, now=lambda: NOW)


def test_fetch_history_descarta_hoy_nulos_y_no_positivos():
    resp = yahoo_history(5)
    q = resp["chart"]["result"][0]["indicators"]["quote"][0]["close"]
    q[1], q[2] = None, -3.0
    out = provider(resp).fetch_history("AAA", "3mo")
    days = [d for d, _ in out["bars"]]
    assert (
        out["currency"] == "USD" and date(2026, 11, 14) not in days
    )  # la barra de hoy (puede estar a medias)
    assert len(out["bars"]) == 2 and days == sorted(days)  # 5 barras: hoy, 1 nula y 1 negativa fuera


@pytest.mark.parametrize(
    "data,msg",
    [({"chart": {"result": None, "error": {"code": "x"}}}, "no tiene historial"), ({}, "formato"),
     ({"chart": {"result": [{"meta": {"currency": "USD"}}]}}, "formato"),
     ({"chart": {"result": [{"meta": {"currency": ""}, "timestamp": [1], "indicators": {"quote": [{"close": [1.0]}]}}]}}, "moneda"),
     ({"chart": {"result": [{"meta": {"currency": "USD"}, "timestamp": [1], "indicators": {"quote": [{"close": [None]}]}}]}}, "cierres válidos")],
)  # fmt: skip
def test_fetch_history_respuestas_invalidas(data, msg):
    from modules.pricing.providers import ProviderError

    with pytest.raises(ProviderError, match=msg):
        provider(data).fetch_history("AAA", "1y")


def test_rango_no_soportado():
    from modules.pricing.providers import ProviderError

    with pytest.raises(ProviderError, match="no soportado"):
        provider(yahoo_history()).fetch_history("AAA", "10y")


@pytest.fixture
def held(db):
    user = get_user_model().objects.create_user("ana", password="x")
    acc = InvestmentAccount.objects.create(owner=user, name="GBM", broker="GBM_USA")
    out = {}
    for t, cls in (("AAA", "STOCK"), ("BBB", "STOCK")):
        ins = Instrument.objects.create(asset_class=cls, name=t, quantity_scale=8)
        InstrumentIdentifier.objects.create(instrument=ins, kind="TICKER", value=t)
        record_buy(
            account=acc,
            instrument=ins,
            quantity=D(1),
            price=D(100),
            executed_at=datetime(2026, 1, 1, tzinfo=UTC),
        )
        record_price(ins, D(100), "MANUAL", datetime.now(UTC))
        out[t] = ins
    PositionSnapshot.objects.create(
        account=acc, file_sha256="a" * 64, as_of=datetime.now(UTC), cash_amount=D(100)
    )
    return user, out


def test_refresh_history_es_idempotente_y_no_duplica(held):
    from modules.pricing.history import refresh_history

    p = provider(yahoo_history(40))
    res = refresh_history(p, "3mo")
    assert sum(res["saved"].values()) > 0 and not res["failed"]
    n = DailyClose.objects.count()
    again = refresh_history(provider(yahoo_history(40)), "3mo")
    assert (
        DailyClose.objects.count() == n
        and again["saved"] == {}
        and sorted(again["unchanged"]) == ["AAA", "BBB"]
    )
    assert {c.provider for c in DailyClose.objects.all()} == {"YAHOO_UNOFFICIAL"}


def test_refresh_history_aborta_si_el_proveedor_cae_y_valida_moneda(held):
    from modules.pricing.history import refresh_history
    from modules.pricing.providers import ProviderError

    caido = provider(ProviderError("caído", transient=True))
    res = refresh_history(caido, "1y")
    assert "_abortado" in res["failed"] and DailyClose.objects.count() == 0
    mxn = yahoo_history(40)
    mxn["chart"]["result"][0]["meta"]["currency"] = "MXN"
    res = refresh_history(provider(mxn), "1y")
    assert "moneda" in " ".join(res["failed"].values()) and DailyClose.objects.count() == 0


# ---------- API ----------


def client_for(user):
    c = APIClient()
    c.force_authenticate(user)
    return c


def test_riesgo_agrega_pesos_de_cuentas_repetidas(held, monkeypatch):
    from . import risk_api

    user, instruments = held
    other = InvestmentAccount.objects.create(owner=user, name="Segunda", broker="GBM_USA")
    record_buy(
        account=other,
        instrument=instruments["AAA"],
        quantity=D(2),
        price=D(100),
        executed_at=datetime(2026, 1, 1, tzinfo=UTC),
    )
    captured = {}
    monkeypatch.setattr(risk_api, "_series_for", lambda *args: ({}, []))

    def analyze(series, weights, index=None):
        captured.update(weights)
        return {"assets": {}, "warnings": []}

    monkeypatch.setattr(risk_api.risk, "analyze", analyze)
    risk_api.risk_report(user, 365)
    assert captured["AAA"] == pytest.approx(0.6)


def load_closes(ins, returns_):
    today = timezone.localdate()  # el día de México, como la app
    p, day = 100.0, today - timedelta(days=len(returns_) + 5)
    rows = [
        DailyClose(
            instrument=ins, date=day, close=D(str(round(p, 6))), currency="USD", provider="YAHOO_UNOFFICIAL"
        )
    ]
    for r in returns_:
        day += timedelta(days=1)
        p *= 1 + r
        rows.append(
            DailyClose(
                instrument=ins,
                date=day,
                close=D(str(round(p, 6))),
                currency="USD",
                provider="YAHOO_UNOFFICIAL",
            )
        )
    DailyClose.objects.bulk_create(rows)


def test_api_riesgo_con_ventana_y_cobertura(held):
    user, ins = held
    rng = random.Random(3)
    load_closes(ins["AAA"], [rng.uniform(-0.02, 0.02) for _ in range(120)])
    load_closes(ins["BBB"], [rng.uniform(-0.02, 0.02) for _ in range(120)])
    d = client_for(user).get("/api/v1/portfolio/risk?window_days=365").json()
    assert d["evaluable"] and set(d["assets"]) == {"AAA", "BBB"} and d["requested_window_days"] == 365
    assert d["portfolio"]["annualized_volatility"] is not None and "no predicen" in d["disclaimer"]
    assert d["correlation_matrix"]["AAA"]["BBB"] is not None and d["providers"] == ["YAHOO_UNOFFICIAL"]
    assert float(d["portfolio"]["covered_share_of_invested"]) == pytest.approx(1.0)


def test_api_caida_contra_el_limite_de_la_politica(held):
    user, ins = held
    for i in ins.values():
        load_closes(i, [0.0] * 40 + [-0.3] + [0.0] * 40)
    c = client_for(user)
    fall = c.get("/api/v1/portfolio/risk").json()["portfolio"]["worst_fall"]
    assert float(fall["value"]) == pytest.approx(-0.2) and "limit_pct" not in fall  # un tercio es efectivo
    assert float(fall["value_usd"]) == pytest.approx(-60, abs=0.01)
    for limit, over in ((15, True), (25, False)):
        r = c.post("/api/v1/portfolio/policies", {"max_drawdown_pct": limit}, format="json")
        assert r.status_code == 201 and float(r.json()["max_drawdown_pct"]) == limit
        fall = c.get("/api/v1/portfolio/risk").json()["portfolio"]["worst_fall"]
        assert float(fall["limit_pct"]) == limit and fall["over_limit"] is over


def test_api_beta_y_perdida_en_dinero(held):
    user, ins = held
    rng = random.Random(4)
    index = [rng.uniform(-0.02, 0.02) for _ in range(120)]
    for i in ins.values():
        load_closes(i, index)
    sin = client_for(user).get("/api/v1/portfolio/risk").json()
    assert sin["index"] is None and sin["portfolio"]["beta"] is None
    assert any("Sin beta" in w for w in sin["warnings"])
    voo = Instrument.objects.create(asset_class="ETF", name="VOO", quantity_scale=8)
    InstrumentIdentifier.objects.create(instrument=voo, kind="TICKER", value="VOO")
    load_closes(voo, index)
    d = client_for(user).get("/api/v1/portfolio/risk").json()
    assert d["index"] == "VOO" and "VOO" not in d["assets"]  # sirve de medida, no es una posición
    assert float(d["portfolio"]["beta"]) == pytest.approx(2 / 3, rel=1e-3)  # un tercio es efectivo
    loss = d["portfolio"]["daily_losses"]
    assert float(loss["var_95_usd"]) == pytest.approx(float(loss["var_95"]) * 300, abs=0.01)
    assert float(loss["expected_shortfall_95_usd"]) >= float(loss["var_95_usd"]) > 0


def test_api_avisa_que_emisoras_no_tienen_historial(held):
    user, ins = held
    load_closes(ins["AAA"], [0.01, -0.01] * 40)
    d = client_for(user).get("/api/v1/portfolio/risk").json()
    assert (
        any("Sin historial guardado" in w and "BBB" in w for w in d["warnings"]) and "BBB" not in d["assets"]
    )


@pytest.mark.parametrize("w", ["10", "abc", "99999", "-5"])
def test_api_valida_la_ventana(held, w):
    assert client_for(held[0]).get(f"/api/v1/portfolio/risk?window_days={w}").status_code == 400


def test_api_sin_posiciones_y_autenticacion(held):
    otro = get_user_model().objects.create_user("beto", password="x")
    assert client_for(otro).get("/api/v1/portfolio/risk").json()["evaluable"] is False
    assert APIClient().get("/api/v1/portfolio/risk").status_code in (401, 403)


def test_el_riesgo_usa_las_velas_recientes_de_tecnico(held):
    ins = InstrumentIdentifier.objects.get(kind="TICKER", value="AAA").instrument
    today = date.today()
    rows = lambda model, days: model.objects.bulk_create(
        model(
            instrument=ins, date=today - timedelta(days=d), close=D(100 + d % 7), currency="USD", provider="P"
        )
        for d in days
    )
    rows(DailyClose, range(40, 120))
    rows(TechnicalClose, range(40))
    data = client_for(held[0]).get("/api/v1/portfolio/risk?window_days=365").json()
    assert data["assets"]["AAA"]["to"] == today.isoformat()
    assert data["assets"]["AAA"]["observations"] == 119
    assert data["providers"] == ["P"]


def test_el_riesgo_no_acorta_la_ventana_por_un_proveedor_con_poco_historial(held):
    ins = InstrumentIdentifier.objects.get(kind="TICKER", value="AAA").instrument
    today = date.today()
    for model, provider, days in ((DailyClose, "LARGO", 200), (TechnicalClose, "CORTO", 40)):
        model.objects.bulk_create(
            model(
                instrument=ins,
                date=today - timedelta(days=d),
                close=D(100 + d % 7),
                currency="USD",
                provider=provider,
            )
            for d in range(days)
        )
    data = client_for(held[0]).get("/api/v1/portfolio/risk?window_days=365").json()
    assert (data["assets"]["AAA"]["observations"], data["providers"]) == (199, ["LARGO"])


def test_los_cierres_se_redondean_a_4_decimales():
    resp = yahoo_history(3)
    resp["chart"]["result"][0]["indicators"]["quote"][0]["close"] = [356.2699890136719, 356.27, 356.2700001]
    out = provider(resp).fetch_history("AAA", "1mo")
    assert [c for _, c in out["bars"]] == [
        D("356.2700")
    ] * 2  # la barra de hoy se descarta; el ruido de float desaparece


def test_la_ventana_de_riesgo_empieza_en_el_dia_de_mexico(held, monkeypatch):
    seen = []
    monkeypatch.setattr(
        "django.utils.timezone.now", lambda: datetime(2026, 12, 23, 1, 0, tzinfo=UTC)
    )  # 22/12, 7 p.m.
    monkeypatch.setattr(risk_api, "_series_for", lambda ids, since: seen.append(since) or ({}, []))
    risk_api.risk_report(held[0], 365)
    assert seen == [date(2025, 12, 22)]
