"""Tests for the market data fetch and the export that depends on it.

No network: every HTTP call goes to a fake session.
"""

import os
import sys
from unittest import mock

import pytest
import requests

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'src'))

import export_stocks  # noqa: E402
import main as main_module  # noqa: E402
from market_data import (  # noqa: E402
    MarketDataError,
    MarketDataFetcher,
    format_change,
    format_volume,
)


def _quote(symbol, price=10.0, change=1.5, volume=12_345_678, name=None):
    return {
        'symbol': symbol,
        'shortName': name or f"{symbol} Inc",
        'regularMarketPrice': price,
        'regularMarketChangePercent': change,
        'regularMarketVolume': volume,
    }


def _payload(quotes):
    return {'finance': {'result': [{'quotes': quotes}], 'error': None}}


class FakeResponse:
    def __init__(self, status=200, json_data=None, text='', json_error=False):
        self.status_code = status
        self._json = json_data
        self.text = text
        self._json_error = json_error

    def json(self):
        if self._json_error:
            raise ValueError("not json")
        return self._json

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(f"{self.status_code} error")


class FakeSession:
    """Answers GET requests from a queue (or a callable) and records them."""

    def __init__(self, responses):
        self.headers = {}
        self.calls = []
        self._responses = list(responses) if isinstance(responses, list) else responses

    def get(self, url, params=None, timeout=None, **kwargs):
        self.calls.append((url, dict(params or {})))
        if callable(self._responses):
            return self._responses(url, params)
        item = self._responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return item

    def close(self):
        pass


MOST_ACTIVE = [
    _quote('NVDA', 181.2, -0.84, 210_400_000, 'NVIDIA Corporation'),
    _quote('TSLA', 455.1, 3.12, 98_700_000, 'Tesla, Inc.'),
    _quote('PLTR', 190.05, 1.0, 61_000_000),
]


# ---------------------------------------------------------------- formatting
def test_format_volume_and_change():
    assert format_volume(49_210_000) == '49.21M'
    assert format_volume(1_500_000_000) == '1.50B'
    assert format_volume(12_300) == '12.30K'
    assert format_volume(None) == 'N/A'
    assert format_change(0.5712) == '+0.57%'
    assert format_change(-2.01) == '-2.01%'
    assert format_change(None) == 'N/A'


# ------------------------------------------------------------------ success
def test_most_active_parses_real_quotes():
    session = FakeSession([FakeResponse(json_data=_payload(MOST_ACTIVE))])
    fetcher = MarketDataFetcher(session=session)

    stocks = fetcher.get_most_active_stocks(limit=2)

    assert [s['symbol'] for s in stocks] == ['NVDA', 'TSLA']
    assert stocks[0] == {
        'symbol': 'NVDA',
        'name': 'NVIDIA Corporation',
        'price': 181.2,
        'change': '-0.84%',
        'change_percent': -0.84,
        'volume': '210.40M',
        'volume_shares': 210_400_000,
    }
    url, params = session.calls[0]
    assert url == MarketDataFetcher.SCREENER_URL
    assert params['scrIds'] == 'most_actives'


def test_each_list_uses_its_own_screener_and_is_cached():
    def respond(url, params):
        return FakeResponse(json_data=_payload([_quote(params['scrIds'].upper()[:4])]))

    session = FakeSession(respond)
    fetcher = MarketDataFetcher(session=session)

    fetcher.get_most_active_stocks(limit=1)
    fetcher.get_most_active_stocks(limit=1)
    fetcher.get_gainers(limit=1)
    fetcher.get_losers(limit=1)

    assert [p['scrIds'] for _, p in session.calls] == ['most_actives', 'day_gainers', 'day_losers']


def test_handles_formatted_values_missing_fields_and_duplicates():
    quotes = [
        {'symbol': 'aapl', 'longName': 'Apple Inc.',
         'regularMarketPrice': {'raw': 250.5, 'fmt': '250.50'},
         'regularMarketChangePercent': {'raw': 1.234, 'fmt': '1.23%'},
         'regularMarketVolume': {'raw': 50_000_000, 'fmt': '50M'}},
        {'symbol': 'AAPL', 'regularMarketPrice': 1.0},   # duplicate
        {'symbol': ''},                                   # junk
        'not-a-dict',
        {'symbol': 'XYZ'},                                # no numbers
    ]
    session = FakeSession([FakeResponse(json_data=_payload(quotes))])
    stocks = MarketDataFetcher(session=session).get_most_active_stocks(limit=10)

    assert [s['symbol'] for s in stocks] == ['AAPL', 'XYZ']
    assert stocks[0]['price'] == 250.5
    assert stocks[0]['change'] == '+1.23%'
    assert stocks[0]['volume'] == '50.00M'
    assert stocks[1] == {
        'symbol': 'XYZ', 'name': 'XYZ', 'price': None, 'change': 'N/A',
        'change_percent': None, 'volume': 'N/A', 'volume_shares': None,
    }


def test_retries_once_with_crumb_after_401():
    session = FakeSession([
        FakeResponse(status=401),                                  # screener
        FakeResponse(status=404),                                  # cookie page
        FakeResponse(text='abcCrumb123'),                          # crumb
        FakeResponse(json_data=_payload(MOST_ACTIVE)),             # screener again
    ])
    stocks = MarketDataFetcher(session=session).get_most_active_stocks(limit=3)

    assert len(stocks) == 3
    assert session.calls[-1][1]['crumb'] == 'abcCrumb123'


