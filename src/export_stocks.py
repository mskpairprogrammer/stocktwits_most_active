"""Extract active stocks and save to file."""

import sys
import os
import logging
import subprocess
from typing import Dict, List, Optional
from market_data import MarketDataFetcher, MarketDataError

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)


def write_symbols(output_file: str, stocks: List[Dict]) -> List[str]:
    """Write one symbol per line, replacing the file only once the write is complete.

    Raises:
        ValueError: if there are no usable symbols to write
    """
    symbols = [s['symbol'] for s in stocks if s.get('symbol')]
    if not symbols:
        raise ValueError("No symbols to export")

    tmp_file = output_file + '.tmp'
    with open(tmp_file, 'w', encoding='utf-8') as f:
        f.write('\n'.join(symbols))
    os.replace(tmp_file, output_file)
    return symbols


def extract_and_save_stocks(output_file: str, active_stocks: Optional[List[Dict]] = None,
                            trigger_automation: bool = True) -> bool:
    """Save the most active symbols to a file and trigger DesktopAuto.exe.

    Nothing is written and DesktopAuto.exe is not started when the market
    data can't be fetched, so an old or made-up list is never analysed.

    Args:
        output_file: Path to save the stock symbols
        active_stocks: Most active stocks already fetched; fetched here if None
        trigger_automation: Start DesktopAuto.exe after a successful export

    Returns:
        True if successful, False otherwise
    """
    fetcher = None
    try:
        if active_stocks is None:
            fetcher = MarketDataFetcher()
            active_stocks = fetcher.get_most_active_stocks(limit=10)

        symbols = write_symbols(output_file, active_stocks)

        logger.info(f"Successfully saved active stocks to {output_file}")
        print(f"✓ Active stocks extracted and saved to: {output_file}")
        print(f"✓ Symbols: {', '.join(symbols)}")

        if not trigger_automation:
            return True

        # Trigger DesktopAuto.exe
        desktop_auto_path = r"C:\Users\senth\OneDrive\Documents\desktop_auto\dist\DesktopAuto.exe"
        desktop_auto_dir = r"C:\Users\senth\OneDrive\Documents\desktop_auto\dist"
        if os.path.exists(desktop_auto_path):
            try:
                logger.info(f"Triggering {desktop_auto_path}...")
                # Launch with proper working directory so it can find config files
                subprocess.Popen(
                    [desktop_auto_path],
                    cwd=desktop_auto_dir,
                    creationflags=subprocess.CREATE_NEW_CONSOLE
                )
                print("✓ DesktopAuto.exe triggered")
            except Exception as e:
                logger.error(f"Failed to trigger DesktopAuto.exe: {e}")
                print(f"✗ Failed to trigger automation: {e}")
        else:
            logger.warning(f"DesktopAuto.exe not found at {desktop_auto_path}")
            print(f"✗ DesktopAuto.exe not found at {desktop_auto_path}")

        return True

    except MarketDataError as e:
        logger.error(f"Market data fetch failed, nothing exported: {e}")
        print(f"✗ Could not fetch real market data. Nothing exported, DesktopAuto.exe not started.\n  {e}")
        return False
    except Exception as e:
        logger.error(f"Error extracting stocks: {e}", exc_info=True)
        print(f"✗ Error: {e}")
        return False
    finally:
        if fetcher is not None:
            fetcher.close()


if __name__ == "__main__":
    output_path = r"C:\Users\senth\OneDrive\Documents\data\screenshots\stock_symbols.txt"
    success = extract_and_save_stocks(output_path)
    sys.exit(0 if success else 1)
