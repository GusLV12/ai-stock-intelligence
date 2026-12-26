import sqlite3
import threading
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest
from django.contrib.auth import get_user_model
from django.db import connections
from rest_framework.test import APIClient

from modules.accounts.models import InvestmentAccount
from modules.instruments.models import Instrument, InstrumentIdentifier
from modules.portfolio.models import TaxLot
from modules.portfolio.services import record_buy, record_sell
from modules.pricing.history_models import DailyClose
from modules.pricing.providers import YahooProvider
from modules.technical.models import PortfolioHistoryRun, PriceAlert, TechnicalClose, WatchlistEntry
from modules.technical.portfolio_refresh import _portfolio, create_run, execute_run, is_due


@pytest.mark.django_db
def test_refresh_aislado_por_usuario_y_control_concurrencia():
    user = get_user_model().objects.create_user("uno")
    other = get_user_model().objects.create_user("otro")
    for owner, ticker in [(user, "AAA"), (other, "BBB")]:
        acc = InvestmentAccount.objects.create(owner=owner, name="GBM", broker="GBM_USA")
        ins = Instrument.objects.create(name=ticker, market="USA (GBM)", currency="USD", asset_class="STOCK")
        InstrumentIdentifier.objects.create(instrument=ins, kind="TICKER", value=ticker)
        record_buy(
            account=acc,
            instrument=ins,
            quantity=Decimal(1),
            price=Decimal(10),
            executed_at=datetime(2026, 1, 1, tzinfo=UTC),
        )

    class Provider:
        name = "YAHOO_UNOFFICIAL"

        def _meta(self, symbol):
            return {"symbol": symbol, "currency": "USD", "exchangeName": "NMS"}

        def fetch_history(self, symbol, range_):
            return {"currency": "USD", "bars": [(date(2026, 1, 2), Decimal(11))]}

    run, created = create_run(user)
    assert created and not create_run(user)[1]
    before = list(TaxLot.objects.values())
    execute_run(run.pk, Provider())
    run.refresh_from_db()
    assert run.status == "completed" and run.results[0]["ticker"] == "AAA"
    assert TechnicalClose.objects.count() == 1 and not DailyClose.objects.exists()
    assert before == list(TaxLot.objects.values())
    client = APIClient()
    client.force_authenticate(other)
    assert client.get("/api/v1/technical/portfolio-history-refresh").status_code == 200
    assert APIClient().get("/api/v1/technical/portfolio-history-refresh").status_code in (401, 403)


def test_vela_actual_solo_con_cierre_comprobado():
    now = datetime(2026, 11, 23, 23, 30, tzinfo=UTC)
    day = now.date()
    timestamp = int((now - timedelta(hours=8)).timestamp())
    metadata = {
        "currency": "USD",
        "gmtoffset": -18000,
        "currentTradingPeriod": {"regular": {"end": int((now - timedelta(minutes=30)).timestamp())}},
    }
    provider = YahooProvider(now=lambda: now, include_closed_today=True)
    assert provider._parse_bars("AAA", [timestamp], [10], metadata)["bars"][0][0] == day
    metadata["currentTradingPeriod"]["regular"]["end"] = int((now + timedelta(hours=1)).timestamp())
    from modules.pricing.providers import ProviderError

    with pytest.raises(ProviderError):
        provider._parse_bars("AAA", [timestamp], [10], metadata)


@pytest.mark.django_db
def test_endpoint_inicia_una_sola_corrida_y_no_muestra_otro_usuario(monkeypatch):
    user = get_user_model().objects.create_user("dueno")
    other = get_user_model().objects.create_user("ajeno")
    calls = []
    monkeypatch.setattr(
        "modules.technical.refresh_api.subprocess.Popen", lambda *args, **kwargs: calls.append(args)
    )
    client = APIClient()
    client.force_authenticate(user)
    first = client.post("/api/v1/technical/portfolio-history-refresh", {}, format="json")
    assert first.status_code == 202 and len(calls) == 1
    assert client.post("/api/v1/technical/portfolio-history-refresh", {}, format="json").status_code == 409
    client.force_authenticate(other)
    assert client.get("/api/v1/technical/portfolio-history-refresh").content == b""


