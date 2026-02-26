import sys
import os

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from typing import Optional, Dict, Any, List
import asyncio
import threading
import time

from aster_client import AsterClient
from trading_logic import TradingLogic
from config import WAIT_TIME_AFTER_LOSS, CHECK_INTERVAL, TAKE_PROFIT_PERCENT, STOP_LOSS_PERCENT

app = FastAPI(title="Asterbot API")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

api_key = ""
secret_key = ""
position_amount_usdt = 0.0  # Store as USDT
position_amount = 0.0  # Actual BTC quantity (calculated from USDT)
is_running = False
trading_thread = None
stop_event = threading.Event()

client: Optional[AsterClient] = None
trading: Optional[TradingLogic] = None


class ConfigInput(BaseModel):
    apiKey: str
    secretKey: str
    positionAmount: float


class OrderRequest(BaseModel):
    side: str
    quantity: float


class ConfigResponse(BaseModel):
    status: str
    apiKey: str
    positionAmount: float


@app.post("/config")
async def set_config(config: ConfigInput):
    global api_key, secret_key, position_amount_usdt, position_amount, client, trading

    api_key = config.apiKey
    secret_key = config.secretKey
    position_amount_usdt = config.positionAmount

    client = AsterClient(api_key=api_key, secret_key=secret_key)
    trading = TradingLogic(client)

    # Calculate BTC amount from USDT
    current_price = client.get_ticker_price()
    position_amount = position_amount_usdt / current_price

    return {
        "status": "configured",
        "apiKey": api_key[:8] + "***" if api_key else "",
        "positionAmount": position_amount_usdt,
        "btcEquivalent": round(position_amount, 6),
    }


@app.get("/config")
async def get_config():
    return {
        "apiKey": api_key[:8] + "***" if api_key else "",
        "positionAmount": position_amount_usdt,
        "isRunning": is_running,
    }


@app.get("/ping")
async def ping():
    if not client:
        raise HTTPException(status_code=400, detail="Bot not configured")
    try:
        client.ping()
        return {"status": "ok", "message": "Connected to Aster DEX"}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/price")
async def get_price():
    if not client:
        raise HTTPException(status_code=400, detail="Bot not configured")
    try:
        price = client.get_ticker_price()
        klines = client.get_klines(interval="1m", limit=100)
        momentum = trading.calculate_momentum(klines)

        return {
            "price": price,
            "momentum": {
                "current_acceleration": momentum[0],
                "avg_acceleration": momentum[1],
                "normalized_acceleration": momentum[2],
            },
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/signal")
async def get_signal():
    if not trading:
        raise HTTPException(status_code=400, detail="Bot not configured")
    try:
        signal = trading.get_momentum_signal()
        return signal
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/order")
async def place_order(order: OrderRequest):
    if not trading:
        raise HTTPException(status_code=400, detail="Bot not configured")
    try:
        result = trading.open_position(side=order.side, quantity=order.quantity)
        return {"status": "success", "order": result}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/close")
async def close_position():
    if not trading:
        raise HTTPException(status_code=400, detail="Bot not configured")
    try:
        result = trading.close_position(reason="manual")
        return {"status": "success", "closed": result}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/position")
async def get_position():
    if not trading:
        raise HTTPException(status_code=400, detail="Bot not configured")
    try:
        status = trading.check_position_status()
        return status
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/balance")
async def get_balance():
    if not client:
        raise HTTPException(status_code=400, detail="Bot not configured")
    try:
        balance = client.get_balance()
        return {"balance": balance}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/portfolio")
async def get_portfolio():
    if not client:
        raise HTTPException(status_code=400, detail="Bot not configured")
    try:
        balance = client.get_balance()
        current_price = client.get_ticker_price()

        # Calculate total USDT value (sum of all asset values in USDT)
        total_usdt_value = 0.0
        for asset in balance:
            # Each asset has balance and usdValue (or we calculate from balance * price)
            usd_value = float(asset.get("usdValue", 0))
            total_usdt_value += usd_value

        return {
            "totalValue": total_usdt_value,
            "btcPrice": current_price,
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


def trading_loop():
    global is_running, stop_event
    wait_after_loss = False

    while not stop_event.is_set():
        if not trading or not is_running:
            time.sleep(1)
            continue

        # If waiting after a loss, skip trading
        if wait_after_loss:
            print(f"Waiting after loss for {WAIT_TIME_AFTER_LOSS} seconds...")
            for _ in range(WAIT_TIME_AFTER_LOSS):
                if stop_event.is_set():
                    break
                time.sleep(1)
            wait_after_loss = False

        try:
            status = trading.check_position_status()

            if status.get("has_position"):
                # Monitor position for TP/SL
                pnl_percent = status.get("pnl_percent", 0)

                # Take profit at +10%, Stop loss at -5%
                if pnl_percent >= TAKE_PROFIT_PERCENT:
                    print(f"Take profit triggered: {pnl_percent:.2f}%")
                    trading.close_position(reason="take_profit")
                elif pnl_percent <= -STOP_LOSS_PERCENT:
                    print(f"Stop loss triggered: {pnl_percent:.2f}%")
                    trading.close_position(reason="stop_loss")
                    wait_after_loss = True
            else:
                # No position - check for signal to open
                # Recalculate BTC amount from USDT based on current price
                current_price = client.get_ticker_price()
                btc_quantity = position_amount_usdt / current_price

                signal = trading.get_momentum_signal()

                if btc_quantity > 0:
                    trading.open_position(
                        side=signal["signal"], quantity=btc_quantity
                    )
                    print(
                        f"Opened {signal['signal']} position at {signal.get('current_price')}"
                    )

            time.sleep(CHECK_INTERVAL)

        except Exception as e:
            print(f"Error in trading loop: {e}")
            time.sleep(CHECK_INTERVAL)


@app.post("/start")
async def start_bot():
    global is_running, trading_thread, stop_event

    if not trading:
        raise HTTPException(status_code=400, detail="Bot not configured")

    if is_running:
        return {"status": "already_running"}

    is_running = True
    stop_event.clear()

    trading_thread = threading.Thread(target=trading_loop, daemon=True)
    trading_thread.start()

    return {"status": "started"}


@app.post("/stop")
async def stop_bot():
    global is_running, stop_event

    is_running = False
    stop_event.set()

    return {"status": "stopped"}


@app.get("/status")
async def get_status():
    has_pos = False
    if trading and trading.current_position is not None:
        has_pos = True
    return {
        "isRunning": is_running,
        "hasPosition": has_pos,
        "positionAmount": position_amount_usdt,
    }


@app.get("/terminal.html")
async def serve_terminal():
    import pathlib
    frontend_path = pathlib.Path(__file__).parent.parent / "frontend" / "terminal.html"
    from fastapi.responses import FileResponse
    return FileResponse(frontend_path)


@app.get("/")
async def root():
    return {"message": "Asterbot API. Go to /terminal.html to open the terminal."}


if __name__ == "__main__":
    import uvicorn
    import webbrowser
    import threading
    import os

    def open_browser():
        webbrowser.open("http://localhost:8000/terminal.html")

    threading.Timer(1.5, open_browser).start()
    uvicorn.run(app, host="0.0.0.0", port=8000)
