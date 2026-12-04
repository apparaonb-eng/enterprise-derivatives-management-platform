"""Enterprise Derivatives Management Platform (Flask + SQLite)."""
import math
import os
import sqlite3
from contextlib import closing

from flask import Flask, abort, flash, redirect, render_template_string, request, url_for

app = Flask(__name__)
app.secret_key = "change-this-key"
app.config["DATABASE"] = os.path.join(os.path.dirname(os.path.abspath(__file__)), "derivatives.db")

TYPES = ["Forward", "Future", "Call Option", "Put Option", "Swap"]


def connect():
    conn = sqlite3.connect(app.config["DATABASE"])
    conn.row_factory = sqlite3.Row
    return conn


def query(sql, args=()):
    with closing(connect()) as conn:
        return conn.execute(sql, args).fetchall()


def execute(sql, args=()):
    with closing(connect()) as conn, conn:
        conn.execute(sql, args)


def init_db():
    with closing(connect()) as conn, conn:
        conn.executescript("""
        CREATE TABLE IF NOT EXISTS counterparties (
            id INTEGER PRIMARY KEY, name TEXT UNIQUE, credit_limit REAL);
        CREATE TABLE IF NOT EXISTS market (asset TEXT PRIMARY KEY, price REAL);
        CREATE TABLE IF NOT EXISTS trades (
            id INTEGER PRIMARY KEY, counterparty_id INTEGER, type TEXT, asset TEXT,
            side TEXT, quantity REAL, strike REAL, premium REAL,
            status TEXT DEFAULT 'Open', settled_pnl REAL);
        """)
        if not conn.execute("SELECT 1 FROM market").fetchone():
            conn.executemany("INSERT INTO counterparties (name, credit_limit) VALUES (?,?)",
                             [("Alpha Bank", 5_000_000), ("Beta Capital", 2_000_000)])
            conn.executemany("INSERT INTO market VALUES (?,?)",
                             [("GOLD", 7000), ("CRUDE", 6200), ("USDINR", 85), ("INTEREST_RATE", 6.5)])


def value(trade, price):
    """Simplified profit or loss of a trade at the given market price."""
    side = 1 if trade["side"] == "Buy" else -1
    kind, qty, strike = trade["type"], trade["quantity"], trade["strike"]
    if kind == "Call Option":
        per_unit = max(price - strike, 0) - trade["premium"]
    elif kind == "Put Option":
        per_unit = max(strike - price, 0) - trade["premium"]
    elif kind == "Swap":  # rates in percent, one year; Buy = pay fixed
        per_unit = (price - strike) / 100
    else:  # Forward and Future
        per_unit = price - strike
    return side * per_unit * qty


def notional(kind, qty, strike):
    return qty if kind == "Swap" else qty * strike


def exposure(counterparty_id):
    rows = query("SELECT * FROM trades WHERE counterparty_id=? AND status='Open'", (counterparty_id,))
    return sum(notional(t["type"], t["quantity"], t["strike"]) for t in rows)


def all_trades():
    rows = query("""SELECT t.*, c.name AS counterparty, m.price FROM trades t
                    JOIN counterparties c ON c.id=t.counterparty_id
                    JOIN market m ON m.asset=t.asset ORDER BY t.id DESC""")
    return [dict(t, pnl=value(t, t["price"]) if t["status"] == "Open" else t["settled_pnl"])
            for t in rows]


