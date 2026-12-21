"""Main entry point for the StockTwits analyzer - Fetch active stocks and trigger automation."""

import sys
import logging
from market_data import MarketDataFetcher, MarketDataError
from export_stocks import extract_and_save_stocks

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)


# Placeholder - no longer used
SAMPLE_POSTS = [
    "SMX Stock Surged Over 220% Today – Check out this molecular technology play!",
    "Nio Gets A Price Target Hike from Freedom Capital, analyst expects revenue at new record levels",
    "Goldman Sachs identifies 6 stocks that are favorites of mutual funds and hedge funds",
    "Trading SPY today, keeping eyes on DIA and QQQ for market direction",
    "NAIL stock looking strong this week, DX and BHE also moving",
    "BOB.X is trending hard right now, TMDX and CRDO gaining momentum",
    "ALGO.X and MOS are my top picks for tomorrow",
    "AAPL showing bullish signals, MSFT consolidating",
    "GOOGL breaking out, tech sector leading the market",
    "Tesla TSLA and Nvidia NVDA continue to dominate",
    "SPY breaks through resistance, bulls in control",
    "Market rotation: DIA outperforming, tech weakness with SPY and QQQ",
    "NAIL and DX experiencing volatility today",
    "Emerging plays: SMX, NIO, and TMDX worth watching",
    "$AAPL $MSFT $GOOGL these mega caps driving overall sentiment",
    "Bearish on QQQ this week, watching SPY support",
    "Gold miners CRDO and energy stocks like MOS on watch list",
    "DIA at all-time highs, sector rotation favorites among fund managers",
    "Small cap plays: ALGO.X and BHE show potential",
]


OUTPUT_PATH = r"C:\Users\senth\OneDrive\Documents\data\screenshots\stock_symbols.txt"


def _fetch_optional(fetch, label: str):
    """Gainers and losers are display-only, so a failure there is a warning."""
    try:
        return fetch(limit=5)
    except MarketDataError as e:
        logger.warning(f"Could not fetch {label}: {e}")
        print(f"! {label.capitalize()} unavailable: {e}")
        return []


def _fmt_price(price) -> str:
    return f"${price:.2f}" if isinstance(price, (int, float)) else "N/A"


# Step 1 & 2 - Market Data & Automation
def main(output_path: str = OUTPUT_PATH) -> bool:
    """Main application flow: Fetch market data and export symbols."""
    print("=" * 80)
    print("StockTwits Most Active Equities Analyzer")
    print("=" * 80)

    fetcher = MarketDataFetcher()

    try:
        # Step 1: Fetch Most Active Equities
        print("\n[Step 1] Fetching Most Active Equities...")
        print("-" * 80)

        try:
            active_stocks = fetcher.get_most_active_stocks(limit=10)
        except MarketDataError as e:
            logger.error(f"Most active fetch failed: {e}")
            print("✗ Could not fetch the most active stocks. Nothing exported, DesktopAuto.exe not started.")
            print(f"  Reason: {e}")
            return False

        gainers = _fetch_optional(fetcher.get_gainers, "top gainers")
        losers = _fetch_optional(fetcher.get_losers, "top losers")

        print(f"✓ Found {len(active_stocks)} most active equities")
        if gainers:
            print(f"✓ Top Gainer: {gainers[0]['symbol']} ({gainers[0]['change']})")
        if losers:
            print(f"✓ Top Loser: {losers[0]['symbol']} ({losers[0]['change']})")

        # Display the data
        print(f"\n[Most Active Equities - Top {len(active_stocks)}]")
        print("-" * 80)
        print(f"{'Rank':<6} {'Symbol':<8} {'Company':<25} {'Price':<12} {'% Change':<12} {'Volume':<15}")
        print("-" * 80)

        for idx, stock in enumerate(active_stocks, 1):
            symbol = stock.get('symbol', 'N/A')
            name = str(stock.get('name', 'N/A'))[:24]
            price = _fmt_price(stock.get('price'))
            change = stock.get('change', 'N/A')
            volume = stock.get('volume', 'N/A')
            print(f"{idx:<6} {symbol:<8} {name:<25} {price:<12} {change:<12} {volume:<15}")

        # Step 2: Export & Automation (reuses the list fetched above)
        print("\n[Step 2] Export Symbols & Trigger Automation...")
        print("-" * 80)

        success = extract_and_save_stocks(output_path, active_stocks=active_stocks)

        if success:
            print("\n✓ Workflow Complete!")
            print("  - Symbols exported to file")
            print("  - DesktopAuto.exe triggered for chart analysis")

        print("\n" + "=" * 80)
        return success

    except Exception as e:
        logger.error(f"Error: {e}", exc_info=True)
        print(f"✗ Error: {e}")
        return False
    finally:
        fetcher.close()


if __name__ == "__main__":
    success = main()
    sys.exit(0 if success else 1)
