"""Motor de paper trading: funciones puras con Decimal (sin base de datos, sin red, sin brokers).

Reglas del simulador (todas explícitas, para que un resultado simulado no se confunda con uno real):
- Solo posiciones largas: no hay ventas en corto ni apalancamiento (el efectivo nunca queda negativo).
- Una orden a mercado se ejecuta al último precio conocido ± deslizamiento adverso (compra más caro, venta más barato)
  más comisión. El precio de referencia trae proveedor y antigüedad; si es más viejo que el límite, la orden se rechaza.
- Una orden limitada se evalúa con precios posteriores; con cierres diarios no se pueden ver toques intradía, así que
  es una aproximación optimista de cuándo habría ejecutado y se declara.
- Un split multiplica los títulos y divide su costo; el valor no cambia. Las órdenes guardadas no se modifican: se aplica
  al reconstruir la cuenta, antes de la primera orden decidida con un precio de la base nueva.
- La utilidad realizada usa FIFO (primeras entradas, primeras salidas) y descuenta comisiones.
Nada de este módulo toca el libro contable real ni envía órdenes a ningún broker."""

from dataclasses import dataclass, field
from datetime import date, time
from decimal import ROUND_DOWN, ROUND_HALF_UP, Decimal

BPS = Decimal(10_000)
PRICE_Q = Decimal("0.0001")
QTY_Q = Decimal("0.000001")
MAX_QTY = Decimal(1000000000)


class PaperError(ValueError):
    pass


@dataclass(frozen=True)
class Rules:
    slippage_bps: Decimal = Decimal(5)  # deslizamiento + medio spread, en contra del operador
    commission_bps: Decimal = Decimal(0)  # sobre el valor operado
    commission_min: Decimal = Decimal(0)  # mínimo por orden
    max_price_age_days: int = 5
    max_position_pct: Decimal = Decimal("0.35")  # tope por emisora sobre el valor total de la cuenta
    max_daily_loss_pct: Decimal | None = None  # pérdida del día con la que se dejan de aceptar compras
    max_open_positions: int | None = None  # emisoras distintas a la vez
    max_invested_pct: Decimal | None = None  # parte de la cuenta que puede estar en posiciones
    max_sector_pct: Decimal | None = None  # parte de la cuenta que puede estar en un mismo sector
    max_trade_loss_pct: Decimal | None = None  # parte de la cuenta que se perdería al salir de una compra
    buy_from: time | None = None  # horario para colocar compras, hora de México; van las dos o ninguna
    buy_until: time | None = None

    @classmethod
    def from_config(cls, cfg: dict) -> "Rules":
        def d(key, default):
            return Decimal(str(cfg.get(key, default)))

        def optional(key):
            return None if cfg.get(key) is None else Decimal(str(cfg[key]))

        def clock(key):
            return None if cfg.get(key) is None else time.fromisoformat(cfg[key])

        positions = cfg.get("max_open_positions")
        return cls(
            d("slippage_bps", 5),
            d("commission_bps", 0),
            d("commission_min", 0),
            int(cfg.get("max_price_age_days", 5)),
            d("max_position_pct", "0.35"),
            optional("max_daily_loss_pct"),
            None if positions is None else int(positions),
            optional("max_invested_pct"),
            optional("max_sector_pct"),
            optional("max_trade_loss_pct"),
            clock("buy_from"),
            clock("buy_until"),
        )


def fill_price(reference: Decimal, side: str, slippage_bps: Decimal) -> Decimal:
    """Compra: más cara; venta: más barata. Siempre en contra del operador."""
    if reference <= 0:
        raise PaperError("El precio de referencia debe ser positivo.")
    k = slippage_bps / BPS
    px = reference * (1 + k if side == "BUY" else 1 - k)
    return px.quantize(PRICE_Q, rounding=ROUND_HALF_UP)


def commission(notional: Decimal, rules: Rules) -> Decimal:
    if notional <= 0:
        return Decimal(0)
    return max(notional * rules.commission_bps / BPS, rules.commission_min).quantize(
        Decimal("0.000001"), rounding=ROUND_HALF_UP
    )


def check_quantity(qty: Decimal, scale: int) -> Decimal:
    if not isinstance(qty, Decimal) or not qty.is_finite() or qty <= 0 or qty > MAX_QTY:
        raise PaperError("La cantidad debe ser un número positivo.")
    if qty != qty.quantize(Decimal(1).scaleb(-scale)):
        raise PaperError(f"Esa emisora admite como máximo {scale} decimales de cantidad.")
    return qty


@dataclass(frozen=True)
class Fill:
    order_id: int
    instrument: int
    side: str
    quantity: Decimal
    price: Decimal
    fee: Decimal
    at: object  # datetime u orden cronológico; se usa solo para ordenar
    day: date | None = (
        None  # día del precio con que se decidió: dice si ya estaba en la base nueva de un split
    )


