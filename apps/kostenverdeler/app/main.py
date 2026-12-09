import os
import time
from contextlib import asynccontextmanager

import psycopg
from psycopg.rows import dict_row
from fastapi import FastAPI, Form, HTTPException, Request
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from logic import compute_balances, parse_amount, split_amount, suggest_settlements

DB_DSN = (
    f"host={os.environ['DB_HOST']} dbname={os.environ['DB_NAME']} "
    f"user={os.environ['DB_USER']} password={os.environ['DB_PASSWORD']}"
)

SCHEMA = """
CREATE TABLE IF NOT EXISTS members (
    username TEXT PRIMARY KEY
);
CREATE TABLE IF NOT EXISTS expenses (
    id SERIAL PRIMARY KEY,
    description TEXT NOT NULL,
    amount_cents INTEGER NOT NULL CHECK (amount_cents > 0),
    paid_by TEXT NOT NULL REFERENCES members(username),
    added_by TEXT NOT NULL REFERENCES members(username),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS expense_shares (
    expense_id INTEGER NOT NULL REFERENCES expenses(id) ON DELETE CASCADE,
    member TEXT NOT NULL REFERENCES members(username),
    share_cents INTEGER NOT NULL CHECK (share_cents >= 0),
    PRIMARY KEY (expense_id, member)
);
CREATE TABLE IF NOT EXISTS payments (
    id SERIAL PRIMARY KEY,
    from_user TEXT NOT NULL REFERENCES members(username),
    to_user TEXT NOT NULL REFERENCES members(username),
    amount_cents INTEGER NOT NULL CHECK (amount_cents > 0),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CHECK (from_user <> to_user)
);
"""

LIST_SQL = """
SELECT e.id, e.description, e.amount_cents, e.paid_by, e.added_by, e.created_at,
       COALESCE(string_agg(s.member, ', ' ORDER BY s.member), '') AS participants
FROM expenses e
LEFT JOIN expense_shares s ON s.expense_id = e.id
GROUP BY e.id
ORDER BY e.created_at DESC
LIMIT 50
"""

templates = Jinja2Templates(directory="templates")
templates.env.filters["euro"] = lambda cents: f"€ {cents / 100:.2f}".replace(".", ",")


def connect():
    return psycopg.connect(DB_DSN, row_factory=dict_row)


def init_db():
    for _ in range(30):
        try:
            with connect() as conn:
                conn.execute(SCHEMA)
            return
        except psycopg.OperationalError:
            time.sleep(2)
    raise RuntimeError("Database niet bereikbaar")


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    yield


app = FastAPI(lifespan=lifespan)
app.mount("/static", StaticFiles(directory="static"), name="static")


def ensure_member(conn, request: Request) -> str:
    # Header wordt gezet door Authentik via Traefik; de app is enkel via Traefik bereikbaar.
    user = request.headers.get("X-authentik-username", "").strip()[:64]
    if not user:
        raise HTTPException(status_code=401, detail="Niet ingelogd")
    conn.execute(
        "INSERT INTO members (username) VALUES (%s) ON CONFLICT DO NOTHING", (user,)
    )
    return user


def all_members(conn) -> list[str]:
    return [r["username"] for r in conn.execute("SELECT username FROM members ORDER BY username")]


@app.get("/health")
def health():
    with connect() as conn:
        conn.execute("SELECT 1")
    return {"status": "ok"}


@app.get("/")
def index(request: Request):
    with connect() as conn:
        user = ensure_member(conn, request)
        members = all_members(conn)
        expenses = conn.execute(LIST_SQL).fetchall()
        all_exp = conn.execute("SELECT paid_by, amount_cents FROM expenses").fetchall()
        all_shares = conn.execute("SELECT member, share_cents FROM expense_shares").fetchall()
        payments = conn.execute(
            "SELECT from_user, to_user, amount_cents FROM payments ORDER BY created_at DESC"
        ).fetchall()
    balances = compute_balances(members, all_exp, all_shares, payments)
    return templates.TemplateResponse(
        request,
        "index.html",
        {
            "user": user,
            "members": members,
            "expenses": expenses,
            "balances": balances,
            "suggestions": suggest_settlements(balances),
            "payments": payments[:10],
        },
    )


@app.post("/expenses")
def add_expense(
    request: Request,
    description: str = Form(...),
    amount: str = Form(...),
    paid_by: str = Form(...),
    participants: list[str] = Form(default=[]),
):
    description = description.strip()[:200]
    if not description:
        raise HTTPException(status_code=400, detail="Omschrijving ontbreekt")
    try:
        cents = parse_amount(amount)
    except ValueError:
        raise HTTPException(status_code=400, detail="Ongeldig bedrag")

    with connect() as conn:
        user = ensure_member(conn, request)
        members = set(all_members(conn))
        chosen = participants or sorted(members)
        if paid_by not in members or not set(chosen) <= members:
            raise HTTPException(status_code=400, detail="Onbekend lid")
        shares = split_amount(cents, chosen)
        row = conn.execute(
            "INSERT INTO expenses (description, amount_cents, paid_by, added_by) "
            "VALUES (%s, %s, %s, %s) RETURNING id",
            (description, cents, paid_by, user),
        ).fetchone()
        for member, share in shares.items():
            conn.execute(
                "INSERT INTO expense_shares (expense_id, member, share_cents) VALUES (%s, %s, %s)",
                (row["id"], member, share),
            )
    return RedirectResponse("/", status_code=303)


@app.post("/expenses/{expense_id}/delete")
def delete_expense(request: Request, expense_id: int):
    with connect() as conn:
        user = ensure_member(conn, request)
        row = conn.execute(
            "SELECT added_by FROM expenses WHERE id = %s", (expense_id,)
        ).fetchone()
        if row is None:
            raise HTTPException(status_code=404, detail="Niet gevonden")
        if row["added_by"] != user:
            raise HTTPException(status_code=403, detail="Alleen de maker mag verwijderen")
        conn.execute("DELETE FROM expenses WHERE id = %s", (expense_id,))
    return RedirectResponse("/", status_code=303)


@app.post("/payments")
def add_payment(request: Request, to_user: str = Form(...), amount: str = Form(...)):
    try:
        cents = parse_amount(amount)
    except ValueError:
        raise HTTPException(status_code=400, detail="Ongeldig bedrag")
    with connect() as conn:
        user = ensure_member(conn, request)
        if to_user == user or to_user not in set(all_members(conn)):
            raise HTTPException(status_code=400, detail="Ongeldige ontvanger")
        conn.execute(
            "INSERT INTO payments (from_user, to_user, amount_cents) VALUES (%s, %s, %s)",
            (user, to_user, cents),
        )
    return RedirectResponse("/", status_code=303)