@pytest.mark.django_db
def test_mercado_incompatible_no_escribe_velas():
    user = get_user_model().objects.create_user("cartera")
    acc = InvestmentAccount.objects.create(owner=user, name="GBM", broker="GBM_USA")
    ins = Instrument.objects.create(name="AAA", market="NMS", currency="USD", asset_class="STOCK")
    InstrumentIdentifier.objects.create(instrument=ins, kind="TICKER", value="AAA")
    record_buy(
        account=acc,
        instrument=ins,
        quantity=Decimal(1),
        price=Decimal(10),
        executed_at=datetime(2026, 1, 1, tzinfo=UTC),
    )

    class Provider:
        name = "YAHOO_UNOFFICIAL"

        def _meta(self, symbol):
            return {"symbol": symbol, "currency": "USD", "exchangeName": "NYQ"}

    run, _ = create_run(user)
    execute_run(run.pk, Provider())
    run.refresh_from_db()
    assert (
        run.status == "partial"
        and run.results[0]["status"] == "error"
        and not TechnicalClose.objects.exists()
    )


@pytest.mark.django_db
def test_reintento_conserva_exitos_y_reprocesa_solo_fallos(monkeypatch):
    from modules.pricing.providers import ProviderError
    from modules.technical import portfolio_refresh

    user = get_user_model().objects.create_user("reintento")
    acc = InvestmentAccount.objects.create(owner=user, name="Cuenta", broker="GBM_USA")
    for ticker in ("AAA", "BBB"):
        ins = Instrument.objects.create(name=ticker, market="NMS", currency="USD", asset_class="STOCK")
        InstrumentIdentifier.objects.create(instrument=ins, kind="TICKER", value=ticker)
        record_buy(
            account=acc,
            instrument=ins,
            quantity=Decimal(1),
            price=Decimal(10),
            executed_at=datetime(2026, 1, 1, tzinfo=UTC),
        )
    calls = []

    def load(provider, ident, *_args):
        calls.append(ident.value)
        if ident.value == "BBB" and calls.count("BBB") == 1:
            raise ProviderError("Fallo temporal")
        return {"ticker": ident.value, "status": "updated"}

    monkeypatch.setattr(portfolio_refresh, "_load_one", load)
    run, _ = create_run(user)
    execute_run(run.pk, provider=object())
    run.refresh_from_db()
    assert run.status == "partial" and len(run.results) == 2
    PortfolioHistoryRun.objects.filter(pk=run.pk).update(status="running")
    execute_run(run.pk, provider=object())
    run.refresh_from_db()
    assert run.status == "completed" and calls == ["AAA", "BBB", "BBB"]
    assert [x["attempts"] for x in run.results] == [1, 2]


@pytest.mark.django_db
def test_historial_anterior_del_mismo_proveedor_se_conserva_sin_editar_quant():
    from modules.technical.api import _bars_for, _bulk_bars_for

    ins = Instrument.objects.create(name="AAA", market="NMS", currency="USD", asset_class="STOCK")
    for day, close in [(date(2021, 1, 1), 10), (date(2021, 1, 2), 11)]:
        DailyClose.objects.create(
            instrument=ins, date=day, close=close, currency="USD", provider="YAHOO_UNOFFICIAL"
        )
    for day, close in [(date(2021, 1, 2), 20), (date(2021, 1, 3), 21)]:
        TechnicalClose.objects.create(
            instrument=ins, date=day, close=close, currency="USD", provider="YAHOO_UNOFFICIAL"
        )
    before = list(DailyClose.objects.values_list("date", "close"))
    bars, provider = _bars_for(ins.id, 10)
    assert provider == "YAHOO_UNOFFICIAL" and [b["close"] for b in bars] == [10.0, 20.0, 21.0]
    assert _bulk_bars_for([ins.id], 10)[ins.id] == (bars, provider)
    assert before == list(DailyClose.objects.values_list("date", "close"))


@pytest.mark.django_db
def test_corrida_sin_pulso_se_muestra_interrumpida_sin_alterar_datos():
    from django.utils import timezone

    user = get_user_model().objects.create_user("sin_pulso")
    run, _ = create_run(user)
    PortfolioHistoryRun.objects.filter(pk=run.pk).update(updated_at=timezone.now() - timedelta(minutes=31))
    client = APIClient()
    client.force_authenticate(user)
    assert client.get("/api/v1/technical/portfolio-history-refresh").json()["status"] == "interrupted"


