# Stock Price Widget for Windows

A compact floating desktop widget for checking selected stocks or futures contracts. On first run it shows only the first instrument in `symbols.json`; add other rows through the right-click chooser. Live instruments stream quotes over the Orvix WebSocket; demo entries use placeholder data.

## Preview

![Market widget with multiple quote rows](screenshots/widget-preview.svg)

Right-click the widget to select which mapped symbols appear:

![Right-click symbol chooser](screenshots/symbol-chooser.svg)

## Run

Install Python 3 for Windows with **tcl/tk support** enabled, then double-click `launch.bat`. The launcher installs the WebSocket dependency from `requirements.txt` on first run. To install it manually, run `python -m pip install -r requirements.txt`, then `python main.py`.

## Build an EXE

Double-click `build.bat`. It creates `dist/MarketWidget.exe` and copies `symbols.json` beside it so you can edit the instrument mapping and WebSocket URLs without rebuilding. The build needs internet access the first time to download PyInstaller and the WebSocket package.

## Use

- The widget shows one row for each selected entry in `symbols.json`. Right-click and choose **Choose symbols** to show or hide rows; its height adjusts to fit. Selections are saved between launches. Use the other menu options to refresh, pin, or remove the widget. Each live entry opens its own WebSocket feed.
- The local clock is centered above the quote rows. Each row shows its symbol, price, and daily price/percentage change. The window has no title bar, header controls, or graph.
- Drag the widget to reposition it; drag the `///` grip in the lower-right corner to resize it.
- The widget saves its last size and screen position in `widget_state.json` and restores them on launch.
- `AAPL`, `MSFT`, `NVDA`, `GOOGL`, `AMZN`, and `TSLA` are USD examples. `RELIANCE.NS` and `TCS.NS` show INR examples.

`symbols.json` is the instrument mapping file. Each entry has a display name and symbol; live entries include `Exchange`, `securityID`, and a WebSocket `url`, which you can edit per instrument. Add a mapping there to show it in the chooser. Symbols without a live exchange/security ID use the placeholder prices in `DummyQuoteProvider`. Live quotes are requested with a `Broadcast` message. Their displayed price is the midpoint of the best bid (`B[0].P`) and best ask (`A[0].P`); daily change uses the response's previous close (`C`).
