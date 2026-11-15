"""Edge calculation and the paper ledger. No order code exists here or anywhere in Phase 1."""
import math
import sqlite3

from ..data.db import log_market, utcnow


def fee_per_contract(price, rate):
    """Taker fee for one contract, rounded up to the next cent."""
    return math.ceil(round(rate * price * (1 - price) * 100, 6)) / 100


def edge(p_model, ask, rate):
    # rounded so float noise cannot push an edge that equals the threshold just below it
    return round(p_model - ask - fee_per_contract(ask, rate), 9)


def candidates(estimated, rate):
    """estimated: [(event, probs)] -> [(edge, event, outcome)] for outcomes with depth >= 1 at the ask.

    An event's own "fee_rate" (base rate x its series' multiplier) overrides the default rate.
    """
    out = []
    for event, probs in estimated:
        for outcome, (ask, size) in event["asks"].items():
            if ask is None or size is None or size < 1:
                continue
            out.append((edge(probs[outcome], ask, event.get("fee_rate", rate)), event, outcome))
    return out


def decide(conn, estimated, window_id, threshold, rate, prompt_version, trade_date):
    """At most one paper trade per trade_date: the highest edge, if it clears the threshold.

    Every estimated event gets a market_log row saying what happened and why.
    """
    cands = sorted(candidates(estimated, rate), key=lambda c: -c[0])
    best = cands[0] if cands else None
    already = conn.execute("SELECT 1 FROM paper_trades WHERE window_id = ? AND trade_date = ?",
                           (window_id, trade_date)).fetchone()
    traded = None
    if best and best[0] >= threshold and not already:
        e, event, outcome = best
        ask, size = event["asks"][outcome]
        try:
            conn.execute(
                "INSERT INTO paper_trades (window_id, trade_date, traded_at, ticker, event_ticker,"
                " outcome, side, price, fee, edge, depth, prompt_version) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                (window_id, trade_date, utcnow(), event["outcomes"][outcome]["ticker"],
                 event["event_ticker"], outcome, "yes", ask,
                 fee_per_contract(ask, event.get("fee_rate", rate)), e, size,
                 prompt_version),
            )
            traded = (event["event_ticker"], outcome)
        except sqlite3.IntegrityError:
            already = True
    for event, _ in estimated:
        mine = [c for c in cands if c[1] is event]
        if not mine:
            log_market(conn, event["event_ticker"], "no_trade", "no outcome with depth >= 1 at the ask")
        elif traded and traded[0] == event["event_ticker"]:
            log_market(conn, event["event_ticker"], "paper_trade", f"{traded[1]} edge {mine[0][0]:.3f}")
        elif mine[0][0] < threshold:
            log_market(conn, event["event_ticker"], "no_trade",
                       f"best edge {mine[0][0]:.3f} below threshold {threshold:.2f}")
        elif already:
            log_market(conn, event["event_ticker"], "no_trade", "a paper trade already exists for this day")
        else:
            log_market(conn, event["event_ticker"], "no_trade",
                       f"edge {mine[0][0]:.3f} cleared the threshold but another market was higher")
    conn.commit()
    return traded