@pytest.mark.django_db
def test_programador_reintenta_parcial_con_limite(monkeypatch):
    from zoneinfo import ZoneInfo

    from django.core.management import call_command
    from django.utils import timezone

    user = get_user_model().objects.create_user("programado")
    acc = InvestmentAccount.objects.create(owner=user, name="Cuenta", broker="GBM_USA")
    ins = Instrument.objects.create(name="AAA", market="NMS", currency="USD", asset_class="STOCK")
    InstrumentIdentifier.objects.create(instrument=ins, kind="TICKER", value="AAA")
    record_buy(
        account=acc,
        instrument=ins,
        quantity=Decimal(1),
        price=Decimal(10),
        executed_at=datetime(2026, 1, 1, tzinfo=UTC),
    )
    local = timezone.now().astimezone(ZoneInfo("America/New_York"))
    target = local.date() if local.hour >= 18 else local.date() - timedelta(days=1)
    run, _ = create_run(user, "scheduled", target)
    PortfolioHistoryRun.objects.filter(pk=run.pk).update(
        status="partial",
        results=[{"ticker": "AAA", "status": "error", "attempts": 1}],
        updated_at=timezone.now() - timedelta(minutes=16),
    )
    calls = []
    monkeypatch.setattr(
        "modules.technical.management.commands.refresh_technical_portfolio.execute_run",
        lambda pk: calls.append(pk),
    )
    call_command("refresh_technical_portfolio", scheduled=True)
    run.refresh_from_db()
    assert calls == [run.pk] and run.status == "running" and run.results[0]["attempts"] == 1
    PortfolioHistoryRun.objects.filter(pk=run.pk).update(
        status="partial",
        results=[{"ticker": "AAA", "status": "error", "attempts": 3}],
        updated_at=timezone.now() - timedelta(minutes=16),
    )
    call_command("refresh_technical_portfolio", scheduled=True)
    assert calls == [run.pk]


@pytest.mark.django_db
def test_trabajador_antiguo_no_reanima_corrida_interrumpida(monkeypatch):
    user = get_user_model().objects.create_user("u_interrupcion")
    acc = InvestmentAccount.objects.create(owner=user, name="Cuenta", broker="GBM_USA")
    ins = Instrument.objects.create(name="AAA", market="NMS", currency="USD", asset_class="STOCK")
    InstrumentIdentifier.objects.create(instrument=ins, kind="TICKER", value="AAA")
    record_buy(
        account=acc,
        instrument=ins,
        quantity=Decimal(1),
        price=Decimal(10),
        executed_at=datetime(2026, 1, 1, tzinfo=UTC),
    )
    run, _ = create_run(user)

    def interrupted(*args):
        PortfolioHistoryRun.objects.filter(pk=run.pk).update(status="interrupted")
        return {"ticker": "AAA", "status": "updated"}

    monkeypatch.setattr("modules.technical.portfolio_refresh._load_one", interrupted)
    execute_run(run.pk, provider=object())
    run.refresh_from_db()
    assert run.status == "interrupted" and run.results == []
    assert create_run(user)[1] is True


@pytest.mark.django_db
def test_trabajador_antiguo_no_sobrescribe_una_reanudacion(monkeypatch):
    user = get_user_model().objects.create_user("u_reanudacion")
    acc = InvestmentAccount.objects.create(owner=user, name="Cuenta", broker="GBM_USA")
    ins = Instrument.objects.create(name="AAA", market="NMS", currency="USD", asset_class="STOCK")
    InstrumentIdentifier.objects.create(instrument=ins, kind="TICKER", value="AAA")
    record_buy(
        account=acc,
        instrument=ins,
        quantity=Decimal(1),
        price=Decimal(10),
        executed_at=datetime(2026, 1, 1, tzinfo=UTC),
    )
    run, _ = create_run(user)
    renewed = run.started_at + timedelta(seconds=1)

    def resume(*args):
        PortfolioHistoryRun.objects.filter(pk=run.pk).update(
            started_at=renewed, results=[{"ticker": "NUEVO"}]
        )
        return {"ticker": "AAA", "status": "updated"}

    monkeypatch.setattr("modules.technical.portfolio_refresh._load_one", resume)
    execute_run(run.pk, provider=object())
    run.refresh_from_db()
    assert run.status == "running" and run.results == [{"ticker": "NUEVO"}]