# ------------------------------------------------------------------ failure
@pytest.mark.parametrize('response', [
    requests.ConnectionError('network down'),
    requests.Timeout('timed out'),
    FakeResponse(status=500),
    FakeResponse(status=200, json_error=True),
    FakeResponse(json_data={'finance': {'result': None,
                                        'error': {'description': 'Invalid screener'}}}),
    FakeResponse(json_data={'unexpected': True}),
    FakeResponse(json_data=_payload([])),
    FakeResponse(json_data=['not', 'a', 'dict']),
])
def test_fetch_failures_raise_instead_of_returning_data(response):
    fetcher = MarketDataFetcher(session=FakeSession([response]))
    with pytest.raises(MarketDataError):
        fetcher.get_most_active_stocks(limit=10)


def test_crumb_failure_raises():
    session = FakeSession([
        FakeResponse(status=401),
        FakeResponse(status=404),
        FakeResponse(text='<html>blocked</html>'),
    ])
    with pytest.raises(MarketDataError):
        MarketDataFetcher(session=session).get_most_active_stocks()


def test_still_unauthorized_after_crumb_raises():
    session = FakeSession([
        FakeResponse(status=401),
        FakeResponse(status=404),
        FakeResponse(text='crumb'),
        FakeResponse(status=401),
    ])
    with pytest.raises(MarketDataError):
        MarketDataFetcher(session=session).get_most_active_stocks()


def test_no_hard_coded_list_left():
    """The old fake list (SMX, DJT, ALT...) must never come back on failure."""
    fetcher = MarketDataFetcher(session=FakeSession([requests.ConnectionError('down')]))
    with pytest.raises(MarketDataError):
        fetcher.get_most_active_stocks()
    assert not hasattr(fetcher, '_fetch_from_yahoo_finance')


# ------------------------------------------------------------------- export
def test_export_writes_fetched_symbols(tmp_path):
    out = tmp_path / 'stock_symbols.txt'
    stocks = [{'symbol': 'NVDA'}, {'symbol': 'TSLA'}]

    ok = export_stocks.extract_and_save_stocks(str(out), active_stocks=stocks,
                                               trigger_automation=False)

    assert ok is True
    assert out.read_text(encoding='utf-8') == 'NVDA\nTSLA'
    assert not (tmp_path / 'stock_symbols.txt.tmp').exists()


def test_export_does_nothing_when_fetch_fails(tmp_path):
    out = tmp_path / 'stock_symbols.txt'
    out.write_text('OLD', encoding='utf-8')

    failing = mock.Mock()
    failing.get_most_active_stocks.side_effect = MarketDataError('down')
    with mock.patch.object(export_stocks, 'MarketDataFetcher', return_value=failing), \
            mock.patch.object(export_stocks.subprocess, 'Popen') as popen:
        ok = export_stocks.extract_and_save_stocks(str(out))

    assert ok is False
    assert out.read_text(encoding='utf-8') == 'OLD'   # untouched, not overwritten
    popen.assert_not_called()                         # DesktopAuto.exe not started


def test_export_refuses_empty_list(tmp_path):
    out = tmp_path / 'stock_symbols.txt'
    ok = export_stocks.extract_and_save_stocks(str(out), active_stocks=[],
                                               trigger_automation=False)
    assert ok is False
    assert not out.exists()


# --------------------------------------------------------------------- main
def _patched_fetcher(most_active=None, most_active_error=None, gainers_error=None):
    fetcher = mock.Mock()
    if most_active_error:
        fetcher.get_most_active_stocks.side_effect = most_active_error
    else:
        fetcher.get_most_active_stocks.return_value = most_active
    if gainers_error:
        fetcher.get_gainers.side_effect = gainers_error
    else:
        fetcher.get_gainers.return_value = [{'symbol': 'UP', 'change': '+9.00%'}]
    fetcher.get_losers.return_value = [{'symbol': 'DN', 'change': '-9.00%'}]
    return fetcher


def test_main_fails_loudly_and_exports_nothing(tmp_path, capsys):
    out = tmp_path / 'stock_symbols.txt'
    fetcher = _patched_fetcher(most_active_error=MarketDataError('Yahoo down'))
    with mock.patch.object(main_module, 'MarketDataFetcher', return_value=fetcher), \
            mock.patch.object(main_module, 'extract_and_save_stocks') as export:
        ok = main_module.main(str(out))

    assert ok is False
    export.assert_not_called()
    assert not out.exists()
    printed = capsys.readouterr().out
    assert 'Could not fetch the most active stocks' in printed
    assert 'Yahoo down' in printed


def test_main_exports_the_list_it_fetched(tmp_path):
    out = tmp_path / 'stock_symbols.txt'
    stocks = [
        {'symbol': 'NVDA', 'name': 'NVIDIA', 'price': 181.2, 'change': '-0.84%', 'volume': '210.40M'},
        {'symbol': 'XYZ', 'name': 'No price', 'price': None, 'change': 'N/A', 'volume': 'N/A'},
    ]
    fetcher = _patched_fetcher(most_active=stocks, gainers_error=MarketDataError('no gainers'))
    with mock.patch.object(main_module, 'MarketDataFetcher', return_value=fetcher), \
            mock.patch.object(export_stocks.subprocess, 'Popen'), \
            mock.patch.object(export_stocks.os.path, 'exists', return_value=False):
        ok = main_module.main(str(out))

    assert ok is True
    assert out.read_text(encoding='utf-8') == 'NVDA\nXYZ'
    # The list is fetched once and reused for the export.
    assert fetcher.get_most_active_stocks.call_count == 1