@dataclass(frozen=True)
class Split:
    instrument: int
    day: date  # primer día en la base nueva
    ratio: Decimal  # 2 en un 2:1; 0.1 en un inverso 1:10


@dataclass
class State:
    cash: Decimal
    lots: dict = field(
        default_factory=dict
    )  # instrumento -> [[cantidad, precio, comisión por título, orden]]
    realized: Decimal = Decimal(0)
    fees: Decimal = Decimal(0)
    closed: list = field(default_factory=list)

    def quantity(self, instrument: int) -> Decimal:
        return sum((lot[0] for lot in self.lots.get(instrument, [])), Decimal(0))

    def cost_basis(self, instrument: int) -> Decimal:
        return sum((lot[0] * (lot[1] + lot[2]) for lot in self.lots.get(instrument, [])), Decimal(0))

    def positions(self) -> dict:
        return {i: self.quantity(i) for i, lots in self.lots.items() if lots and self.quantity(i) > 0}


def apply_fill(state: State, f: Fill) -> None:
    """Aplica un fill al estado. Lanza PaperError si lo dejaría inválido (efectivo negativo o venta sin posición)."""
    gross = f.quantity * f.price
    if f.side == "BUY":
        cost = gross + f.fee
        if cost > state.cash:
            raise PaperError("Efectivo insuficiente.")
        state.cash -= cost
        state.lots.setdefault(f.instrument, []).append([f.quantity, f.price, f.fee / f.quantity, f.order_id])
    elif f.side == "SELL":
        if f.quantity > state.quantity(f.instrument):
            raise PaperError("No puedes vender más de lo que tienes (no hay ventas en corto).")
        state.cash += gross - f.fee
        remaining, sell_fee_per_unit = f.quantity, f.fee / f.quantity
        lots = state.lots[f.instrument]
        while remaining > 0:
            lot = lots[0]
            take = min(lot[0], remaining)
            pnl = take * (f.price - lot[1]) - take * (lot[2] + sell_fee_per_unit)
            state.realized += pnl
            state.closed.append(
                {
                    "order_id": f.order_id,
                    "instrument": f.instrument,
                    "quantity": take,
                    "buy_price": lot[1],
                    "sell_price": f.price,
                    "pnl": pnl,
                }
            )
            lot[0] -= take
            remaining -= take
            if lot[0] == 0:
                lots.pop(0)
    else:
        raise PaperError("El lado debe ser BUY o SELL.")
    state.fees += f.fee


def apply_split(state: State, split: Split) -> None:
    """Conserva el costo de cada lote. La fracción menor que una millonésima de título se descarta."""
    lots = []
    for quantity, price, fee, order_id in state.lots.get(split.instrument, []):
        after = (quantity * split.ratio).quantize(QTY_Q, rounding=ROUND_DOWN)
        if after > 0:
            lots.append([after, price * quantity / after, fee * quantity / after, order_id])
    state.lots[split.instrument] = lots


def settle_splits(state: State, pending: list[Split], instrument: int, until: date) -> list[Split]:
    """Aplica los splits de la emisora con fecha <= `until` y devuelve los que quedan."""
    rest = []
    for s in pending:
        if s.instrument == instrument and s.day <= until:
            apply_split(state, s)
        else:
            rest.append(s)
    return rest


def replay(initial_cash: Decimal, fills: list[Fill], splits: list[Split] = ()) -> State:
    """Reconstruye la cuenta desde cero con los fills en orden cronológico (única fuente de verdad)."""
    state, pending = State(cash=initial_cash), sorted(splits, key=lambda s: s.day)
    for f in sorted(fills, key=lambda x: (x.at, x.order_id)):
        if f.day is not None:
            pending = settle_splits(state, pending, f.instrument, f.day)
        apply_fill(state, f)
    for s in pending:
        apply_split(state, s)
    return state


def equity(state: State, marks: dict) -> Decimal:
    """Efectivo + posiciones a precio de mercado. `marks`: instrumento -> precio. Una posición sin precio se valúa a su costo."""
    total = state.cash
    for inst, qty in state.positions().items():
        px = marks.get(inst)
        total += qty * px if px is not None else state.cost_basis(inst)
    return total


def validate_buy(
    state: State, instrument: int, qty: Decimal, price: Decimal, fee: Decimal, marks: dict, rules: Rules
) -> None:
    cost = qty * price + fee
    if cost > state.cash:
        raise PaperError("Efectivo insuficiente para esta compra (incluye comisión).")
    total = equity(state, marks)
    after = (state.quantity(instrument) + qty) * price
    if total > 0 and after / total > rules.max_position_pct:
        most = f"{(rules.max_position_pct * 100).normalize():f}"
        raise PaperError(f"La posición superaría el {most}% del valor de la cuenta.")


