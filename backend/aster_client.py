import hmac
import hashlib
import time
import httpx
from typing import Optional, Dict, Any, List
from config import BASE_URL, SYMBOL

# For EIP-712 signing
try:
    from web3 import Web3
    from eth_account import Account
    from eth_abi import encode
    from eth_utils import keccak
except ImportError:
    print("Installing web3 dependencies...")
    import subprocess
    subprocess.run(["pip", "install", "web3", "eth-account", "eth-abi"], check=True)
    from web3 import Web3
    from eth_account import Account
    from eth_abi import encode
    from eth_utils import keccak


class AsterClient:
    def __init__(self, api_key: str = "", secret_key: str = ""):
        # api_key format: "user:signer" (both Ethereum addresses)
        # secret_key: private key of the signer (Agent wallet)
        self.api_key = api_key
        self.secret_key = secret_key
        self.base_url = BASE_URL

        # Parse user and signer from api_key if provided as "user:signer"
        if ":" in api_key:
            parts = api_key.split(":")
            self.user_address = parts[0]  # Main wallet
            self.signer_address = parts[1]  # Agent wallet
        else:
            # If only one address provided, use it as both (not recommended)
            self.user_address = api_key
            self.signer_address = api_key

    def _get_nonce(self) -> str:
        return str(int(time.time() * 1000))

    def _sign_eip712(self, params: Dict) -> str:
        """Sign parameters using EIP-712"""
        if not self.secret_key:
            raise Exception("Private key required for signing")

        # Add auth params
        params["user"] = self.user_address
        params["signer"] = self.signer_address
        params["nonce"] = self._get_nonce()

        # Sort params by key (ASCII order)
        sorted_params = sorted(params.items(), key=lambda x: x[0])

        # Build message string
        msg_parts = []
        for k, v in sorted_params:
            if k == "signature":
                continue
            msg_parts.append(f"{k}={v}")
        message = "&".join(msg_parts)

        # EIP-712 signing
        domain = {
            "name": "AsterSignTransaction",
            "version": "1",
            "chainId": 714,  # Godwoken mainnet
            "verifyingContract": "0x0000000000000000000000000000000000000000",
        }

        message_types = ["Message"]
        message_data = {"msg": message}

        # Sign using eth_account
        account = Account.from_key(self.secret_key)

        # Create the types dict for signing
        types = {"Message": [{"name": "msg", "type": "string"}]}

        # Sign the typed data
        signed = account.sign_message(
            message=types,
            domain_separator=domain,
            message_values=message_data,
        )

        return signed.signature.hex()

    def _request(
        self,
        method: str,
        endpoint: str,
        params: Optional[Dict] = None,
        signed: bool = False,
    ) -> Any:
        url = f"{self.base_url}{endpoint}"

        if params is None:
            params = {}

        if signed:
            params["nonce"] = self._get_nonce()
            params["user"] = self.user_address
            params["signer"] = self.signer_address
            params["recvWindow"] = 5000

            # Sort and create message
            sorted_params = sorted(params.items(), key=lambda x: x[0])
            msg_parts = []
            for k, v in sorted_params:
                if k == "signature":
                    continue
                msg_parts.append(f"{k}={v}")
            message = "&".join(msg_parts)

            # Sign with EIP-712
            signature = self._sign_eip712(params)
            params["signature"] = signature

            headers = {"X-MBX-APIKEY": self.api_key}
        else:
            headers = None

        with httpx.Client(timeout=30.0) as client:
            if method == "GET":
                response = client.get(
                    url, params=params if params else None, headers=headers
                )
            elif method == "POST":
                response = client.post(
                    url, data=params if params else None, headers=headers
                )
            elif method == "DELETE":
                response = client.delete(
                    url, params=params if params else None, headers=headers
                )
            else:
                raise ValueError(f"Unsupported method: {method}")

            if response.status_code == 200:
                return response.json()
            elif response.status_code == 429:
                raise Exception("Rate limit exceeded")
            elif response.status_code == 403:
                raise Exception(f"Access forbidden - check API key permissions: {response.text}")
            elif response.status_code == 401:
                raise Exception(f"Unauthorized - check API key and secret: {response.text}")
            else:
                raise Exception(f"API Error: {response.status_code} - {response.text}")

    def ping(self) -> Dict:
        return self._request("GET", "/fapi/v1/ping")

    def get_server_time(self) -> int:
        data = self._request("GET", "/fapi/v1/time")
        return data["serverTime"]

    def get_exchange_info(self) -> Dict:
        return self._request("GET", "/fapi/v1/exchangeInfo", {"symbol": SYMBOL})

    def get_klines(self, interval: str = "1m", limit: int = 100) -> List[List]:
        params = {"symbol": SYMBOL, "interval": interval, "limit": limit}
        return self._request("GET", "/fapi/v1/klines", params)

    def get_ticker_price(self) -> float:
        params = {"symbol": SYMBOL}
        data = self._request("GET", "/fapi/v1/ticker/price", params)
        return float(data["price"])

    def get_mark_price(self) -> Dict:
        params = {"symbol": SYMBOL}
        return self._request("GET", "/fapi/v1/premiumIndex", params)

    def get_position_risk(self) -> List[Dict]:
        if not self.api_key:
            raise Exception("API key required for position data")
        return self._request(
            "GET", "/fapi/v3/positionRisk", {"symbol": SYMBOL}, signed=True
        )

    def get_account(self) -> Dict:
        if not self.api_key:
            raise Exception("API key required for account data")
        return self._request("GET", "/fapi/v3/account", {}, signed=True)

    def get_balance(self) -> List[Dict]:
        if not self.api_key:
            raise Exception("API key required for balance data")
        return self._request("GET", "/fapi/v2/balance", {}, signed=True)

    def place_order(
        self,
        side: str,
        order_type: str,
        quantity: float,
        price: Optional[float] = None,
        stop_price: Optional[float] = None,
        time_in_force: str = "GTC",
    ) -> Dict:
        if not self.api_key:
            raise Exception("API key required for trading")

        params = {
            "symbol": SYMBOL,
            "side": side,
            "type": order_type,
            "quantity": quantity,
            "recvWindow": 5000,
        }

        if price and order_type == "LIMIT":
            params["price"] = price
            params["timeInForce"] = time_in_force

        if stop_price and order_type in [
            "STOP",
            "TAKE_PROFIT",
            "STOP_MARKET",
            "TAKE_PROFIT_MARKET",
        ]:
            params["stopPrice"] = stop_price

        return self._request("POST", "/fapi/v3/order", params, signed=True)

    def cancel_order(self, order_id: int) -> Dict:
        if not self.api_key:
            raise Exception("API key required for trading")

        params = {"symbol": SYMBOL, "orderId": order_id, "recvWindow": 5000}
        return self._request("DELETE", "/fapi/v1/order", params, signed=True)

    def get_open_orders(self) -> List[Dict]:
        if not self.api_key:
            raise Exception("API key required for trading")

        return self._request(
            "GET", "/fapi/v1/openOrders", {"symbol": SYMBOL}, signed=True
        )

    def get_all_orders(self, limit: int = 100) -> List[Dict]:
        if not self.api_key:
            raise Exception("API key required for trading")

        return self._request(
            "GET", "/fapi/v1/allOrders", {"symbol": SYMBOL, "limit": limit}, signed=True
        )
