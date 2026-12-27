"""Servicios del paper trading: precios de referencia con procedencia, ejecución simulada, reproceso de órdenes
limitadas, resumen, curva de capital, métricas y propuestas a partir de un experimento del Quant Lab.

Todo el estado de la cuenta se reconstruye con `engine.replay` a partir de las órdenes ejecutadas (única fuente de
verdad). Este módulo no importa nada del libro contable real ni de ningún cliente de broker."""

import math
from datetime import date, datetime, time, timedelta
from decimal import ROUND_DOWN, Decimal

from django.db import transaction
from django.utils import timezone

from modules.instruments.known import METALS, PEER_GROUPS, industry_of
from modules.pricing.history_models import DailyClose
from modules.technical.models import TechnicalClose
from modules.technical.quotes import latest_quote
from modules.technical.split_view import split_events, split_ratio, unexplained_jump

from . import engine
from .engine import PaperError, Rules
from .models import PaperAccount, PaperJournalEntry, PaperOrder

LIMIT_EXPIRY_DAYS = 30
REBALANCE_BAND = Decimal("0.02")  # diferencias menores al 2 % del peso objetivo no generan orden
BPS = Decimal(10_000)


# ------------------------------------------------------------------------------------------------ precios de referencia
def reference_price(instrument, now: datetime) -> tuple[Decimal, dict] | None:
    """Último precio conocido (el más reciente entre precio manual/proveedor y cierre diario) con su procedencia."""
    quote = latest_quote(instrument)
    if quote is None:
        return None
    age = round((now - quote.observed_at).total_seconds() / 86400, 2)
    return Decimal(quote.price), {
        "kind": quote.kind,
        "provider": quote.provider,
        "observed_at": quote.observed_at.isoformat(),
        "age_days": age,
        "currency": quote.currency,
    }


# ------------------------------------------------------------------------------------------------------------ cuenta
def _local_day(moment: datetime) -> date:
    """Día en México: en UTC, lo decidido desde las 6 p.m. caería en el día siguiente."""
    return timezone.localtime(moment).date()


def _price_day(source: dict, fallback: datetime) -> date:
    seen = (source or {}).get("observed_at")
    return _local_day(datetime.fromisoformat(seen) if seen else fallback)


def _fill(o: PaperOrder) -> engine.Fill:
    day = _price_day(o.reference_source, o.decided_at)
    return engine.Fill(o.id, o.instrument_id, o.side, o.quantity, o.fill_price, o.fee, o.decided_at, day)


def fills_of(account: PaperAccount) -> list[engine.Fill]:
    rows = account.orders.filter(status=PaperOrder.Status.FILLED).order_by("decided_at", "id")
    return [_fill(o) for o in rows]


def splits_of(fills: list[engine.Fill]) -> list[engine.Split]:
    """Splits de lo operado, según los cierres guardados, desde el precio con que se decidió la primera orden."""
    first: dict = {}
    for f in fills:
        first[f.instrument] = min(first.get(f.instrument, f.day), f.day)
    found = [
        engine.Split(i, day, ratio) for i, since in first.items() for day, ratio in split_events(i, since)
    ]
    return sorted(found, key=lambda s: s.day)


def account_state(account: PaperAccount) -> engine.State:
    fills = fills_of(account)
    return engine.replay(account.initial_cash, fills, splits_of(fills))


def _marks(state: engine.State, now: datetime) -> dict:
    from modules.instruments.models import Instrument

    out = {}
    for inst_id in state.positions():
        ref = reference_price(Instrument.objects.get(pk=inst_id), now)
        if ref is not None:
            out[inst_id] = ref[0]
    return out


def sectors_of(instrument_ids) -> dict:
    """Sector de cada emisora según la agrupación propia de la app; None si no tiene uno, y entonces no cuenta en el
    límite por sector, igual que en la política de Inteligencia."""
    from modules.instruments.models import InstrumentIdentifier

    rows = InstrumentIdentifier.objects.filter(kind="TICKER", instrument_id__in=list(instrument_ids))
    out = dict.fromkeys(instrument_ids)
    for r in rows.select_related("instrument"):
        name = industry_of(r.value, r.instrument.asset_class)
        if name in PEER_GROUPS or name == METALS:
            out[r.instrument_id] = name
    return out


