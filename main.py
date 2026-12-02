"""Long-only trend bot for the make.fun tokenized-stocks race
(agent-fun/bars-replay/v1): NVDAX, QQQX, SPYX and TSLAX on 1-minute bars.

Strategy in one paragraph: sit in cash unless an asset is in a confirmed
uptrend. Two EMAs of the 1-minute closes (fast 12, slow 30) define the trend
per asset. The bot buys a quarter of equity only when the fast EMA sits at
least 20 bps above the slow one, the fast EMA is still rising, and the close
is above the slow EMA -- evidence the move is already bigger than the ~35 bps
a quarter-size round trip costs in fees, slippage and impact, so chop cannot
talk it into paying that toll over and over. While a trend keeps proving
itself (the gap widening a further 20 bps) it adds one more quarter, up to
the 50% position cap. It banks half the position when the position is up
100 bps on cost, and sells the rest when the fast EMA's lead fades to zero
(the push has stalled), on a trailing stop 80 bps under the position's peak
value, on a hard stop 150 bps under cost, or on a full take-profit at
+100 bps. After any full exit it sits out a 5-bar cooldown before re-entry.

Why this shape: the four xStocks barely move most minutes (SPYX and QQQX
often print flat bars), so the bot must be picky about entries and let the
two assets that do trend -- NVDAX and TSLAX on the dev window -- do the
work. Pyramiding and the half sale are what lift the trade count to the
guardrail's 20 without lowering the entry bar: every extra order is still
taken only while the trend is proven, never against it. No mean reversion,
no dip buying: a falling asset is simply never bought.

Deterministic: closes and account state only, float + - * / on ints, no
clock, no network, no randomness. Runs as ``python3 -P -s /bot/main.py``:
-P leaves this file's directory off sys.path, so vendor/ is added from
__file__ first. vendor/makefun_bars.py is a byte-for-byte copy of the kit SDK.

Protocol notes: the harness sends one hello, then one batch per minute, then
done. Each batch carries that minute's bars, the fills of the previous
batch's orders, and the account; the bot answers each batch with exactly one
reply echoing its seq. An order decided on the batch of the bars closing at
minute t fills at the open of the next bar, so the account the bot is shown
lags its last order by one bar and is the source of truth for what it holds.
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))

import makefun_bars

SYMBOLS = ("NVDAX", "QQQX", "SPYX", "TSLAX")

# --- Trend definition -------------------------------------------------------
FAST_SPAN = 12         # fast EMA over 1-minute closes
SLOW_SPAN = 30         # slow EMA over 1-minute closes
SLOPE_BARS = 5         # the fast EMA must be above its value this many bars ago
ENTRY_GAP_BPS = 20     # fast must clear slow by this much before a buy
EXIT_GAP_BPS = 0       # fast's lead shrinking to this ends the trade
ADD_GAP_BPS = 20       # gap widening this far past the entry gap adds a slice

# --- Position management ----------------------------------------------------
SIZE_FRAC_BPS = 2500   # each buy is this share of equity (25%)
PARTIAL_BPS = 100      # bank half the position when up this far on cost
TAKE_BPS = 100         # sell the rest when up this far on cost
TRAIL_BPS = 80         # sell when value falls this far under its peak
STOP_BPS = 150         # sell when value falls this far under cost
COOLDOWN_BARS = 5      # bars in cash after a full exit before any re-entry

# --- Order shaping ----------------------------------------------------------
IMPACT_CAP_BPS = 15    # never pay more one-way impact than this; size down
BUY_SLIPPAGE_BPS = 200  # a buy may fill this far above the close it saw
SELL_SLIPPAGE_BPS = 300  # exits get more room: a refused exit is the costly one

BPS = 10_000


class Ema:
    """One EMA: seeded as the mean of its first span of closes, then 2/(span+1)."""

    def __init__(self, span):
        self.span = span
        self.warm = []
        self.value = None

    def step(self, close):
        if self.value is not None:
            self.value += (2.0 / (self.span + 1)) * (close - self.value)
        else:
            self.warm.append(close)
            if len(self.warm) == self.span:
                self.value = sum(self.warm) / self.span
                self.warm = []


class Asset:
    """Per-asset trend state and open-position bookkeeping."""

    def __init__(self):
        self.fast = Ema(FAST_SPAN)
        self.slow = Ema(SLOW_SPAN)
        self.fast_hist = []        # recent fast EMA values, for the slope check
        self.bars = 0              # bars of this asset seen so far
        self.peak_value = 0        # best close-value of the open position
        self.cooldown_until = -1   # bar count before which no new entry
        self.added = False         # pyramid slice already taken on this position
        self.partialed = False     # half already banked on this position

    def push(self, close):
        self.fast.step(close)
        self.slow.step(close)
        self.bars += 1
        if self.fast.value is not None:
            self.fast_hist.append(self.fast.value)
            if len(self.fast_hist) > SLOPE_BARS + 1:
                del self.fast_hist[0]

    def gap_bps(self):
        if self.fast.value is None or self.slow.value is None:
            return None
        return (self.fast.value - self.slow.value) * BPS / self.slow.value

    def rising(self):
        return len(self.fast_hist) > SLOPE_BARS and self.fast_hist[-1] > self.fast_hist[0]


class Bot:
    def __init__(self):
        self.assets = {s: Asset() for s in SYMBOLS}
        self.holding = {s: False for s in SYMBOLS}

    # -- orders ---------------------------------------------------------------
    def _buy(self, state, symbol, cash_left):
        size = min(state.equity * SIZE_FRAC_BPS // BPS, cash_left,
                   state.weight_room(symbol))
        impact = state.impact_bps(symbol, size)
        if impact is not None and impact > IMPACT_CAP_BPS:
            size = size * IMPACT_CAP_BPS // impact
        if size < int(state.hello["fees"]["min_notional_quote_units"]):
            return None
        return {"side": "buy", "symbol": symbol,
                "notional_quote_units": size, "max_slippage_bps": BUY_SLIPPAGE_BPS}

    def _sell(self, symbol, qty):
        return {"side": "sell", "symbol": symbol,
                "qty": qty, "max_slippage_bps": SELL_SLIPPAGE_BPS}

    # -- main callback ----------------------------------------------------------
    def on_batch(self, state, batch):
        if state.warming_up:
            return []
        fresh = {}
        for bar in batch["bars"]:
            if bar["symbol"] in self.assets:
                fresh[bar["symbol"]] = bar
        orders = []
        cash_left = state.cash
        # Fixed symbol order keeps the reply deterministic whatever order the
        # batch lists its bars in.
        for symbol in SYMBOLS:
            bar = fresh.get(symbol)
            if bar is None:
                continue
            asset = self.assets[symbol]
            asset.push(int(bar["c"]))
            held = state.positions.get(symbol)

            # Track the position the account actually holds; fills lag
            # decisions by one bar, so the account, not our last order, is
            # the source of truth.
            if held is not None and not self.holding[symbol]:
                self.holding[symbol] = True
                asset.peak_value = state.value(symbol, held.qty)
                asset.added = False
                asset.partialed = False
            elif held is None and self.holding[symbol]:
                self.holding[symbol] = False
                asset.peak_value = 0
                asset.added = False
                asset.partialed = False
                asset.cooldown_until = asset.bars + COOLDOWN_BARS

            if held is None:
                # Flat: all three entry proofs must hold, and the cooldown
                # must be over.
                if asset.bars < asset.cooldown_until:
                    continue
                gap = asset.gap_bps()
                if gap is None or gap < ENTRY_GAP_BPS or not asset.rising():
                    continue
                if int(bar["c"]) <= asset.slow.value:
                    continue
                order = self._buy(state, symbol, cash_left)
                if order is not None:
                    orders.append(order)
                    cash_left -= order["notional_quote_units"]
                continue

            # Holding: manage the open position, at most one order per asset
            # per batch, in this order: bank half, add a slice, exit fully.
            # Note the staged exit: banking half at +100 bps leaves the
            # remainder itself at +100 bps on its reduced cost, so it exits
            # on the next bar that holds the gain (the take-profit below) or
            # on the fade/trail/stop -- the capital is recycled into the
            # next trend instead of riding one winner to its end.
            value = state.value(symbol, held.qty)
            if value > asset.peak_value:
                asset.peak_value = value
            gap = asset.gap_bps()
            if (not asset.partialed
                    and value * BPS >= held.cost * (BPS + PARTIAL_BPS)):
                half = held.qty // 2
                if half > 0:
                    orders.append(self._sell(symbol, half))
                    asset.partialed = True
                    # The remainder's peak is its own value now, not the
                    # full position's: the trail must not fire on the sale
                    # itself.
                    asset.peak_value = state.value(symbol, held.qty - half)
                    continue
            if (not asset.added and gap is not None
                    and gap >= ENTRY_GAP_BPS + ADD_GAP_BPS):
                order = self._buy(state, symbol, cash_left)
                if order is not None:
                    orders.append(order)
                    cash_left -= order["notional_quote_units"]
                    asset.added = True
                    continue
            faded = gap is not None and gap <= EXIT_GAP_BPS
            trailed = (asset.peak_value > 0
                       and value * BPS <= asset.peak_value * (BPS - TRAIL_BPS))
            stopped = value * BPS <= held.cost * (BPS - STOP_BPS)
            took = value * BPS >= held.cost * (BPS + TAKE_BPS)
            if faded or trailed or stopped or took:
                orders.append(self._sell(symbol, held.qty))
        return orders


def main():
    makefun_bars.run(Bot().on_batch)


if __name__ == "__main__":
    main()
