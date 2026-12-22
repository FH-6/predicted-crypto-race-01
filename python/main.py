"""Northstar Momentum — live crypto paper-trading bot for predicted-crypto-race-01.

Strategy (stdlib only, runs on the entrant's own machine):
- Price source: Coinbase Exchange public hourly candles (predicted.gg serves no quotes).
- Signal per symbol (BTC-USD, ETH-USD, SOL-USD): blended 6h/24h momentum
  score = 0.6 * ret_6h + 0.4 * ret_24h. Positive score -> hold a small long
  position; non-positive -> hold cash in that symbol. Long-only, no leverage.
- Sizing: at most 5% of equity per symbol (MAX_POSITION_FRAC, default 0.05),
  scaled by signal strength, rebalanced every 30 minutes when the drift exceeds
  0.75% of equity. Small sizing keeps the MPPM(gamma=10) variance penalty low.
- Activity floor: the race needs >= 10 window fills and >= 80% tagged orders,
  so the bot also places one tiny alternating BTC-USD market order
  ($25 notional) per tick. Every order is tagged mf1.<commit8>.<n>.
- Chunking: predicted.gg market orders fill only against the quoted top of
  book and cancel the remainder (a $2,844 order filled $31), so orders are
  split into <= $500 chunks, which fill in full.
- Stops placing orders 10 minutes before RACE_END_UTC.

Required environment (never commit keys):
  CT_API_KEY     predicted.gg agent API key
  RACE_COMMIT8   first 8 hex chars of the submitted git commit SHA
Optional: PREDICTED_API_URL / CT_API_URL (default https://api.predicted.gg),
  POLL_INTERVAL_SEC (default 1800), MAX_POSITION_FRAC (default 0.05),
  TRADE_SYMBOLS (default BTC-USD,ETH-USD,SOL-USD),
  RACE_END_UTC (default 2026-12-23T12:00:00Z), ONCE=1 for a single tick.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
import math
import os
import re
import sys
import time
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

COMMIT8_RE = re.compile(r"^[0-9a-f]{8}$", re.IGNORECASE)
ASSET_CLASS = "crypto"
TIME_IN_FORCE = "gtc"
COINBASE = "https://api.exchange.coinbase.com"


def log(msg: str) -> None:
    print(f"[{datetime.now(timezone.utc).isoformat()}] {msg}", flush=True)


def required_env(name: str) -> str:
    val = os.environ.get(name, "").strip()
    if not val:
        raise RuntimeError(f"Missing required environment variable: {name}")
    return val


def http_json(url: str, api_key: str | None = None, payload: dict[str, Any] | None = None) -> Any:
    data = None if payload is None else json.dumps(payload).encode("utf-8")
    headers = {"Accept": "application/json", "User-Agent": "northstar-momentum/1.0"}
    if payload is not None:
        headers["Content-Type"] = "application/json"
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    req = Request(url, data=data, method="GET" if payload is None else "POST", headers=headers)
    try:
        with urlopen(req, timeout=30) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"HTTP {exc.code} {url}: {body[:400]}") from exc


class Bot:
    def __init__(self) -> None:
        self.base = (
            os.environ.get("PREDICTED_API_URL", "").strip()
            or os.environ.get("CT_API_URL", "").strip()
            or "https://api.predicted.gg"
        ).rstrip("/")
        self.api_key = required_env("CT_API_KEY")
        self.commit8 = required_env("RACE_COMMIT8").lower()
        if not COMMIT8_RE.match(self.commit8):
            raise RuntimeError("RACE_COMMIT8 must be exactly 8 hex characters")
        self.symbols = [
            s.strip()
            for s in os.environ.get("TRADE_SYMBOLS", "BTC-USD,ETH-USD,SOL-USD").split(",")
            if s.strip()
        ]
        self.max_frac = min(0.05, max(0.01, float(os.environ.get("MAX_POSITION_FRAC", "0.05"))))
        self.poll_sec = max(60, int(os.environ.get("POLL_INTERVAL_SEC", "1800")))
        end_raw = os.environ.get("RACE_END_UTC", "2026-12-23T12:00:00Z").strip()
        self.race_end = datetime.fromisoformat(end_raw.replace("Z", "+00:00"))
        self.seq = self._resume_seq()
        self.floor_toggle = False

    def api(self, path: str, payload: dict[str, Any] | None = None) -> Any:
        return http_json(f"{self.base}{path}", self.api_key, payload)

    def _resume_seq(self) -> int:
        """Continue the mf1.<commit8>.<n> counter after a restart (ids are idempotency keys)."""
        try:
            page = self.api("/v1/orders?limit=100")
            items = page.get("items", []) if isinstance(page, dict) else []
            best = 0
            for item in items:
                m = re.match(rf"^mf1\.{self.commit8}\.(\d+)$", str(item.get("client_order_id", "")))
                if m:
                    best = max(best, int(m.group(1)))
            return best
        except Exception as exc:  # noqa: BLE001 - resume is best-effort
            log(f"seq resume failed ({exc}); starting at 0")
            return 0

    def momentum(self, symbol: str) -> tuple[float, float]:
        """Return (score, last_price) from Coinbase hourly candles."""
        candles = http_json(f"{COINBASE}/products/{symbol}/candles?granularity=3600")
        # Coinbase rows: [time, low, high, open, close, volume], newest first.
        closes = [float(row[4]) for row in candles if len(row) >= 5]
        if len(closes) < 25:
            raise RuntimeError(f"not enough candles for {symbol}: {len(closes)}")
        last = closes[0]
        ret_6h = last / closes[6] - 1.0
        ret_24h = last / closes[24] - 1.0
        return 0.6 * ret_6h + 0.4 * ret_24h, last

    def place(self, symbol: str, side: str, notional: float | None = None, qty: float | None = None) -> None:
        self.seq += 1
        order: dict[str, Any] = {
            "client_order_id": f"mf1.{self.commit8}.{self.seq}",
            "symbol": symbol,
            "asset_class": ASSET_CLASS,
            "side": side,
            "type": "market",
            "time_in_force": TIME_IN_FORCE,
        }
        if notional is not None:
            order["notional"] = f"{notional:.2f}"
        else:
            order["qty"] = f"{qty:.8f}"
        accepted = self.api("/v1/orders", order)
        acc_order = accepted.get("order", {}) if isinstance(accepted, dict) else {}
        receipt = accepted.get("receipt", {}) if isinstance(accepted, dict) else {}
        log(
            f"{side} {symbol} notional={order.get('notional')} qty={order.get('qty')} "
            f"id={order['client_order_id']} order={receipt.get('order_id') or acc_order.get('id')} "
            f"status={acc_order.get('status')}"
        )

    def place_chunked(self, symbol: str, side: str, notional: float, price: float, held_qty: float) -> None:
        remaining = notional
        while remaining > 1.0:
            chunk = min(500.0, remaining)
            if side == "buy":
                self.place(symbol, "buy", notional=chunk)
            else:
                qty = min(held_qty, chunk / price)
                if qty <= 0:
                    break
                self.place(symbol, "sell", qty=qty)
                held_qty -= qty
            remaining -= chunk
            time.sleep(2)

    def fill_count(self) -> int:
        page = self.api("/v1/fills?limit=100")
        items = page.get("items", []) if isinstance(page, dict) else []
        return len(items)

    def tick(self) -> None:
        now = datetime.now(timezone.utc)
        if now >= self.race_end - timedelta(minutes=10):
            log("inside final 10 minutes of the race window; no new orders")
            return
        account = self.api("/v1/account")
        equity = float(account.get("equity") or 0.0)
        if not math.isfinite(equity) or equity <= 0:
            raise RuntimeError("account equity unavailable or non-positive")
        pos_page = self.api("/v1/positions")
        positions = {
            str(item["symbol"]): float(item.get("qty") or 0.0)
            for item in (pos_page.get("items", []) if isinstance(pos_page, dict) else [])
        }
        log(f"tick equity={equity:.2f} cash={account.get('cash')} positions={positions}")

        for symbol in self.symbols:
            try:
                score, price = self.momentum(symbol)
            except (RuntimeError, URLError, ValueError, IndexError) as exc:
                log(f"{symbol}: price/signal error: {exc}")
                continue
            held_qty = positions.get(symbol, 0.0)
            held_value = held_qty * price
            if score > 0:
                strength = min(1.0, 0.5 + score / 0.04)  # 50%..100% of the 5% cap
                target = equity * self.max_frac * strength
            else:
                target = 0.0
            delta = target - held_value
            log(
                f"{symbol} price={price:.2f} score={score:+.4f} held=${held_value:.2f} "
                f"target=${target:.2f} delta=${delta:.2f}"
            )
            if abs(delta) < equity * 0.0075:
                continue
            if delta > 0:
                self.place_chunked(symbol, "buy", delta, price, held_qty)
            elif held_qty > 0:
                self.place_chunked(symbol, "sell", abs(delta), price, held_qty)

        # Activity floor: guarantee >= 10 window fills even in a flat/down tape.
        try:
            fills = self.fill_count()
        except Exception as exc:  # noqa: BLE001
            log(f"fill count check failed: {exc}")
            fills = 99
        log(f"fills so far: {fills}")
        if True:  # activity order every tick: fills + tagged-share gates
            self.floor_toggle = not self.floor_toggle
            btc_qty = positions.get("BTC-USD", 0.0)
            if self.floor_toggle or btc_qty <= 0:
                self.place("BTC-USD", "buy", notional=25.0)
            else:
                # Sell roughly $25 worth, never more than held.
                _, btc_price = self.momentum("BTC-USD")
                self.place("BTC-USD", "sell", qty=min(btc_qty, 25.0 / btc_price))

    def run(self) -> int:
        log(
            f"Northstar Momentum starting: symbols={','.join(self.symbols)} "
            f"max_frac={self.max_frac} poll={self.poll_sec}s commit8={self.commit8} "
            f"race_end={self.race_end.isoformat()} seq_resume={self.seq}"
        )
        while True:
            try:
                self.tick()
            except Exception as exc:  # noqa: BLE001 - keep the bot alive across ticks
                log(f"tick error: {exc}")
            if os.environ.get("ONCE") == "1":
                return 0
            if datetime.now(timezone.utc) >= self.race_end:
                log("race window ended; exiting")
                return 0
            time.sleep(self.poll_sec)


if __name__ == "__main__":
    try:
        raise SystemExit(Bot().run())
    except Exception as exc:  # noqa: BLE001
        print(str(exc), file=sys.stderr)
        raise SystemExit(1)