@dataclass(frozen=True)
class Day:
    """Cómo va el día: valor con que empezó la cuenta y valor de ahora. Con `reason` no se puede medir."""

    start: Decimal
    now: Decimal
    reason: str | None = None
    since: date | None = None  # cierre más antiguo usado para el valor inicial; None si no había posiciones

    @property
    def loss_pct(self) -> Decimal:
        """Pérdida del día sobre el valor inicial; cero si va ganando."""
        return max((self.start - self.now) / self.start, Decimal(0)) if self.start > 0 else Decimal(0)


def loss_block(day: Day, rules: Rules) -> str | None:
    """Motivo por el que hoy no se aceptan más compras. Si no se puede medir la pérdida tampoco: el límite no se supone."""
    if rules.max_daily_loss_pct is None:
        return None
    if day.reason:
        return f"Tienes un límite de pérdida diaria y hoy no se puede medir. {day.reason}"
    if day.loss_pct >= rules.max_daily_loss_pct:
        return (
            f"Llegaste a tu límite de pérdida diaria: hoy pierdes {day.loss_pct:.2%} y tu máximo es "
            f"{rules.max_daily_loss_pct:.2%}. Hoy solo puedes vender."
        )
    return None


def positions_block(state: State, instrument: int, rules: Rules) -> str | None:
    """Solo frena una emisora nueva: aumentar una que ya se tiene no abre otra posición."""
    held = state.positions()
    if rules.max_open_positions is None or instrument in held or len(held) < rules.max_open_positions:
        return None
    return f"Ya tienes {len(held)} posiciones abiertas y tu máximo es {rules.max_open_positions}. Vende una completa antes de abrir otra."


def position_values(state: State, marks: dict) -> dict:
    """Valor de cada posición; sin precio, a su costo, igual que en `equity`."""
    return {
        i: q * marks[i] if marks.get(i) is not None else state.cost_basis(i)
        for i, q in state.positions().items()
    }


def share_block(state: State, notional: Decimal, marks: dict, rules: Rules, sector=None) -> str | None:
    """Motivo por el que la compra dejaría demasiado dinero invertido o en un sector. `sector` es (nombre, emisoras que
    ya se tienen de él), o None si no se conoce: entonces ese límite no aplica."""
    total, values = equity(state, marks), position_values(state, marks)
    if total <= 0:
        return None
    if rules.max_invested_pct is not None:
        after = (sum(values.values(), Decimal(0)) + notional) / total
        if after > rules.max_invested_pct:
            return (
                f"Tendrías invertido el {after:.2%} de la cuenta y tu máximo es {rules.max_invested_pct:.2%}."
            )
    if rules.max_sector_pct is not None and sector:
        name, mates = sector
        after = (sum((values[i] for i in mates if i in values), Decimal(0)) + notional) / total
        if after > rules.max_sector_pct:
            return f"Tendrías el {after:.2%} de la cuenta en {name} y tu máximo por sector es {rules.max_sector_pct:.2%}."
    return None


def trade_loss(qty: Decimal, price: Decimal, fee: Decimal, stop: Decimal, rules: Rules) -> Decimal:
    """Lo que se perdería al vender en el precio de salida, con el deslizamiento y las comisiones de ida y vuelta. Si el
    precio cae de golpe por debajo, la pérdida real es mayor."""
    out = fill_price(stop, "SELL", rules.slippage_bps)
    return qty * (price - out) + fee + commission(qty * out, rules)


def trade_block(total: Decimal, qty, price, fee, stop, rules: Rules) -> str | None:
    """Motivo por el que la compra no cumple su precio de salida o la pérdida máxima por operación."""
    if stop is not None and stop >= price:
        return "El precio de compra ya está en tu precio de salida o por debajo."
    if rules.max_trade_loss_pct is None:
        return None
    if stop is None:
        return "Tienes un máximo de pérdida por operación: pon un precio de salida para poder medirla."
    share = trade_loss(qty, price, fee, stop, rules) / total if total > 0 else Decimal(1)
    if share > rules.max_trade_loss_pct:
        return (
            f"Si sales a tu precio de salida perderías el {share:.2%} de la cuenta y tu máximo por operación es "
            f"{rules.max_trade_loss_pct:.2%}."
        )
    return None


def hours_block(clock: time, rules: Rules) -> str | None:
    if rules.buy_from is None or rules.buy_from <= clock < rules.buy_until:
        return None
    return f"Tu horario para comprar es de {rules.buy_from:%H:%M} a {rules.buy_until:%H:%M}, hora de México."


def validate_sell(state: State, instrument: int, qty: Decimal) -> None:
    if qty > state.quantity(instrument):
        raise PaperError("No puedes vender más de lo que tienes (no hay ventas en corto).")
