# Enterprise Derivatives Management Platform

Python (Flask) + SQLite web application.

## Run
1. Install Python 3.
2. Open a terminal in this folder.
3. pip install -r requirements.txt
4. python app.py
5. Open http://127.0.0.1:5000

## Modules
Dashboard, Trade Booking, Market Prices, Counterparties

## Valuation (simplified, per Buy side; Sell is the negative)
- Forward / Future: (market - strike) x quantity
- Call: (max(market - strike, 0) - premium) x quantity
- Put: (max(strike - market, 0) - premium) x quantity
- Swap: (market rate - fixed rate) / 100 x notional (one year)

No time value or discounting. Prices are sample values.
Exposure is measured as open notional against the credit limit.
