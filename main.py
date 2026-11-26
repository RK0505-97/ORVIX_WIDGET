"""Compact floating Windows market widget with JSON-configured instruments."""

from __future__ import annotations

import asyncio
import json
import queue
import random
import re
import sys
import threading
import tkinter as tk
from datetime import datetime
from pathlib import Path

BACKGROUND = "#10151d"
PANEL = "#171e29"
MUTED = "#8995a6"
TEXT = "#f4f7fb"
GREEN = "#36d399"
RED = "#fb7185"
BLUE = "#83aaff"
QUOTE_REFRESH_MS = 1_000
GOLDM = "GOLDM_05122026"
GOLDM_WS_URL = "wss://wss.orvixtech.com:15208"
APP_DIR = Path(sys.executable).resolve().parent if getattr(sys, "frozen", False) else Path(__file__).resolve().parent
SYMBOLS_PATH = APP_DIR / "symbols.json"
with SYMBOLS_PATH.open("r", encoding="utf-8") as symbols_file:
    SYMBOLS = json.load(symbols_file)["symbols"]
SYMBOL_BY_ID = {item["symbol"]: item for item in SYMBOLS}


def is_live_instrument(instrument: dict) -> bool:
    return bool(instrument.get("Exchange") and instrument.get("securityID"))


class DummyQuoteProvider:
    QUOTES = {
        "AAPL": (231.41, 2.18, 0.95, "Apple Inc."),
        "MSFT": (415.32, -3.76, -0.90, "Microsoft Corporation"),
        "NVDA": (143.85, 4.62, 3.32, "NVIDIA Corporation"),
        "GOOGL": (172.64, 1.27, 0.74, "Alphabet Inc."),
        "AMZN": (214.18, -1.09, -0.51, "Amazon.com, Inc."),
        "TSLA": (338.11, 5.83, 1.75, "Tesla, Inc."),
        "RELIANCE.NS": (1286.40, 12.65, 0.99, "Reliance Industries"),
        "TCS.NS": (3184.20, -18.30, -0.57, "Tata Consultancy Services"),
    }

    def get_quote(self, symbol: str, instrument: dict) -> dict:
        price, change, percent, _name = self.QUOTES[symbol]
        currency = instrument.get("currency")
        if currency not in ("$", "\u20b9"):
            currency = "\u20b9" if symbol.endswith(".NS") else "$"
        return {
            "symbol": symbol,
            "name": instrument["name"],
            "price": price + random.uniform(-0.13, 0.13),
            "change": change,
            "percent": percent,
            "currency": currency,
        }

    def parse_broadcast(self, data: dict, instrument: dict) -> dict:
        best_bid = float(data["B"][0]["P"])
        best_ask = float(data["A"][0]["P"])
        price = (best_bid + best_ask) / 2.0
        previous_close = float(data.get("C", price))
        change = price - previous_close
        percent = (change / previous_close * 100) if previous_close else 0.0
        currency = instrument.get("currency")
        if currency not in ("$", "\u20b9"):
            currency = "\u20b9" if instrument.get("Exchange") in {"MCX", "NSECM", "NSEFO"} else "$"
        return {
            "symbol": instrument["symbol"],
            "name": instrument["name"],
            "price": price,
            "change": change,
            "percent": percent,
            "currency": currency,
        }


