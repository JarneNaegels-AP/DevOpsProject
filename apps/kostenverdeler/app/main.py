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
CREATE TABLE IF NOT EXISTS expense_groups (
    id SERIAL PRIMARY KEY,
    name TEXT NOT NULL,
    created_by TEXT NOT NULL REFERENCES members(username),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS group_members (
    group_id INTEGER NOT NULL REFERENCES expense_groups(id) ON DELETE CASCADE,
    username TEXT NOT NULL REFERENCES members(username),
    PRIMARY KEY (group_id, username)
);
CREATE TABLE IF NOT EXISTS group_invites (
    id SERIAL PRIMARY KEY,
    group_id INTEGER NOT NULL REFERENCES expense_groups(id) ON DELETE CASCADE,
    invitee TEXT NOT NULL,
    invited_by TEXT NOT NULL REFERENCES members(username),
    status TEXT NOT NULL DEFAULT 'pending'
        CHECK (status IN ('pending', 'accepted', 'declined')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    responded_at TIMESTAMPTZ
);
CREATE UNIQUE INDEX IF NOT EXISTS group_invites_one_pending
    ON group_invites (group_id, invitee) WHERE status = 'pending';
CREATE TABLE IF NOT EXISTS expenses (
    id SERIAL PRIMARY KEY,
    group_id INTEGER NOT NULL REFERENCES expense_groups(id) ON DELETE CASCADE,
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
    group_id INTEGER NOT NULL REFERENCES expense_groups(id) ON DELETE CASCADE,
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
WHERE e.group_id = %s
GROUP BY e.id
ORDER BY e.created_at DESC
LIMIT 50
"""

INVITABLE_SQL = """
SELECT m.username FROM members m
WHERE m.username NOT IN (SELECT username FROM group_members WHERE group_id = %s)
  AND m.username NOT IN (
      SELECT invitee FROM group_invites WHERE group_id = %s AND status = 'pending')
ORDER BY m.username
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


def members_of(conn, group_id: int) -> list[str]:
    rows = conn.execute(
        "SELECT username FROM group_members WHERE group_id = %s ORDER BY username",
        (group_id,),
    )
    return [r["username"] for r in rows]


def require_group(conn, group_id: int, user: str):
    """Geeft de groep terug als de gebruiker lid is; anders 404 (geen info lekken)."""
    row = conn.execute(
        "SELECT g.id, g.name, g.created_by FROM expense_groups g "
        "JOIN group_members gm ON gm.group_id = g.id "
        "WHERE g.id = %s AND gm.username = %s",
        (group_id, user),
    ).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="Groep niet gevonden")
    return row


def to_group(group_id: int) -> RedirectResponse:
    return RedirectResponse(f"/groups/{group_id}", status_code=303)


@app.get("/health")
def health():
    with connect() as conn:
        conn.execute("SELECT 1")
    return {"status": "ok"}


@app.get("/")
def index(request: Request):
    with connect() as conn:
        user = ensure_member(conn, request)
        groups = conn.execute(
            "SELECT g.id, g.name, g.created_by, "
            "(SELECT count(*) FROM group_members x WHERE x.group_id = g.id) AS member_count "
            "FROM expense_groups g JOIN group_members gm ON gm.group_id = g.id "
            "WHERE gm.username = %s ORDER BY g.created_at DESC",
            (user,),
        ).fetchall()
        invites = conn.execute(
            "SELECT i.id, i.invited_by, g.name "
            "FROM group_invites i JOIN expense_groups g ON g.id = i.group_id "
            "WHERE i.invitee = %s AND i.status = 'pending' ORDER BY i.created_at DESC",
            (user,),
        ).fetchall()
    return templates.TemplateResponse(
        request, "groups.html", {"user": user, "groups": groups, "invites": invites}
    )


@app.post("/groups")
def create_group(request: Request, name: str = Form(...)):
    name = name.strip()[:80]
    if not name:
        raise HTTPException(status_code=400, detail="Naam ontbreekt")
    with connect() as conn:
        user = ensure_member(conn, request)
        row = conn.execute(
            "INSERT INTO expense_groups (name, created_by) VALUES (%s, %s) RETURNING id",
            (name, user),
        ).fetchone()
        conn.execute(
            "INSERT INTO group_members (group_id, username) VALUES (%s, %s)",
            (row["id"], user),
        )
    return to_group(row["id"])


@app.get("/groups/{group_id}")
def group_page(request: Request, group_id: int):
    with connect() as conn:
        user = ensure_member(conn, request)
        group = require_group(conn, group_id, user)
        members = members_of(conn, group_id)
        invitable = [r["username"] for r in conn.execute(INVITABLE_SQL, (group_id, group_id))]
        invites = conn.execute(
            "SELECT id, invitee, invited_by FROM group_invites "
            "WHERE group_id = %s AND status = 'pending' ORDER BY created_at",
            (group_id,),
        ).fetchall()
        expenses = conn.execute(LIST_SQL, (group_id,)).fetchall()
        all_exp = conn.execute(
            "SELECT paid_by, amount_cents FROM expenses WHERE group_id = %s", (group_id,)
        ).fetchall()
        all_shares = conn.execute(
            "SELECT s.member, s.share_cents FROM expense_shares s "
            "JOIN expenses e ON e.id = s.expense_id WHERE e.group_id = %s",
            (group_id,),
        ).fetchall()
        payments = conn.execute(
            "SELECT from_user, to_user, amount_cents FROM payments "
            "WHERE group_id = %s ORDER BY created_at DESC",
            (group_id,),
        ).fetchall()
    balances = compute_balances(members, all_exp, all_shares, payments)
    return templates.TemplateResponse(
        request,
        "group.html",
        {
            "user": user,
            "group": group,
            "members": members,
            "invitable": invitable,
            "invites": invites,
            "expenses": expenses,
            "balances": balances,
            "suggestions": suggest_settlements(balances),
            "payments": payments[:10],
        },
    )


@app.post("/groups/{group_id}/invites")
def send_invite(request: Request, group_id: int, username: str = Form(...)):
    username = username.strip()[:64]
    if not username:
        raise HTTPException(status_code=400, detail="Gebruikersnaam ontbreekt")
    with connect() as conn:
        user = ensure_member(conn, request)
        require_group(conn, group_id, user)
        known = conn.execute(
            "SELECT 1 FROM members WHERE username = %s", (username,)
        ).fetchone()
        if known is None:
            raise HTTPException(status_code=400, detail="Onbekende gebruiker")
        if username in set(members_of(conn, group_id)):
            raise HTTPException(status_code=400, detail="Is al lid van de groep")
        conn.execute(
            "INSERT INTO group_invites (group_id, invitee, invited_by) VALUES (%s, %s, %s) "
            "ON CONFLICT (group_id, invitee) WHERE status = 'pending' DO NOTHING",
            (group_id, username, user),
        )
    return to_group(group_id)


@app.post("/groups/{group_id}/invites/{invite_id}/cancel")
def cancel_invite(request: Request, group_id: int, invite_id: int):
    with connect() as conn:
        user = ensure_member(conn, request)
        group = require_group(conn, group_id, user)
        invite = conn.execute(
            "SELECT invited_by FROM group_invites "
            "WHERE id = %s AND group_id = %s AND status = 'pending'",
            (invite_id, group_id),
        ).fetchone()
        if invite is None:
            raise HTTPException(status_code=404, detail="Uitnodiging niet gevonden")
        if invite["invited_by"] != user and group["created_by"] != user:
            raise HTTPException(status_code=403, detail="Niet toegestaan")
        conn.execute("DELETE FROM group_invites WHERE id = %s", (invite_id,))
    return to_group(group_id)


@app.post("/invites/{invite_id}/accept")
def accept_invite(request: Request, invite_id: int):
    with connect() as conn:
        user = ensure_member(conn, request)
        invite = conn.execute(
            "UPDATE group_invites SET status = 'accepted', responded_at = now() "
            "WHERE id = %s AND invitee = %s AND status = 'pending' RETURNING group_id",
            (invite_id, user),
        ).fetchone()
        if invite is None:
            raise HTTPException(status_code=404, detail="Uitnodiging niet gevonden")
        conn.execute(
            "INSERT INTO group_members (group_id, username) VALUES (%s, %s) "
            "ON CONFLICT DO NOTHING",
            (invite["group_id"], user),
        )
    return to_group(invite["group_id"])


@app.post("/invites/{invite_id}/decline")
def decline_invite(request: Request, invite_id: int):
    with connect() as conn:
        user = ensure_member(conn, request)
        invite = conn.execute(
            "UPDATE group_invites SET status = 'declined', responded_at = now() "
            "WHERE id = %s AND invitee = %s AND status = 'pending' RETURNING id",
            (invite_id, user),
        ).fetchone()
        if invite is None:
            raise HTTPException(status_code=404, detail="Uitnodiging niet gevonden")
    return RedirectResponse("/", status_code=303)


@app.post("/groups/{group_id}/delete")
def delete_group(request: Request, group_id: int):
    with connect() as conn:
        user = ensure_member(conn, request)
        group = require_group(conn, group_id, user)
        if group["created_by"] != user:
            raise HTTPException(status_code=403, detail="Alleen de maker mag de groep verwijderen")
        conn.execute("DELETE FROM expense_groups WHERE id = %s", (group_id,))
    return RedirectResponse("/", status_code=303)


@app.post("/groups/{group_id}/expenses")
def add_expense(
    request: Request,
    group_id: int,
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
        require_group(conn, group_id, user)
        members = set(members_of(conn, group_id))
        chosen = participants or sorted(members)
        if paid_by not in members or not set(chosen) <= members:
            raise HTTPException(status_code=400, detail="Onbekend lid")
        shares = split_amount(cents, chosen)
        row = conn.execute(
            "INSERT INTO expenses (group_id, description, amount_cents, paid_by, added_by) "
            "VALUES (%s, %s, %s, %s, %s) RETURNING id",
            (group_id, description, cents, paid_by, user),
        ).fetchone()
        for member, share in shares.items():
            conn.execute(
                "INSERT INTO expense_shares (expense_id, member, share_cents) VALUES (%s, %s, %s)",
                (row["id"], member, share),
            )
    return to_group(group_id)


@app.post("/groups/{group_id}/expenses/{expense_id}/delete")
def delete_expense(request: Request, group_id: int, expense_id: int):
    with connect() as conn:
        user = ensure_member(conn, request)
        require_group(conn, group_id, user)
        row = conn.execute(
            "SELECT added_by FROM expenses WHERE id = %s AND group_id = %s",
            (expense_id, group_id),
        ).fetchone()
        if row is None:
            raise HTTPException(status_code=404, detail="Niet gevonden")
        if row["added_by"] != user:
            raise HTTPException(status_code=403, detail="Alleen de maker mag verwijderen")
        conn.execute("DELETE FROM expenses WHERE id = %s", (expense_id,))
    return to_group(group_id)


@app.post("/groups/{group_id}/payments")
def add_payment(
    request: Request, group_id: int, to_user: str = Form(...), amount: str = Form(...)
):
    try:
        cents = parse_amount(amount)
    except ValueError:
        raise HTTPException(status_code=400, detail="Ongeldig bedrag")
    with connect() as conn:
        user = ensure_member(conn, request)
        require_group(conn, group_id, user)
        if to_user == user or to_user not in set(members_of(conn, group_id)):
            raise HTTPException(status_code=400, detail="Ongeldige ontvanger")
        conn.execute(
            "INSERT INTO payments (group_id, from_user, to_user, amount_cents) "
            "VALUES (%s, %s, %s, %s)",
            (group_id, user, to_user, cents),
        )
    return to_group(group_id)
