"""Read-only Kalshi market data. Public endpoints only: no key, no order code (Phase 1)."""
import time

import requests


class KalshiClient:
    def __init__(self, base_url, session=None):
        self.base_url = base_url.rstrip("/")
        self.session = session or requests.Session()

    def _get(self, path, params):
        for attempt in range(4):
            resp = self.session.get(self.base_url + path, params=params, timeout=30)
            if resp.status_code != 429:
                resp.raise_for_status()
                return resp.json()
            time.sleep(2 ** attempt)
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