PAGE = """
<!doctype html>
<html lang="en"><head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Derivatives Management</title>
<style>
 body{font-family:Arial,sans-serif;margin:0;background:#f3f5f7;color:#1f2937}
 nav{background:#172033;padding:14px 20px}
 nav a{color:#fff;margin-right:18px;text-decoration:none;font-weight:bold}
 main{max-width:1000px;margin:auto;padding:20px}
 .cards{display:flex;gap:12px;flex-wrap:wrap}
 .card{background:#fff;padding:16px;border-radius:8px;flex:1;min-width:160px}
 .card b{display:block;font-size:24px}
 .scroll{overflow-x:auto}
 table{width:100%;border-collapse:collapse;background:#fff;margin-top:14px}
 th,td{border:1px solid #d8dde3;padding:8px;text-align:left}
 form.box{display:flex;gap:10px;flex-wrap:wrap}
 input,select,button{padding:8px}
 button{background:#2563a8;color:#fff;border:0;border-radius:4px;cursor:pointer}
 .msg{background:#fff3cd;padding:10px;border-radius:6px}
</style></head><body>
<nav><a href="/">Dashboard</a><a href="/trades">Trades</a>
<a href="/market">Market Prices</a><a href="/counterparties">Counterparties</a></nav>
<main>{% for m in get_flashed_messages() %}<p class="msg">{{ m }}</p>{% endfor %}BODY</main></body></html>
"""


def page(body, **data):
    return render_template_string(PAGE.replace("BODY", body), **data)


def text(field):
    result = request.form[field].strip()
    if not result:
        abort(400)
    return result


def number(field, allow_zero=False):
    result = request.form.get(field, type=float)
    if result is None or not math.isfinite(result) or result > 1e12 or result < 0 \
            or (result == 0 and not allow_zero):
        abort(400)
    return result


def counterparty_rows():
    return [dict(c, used=exposure(c["id"])) for c in query("SELECT * FROM counterparties")]


@app.route("/")
def dashboard():
    trades = all_trades()
    live = [t for t in trades if t["status"] == "Open"]
    return page("""
    <h1>Enterprise Derivatives Management Platform</h1>
    <div class="cards">
     <div class="card">Open Trades<b>{{ count }}</b></div>
     <div class="card">Total Notional<b>{{ "{:,.0f}".format(total) }}</b></div>
     <div class="card">Unrealised P&amp;L<b>{{ "{:,.2f}".format(unrealised) }}</b></div>
     <div class="card">Realised P&amp;L<b>{{ "{:,.2f}".format(realised) }}</b></div>
    </div>
    <h2>Counterparty Exposure</h2>
    <div class="scroll"><table><tr><th>Counterparty</th><th>Used</th><th>Limit</th><th>Utilisation</th></tr>
    {% for c in parties %}<tr><td>{{ c.name }}</td><td>{{ "{:,.0f}".format(c.used) }}</td>
    <td>{{ "{:,.0f}".format(c.credit_limit) }}</td><td>{{ (100 * c.used / c.credit_limit)|round(1) }}%</td></tr>{% endfor %}
    </table></div>
    """, count=len(live), total=sum(notional(t["type"], t["quantity"], t["strike"]) for t in live),
        unrealised=sum(t["pnl"] for t in live),
        realised=sum(t["pnl"] for t in trades if t["status"] == "Settled"), parties=counterparty_rows())


