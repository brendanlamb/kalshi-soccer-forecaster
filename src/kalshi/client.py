"""Read-only Kalshi market data. Public endpoints only: no key, no order code (Phase 1)."""
import time

import requests


class KalshiClient:
    def __init__(self, base_url, session=None):
        self.base_url = base_url.rstrip("/")
        self.session = session or requests.Session()

    def _get(self, path, params):
        """GET with backoff on 429. Kalshi sends no Retry-After; X-RateLimit-Reset says when it refills."""
        for attempt in range(8):
            resp = self.session.get(self.base_url + path, params=params, timeout=30)
            if resp.status_code != 429:
                resp.raise_for_status()
                return resp.json()
            try:
                wait = float(resp.headers.get("X-RateLimit-Reset", 0))
            except ValueError:
                wait = 0
            time.sleep(max(wait, 2 ** attempt) + 0.5)
        resp.raise_for_status()

    def fee_multiplier(self, series_ticker):
        """The series' fee multiplier. Raises if the fee model is not the quadratic one we compute."""
        series = self._get(f"/series/{series_ticker}", None)["series"]
        if not str(series.get("fee_type", "")).startswith("quadratic"):
            raise ValueError(f"{series_ticker}: unsupported fee_type {series.get('fee_type')!r}")
        return float(series["fee_multiplier"])

    def open_markets(self, series_ticker):
        markets, cursor = [], None
        while True:
            params = {"series_ticker": series_ticker, "status": "open", "limit": 1000}
            if cursor:
                params["cursor"] = cursor
            page = self._get("/markets", params)
            markets.extend(page.get("markets") or [])
            cursor = page.get("cursor")
            if not cursor:
                return markets

    def _paged(self, path, params):
        markets, cursor = [], None
        while True:
            page = self._get(path, {**params, "limit": 1000, **({"cursor": cursor} if cursor else {})})
            markets.extend(page.get("markets") or [])
            cursor = page.get("cursor")
            if not cursor:
                return markets

    def settled_markets(self, series_ticker):
        """Settled markets from the live and archived tiers, each tagged with where it came from."""
        live = self._paged("/markets", {"series_ticker": series_ticker, "status": "settled"})
        archived = self._paged("/historical/markets", {"series_ticker": series_ticker})
        out = {m["ticker"]: {**m, "_archived": True} for m in archived}
        out.update({m["ticker"]: {**m, "_archived": False} for m in live})
        return list(out.values())

    def candlesticks(self, series_ticker, ticker, start_ts, end_ts, archived, period=60):
        path = (f"/historical/markets/{ticker}/candlesticks" if archived
                else f"/series/{series_ticker}/markets/{ticker}/candlesticks")
        return self._get(path, {"start_ts": start_ts, "end_ts": end_ts, "period_interval": period}).get(
            "candlesticks") or []
