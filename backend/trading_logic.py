from typing import List, Dict, Tuple, Optional
from aster_client import AsterClient
from config import MOMENTUM_THRESHOLD, TAKE_PROFIT_PERCENT, STOP_LOSS_PERCENT
import time


class TradingLogic:
    def __init__(self, client: AsterClient):
        self.client = client
        self.current_position: Optional[Dict] = None
        self.entry_price: Optional[float] = None
        self.position_side: Optional[str] = None

    def calculate_momentum(self, klines: List[List]) -> Tuple[float, float, float]:
        if len(klines) < 3:
            return 0.0, 0.0, 0.0

        prices = [float(kline[4]) for kline in klines]

        first_derivative = []
        for i in range(1, len(prices)):
            first_derivative.append(prices[i] - prices[i - 1])

        second_derivative = []
        for i in range(1, len(first_derivative)):
            second_derivative.append(first_derivative[i] - first_derivative[i - 1])

        if not second_derivative:
            return 0.0, 0.0, 0.0

        current_acceleration = second_derivative[-1]
        avg_acceleration = sum(second_derivative) / len(second_derivative)
        normalized_acceleration = current_acceleration / prices[-1] * 100

        return current_acceleration, avg_acceleration, normalized_acceleration

    def get_momentum_signal(self) -> str:
        klines = self.client.get_klines(interval="1m", limit=100)
        current_acc, avg_acc, norm_acc = self.calculate_momentum(klines)

        current_price = float(klines[-1][4])

        return {
            "signal": "LONG" if norm_acc >= MOMENTUM_THRESHOLD else "SHORT",
            "current_acceleration": current_acc,
            "avg_acceleration": avg_acc,
            "normalized_acceleration": norm_acc,
            "current_price": current_price,
            "threshold": MOMENTUM_THRESHOLD,
        }

    def calculate_take_profit_price(self, entry_price: float, side: str) -> float:
        if side == "LONG":
            return entry_price * (1 + TAKE_PROFIT_PERCENT / 100)
        else:
            return entry_price * (1 - TAKE_PROFIT_PERCENT / 100)

    def calculate_stop_loss_price(self, entry_price: float, side: str) -> float:
        if side == "LONG":
            return entry_price * (1 - STOP_LOSS_PERCENT / 100)
        else:
            return entry_price * (1 + STOP_LOSS_PERCENT / 100)

    def open_position(self, side: str, quantity: float) -> Dict:
        current_price = self.client.get_ticker_price()

        entry_side = "BUY" if side == "LONG" else "SELL"

        main_order = self.client.place_order(
            side=entry_side, order_type="LIMIT", quantity=quantity, price=current_price
        )

        self.entry_price = current_price
        self.position_side = side

        take_profit_price = self.calculate_take_profit_price(current_price, side)
        stop_loss_price = self.calculate_stop_loss_price(current_price, side)

        if side == "LONG":
            tp_side = "SELL"
            sl_side = "SELL"
        else:
            tp_side = "BUY"
            sl_side = "BUY"

        try:
            self.client.place_order(
                side=tp_side,
                order_type="TAKE_PROFIT",
                quantity=quantity,
                stop_price=take_profit_price,
                time_in_force="GTC",
            )
        except Exception as e:
            print(f"Take profit order failed: {e}")

        try:
            self.client.place_order(
                side=sl_side,
                order_type="STOP",
                quantity=quantity,
                stop_price=stop_loss_price,
                time_in_force="GTC",
            )
        except Exception as e:
            print(f"Stop loss order failed: {e}")

        self.current_position = {
            "side": side,
            "quantity": quantity,
            "entry_price": current_price,
            "main_order_id": main_order.get("orderId"),
            "take_profit": take_profit_price,
            "stop_loss": stop_loss_price,
        }

        return self.current_position

    def close_position(self, reason: str = "manual") -> bool:
        if not self.current_position:
            return False

        side = self.current_position["side"]
        quantity = self.current_position["quantity"]

        close_side = "SELL" if side == "LONG" else "BUY"

        try:
            self.client.place_order(
                side=close_side, order_type="MARKET", quantity=quantity
            )

            self.current_position = None
            self.entry_price = None
            self.position_side = None

            return True
        except Exception as e:
            print(f"Failed to close position: {e}")
            return False

    def check_position_status(self) -> Dict:
        try:
            positions = self.client.get_position_risk()
            for pos in positions:
                if (
                    pos.get("symbol") == "BTCUSDT"
                    and float(pos.get("positionAmt", 0)) != 0
                ):
                    entry_price = float(pos.get("entryPrice", 0))
                    position_amt = float(pos.get("positionAmt", 0))
                    mark_price = float(pos.get("markPrice", 0))
                    unrealized_pnl = float(pos.get("unRealizedProfit", 0))

                    current_side = "LONG" if position_amt > 0 else "SHORT"

                    if self.position_side is None:
                        self.position_side = current_side
                        self.entry_price = entry_price

                    if self.position_side == "LONG":
                        pnl_percent = (mark_price - entry_price) / entry_price * 100
                    else:
                        pnl_percent = (entry_price - mark_price) / entry_price * 100

                    return {
                        "has_position": True,
                        "side": current_side,
                        "quantity": abs(position_amt),
                        "entry_price": entry_price,
                        "mark_price": mark_price,
                        "pnl_percent": pnl_percent,
                        "unrealized_pnl": unrealized_pnl,
                    }

            if self.current_position:
                self.current_position = None
                self.entry_price = None
                self.position_side = None

            return {"has_position": False}

        except Exception as e:
            return {"has_position": False, "error": str(e)}

    def wait_after_loss(self, wait_seconds: int = 60):
        print(f"Waiting {wait_seconds} seconds after loss...")
        time.sleep(wait_seconds)