@app.route("/trades", methods=["GET", "POST"])
def trades():
    if request.method == "POST":
        kind, side, asset = request.form["type"], request.form["side"], request.form["asset"]
        if kind not in TYPES or side not in ("Buy", "Sell") \
                or not query("SELECT 1 FROM market WHERE asset=?", (asset,)):
            abort(400)
        if (kind == "Swap") != (asset == "INTEREST_RATE"):
            flash("Swaps use INTEREST_RATE, and other products use a price asset.")
            return redirect(url_for("trades"))
        party = query("SELECT * FROM counterparties WHERE id=?", (request.form.get("counterparty_id", type=int),))
        if not party:
            abort(400)
        qty, strike = number("quantity"), number("strike")
        premium = number("premium", allow_zero=True) if "Option" in kind else 0
        if exposure(party[0]["id"]) + notional(kind, qty, strike) > party[0]["credit_limit"]:
            flash("Trade rejected: counterparty credit limit exceeded.")
        else:
            execute("""INSERT INTO trades (counterparty_id, type, asset, side, quantity, strike, premium)
                       VALUES (?,?,?,?,?,?,?)""", (party[0]["id"], kind, asset, side, qty, strike, premium))
            flash("Trade booked.")
        return redirect(url_for("trades"))
    return page("""
    <h1>Trade Booking</h1>
    <form class="box" method="post">
     <select name="counterparty_id">{% for c in parties %}<option value="{{ c.id }}">{{ c.name }}</option>{% endfor %}</select>
     <select name="type">{% for t in types %}<option>{{ t }}</option>{% endfor %}</select>
     <select name="asset">{% for a in assets %}<option>{{ a.asset }}</option>{% endfor %}</select>
     <select name="side"><option>Buy</option><option>Sell</option></select>
     <input type="number" step="any" name="quantity" placeholder="Quantity / swap notional" required>
     <input type="number" step="any" name="strike" placeholder="Strike / fixed rate %" required>
     <input type="number" step="any" min="0" name="premium" value="0" title="Option premium per unit">
     <button>Book Trade</button>
    </form>
    <p>The last box is the option premium per unit.</p>
    <div class="scroll"><table><tr><th>ID</th><th>Counterparty</th><th>Type</th><th>Asset</th><th>Side</th><th>Qty</th><th>Strike</th><th>P&amp;L</th><th>Status</th></tr>
    {% for t in rows %}<tr><td>{{ t.id }}</td><td>{{ t.counterparty }}</td><td>{{ t.type }}</td><td>{{ t.asset }}</td>
    <td>{{ t.side }}</td><td>{{ "{:,.2f}".format(t.quantity) }}</td><td>{{ t.strike }}</td><td>{{ "{:,.2f}".format(t.pnl) }}</td>
    <td>{% if t.status == 'Open' %}<form method="post" action="/trades/{{ t.id }}/settle"><button>Settle</button></form>
    {% else %}Settled{% endif %}</td></tr>{% endfor %}</table></div>
    """, rows=all_trades(), parties=query("SELECT * FROM counterparties"),
        assets=query("SELECT * FROM market"), types=TYPES)


@app.post("/trades/<int:trade_id>/settle")
def settle(trade_id):
    found = [t for t in all_trades() if t["id"] == trade_id and t["status"] == "Open"]
    if found:
        execute("UPDATE trades SET status='Settled', settled_pnl=? WHERE id=? AND status='Open'",
                (found[0]["pnl"], trade_id))
        flash("Trade settled.")
    return redirect(url_for("trades"))


@app.route("/market", methods=["GET", "POST"])
def market():
    if request.method == "POST":
        execute("UPDATE market SET price=? WHERE asset=?", (number("price"), request.form["asset"]))
        flash("Price updated.")
        return redirect(url_for("market"))
    return page("""
    <h1>Market Prices</h1><p>Sample prices, updated by hand.</p>
    <div class="scroll"><table><tr><th>Asset</th><th>Price</th><th>New Price</th></tr>
    {% for a in rows %}<tr><td>{{ a.asset }}</td><td>{{ a.price }}</td>
    <td><form class="box" method="post"><input type="hidden" name="asset" value="{{ a.asset }}">
    <input type="number" step="any" name="price" required><button>Update</button></form></td></tr>{% endfor %}</table></div>
    """, rows=query("SELECT * FROM market"))


@app.route("/counterparties", methods=["GET", "POST"])
def counterparties():
    if request.method == "POST":
        try:
            execute("INSERT INTO counterparties (name, credit_limit) VALUES (?,?)",
                    (text("name"), number("credit_limit")))
            flash("Counterparty added.")
        except sqlite3.IntegrityError:
            flash("That counterparty already exists.")
        return redirect(url_for("counterparties"))
    return page("""
    <h1>Counterparties</h1>
    <form class="box" method="post"><input name="name" placeholder="Name" required>
    <input type="number" step="any" name="credit_limit" placeholder="Credit limit" required><button>Add</button></form>
    <div class="scroll"><table><tr><th>Name</th><th>Credit Limit</th></tr>
    {% for c in rows %}<tr><td>{{ c.name }}</td><td>{{ "{:,.0f}".format(c.credit_limit) }}</td></tr>{% endfor %}</table></div>
    """, rows=counterparty_rows())


init_db()

if __name__ == "__main__":
    app.run()