def create_account(
    user, name: str, initial_cash: Decimal, config: dict | None = None, currency: str = "USD"
) -> PaperAccount:
    if not initial_cash.is_finite() or not Decimal(100) <= initial_cash <= Decimal("1e9"):
        raise PaperError("El capital inicial debe estar entre 100 y 1,000,000,000.")
    cfg = {k: str(v) for k, v in (config or {}).items()}
    Rules.from_config(cfg)  # valida
    return PaperAccount.objects.create(
        user=user,
        name=name[:80] or "Cuenta de práctica",
        initial_cash=initial_cash,
        currency=currency,
        config=cfg,
    )


# ------------------------------------------------------------------------------------------------------- ejecución
def _reject(order: PaperOrder, reason: str, now: datetime, ref=None) -> PaperOrder:
    order.status, order.reason, order.decided_at = PaperOrder.Status.REJECTED, reason[:300], now
    if ref:
        order.reference_price, order.reference_source = ref[0], ref[1]
    order.save()
    return order


def _try_fill(order: PaperOrder, now: datetime, creating: bool) -> PaperOrder:
    account, rules = order.account, Rules.from_config(order.account.config)
    ref = reference_price(order.instrument, now)
    if ref is None:
        return _reject(order, "No hay ningún precio de este instrumento.", now) if creating else order
    price, src = ref
    if src["currency"] != account.currency:
        return _reject(
            order,
            f"El instrumento cotiza en {src['currency']} y la cuenta es en {account.currency}.",
            now,
            ref,
        )
    if src["age_days"] > rules.max_price_age_days:
        msg = f"Precio desactualizado ({src['age_days']:.1f} días; máximo {rules.max_price_age_days})."
        return _reject(order, msg, now, ref) if creating else order
    if last := unexplained_jump(order.instrument_id, price, src["kind"]):
        msg = f"El precio difiere mucho del cierre del {last:%d/%m/%Y}: puede haber un split. Actualiza el historial en Técnico."
        return _reject(order, msg, now, ref) if creating else order
    limit, quantity, price_day = order.limit_price, order.quantity, _price_day(src, now)
    stop = order.stop_price
    base_day = order.source.get("price_day")  # día del precio que se veía al colocar la orden pendiente
    since = date.fromisoformat(base_day) if base_day else timezone.localtime(order.created_at).date()
    ratio = Decimal(1) if creating else split_ratio(order.instrument_id, since, price_day)
    if ratio != 1:
        quantity = (quantity * ratio).quantize(
            Decimal(1).scaleb(-order.instrument.quantity_scale), ROUND_DOWN
        )
        limit = None if limit is None else limit / ratio
        stop = None if stop is None else stop / ratio
        if quantity <= 0:
            return _reject(order, "Tras un split la cantidad quedó en cero.", now, ref)
    if order.order_type == PaperOrder.Type.LIMIT:
        marketable = price <= limit if order.side == "BUY" else price >= limit
        if not marketable:
            if creating:
                order.source = {**order.source, "price_day": price_day.isoformat()}
                order.save()
            return order  # sigue pendiente
    fp = engine.fill_price(price, order.side, rules.slippage_bps)
    if limit is not None:  # nunca peor que el límite del operador
        fp = min(fp, limit) if order.side == "BUY" else max(fp, limit)
    fee = engine.commission(quantity * fp, rules)
    state = account_state(account)
    try:
        if order.side == "BUY":
            if blocked := engine.positions_block(state, order.instrument_id, rules) or (
                rules.max_daily_loss_pct is not None and engine.loss_block(day_result(account, now), rules)
            ):
                raise PaperError(blocked)
            marks = _marks(state, now)
            engine.validate_buy(state, order.instrument_id, quantity, fp, fee, marks, rules)
            if blocked := engine.trade_block(engine.equity(state, marks), quantity, fp, fee, stop, rules):
                raise PaperError(blocked)
            sectors = sectors_of({*state.positions(), order.instrument_id})
            name = sectors[order.instrument_id]
            mates = name and (name, [i for i, other in sectors.items() if other == name])
            if blocked := engine.share_block(state, quantity * fp, marks, rules, mates):
                raise PaperError(blocked)
        else:
            engine.validate_sell(state, order.instrument_id, quantity)
    except PaperError as exc:
        return _reject(order, str(exc), now, ref)
    adverse = (fp - price) / price * BPS if order.side == "BUY" else (price - fp) / price * BPS
    if ratio != 1:  # se ejecuta en la base nueva y queda escrito lo que se había pedido
        order.reason = f"Ajustada por un split: pediste {order.quantity.normalize():f} títulos a {order.limit_price.normalize():f}."
        order.quantity, order.limit_price, order.stop_price = quantity, limit, stop
    order.status, order.decided_at = PaperOrder.Status.FILLED, now
    order.reference_price, order.reference_source = price, src
    order.fill_price, order.fee, order.adverse_slippage_bps = fp, fee, adverse.quantize(Decimal("0.0001"))
    order.save()
    return order


