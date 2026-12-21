"""Fetch real market data for the most active stocks.

Data comes from Yahoo Finance's public predefined screeners (``most_actives``,
``day_gainers`` and ``day_losers``). They need no API key or sign-in.

When a fetch fails, the methods raise :class:`MarketDataError` instead of
returning stale or made-up data, so callers can stop before exporting symbols.
"""

import logging
import math
from typing import Dict, List, Optional

import requests

logger = logging.getLogger(__name__)


class MarketDataError(RuntimeError):
    """Raised when real market data could not be fetched or parsed."""


def format_volume(volume: Optional[float]) -> str:
    """Format a share count the way the display code expects (e.g. ``49.21M``)."""
    if volume is None:
        return "N/A"
    if volume >= 1_000_000_000:
        return f"{volume / 1_000_000_000:.2f}B"
    if volume >= 1_000_000:
        return f"{volume / 1_000_000:.2f}M"
    if volume >= 1_000:
        return f"{volume / 1_000:.2f}K"
    return f"{int(volume)}"


def format_change(change_percent: Optional[float]) -> str:
    """Format a percent change with its sign (e.g. ``+0.57%``)."""
    if change_percent is None:
        return "N/A"
    return f"{change_percent:+.2f}%"


def _raw(value):
    """Yahoo sometimes wraps numbers as ``{"raw": 1.2, "fmt": "1.20"}``."""
    if isinstance(value, dict):
        value = value.get("raw")
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)) and not (isinstance(value, float) and math.isnan(value)):
        return value
    return None


class MarketDataFetcher:
    """Fetches the most active stocks, top gainers and top losers."""

    SCREENER_URL = "https://query1.finance.yahoo.com/v1/finance/screener/predefined/saved"
    COOKIE_URL = "https://fc.yahoo.com"
    CRUMB_URL = "https://query1.finance.yahoo.com/v1/test/getcrumb"

    MOST_ACTIVE = "most_actives"
    GAINERS = "day_gainers"
    LOSERS = "day_losers"

    def __init__(self, timeout: int = 10, session: Optional[requests.Session] = None):
        """Initialize the market data fetcher.

        Args:
            timeout: Request timeout in seconds
            session: Optional requests session (used by tests)
        """
        self.timeout = timeout
        self.session = session or requests.Session()
        self.session.headers.update({
            'User-Agent': (
                'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 '
                '(KHTML, like Gecko) Chrome/124.0 Safari/537.36'
            ),
            'Accept': 'application/json',
        })
        self._crumb: Optional[str] = None
        self._cache: Dict[str, List[Dict]] = {}

    # ------------------------------------------------------------------ #
    # Public API
    # ------------------------------------------------------------------ #
    def get_most_active_stocks(self, limit: int = 10) -> List[Dict]:
        """Get the most actively traded stocks (by volume), most active first.

        Raises:
            MarketDataError: if the data could not be fetched
        """
        return self._screen(self.MOST_ACTIVE, limit)

    def get_gainers(self, limit: int = 10) -> List[Dict]:
        """Get the top gaining stocks today.

        Raises:
            MarketDataError: if the data could not be fetched
        """
        return self._screen(self.GAINERS, limit)

    def get_losers(self, limit: int = 10) -> List[Dict]:
        """Get the top losing stocks today.

        Raises:
            MarketDataError: if the data could not be fetched
        """
        return self._screen(self.LOSERS, limit)

    def close(self):
        """Close the session."""
        self.session.close()

    # ------------------------------------------------------------------ #
    # Internals
    # ------------------------------------------------------------------ #
    def _screen(self, screener_id: str, limit: int) -> List[Dict]:
        if limit <= 0:
            return []
        cached = self._cache.get(screener_id)
        if cached is not None and len(cached) >= limit:
            return cached[:limit]

        payload = self._request_screener(screener_id, max(limit, 25))
        stocks = self._parse_quotes(payload, screener_id)
        if not stocks:
            raise MarketDataError(
                f"Yahoo Finance screener '{screener_id}' returned no stocks"
            )
        self._cache[screener_id] = stocks
        return stocks[:limit]

    def _request_screener(self, screener_id: str, count: int) -> Dict:
        params = {
            'scrIds': screener_id,
            'count': count,
            'start': 0,
            'formatted': 'false',
            'lang': 'en-US',
            'region': 'US',
        }
        try:
            response = self._get(params)
            if response.status_code in (401, 403):
                # Yahoo sometimes wants a cookie + crumb. Get them and retry once.
                logger.info("Yahoo Finance asked for a crumb; retrying with one")
                params['crumb'] = self._get_crumb()
                response = self._get(params)
            response.raise_for_status()
            payload = response.json()
        except MarketDataError:
            raise
        except requests.RequestException as e:
            raise MarketDataError(
                f"Could not fetch '{screener_id}' from Yahoo Finance: {e}"
            ) from e
        except ValueError as e:
            raise MarketDataError(
                f"Yahoo Finance returned a response for '{screener_id}' that is not JSON"
            ) from e

        if not isinstance(payload, dict):
            raise MarketDataError(
                f"Unexpected response for '{screener_id}' from Yahoo Finance"
            )
        error = (payload.get('finance') or {}).get('error')
        if error:
            description = error.get('description') if isinstance(error, dict) else error
            raise MarketDataError(
                f"Yahoo Finance returned an error for '{screener_id}': {description}"
            )
        return payload

    def _get(self, params: Dict) -> requests.Response:
        return self.session.get(self.SCREENER_URL, params=params, timeout=self.timeout)

    def _get_crumb(self) -> str:
        if self._crumb:
            return self._crumb
        try:
            # This call mainly sets Yahoo's cookie; its status code doesn't matter.
            self.session.get(self.COOKIE_URL, timeout=self.timeout, allow_redirects=True)
            response = self.session.get(self.CRUMB_URL, timeout=self.timeout)
            response.raise_for_status()
        except requests.RequestException as e:
            raise MarketDataError(f"Could not get a Yahoo Finance crumb: {e}") from e
        crumb = response.text.strip()
        if not crumb or '<' in crumb or ' ' in crumb:
            raise MarketDataError("Yahoo Finance did not return a usable crumb")
        self._crumb = crumb
        return crumb

    @staticmethod
    def _parse_quotes(payload: Dict, screener_id: str) -> List[Dict]:
        try:
            results = payload['finance']['result']
            quotes = results[0]['quotes'] if results else []
        except (KeyError, IndexError, TypeError) as e:
            raise MarketDataError(
                f"Unexpected response shape for '{screener_id}' from Yahoo Finance"
            ) from e

        stocks: List[Dict] = []
        seen = set()
        for quote in quotes or []:
            if not isinstance(quote, dict):
                continue
            symbol = quote.get('symbol')
            if not isinstance(symbol, str) or not symbol.strip():
                continue
            symbol = symbol.strip().upper()
            if symbol in seen:
                continue
            seen.add(symbol)

            price = _raw(quote.get('regularMarketPrice'))
            change_pct = _raw(quote.get('regularMarketChangePercent'))
            volume = _raw(quote.get('regularMarketVolume'))
            name = quote.get('shortName') or quote.get('longName') or quote.get('displayName') or symbol

            stocks.append({
                'symbol': symbol,
                'name': str(name),
                'price': float(price) if price is not None else None,
                'change': format_change(change_pct),
                'change_percent': float(change_pct) if change_pct is not None else None,
                'volume': format_volume(volume),
                'volume_shares': int(volume) if volume is not None else None,
            })
        return stocks
