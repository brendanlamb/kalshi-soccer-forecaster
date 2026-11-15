"""Group Kalshi match markets into events, snapshot quotes, derive implied probabilities."""
import re
from collections import defaultdict
from datetime import datetime, timedelta

from ..data.db import log_market, utcnow
from ..data.teams import UnknownTeam, canonical

_RULES = re.compile(r"(?:of|wins) the (.+?) vs (.+?) professional")


class Skip(Exception):
    """A match that is considered but not usable; the message is the logged reason."""


def _f(market, key):
    v = market.get(key)
    return float(v) if v not in (None, "") else None


def group_events(markets):
    by_event = defaultdict(list)
    for m in markets:
        by_event[m["event_ticker"]].append(m)
    return by_event


def build_event(event_ticker, markets):
    """Return {'home','away','outcomes': {home|draw|away: market}} or raise Skip."""
    if len(markets) != 3:
        raise Skip(f"expected 3 markets, found {len(markets)}")
    m = _RULES.search(markets[0].get("rules_primary") or "")
    if not m:
        raise Skip("cannot read home/away from market rules")
    try:
        home, away = canonical(m.group(1)), canonical(m.group(2))
        outcomes = {}
        for mk in markets:
            sub = mk["yes_sub_title"]
            if sub == "Tie":
                outcomes["draw"] = mk
            elif canonical(sub) == home:
                outcomes["home"] = mk
            elif canonical(sub) == away:
                outcomes["away"] = mk
    except UnknownTeam as e:
        raise Skip(f"unknown team {e}")
    if set(outcomes) != {"home", "draw", "away"}:
        raise Skip("markets do not map to home/draw/away")
    return {"event_ticker": event_ticker, "home": home, "away": away, "outcomes": outcomes}


def kickoff_utc(market, offset_minutes):
    """Kalshi does not publish kickoff; expected expiration is kickoff plus a fixed offset."""
    exp = datetime.fromisoformat(market["expected_expiration_time"].replace("Z", "+00:00"))
    return (exp - timedelta(minutes=offset_minutes)).isoformat(timespec="seconds")


def implied_probs(quotes, max_spread):
    """quotes: {outcome: (yes_bid, yes_ask)} -> {outcome: p}, midpoints normalised to sum to 1.

    Raises Skip if any outcome lacks a two-sided quote or its spread exceeds max_spread.
    """
    mids = {}
    for outcome, (bid, ask) in quotes.items():
        if bid is None or ask is None or bid <= 0 or ask >= 1 or ask <= bid:
            raise Skip(f"no two-sided quote on {outcome}")
        if ask - bid > max_spread + 1e-9:
            raise Skip(f"spread {ask - bid:.2f} on {outcome} exceeds {max_spread:.2f}")
        mids[outcome] = (bid + ask) / 2
    total = sum(mids.values())
    return {o: p / total for o, p in mids.items()}


def snapshot_league(conn, client, league, series_ticker, max_spread, kickoff_offset_minutes=180):
    """Discover open match markets, store a quote snapshot, return usable events.

    Every event is logged as 'snapshot' or 'skip' with a reason.
    """
    now = utcnow()
    usable = []
    for event_ticker, mkts in sorted(group_events(client.open_markets(series_ticker)).items()):
        try:
            ev = build_event(event_ticker, mkts)
        except Skip as s:
            log_market(conn, event_ticker, "skip", str(s))
            continue
        quotes = {}
        ev["league"] = league
        ev["kickoff_utc"] = kickoff_utc(mkts[0], kickoff_offset_minutes)
        for outcome, mk in ev["outcomes"].items():
            bid, ask = _f(mk, "yes_bid_dollars"), _f(mk, "yes_ask_dollars")
            quotes[outcome] = (bid, ask)
            ev.setdefault("asks", {})[outcome] = (ask, _f(mk, "yes_ask_size_fp"))
            conn.execute(
                "INSERT OR REPLACE INTO kalshi_markets VALUES (?,?,?,?,?,?,?,?,?,?)",
                (mk["ticker"], event_ticker, league, ev["home"], ev["away"], outcome,
                 ev["kickoff_utc"], mk.get("close_time"), mk.get("expected_expiration_time"), now),
            )
            conn.execute(
                "INSERT INTO kalshi_snapshots (ticker, event_ticker, snapshot_at, yes_bid, yes_ask,"
                " yes_bid_size, yes_ask_size, last_price) VALUES (?,?,?,?,?,?,?,?)",
                (mk["ticker"], event_ticker, now, bid, ask, _f(mk, "yes_bid_size_fp"),
                 _f(mk, "yes_ask_size_fp"), _f(mk, "last_price_dollars")),
            )
        try:
            ev["implied"] = implied_probs(quotes, max_spread)
        except Skip as s:
            log_market(conn, event_ticker, "skip", str(s))
            continue
        ev["snapshot_at"] = now
        log_market(conn, event_ticker, "snapshot")
        usable.append(ev)
    conn.commit()
    return usable