@transaction.atomic
def place_order(
    account,
    instrument,
    side,
    quantity,
    order_type="MARKET",
    limit_price=None,
    note="",
    source=None,
    now=None,
    stop_price=None,
) -> PaperOrder:
    """Crea y, si procede, ejecuta (simulado) una orden. Los errores de captura lanzan PaperError y no dejan rastro;
    los rechazos de negocio (sin efectivo, precio viejo…) se guardan como orden REJECTED con su motivo."""
    now = now or timezone.now()
    if side not in ("BUY", "SELL") or order_type not in ("MARKET", "LIMIT"):
        raise PaperError("Lado u orden inválidos.")
    if instrument.research_only:
        raise PaperError("Ese instrumento es solo de investigación; elige uno de tu catálogo.")
    quantity = engine.check_quantity(quantity, instrument.quantity_scale)
    if order_type == "LIMIT":
        if (
            limit_price is None
            or not limit_price.is_finite()
            or not Decimal(0) < limit_price <= Decimal("1e12")
        ):
            raise PaperError("La orden limitada necesita un precio límite positivo.")
    else:
        limit_price = None
    if stop_price is not None:
        if side != "BUY":
            raise PaperError("El precio de salida solo va en una compra.")
        if not stop_price.is_finite() or not Decimal(0) < stop_price <= Decimal("1e12"):
            raise PaperError("El precio de salida debe ser positivo.")
        if limit_price is not None and stop_price >= limit_price:
            raise PaperError("El precio de salida debe estar por debajo del precio límite.")
    order = PaperOrder.objects.create(
        account=account, instrument=instrument, side=side, order_type=order_type, quantity=quantity, limit_price=limit_price,
        note=(note or "")[:300], source=source or {}, stop_price=stop_price,
    )  # fmt: skip
    # El horario se revisa al decidir la compra; una limitada que ya estaba puesta puede ejecutarse a cualquier hora.
    clock = timezone.localtime(now).time()
    if side == "BUY" and (closed := engine.hours_block(clock, Rules.from_config(account.config))):
        return _reject(order, closed, now)
    return _try_fill(order, now, creating=True)


@transaction.atomic
def process_pending(account, now=None) -> dict:
    """Reevalúa las órdenes limitadas pendientes con los precios más recientes y vence las que llevan demasiado tiempo."""
    now = now or timezone.now()
    out = {"filled": [], "expired": [], "rejected": [], "still_pending": []}
    for o in (
        account.orders.filter(status=PaperOrder.Status.PENDING)
        .select_related("instrument", "account")
        .order_by("created_at", "id")
    ):
        if now - o.created_at > timedelta(days=LIMIT_EXPIRY_DAYS):
            o.status, o.reason, o.decided_at = (
                PaperOrder.Status.EXPIRED,
                f"Venció a los {LIMIT_EXPIRY_DAYS} días.",
                now,
            )
            o.save()
            out["expired"].append(o.id)
            continue
        o = _try_fill(o, now, creating=False)
        key = {"FILLED": "filled", "REJECTED": "rejected"}.get(o.status, "still_pending")
        out[key].append(o.id)
    return out


@transaction.atomic
def cancel_order(order: PaperOrder, now=None) -> PaperOrder:
    if order.status != PaperOrder.Status.PENDING:
        raise PaperError("Solo se pueden cancelar órdenes pendientes.")
    order.status, order.decided_at, order.reason = (
        PaperOrder.Status.CANCELLED,
        now or timezone.now(),
        "Cancelada por el usuario.",
    )
    order.save()
    return order