@pytest.mark.django_db
def test_interrupcion_durante_descarga_no_guarda_velas():
    user = get_user_model().objects.create_user("u_sin_velas")
    acc = InvestmentAccount.objects.create(owner=user, name="Cuenta", broker="GBM_USA")
    ins = Instrument.objects.create(name="AAA", market="NMS", currency="USD", asset_class="STOCK")
    InstrumentIdentifier.objects.create(instrument=ins, kind="TICKER", value="AAA")
    record_buy(
        account=acc,
        instrument=ins,
        quantity=Decimal(1),
        price=Decimal(10),
        executed_at=datetime(2026, 1, 1, tzinfo=UTC),
    )
    run, _ = create_run(user)

    class Provider:
        name = "YAHOO_UNOFFICIAL"

        def _meta(self, symbol):
            return {"symbol": symbol, "currency": "USD", "exchangeName": "NMS"}

        def fetch_history(self, symbol, range_):
            PortfolioHistoryRun.objects.filter(pk=run.pk).update(status="interrupted")
            return {"currency": "USD", "bars": [(date(2026, 1, 2), Decimal(11))]}

    execute_run(run.pk, provider=Provider())
    run.refresh_from_db()
    assert run.status == "interrupted" and not TechnicalClose.objects.exists()


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("now", "due"),
    [
        (
            datetime(2026, 12, 11, 22, 59, tzinfo=UTC),
            False,
        ),  # viernes 17:59 en Nueva York: falta el cierre de hoy
        (datetime(2026, 12, 11, 23, 0, tzinfo=UTC), True),
        (datetime(2026, 12, 14, 15, 0, tzinfo=UTC), True),  # lunes: la última sesión es la del viernes
    ],
)
def test_falta_actualizar_solo_tras_una_sesion_nueva(now, due):
    user = get_user_model().objects.create_user("uno")
    assert is_due(user, now)  # nunca se ha descargado
    run, _ = create_run(user)
    # Jueves a las 18:30 de Nueva York
    PortfolioHistoryRun.objects.filter(pk=run.pk).update(
        status="completed", started_at=datetime(2026, 12, 10, 23, 30, tzinfo=UTC)
    )
    assert is_due(user, now) is due


@pytest.mark.django_db
def test_el_fin_de_semana_no_repite_la_descarga_del_viernes_salvo_que_fallara():
    user = get_user_model().objects.create_user("uno")
    run, _ = create_run(user)
    row = PortfolioHistoryRun.objects.filter(pk=run.pk)
    row.update(status="partial", started_at=datetime(2026, 12, 11, 23, 30, tzinfo=UTC))
    sunday = datetime(2026, 12, 13, 23, 30, tzinfo=UTC)
    assert not is_due(user, sunday)
    row.update(status="failed")
    assert is_due(user, sunday)


@pytest.mark.django_db
def test_al_abrir_se_inicia_una_vez_y_respeta_los_interruptores(monkeypatch):
    from django.core.cache import cache

    cache.clear()
    calls = []
    monkeypatch.setattr(
        "modules.technical.refresh_api.subprocess.Popen", lambda *args, **kwargs: calls.append(args)
    )
    user = get_user_model().objects.create_user("dueno")
    client = APIClient()
    client.force_authenticate(user)

    def open_app():
        return client.post("/api/v1/technical/portfolio-history-refresh", {"auto": True}, format="json")

    for name in ("MARKET_AUTO_REFRESH", "YAHOO_FALLBACK"):
        monkeypatch.setenv(name, "0")
        assert open_app().json() == {"started": False}
        monkeypatch.setenv(name, "1")
    assert not calls and not PortfolioHistoryRun.objects.exists()
    first = open_app()
    assert first.status_code == 202 and first.json()["source"] == "auto"
    assert open_app().json() == {"started": False} and len(calls) == 1
    PortfolioHistoryRun.objects.update(status="failed")  # recién falló: no se insiste enseguida
    assert open_app().json() == {"started": False} and len(calls) == 1
    cache.clear()


