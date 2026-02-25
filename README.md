# Asterbot

A momentum-based trading bot for Aster DEX BTCUSDT perpetual futures.

## Features

- Momentum-based trading signals using second derivative (acceleration)
- Automatic long/short position opening based on momentum threshold
- Take profit at 10% and stop loss at 5%
- Browser-based terminal for control and monitoring
- Real-time position tracking

## Prerequisites

- Python 3.8+
- Aster DEX API key (generate at asterdex.com)

## Installation

1. Install Python dependencies:
```bash
cd Asterbot
pip install -r requirements.txt
```

## Running the Bot

1. Start the backend server:
```bash
cd Asterbot/backend
python -m app
```

The server will start on `http://localhost:8000`

2. Open the terminal in your browser:
```bash
# Open the HTML file directly in your browser
frontend/terminal.html
```

Or navigate to `http://localhost:8000/docs` for API documentation.

## Configuration

1. Generate API keys at [Aster DEX](https://www.asterdex.com/en/trade/pro/futures/BTCUSDT)
2. Enter API Key, Secret Key, and Position Amount in the terminal
3. Click "Configure"

## Trading Logic

- **Momentum Calculation**: Uses the second derivative (acceleration) of price changes
- **Signal Generation**:
  - If normalized acceleration >= 0.1 → Open LONG
  - If normalized acceleration < 0.1 → Open SHORT
- **Take Profit**: 10% profit
- **Stop Loss**: 5% loss
- **Recovery**: After stop loss, waits 60 seconds before taking new signal

## API Endpoints

| Endpoint | Method | Description |
|----------|--------|-------------|
| `/config` | POST | Configure API keys and position amount |
| `/ping` | GET | Test connection |
| `/price` | GET | Get current BTC price and momentum |
| `/signal` | GET | Get trading signal |
| `/order` | POST | Place manual order |
| `/close` | POST | Close current position |
| `/position` | GET | Get position status |
| `/balance` | GET | Get account balance |
| `/start` | POST | Start automated trading |
| `/stop` | POST | Stop trading |
| `/status` | GET | Get bot status |

## Warning

This bot is for educational purposes. Cryptocurrency trading involves substantial risk. Always test with small amounts first and never trade more than you can afford to lose.