# --------------------------------------------------------------------------------------------------------- resumen
def _exits(account: PaperAccount, state: engine.State, now: datetime) -> dict:
    """Precio de salida vigente de cada posición: el de la compra más reciente que siga abierta y lo tenga, en la base de
    hoy si hubo un split."""
    lots = {i: [lot[3] for lot in lots] for i, lots in state.lots.items() if lots}
    orders = account.orders.filter(id__in=[o for ids in lots.values() for o in ids], stop_price__isnull=False)
    out = {}
    for o in orders.order_by("decided_at", "id"):
        ratio = split_ratio(o.instrument_id, _price_day(o.reference_source, o.decided_at), _local_day(now))
        out[o.instrument_id] = o.stop_price / ratio
    return out


def summary(account: PaperAccount, now=None) -> dict:
    from modules.instruments.models import Instrument, InstrumentIdentifier

    now = now or timezone.now()
    st = account_state(account)
    marks, positions, exits = _marks(st, now), [], _exits(account, st, now)
    tickers = dict(
        InstrumentIdentifier.objects.filter(
            kind="TICKER", instrument_id__in=list(st.positions())
        ).values_list("instrument_id", "value")
    )
    for inst_id, qty in sorted(st.positions().items()):
        px, cost = marks.get(inst_id), st.cost_basis(inst_id)
        ref = reference_price(Instrument.objects.get(pk=inst_id), now)
        positions.append({
            "instrument": inst_id, "ticker": tickers.get(inst_id, str(inst_id)), "quantity": qty, "avg_cost": cost / qty, "price": px,
            "market_value": qty * px if px is not None else None, "unrealized": qty * px - cost if px is not None else None,
            "price_source": ref[1] if ref else None, "stop": exits.get(inst_id),
            "below_stop": inst_id in exits and px is not None and px <= exits[inst_id],
        })  # fmt: skip
    total = engine.equity(st, marks)
    return {
        "account": {"id": account.id, "name": account.name, "currency": account.currency, "initial_cash": account.initial_cash, "config": account.config, "created_at": account.created_at},
        "cash": st.cash, "equity": total, "return_pct": (total / account.initial_cash - 1) * 100,
        "realized": st.realized, "unrealized": sum((p["unrealized"] or Decimal(0) for p in positions), Decimal(0)),
        "fees": st.fees, "positions": positions, "valuation_complete": all(p["price"] is not None for p in positions), "pending_orders": account.orders.filter(status="PENDING").count(),
        "notice": "Cuenta virtual: no hay dinero real ni órdenes reales. Precios con retraso de proveedor gratuito; la ejecución es una simulación.",
    }  # fmt: skip


def day_result(account: PaperAccount, now=None) -> engine.Day:
    """Valor de la cuenta al terminar el último día anterior a hoy (México) contra el de ahora, comisiones incluidas.
    No se puede medir si a una posición le falta precio, es viejo o parece haber un split sin registrar."""
    from modules.instruments.models import Instrument, InstrumentIdentifier

    now = now or timezone.now()
    today, rules, st = _local_day(now), Rules.from_config(account.config), account_state(account)
    before = [p for p in _daily_equity(account) if p["date"] < today]
    # Sin un cierre reciente antes de hoy, la pérdida de varios días parecería de uno.
    seen = before[-1]["marked"] if before else {}
    unknown = {i for i, day in seen.items() if (today - day).days > rules.max_price_age_days}
    marks = {}
    for inst_id in st.positions():
        ref = reference_price(Instrument.objects.get(pk=inst_id), now)
        old = ref is None or ref[1]["age_days"] > rules.max_price_age_days
        if old or unexplained_jump(inst_id, ref[0], ref[1]["kind"]):
            unknown.add(inst_id)
        else:
            marks[inst_id] = ref[0]
    reason = None
    if unknown:
        tickers = InstrumentIdentifier.objects.filter(kind="TICKER", instrument_id__in=unknown)
        names = ", ".join(sorted(set(tickers.values_list("value", flat=True))))
        reason = f"Faltan precios recientes y confiables de {names}: actualiza su historial en Técnico."
    start = before[-1]["equity"] if before else account.initial_cash
    return engine.Day(start, engine.equity(st, marks), reason, min(seen.values(), default=None))


def _clock(value: time | None) -> str | None:
    return value and value.isoformat("minutes")


