"""Observations de marché et résultats de trades, indépendants de PyTorch."""
from dataclasses import dataclass
from datetime import datetime, timezone
import math
import re
import statistics
import time

MARKET_FEATURES = 5
BOT_FEATURES = 4


def finite(value):
    if isinstance(value, bool):
        raise ValueError("booléen au lieu d'un nombre")
    result = float(value)
    if not math.isfinite(result):
        raise ValueError("valeur non finie")
    return result


def clip(value, low=-1.0, high=1.0):
    return max(low, min(high, value))


def timeframe_seconds(timeframe):
    # Les intervalles mensuels variables ne sont pas gérés.
    m = re.fullmatch(r"([1-9][0-9]*)([smhdw])", str(timeframe))
    if not m:
        return None
    return int(m[1]) * {"s": 1, "m": 60, "h": 3600, "d": 86400, "w": 604800}[m[2]]


def epoch(value):
    if isinstance(value, (int, float)):
        value = finite(value)
        return value / 1000 if value > 1e11 else value
    text = str(value)
    try:
        return epoch(float(text))
    except ValueError:
        dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
        return dt.replace(tzinfo=dt.tzinfo or timezone.utc).timestamp()


@dataclass(frozen=True)
class MarketObservation:
    pair: str
    timeframe: str
    candle_ts: int
    close: float
    features: tuple


def parse_candles(payload, pair, timeframe, now=None):
    """Extrait uniquement les bougies clôturées, triées, finies et récentes."""
    sec = timeframe_seconds(timeframe)
    if not sec or not isinstance(payload, dict):
        return None
    if payload.get("pair", pair) != pair or payload.get("timeframe", timeframe) != timeframe:
        return None
    columns = payload.get("columns")
    rows = payload.get("data")
    if not isinstance(columns, list) or not isinstance(rows, list):
        return None
    ts_col = next((x for x in ("__date_ts", "date", "timestamp") if x in columns), None)
    required = [ts_col, "open", "high", "low", "close", "volume"]
    if not ts_col or any(x not in columns for x in required):
        return None
    indexes = [columns.index(x) for x in required]
    now = time.time() if now is None else now
    valid = {}
    for row in rows:
        try:
            t = int(epoch(row[indexes[0]]))
            o, h, l, c, v = (finite(row[i]) for i in indexes[1:])
            if t + sec > now or t <= 0 or min(o, h, l, c) <= 0 or v < 0 or l > min(o, c) or h < max(o, c):
                continue
            valid[t] = (o, h, l, c, v)
        except (ValueError, TypeError, IndexError, KeyError, OverflowError):
            continue
    times = sorted(valid)
    if len(times) < 6 or now - (times[-1] + sec) > 2 * sec:
        return None
    times = times[-6:]
    if any(b - a != sec for a, b in zip(times, times[1:])):
        return None
    values = [valid[t] for t in times]
    closes = [x[3] for x in values]
    returns = [b / a - 1 for a, b in zip(closes, closes[1:])]
    avg_volume = statistics.fmean(x[4] for x in values[:-1])
    o, h, l, c, v = values[-1]
    features = (
        clip(returns[-1] * 20),
        clip((c / closes[0] - 1) * 10),
        clip(statistics.pstdev(returns) * 20, 0, 1),
        clip((h - l) / c * 20, 0, 1),
        clip((v / avg_volume - 1) / 3) if avg_volume > 0 else 0.0,
    )
    return MarketObservation(pair, timeframe, times[-1], c, features)


def choose_pair(pairs, goal, title, step):
    """Préférence textuelle explicite; rotation déterministe sinon."""
    pairs = list(dict.fromkeys(p for p in pairs if isinstance(p, str) and "/" in p))
    if not pairs:
        return None
    for text in (goal, title):
        tokens = set(re.findall(r"[A-Z0-9]+", str(text).upper()))
        matching = [p for p in pairs if p.split("/")[0].upper() in tokens]
        if matching:
            return matching[step % len(matching)]
    return pairs[step % len(pairs)]


def bot_features(snapshot, pair, trust):
    trades = snapshot.get("open_trades", [])
    return (
        clip(len(trades) / 3, 0, 1),
        clip(finite(snapshot.get("profit_pct", 0)) / 5),
        clip(finite(trust) / 100, 0, 1),
        float(any(isinstance(t, dict) and t.get("pair") == pair for t in trades)),
    )


def consecutive(previous, current):
    return (previous.pair == current.pair and previous.timeframe == current.timeframe
            and current.candle_ts - previous.candle_ts == timeframe_seconds(current.timeframe))


def trade_open_timestamp(data):
    try:
        timestamp = int(finite(data["open_timestamp"]))
        return timestamp if timestamp > 0 else None
    except (TypeError, ValueError, KeyError, OverflowError):
        return None


def closed_trade_net_profit(data, trade_id, pair, open_timestamp=None):
    """Résultat net d'une position identifiée et réellement clôturée (dry-run)."""
    if not isinstance(data, dict) or data.get("is_open") is not False:
        return None
    if str(data.get("trade_id")) != str(trade_id) or data.get("pair") != pair:
        return None
    if open_timestamp is not None and trade_open_timestamp(data) != open_timestamp:
        return None
    try:
        value = next((data[k] for k in ("profit_abs", "close_profit_abs", "realized_profit") if data.get(k) is not None), None)
        return finite(value)
    except (ValueError, TypeError, KeyError):
        return None


def closed_trade_reward(data, trade_id, pair, open_timestamp=None):
    """Récompense bornée dérivée du montant net dans la devise du bot."""
    net = closed_trade_net_profit(data, trade_id, pair, open_timestamp)
    return None if net is None else clip(net, -2, 2)