@pytest.mark.django_db
def test_incluye_lo_que_ya_vendiste_pero_no_lo_de_otra_persona():
    user = get_user_model().objects.create_user("uno")
    other = get_user_model().objects.create_user("otro")
    for owner, ticker in ((user, "VEND"), (other, "AJENA")):
        acc = InvestmentAccount.objects.create(owner=owner, name="GBM", broker="GBM_USA")
        ins = Instrument.objects.create(name=ticker, market="USA (GBM)", currency="USD", asset_class="STOCK")
        InstrumentIdentifier.objects.create(instrument=ins, kind="TICKER", value=ticker)
        for record, day in ((record_buy, 5), (record_sell, 6)):
            record(
                account=acc,
                instrument=ins,
                quantity=Decimal(1),
                price=Decimal(10),
                executed_at=datetime(2026, 1, day, tzinfo=UTC),
            )
    assert [ins.name for ins in _portfolio(user)] == ["VEND"]
    # Lo que sigues también se actualiza, y solo para quien lo sigue.
    seen = Instrument.objects.create(name="SIGO", market="US", currency="USD", asset_class="STOCK")
    WatchlistEntry.objects.create(user=user, instrument=seen)
    assert [ins.name for ins in _portfolio(user)] == ["VEND", "SIGO"]
    assert [ins.name for ins in _portfolio(other)] == ["AJENA"]
    # Una alerta activa también necesita precios nuevos; cancelada o cumplida, ya no.
    watched = Instrument.objects.create(name="ALERTA", market="US", currency="USD", asset_class="STOCK")
    alert = PriceAlert.objects.create(user=other, instrument=watched, kind="PRICE_BELOW", threshold=5)
    assert [ins.name for ins in _portfolio(other)] == ["AJENA", "ALERTA"]
    assert "ALERTA" not in [ins.name for ins in _portfolio(user)]
    PriceAlert.objects.filter(pk=alert.pk).update(active=False)
    assert [ins.name for ins in _portfolio(other)] == ["AJENA"]


@pytest.mark.django_db
def test_dos_procesos_pueden_escribir_a_la_vez(tmp_path):
    """La descarga lee y luego escribe en una transacción mientras la app guarda precios: debe esperar, no fallar."""
    config = connections["default"].settings_dict
    if "sqlite3" not in config["ENGINE"]:
        pytest.skip("Solo aplica a SQLite")
    path = str(tmp_path / "dos.sqlite3")
    app = sqlite3.connect(path, isolation_level=None, check_same_thread=False)
    app.execute("create table t (n integer)")
    app.execute("begin immediate")
    app.execute("insert into t values (1)")
    release = threading.Timer(0.5, lambda: app.execute("commit"))
    release.start()
    job = connections["default"].__class__(config | {"NAME": path}, "dos")
    try:
        job.connect()
        job.set_autocommit(False, force_begin_transaction_with_broken_autocommit=True)
        with job.cursor() as cursor:
            cursor.execute("select count(*) from t")
            assert cursor.fetchone()[0] == 1  # esperó: ya ve lo que guardó la app
            cursor.execute("insert into t values (2)")
        job.commit()
    finally:
        release.join()
        app.close()
        job.close()


@pytest.mark.django_db
def test_al_seguir_una_emisora_se_traen_sus_cierres_si_faltan(monkeypatch):
    from modules.pricing.providers import ProviderError
    from modules.technical import portfolio_refresh

    user = get_user_model().objects.create_user("uno")
    asked = []

    class Provider:
        name = "YAHOO_UNOFFICIAL"

        def _meta(self, symbol):
            asked.append(symbol)
            if symbol == "CAE":
                raise ProviderError("caído", transient=True)
            return {"symbol": symbol, "currency": "USD", "exchangeName": "NMS"}

        def fetch_history(self, symbol, range_):
            return {"currency": "USD", "bars": [(portfolio_refresh.last_session(), Decimal(11))]}

    def follow(ticker):
        ins = Instrument.objects.filter(name=ticker).first()
        if ins is None:
            ins = Instrument.objects.create(name=ticker, market="US", currency="USD", asset_class="STOCK")
            InstrumentIdentifier.objects.create(instrument=ins, kind="TICKER", value=ticker)
        portfolio_refresh.follow(user, ins, Provider())
        return ins

    switches = {"auto": True, "yahoo": True}
    monkeypatch.setattr(portfolio_refresh, "auto_refresh", lambda: switches["auto"])
    monkeypatch.setattr(portfolio_refresh, "yahoo_enabled", lambda: switches["yahoo"])
    first = follow("AAA")
    assert TechnicalClose.objects.get().instrument == first and not DailyClose.objects.exists()
    follow("AAA")  # ya la seguía
    WatchlistEntry.objects.all().delete()
    follow("AAA")  # la vuelve a seguir con los cierres al día
    assert asked == ["AAA"]
    follow("CAE")  # la descarga falla, pero queda en seguimiento
    portfolio_refresh.catch_up(Instrument.objects.get(name="CAE"), Provider())  # no insiste enseguida
    for name in switches:
        switches[name] = False
        follow(name.upper())
        switches[name] = True
    assert asked == ["AAA", "CAE"] and TechnicalClose.objects.count() == 1
    assert WatchlistEntry.objects.count() == 4