def limits_status(account: PaperAccount, now=None) -> dict:
    """Los límites que puso el usuario, cómo va el día y qué compras están frenadas."""
    now = now or timezone.now()
    rules, day = Rules.from_config(account.config), day_result(account, now)
    st = account_state(account)
    marks, held = _marks(st, now), len(st.positions())
    total, values, sectors = engine.equity(st, marks), engine.position_values(st, marks), {}
    known = sectors_of(values)
    for i, value in values.items():
        if known[i]:
            sectors[known[i]] = sectors.get(known[i], Decimal(0)) + value
    top = max(sectors, key=sectors.get, default=None)
    return {
        "max_invested_pct": rules.max_invested_pct,
        "invested_pct": sum(values.values(), Decimal(0)) / total if total > 0 else None,
        "max_sector_pct": rules.max_sector_pct,
        "max_position_pct": rules.max_position_pct,
        "max_trade_loss_pct": rules.max_trade_loss_pct,
        "buy_from": _clock(rules.buy_from),
        "buy_until": _clock(rules.buy_until),
        "hours_blocked": engine.hours_block(timezone.localtime(now).time(), rules),
        "top_sector": top and {"name": top, "pct": sectors[top] / total if total > 0 else None},
        "without_sector": sum(name is None for name in known.values()),
        "max_daily_loss_pct": rules.max_daily_loss_pct,
        "max_open_positions": rules.max_open_positions,
        "open_positions": held,
        "day_start": day.start,
        "day_since": day.since,
        "day_change": None if day.reason else day.now - day.start,
        "day_loss_pct": None if day.reason else day.loss_pct,
        "day_reason": day.reason,
        "loss_blocked": engine.loss_block(day, rules),
        "positions_full": rules.max_open_positions is not None and held >= rules.max_open_positions,
    }


LIMITS = {
    "max_daily_loss_pct": "pérdida diaria",
    "max_open_positions": "posiciones abiertas",
    "max_invested_pct": "dinero invertido",
    "max_sector_pct": "por sector",
    "max_position_pct": "por emisora",  # nunca vacío: sin valor propio, el de fábrica
    "max_trade_loss_pct": "pérdida por operación",
    "buy_from": "comprar desde",
    "buy_until": "comprar hasta",
}


@transaction.atomic
def set_limits(account: PaperAccount, wanted: dict) -> PaperAccount:
    """Cambia los límites de `wanted` (None quita uno) y lo deja escrito en el diario, que no se puede borrar: aflojarlos
    a media pérdida se nota."""
    account = PaperAccount.objects.select_for_update().get(pk=account.pk)
    old = Rules.from_config(account.config)
    kept = {k: v for k, v in account.config.items() if k not in wanted}
    config = kept | {k: str(v) for k, v in wanted.items() if v is not None}
    new = Rules.from_config(config)
    if new == old:
        return account
    account.config = config
    account.save(update_fields=["config"])

    def text(rules):
        def shown(key):
            value = getattr(rules, key)
            if value is None:
                return "sin límite"
            if isinstance(value, time):
                return _clock(value)
            return f"{(value * 100).normalize():f} %" if key.endswith("_pct") else str(value)

        return ", ".join(f"{label} {shown(key)}" for key, label in LIMITS.items())

    PaperJournalEntry.objects.create(
        account=account,
        kind=PaperJournalEntry.Kind.NOTE,
        text=f"Cambio de límites. Antes: {text(old)}. Ahora: {text(new)}.",
    )
    return account


def equity_curve(account: PaperAccount) -> list[dict]:
    """Capital diario (efectivo + posiciones al cierre). Antes de la primera operación es el capital inicial."""
    return [{"date": p["date"], "equity": p["equity"]} for p in _daily_equity(account)]