class StockWidget:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.provider = DummyQuoteProvider()
        self.pinned = tk.BooleanVar(value=True)
        self.drag_origin = (0, 0)
        self.resize_start = None
        self.time_job = None
        self.live_results = queue.Queue()
        self.feed_stops = {}
        self.feed_threads = {}
        self.latest_quotes = {}
        self.rows = {}
        self.state_path = APP_DIR / "widget_state.json"
        saved_state = self.load_state()
        saved_symbols = saved_state.get("symbols")
        has_saved_selection = isinstance(saved_symbols, list)
        if has_saved_selection:
            self.selected_symbols = set(saved_symbols) & set(SYMBOL_BY_ID)
            if saved_symbols and not self.selected_symbols:
                first_symbol = GOLDM if GOLDM in SYMBOL_BY_ID else next(iter(SYMBOL_BY_ID), None)
                self.selected_symbols = {first_symbol} if first_symbol else set()
        else:
            first_symbol = GOLDM if GOLDM in SYMBOL_BY_ID else next(iter(SYMBOL_BY_ID), None)
            self.selected_symbols = {first_symbol} if first_symbol else set()
        stale_selection = has_saved_selection and len(self.selected_symbols) < len(set(saved_symbols))

        self.root.title("Market widget")
        geometry = saved_state.get("geometry", "")
        if not isinstance(geometry, str) or not re.fullmatch(r"\d+x\d+[+-]\d+[+-]\d+", geometry):
            geometry = f"360x{54 + 23 * max(1, len(self.selected_symbols))}+100+100"
        elif not has_saved_selection or stale_selection:
            match = re.fullmatch(r"(\d+)x\d+([+-]\d+[+-]\d+)", geometry)
            if match:
                geometry = f"{match.group(1)}x{54 + 23 * max(1, len(self.selected_symbols))}{match.group(2)}"
        self.root.geometry(geometry)
        self.root.minsize(285, 68)
        self.root.resizable(True, True)
        self.root.overrideredirect(True)
        self.root.configure(bg=BACKGROUND)
        self.root.attributes("-topmost", True)

        self.build()
        self.update_time()
        self.rebuild_rows()
        self.refresh_quotes()

        self.context_menu = tk.Menu(
            self.root, tearoff=False, bg=PANEL, fg=TEXT,
            activebackground="#283548", activeforeground=TEXT,
            selectcolor="#879bb5", disabledforeground=MUTED,
            bd=0, font=("Segoe UI", 10),
        )
        self.context_menu.add_command(label="Choose symbols", command=self.show_symbols_menu)
        self.context_menu.add_command(label="Refresh quotes", command=self.refresh_quotes)
        self.context_menu.add_checkbutton(
            label="Keep on top", variable=self.pinned, command=self.apply_pin
        )
        self.context_menu.add_separator()
        self.context_menu.add_command(label="Remove widget", command=self.root.destroy)
        self.root.bind_all("<Button-3>", self.show_context_menu)
        self.root.after(QUOTE_REFRESH_MS, self.auto_refresh)
        self.root.after(100, self.process_live_results)
        self.root.bind("<Destroy>", self.on_destroy, add="+")

    def build(self):
        self.outer = tk.Frame(self.root, bg=BACKGROUND, padx=10, pady=5)
        self.outer.pack(fill="both", expand=True)
        self.time_label = tk.Label(
            self.outer, text="", bg=BACKGROUND, fg=MUTED,
            font=("Segoe UI", 12, "bold"),
        )
        self.time_label.pack(anchor="n")
        self.rows_frame = tk.Frame(self.outer, bg=BACKGROUND)
        self.rows_frame.pack(fill="x")
        self.empty_label = tk.Label(
            self.rows_frame, text="Right-click to choose symbols",
            bg=BACKGROUND, fg=MUTED, font=("Segoe UI", 9),
        )
        self.resize_grip = tk.Label(
            self.outer, text="///", bg=BACKGROUND, fg=MUTED,
            cursor="size_nw_se", font=("Segoe UI", 8, "bold"),
        )
        self.resize_grip.place(relx=1.0, rely=1.0, anchor="se")
        self.resize_grip.bind("<ButtonPress-1>", self.start_resize)
        self.resize_grip.bind("<B1-Motion>", self.resize)
        self.resize_grip.bind("<ButtonRelease-1>", self.finish_drag)
        self.bind_drag(self.outer)

    def bind_drag(self, widget):
        widget.bind("<ButtonPress-1>", self.start_drag)
        widget.bind("<B1-Motion>", self.drag)
        widget.bind("<ButtonRelease-1>", self.finish_drag)
        for child in widget.winfo_children():
            if child is not self.resize_grip:
                self.bind_drag(child)

    def rebuild_rows(self, fit_height=False):
        for child in self.rows_frame.winfo_children():
            child.destroy()
        self.rows.clear()
        if not self.selected_symbols:
            self.empty_label.pack(anchor="w", pady=3)
        else:
            for symbol in (item["symbol"] for item in SYMBOLS if item["symbol"] in self.selected_symbols):
                instrument = SYMBOL_BY_ID[symbol]
                row = tk.Frame(self.rows_frame, bg=BACKGROUND)
                row.pack(fill="x", pady=1)
                name = tk.Label(
                    row, text=instrument["name"], bg=BACKGROUND, fg=BLUE,
                    anchor="w", font=("Segoe UI", 8, "bold"),
                )
                name.pack(side="left")
                price = tk.Label(
                    row, text="Connecting..." if is_live_instrument(instrument) else "",
                    bg=BACKGROUND, fg=TEXT, font=("Segoe UI", 9, "bold"),
                )
                price.pack(side="left", padx=(8, 0))
                change = tk.Label(row, text="", bg=BACKGROUND, font=("Segoe UI", 8, "bold"))
                change.pack(side="left", padx=(7, 0))
                self.rows[symbol] = {"frame": row, "name": name, "price": price, "change": change}
                self.bind_drag(row)
                quote = self.latest_quotes.get(symbol)
                if quote:
                    self.show_quote(symbol, quote)
        self.root.update_idletasks()
        required_height = 45 + 22 * max(1, len(self.selected_symbols))
        self.root.minsize(285, required_height)
        if fit_height or self.root.winfo_height() < required_height:
            x, y = self.root.winfo_x(), self.root.winfo_y()
            virtual_x = self.root.winfo_vrootx()
            virtual_y = self.root.winfo_vrooty()
            virtual_right = virtual_x + self.root.winfo_vrootwidth()
            virtual_bottom = virtual_y + self.root.winfo_vrootheight()
            width = max(285, self.root.winfo_width())
            x = min(max(x, virtual_x), max(virtual_x, virtual_right - width))
            y = min(max(y, virtual_y), max(virtual_y, virtual_bottom - required_height))
            self.root.geometry(
                f"{width}x{required_height}{x:+d}{y:+d}"
            )

    def refresh_quotes(self):
        for symbol in self.selected_symbols:
            instrument = SYMBOL_BY_ID[symbol]
            if is_live_instrument(instrument):
                self.start_feed(instrument)
            else:
                try:
                    self.show_quote(symbol, self.provider.get_quote(symbol, instrument))
                except KeyError:
                    self.show_error(symbol, "No demo quote configured")

    def show_quote(self, symbol: str, quote: dict):
        self.latest_quotes[symbol] = quote
        row = self.rows.get(symbol)
        if not row:
            return
        currency = quote["currency"]
        row["price"].configure(text=f'{currency}{quote["price"]:,.2f}', fg=TEXT)
        positive = quote["change"] >= 0
        sign = "+" if positive else "-"
        row["change"].configure(
            text=f'{sign}{currency}{abs(quote["change"]):,.2f} ({sign}{abs(quote["percent"]):.2f}%)',
            fg=GREEN if positive else RED,
        )

    def show_error(self, symbol: str, message: str):
        row = self.rows.get(symbol)
        if row:
            row["price"].configure(text=message, fg=RED)
            row["change"].configure(text="")

    def auto_refresh(self):
        self.refresh_quotes()
        self.root.after(QUOTE_REFRESH_MS, self.auto_refresh)

    def start_feed(self, instrument: dict):
        symbol = instrument["symbol"]
        thread = self.feed_threads.get(symbol)
        stop_event = self.feed_stops.get(symbol)
        if thread and thread.is_alive():
            return
        stop_event = threading.Event()
        self.feed_stops[symbol] = stop_event
        thread = threading.Thread(
            target=self._run_websocket, args=(dict(instrument), stop_event),
            daemon=True, name=f"market-feed-{symbol}",
        )
        self.feed_threads[symbol] = thread
        thread.start()

    def _run_websocket(self, instrument: dict, stop_event: threading.Event):
        try:
            asyncio.run(self._websocket_client(instrument, stop_event))
        except Exception as error:
            if not stop_event.is_set():
                self.live_results.put((instrument["symbol"], None, str(error)))

    async def _websocket_client(self, instrument: dict, stop_event: threading.Event):
        import websockets

        symbol = instrument["symbol"]
        exchange = instrument["Exchange"]
        security_id = str(instrument["securityID"])
        request = json.dumps({"Message": "Broadcast", "EXC": exchange, "SECID": security_id})
        while not stop_event.is_set():
            try:
                async with websockets.connect(
                    instrument.get("url", GOLDM_WS_URL),
                    open_timeout=10, ping_interval=20, ping_timeout=20,
                ) as websocket:
                    await asyncio.wait_for(websocket.recv(), timeout=10)
                    await websocket.send(request)
                    while not stop_event.is_set():
                        try:
                            raw_message = await asyncio.wait_for(websocket.recv(), timeout=1)
                        except asyncio.TimeoutError:
                            continue
                        data = json.loads(raw_message)
                        if (data.get("Message") == "Broadcast"
                                and data.get("EXC") == exchange
                                and str(data.get("SECID")) == security_id):
                            quote = self.provider.parse_broadcast(data, instrument)
                            self.live_results.put((symbol, quote, None))
            except Exception as error:
                if stop_event.is_set():
                    break
                self.live_results.put((symbol, None, str(error)))
                await asyncio.sleep(3)

    def process_live_results(self):
        try:
            while True:
                symbol, quote, error = self.live_results.get_nowait()
                if quote:
                    self.latest_quotes[symbol] = quote
                if symbol not in self.selected_symbols:
                    continue
                if error:
                    self.show_error(symbol, "Quote unavailable")
                else:
                    self.show_quote(symbol, quote)
        except queue.Empty:
            pass
        self.root.after(100, self.process_live_results)

    def update_time(self):
        self.time_label.configure(text=datetime.now().strftime("%I:%M:%S %p"))
        self.time_job = self.root.after(1000, self.update_time)

    def toggle_pin(self):
        self.pinned.set(not self.pinned.get())
        self.apply_pin()

    def apply_pin(self):
        self.root.attributes("-topmost", self.pinned.get())

    def start_drag(self, event):
        self.drag_origin = (event.x_root - self.root.winfo_x(), event.y_root - self.root.winfo_y())
        self.resize_start = None

    def drag(self, event):
        if self.resize_start:
            x0, y0, w0, h0 = self.resize_start
            width = max(self.root.winfo_width(), w0 + event.x_root - x0)
            height = max(self.root.winfo_height(), h0 + event.y_root - y0)
            self.root.geometry(f"{width}x{height}")
            return
        x = event.x_root - self.drag_origin[0]
        y = event.y_root - self.drag_origin[1]
        self.root.geometry(f"+{x}+{y}")

    def start_resize(self, event):
        self.resize_start = (
            event.x_root, event.y_root, self.root.winfo_width(), self.root.winfo_height()
        )

    def resize(self, event):
        if self.resize_start:
            x0, y0, w0, h0 = self.resize_start
            width = max(190, w0 + event.x_root - x0)
            height = max(self.root.minsize()[1], h0 + event.y_root - y0)
            self.root.geometry(f"{width}x{height}")

    def finish_drag(self, _event):
        self.resize_start = None
        self.save_state()

    def load_state(self):
        try:
            state = json.loads(self.state_path.read_text(encoding="utf-8"))
            return state if isinstance(state, dict) else {}
        except (OSError, ValueError):
            return {}

    def save_state(self):
        try:
            self.root.update_idletasks()
            self.state_path.write_text(
                json.dumps({
                    "geometry": self.root.geometry(),
                    "symbols": sorted(self.selected_symbols),
                }, indent=2),
                encoding="utf-8",
            )
        except (OSError, tk.TclError):
            pass

    def on_destroy(self, event):
        if event.widget is self.root:
            self.save_state()
            for stop_event in self.feed_stops.values():
                stop_event.set()

    def show_context_menu(self, event):
        try:
            self.context_menu.tk_popup(event.x_root, event.y_root)
        finally:
            self.context_menu.grab_release()

    def show_symbols_menu(self):
        menu = tk.Menu(
            self.root, tearoff=False, bg=PANEL, fg=TEXT,
            activebackground="#283548", activeforeground=TEXT,
            selectcolor="#879bb5", disabledforeground=MUTED,
            bd=0, font=("Segoe UI", 10),
        )
        variables = {}
        for instrument in SYMBOLS:
            symbol = instrument["symbol"]
            selected = tk.BooleanVar(value=symbol in self.selected_symbols)
            variables[symbol] = selected
            menu.add_checkbutton(
                label=instrument["name"], variable=selected,
                command=lambda vars_by_symbol=variables: self.apply_symbol_selection(vars_by_symbol),
            )
        try:
            menu.tk_popup(self.root.winfo_pointerx(), self.root.winfo_pointery())
        finally:
            menu.grab_release()

    def apply_symbol_selection(self, variables):
        self.selected_symbols = {symbol for symbol, selected in variables.items() if selected.get()}
        self.rebuild_rows(fit_height=True)
        self.refresh_quotes()
        self.save_state()


if __name__ == "__main__":
    app = tk.Tk()
    StockWidget(app)
    app.mainloop()