def _daily_equity(account: PaperAccount) -> list[dict]:
    """La curva y, por cada día, de qué fecha es el precio usado en cada posición (`marked`)."""
    orders = list(account.orders.filter(status=PaperOrder.Status.FILLED).order_by("decided_at", "id"))
    start = (
        min(_local_day(account.created_at), _local_day(orders[0].decided_at))
        if orders
        else _local_day(account.created_at)
    )
    curve = [{"date": start, "equity": account.initial_cash, "marked": {}}]
    if not orders:
        return curve
    first = _local_day(orders[0].decided_at)
    insts = {o.instrument_id for o in orders}
    closes: dict = {i: {} for i in insts}
    for model in (DailyClose, TechnicalClose):  # el mismo día manda el cierre de Técnico, como en su pantalla
        for r in model.objects.filter(instrument_id__in=insts, date__gte=first).order_by("provider", "date"):
            closes[r.instrument_id][r.date] = r.close
    dates = sorted({d for c in closes.values() for d in c} | {_local_day(o.decided_at) for o in orders})
    state, pending, last = engine.State(cash=account.initial_cash), [_fill(o) for o in orders], {}
    marked: dict = {}  # emisora -> día del último precio usado
    splits = splits_of(pending)
    for d in dates:
        while pending and _local_day(pending[0].at) <= d:
            f = pending.pop(0)
            splits = engine.settle_splits(state, splits, f.instrument, f.day)
            engine.apply_fill(state, f)
            last.setdefault(f.instrument, f.price)
            marked.setdefault(f.instrument, d)
        # Un split espera si aún falta una orden decidida con un precio anterior a él, igual que en `replay`.
        for s in [s for s in splits if s.day <= d]:
            if not any(f.instrument == s.instrument and f.day < s.day for f in pending):
                splits.remove(s)
                engine.apply_split(state, s)
                last[s.instrument] /= s.ratio
        for i in insts:
            if d in closes[i]:
                last[i], marked[i] = closes[i][d], d
        held = {i: marked[i] for i in state.positions()}
        curve.append({"date": d, "equity": engine.equity(state, dict(last)), "marked": held})
    if (
        len(curve) > 1 and curve[1]["date"] <= start
    ):  # la primera operación es el mismo día de la creación: un solo punto por fecha
        curve = curve[1:]
    return curve


def metrics(account: PaperAccount, now=None) -> dict:
    curve = equity_curve(account)
    values = [float(c["equity"]) for c in curve]
    rets = [values[i] / values[i - 1] - 1 for i in range(1, len(values)) if values[i - 1] > 0]
    peak, mdd = values[0], 0.0
    for v in values:
        peak = max(peak, v)
        mdd = min(mdd, v / peak - 1)
    n = len(rets)
    sd = math.sqrt(sum((r - sum(rets) / n) ** 2 for r in rets) / (n - 1)) if n > 1 else None
    st = account_state(account)
    wins = [c["pnl"] for c in st.closed if c["pnl"] > 0]
    losses = [c["pnl"] for c in st.closed if c["pnl"] < 0]
    filled = list(account.orders.filter(status="FILLED"))
    slip = [o.adverse_slippage_bps for o in filled if o.adverse_slippage_bps is not None]
    traded = sum((o.quantity * o.fill_price for o in filled), Decimal(0))
    return {
        "days": len(curve), "total_return": values[-1] / values[0] - 1, "max_drawdown": mdd,
        "daily_vol": sd, "sharpe": (sum(rets) / n / sd * math.sqrt(252)) if sd and n >= 30 else None,
        "sharpe_note": None if n >= 30 else "Menos de 30 observaciones diarias: no se calcula Sharpe (sería ruido).",
        "orders": {s: account.orders.filter(status=s).count() for s in ("FILLED", "REJECTED", "PENDING", "CANCELLED", "EXPIRED")},
        "closed_trades": len(st.closed), "win_rate": len(wins) / len(st.closed) if st.closed else None,
        "avg_win": sum(wins, Decimal(0)) / len(wins) if wins else None, "avg_loss": sum(losses, Decimal(0)) / len(losses) if losses else None,
        "profit_factor": (sum(wins, Decimal(0)) / -sum(losses, Decimal(0))) if losses and wins else None,
        "realized": st.realized, "fees": st.fees, "traded_value": traded,
        "avg_adverse_slippage_bps": sum(slip, Decimal(0)) / len(slip) if slip else None,
        "sample_note": "Pocas operaciones cerradas: la tasa de acierto y el factor de beneficio no son concluyentes." if len(st.closed) < 30 else None,
    }  # fmt: skip


# ------------------------------------------------------------------------------- propuesta desde el Quant Lab
def propose_from_experiment(
    account: PaperAccount, experiment, top_k: int = 3, cash_buffer: Decimal = Decimal("0.02"), now=None
) -> dict:
    """Convierte el ranking más reciente de un experimento en órdenes PROPUESTAS (no se crean): equiponderadas entre las
    `top_k` primeras, vendiendo lo que ya no esté en el top. El usuario decide si las coloca."""
    from modules.instruments.models import Instrument, InstrumentIdentifier

    now = now or timezone.now()
    ranking = experiment.result.get("latest_scores", [])[:top_k]
    warnings = [
        "Ranking de investigación, no una recomendación: las propuestas son para practicar y medir si la señal sirve."
    ]
    if experiment.verdict != "PROMOVER_A_SEGUIMIENTO":
        warnings.append(
            f"Este experimento NO fue promovido (veredicto {experiment.verdict}): úsalo solo como ensayo, sin esperar ventaja."
        )
    st = account_state(account)
    marks = _marks(st, now)
    total = engine.equity(st, marks)
    rules = Rules.from_config(account.config)
    count, room = max(len(ranking), 1), Decimal("0.99")  # deja lugar al deslizamiento y la comisión
    target_value = min(
        total * (1 - cash_buffer) / count,
        total * rules.max_position_pct * room,
        total * (1 if rules.max_invested_pct is None else rules.max_invested_pct * room) / count,
    )  # sin pasar el tope por emisora ni el de dinero invertido
    if rules.max_sector_pct is not None:
        groups = [name for name in sectors_of([r["instrument"] for r in ranking]).values() if name]
        for name in sorted(set(groups)):
            if groups.count(name) * target_value > total * rules.max_sector_pct:
                warnings.append(
                    f"{name}: la propuesta supera tu máximo por sector de {rules.max_sector_pct:.2%}; algunas compras se rechazarían."
                )
    insts = {
        i.id: i
        for i in Instrument.objects.filter(pk__in=[r["instrument"] for r in ranking] + list(st.positions()))
    }
    tickers = dict(
        InstrumentIdentifier.objects.filter(kind="TICKER", instrument_id__in=list(insts)).values_list(
            "instrument_id", "value"
        )
    )
    proposals, wanted = [], {r["instrument"] for r in ranking}
    for inst_id, qty in st.positions().items():
        if inst_id not in wanted:
            proposals.append(
                {
                    "instrument": inst_id,
                    "ticker": tickers.get(inst_id, str(inst_id)),
                    "side": "SELL",
                    "quantity": qty,
                    "reason": "Salió del top del ranking.",
                }
            )
    for r in ranking:
        ins = insts.get(r["instrument"])
        if ins is None or ins.research_only:
            warnings.append(
                f"{tickers.get(r['instrument'], r['instrument'])}: instrumento solo de investigación; no se puede practicar con él."
            )
            continue
        ref = reference_price(ins, now)
        if ref is None or ref[1]["age_days"] > rules.max_price_age_days:
            warnings.append(f"{tickers.get(ins.id, ins.id)}: sin precio reciente; no se propone.")
            continue
        px = engine.fill_price(ref[0], "BUY", rules.slippage_bps)
        step = Decimal(1).scaleb(-ins.quantity_scale)
        want = (target_value / px).quantize(step, rounding=ROUND_DOWN)
        diff = want - st.quantity(ins.id)
        if abs(diff * px) < REBALANCE_BAND * target_value:  # banda: no operar por diferencias insignificantes
            continue
        if diff > 0:
            proposals.append(
                {
                    "instrument": ins.id,
                    "ticker": tickers.get(ins.id, str(ins.id)),
                    "side": "BUY",
                    "quantity": diff,
                    "reason": f"Puesto {ranking.index(r) + 1} del ranking.",
                }
            )
        elif diff < 0:
            proposals.append(
                {
                    "instrument": ins.id,
                    "ticker": tickers.get(ins.id, str(ins.id)),
                    "side": "SELL",
                    "quantity": -diff,
                    "reason": "Reducir al peso objetivo.",
                }
            )
    buying = any(p["side"] == "BUY" for p in proposals)
    if buying and (blocked := engine.loss_block(day_result(account, now), rules)):
        warnings.append(f"Las compras se rechazarían. {blocked}")
    sold = {
        p["instrument"]
        for p in proposals
        if p["side"] == "SELL" and p["quantity"] == st.quantity(p["instrument"])
    }
    after = (set(st.positions()) - sold) | {p["instrument"] for p in proposals if p["side"] == "BUY"}
    if rules.max_open_positions is not None and len(after) > rules.max_open_positions:
        warnings.append(
            f"Con esta propuesta tendrías {len(after)} posiciones y tu máximo es {rules.max_open_positions}: las compras que lo pasen se rechazarían."
        )
    if rules.max_trade_loss_pct is not None and any(p["side"] == "BUY" for p in proposals):
        warnings.append(
            "Tienes un máximo de pérdida por operación: pon un precio de salida en cada compra o se rechazará."
        )
    return {
        "experiment": experiment.id,
        "verdict": experiment.verdict,
        "top_k": top_k,
        "proposals": proposals,
        "warnings": warnings,
    }
