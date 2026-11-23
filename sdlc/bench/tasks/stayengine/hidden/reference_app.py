#!/usr/bin/env python3
"""Reference implementation of the StayEngine brief (stdlib only, no tzdata needed).

Used only by `bench.py selftest` to prove that the hidden acceptance suite is correct: every hidden test must pass
against it, and each seeded bug must be caught. Never shown to the agents under test.

  python reference_app.py --port 5055 --db /tmp/ref.db      (test clock always on)
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import sqlite3
import threading
from decimal import ROUND_HALF_UP, Decimal
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

USERS = {"token-anna": ("anna", "guest"), "token-ben": ("ben", "guest"), "token-admin": ("admin", "admin")}
PLANS = {"FLEX": Decimal("0"), "NONREF": Decimal("0.10"), "LONGSTAY": Decimal("0.15")}
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
TS_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d+)?Z$")
CENT, TENTH = Decimal("0.01"), Decimal("0.1")
UTC = dt.timezone.utc


class ApiError(Exception):
    def __init__(self, status: int, code: str):
        super().__init__(code)
        self.status, self.code = status, code


def bad() -> ApiError:
    return ApiError(400, "VALIDATION_ERROR")


def rnd(v: Decimal) -> Decimal:
    return v.quantize(CENT, rounding=ROUND_HALF_UP)


def num(v) -> float | int:
    v = rnd(Decimal(v))
    return int(v) if v == v.to_integral_value() else float(v)


# ----- Europe/Warsaw without tzdata: CET, CEST from the last Sunday of March 01:00 UTC to the last Sunday of October

def last_sunday(year: int, month: int) -> dt.date:
    d = dt.date(year, month + 1, 1) - dt.timedelta(days=1) if month < 12 else dt.date(year, 12, 31)
    return d - dt.timedelta(days=(d.weekday() + 1) % 7)


def offset_at(instant: dt.datetime) -> int:
    y = instant.year
    start = dt.datetime.combine(last_sunday(y, 3), dt.time(1), UTC)
    end = dt.datetime.combine(last_sunday(y, 10), dt.time(1), UTC)
    return 2 if start <= instant < end else 1


def local_date(instant: dt.datetime) -> dt.date:
    return (instant + dt.timedelta(hours=offset_at(instant))).date()


def local_to_utc(day: dt.date, hour: int) -> dt.datetime:
    wall = dt.datetime.combine(day, dt.time(hour), UTC)
    for off in (2, 1):
        utc = wall - dt.timedelta(hours=off)
        if offset_at(utc) == off:
            return utc
    return wall - dt.timedelta(hours=1)


def iso(t: dt.datetime) -> str:
    return t.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def pdate(v) -> dt.date:
    if not isinstance(v, str) or not DATE_RE.match(v):
        raise bad()
    try:
        return dt.date.fromisoformat(v)
    except ValueError:
        raise bad() from None


def dec(v, lo: Decimal, hi: Decimal, places: int = 2, lo_open: bool = True) -> Decimal:
    if isinstance(v, bool) or not isinstance(v, (int, Decimal)):
        raise bad()
    d = Decimal(v)
    if (d <= lo if lo_open else d < lo) or d > hi or d != d.quantize(Decimal(1).scaleb(-places)):
        raise bad()
    return d


def integer(v, lo: int, hi: int | None = None) -> int:
    if isinstance(v, bool) or not isinstance(v, int) or v < lo or (hi is not None and v > hi):
        raise bad()
    return v


def text(v, lo: int, hi: int) -> str:
    if not isinstance(v, str) or not (lo <= len(v) <= hi) or not v.strip():
        raise bad()
    return v


class Engine:
    def __init__(self, path: str):
        self.lock = threading.Lock()
        self.fixed: dt.datetime | None = None
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS room_types (id INTEGER PRIMARY KEY, code TEXT UNIQUE, name TEXT, capacity INT,
              inventory INT, base_rate TEXT, overbooking INT);
            CREATE TABLE IF NOT EXISTS seasons (id INTEGER PRIMARY KEY, name TEXT, d_from TEXT, d_to TEXT, mult TEXT);
            CREATE TABLE IF NOT EXISTS promos (id INTEGER PRIMARY KEY, code TEXT UNIQUE, percent INT, valid_from TEXT,
              valid_to TEXT, min_nights INT, max_uses INT);
            CREATE TABLE IF NOT EXISTS holds (id INTEGER PRIMARY KEY, user_id TEXT, status TEXT, expires_at TEXT,
              quote TEXT, promo TEXT);
            CREATE TABLE IF NOT EXISTS reservations (id INTEGER PRIMARY KEY, hold_id INT, user_id TEXT, guest_name TEXT,
              status TEXT, quote TEXT, promo TEXT, promo_percent INT, fee TEXT, refund TEXT);
        """)
        self.db.commit()

    def now(self) -> dt.datetime:
        return self.fixed or dt.datetime.now(UTC)

    def today(self) -> dt.date:
        return local_date(self.now())

    # ---------- catalogue ----------
    def room_type_json(self, r) -> dict:
        return {"id": r["id"], "code": r["code"], "name": r["name"], "capacity": r["capacity"],
                "inventory": r["inventory"], "baseRate": num(r["base_rate"]), "overbookingPercent": r["overbooking"]}

    def add_room_type(self, b: dict) -> dict:
        code = b.get("code")
        if not isinstance(code, str) or not re.match(r"^[A-Z]{3}$", code):
            raise bad()
        name = text(b.get("name"), 1, 60)
        cap, inv = integer(b.get("capacity"), 1, 6), integer(b.get("inventory"), 1, 200)
        rate = dec(b.get("baseRate"), Decimal(0), Decimal(10000))
        ob = integer(b.get("overbookingPercent"), 0, 10)
        if self.db.execute("SELECT 1 FROM room_types WHERE code=?", (code,)).fetchone():
            raise ApiError(409, "DUPLICATE_CODE")
        cur = self.db.execute("INSERT INTO room_types (code,name,capacity,inventory,base_rate,overbooking) VALUES "
                              "(?,?,?,?,?,?)", (code, name, cap, inv, str(rate), ob))
        self.db.commit()
        return self.room_type_json(self.db.execute("SELECT * FROM room_types WHERE id=?", (cur.lastrowid,)).fetchone())

    def add_season(self, b: dict) -> dict:
        name = text(b.get("name"), 1, 60)
        f, t = pdate(b.get("from")), pdate(b.get("to"))
        mult = dec(b.get("multiplier"), Decimal(0), Decimal(3))
        if f > t or (t - f).days + 1 > 366:
            raise bad()
        if self.db.execute("SELECT 1 FROM seasons WHERE d_from<=? AND d_to>=?", (t.isoformat(), f.isoformat())).fetchone():
            raise ApiError(409, "SEASON_OVERLAP")
        cur = self.db.execute("INSERT INTO seasons (name,d_from,d_to,mult) VALUES (?,?,?,?)",
                              (name, f.isoformat(), t.isoformat(), str(mult)))
        self.db.commit()
        return {"id": cur.lastrowid, "name": name, "from": f.isoformat(), "to": t.isoformat(), "multiplier": num(mult)}

    def add_promo(self, b: dict) -> dict:
        code = b.get("code")
        if not isinstance(code, str) or not re.match(r"^[A-Z0-9]{4,12}$", code):
            raise bad()
        pct = integer(b.get("percent"), 1, 50)
        vf, vt = pdate(b.get("validFrom")), pdate(b.get("validTo"))
        mn, mu = integer(b.get("minNights"), 1, 30), integer(b.get("maxUses"), 1)
        if vf > vt:
            raise bad()
        if self.db.execute("SELECT 1 FROM promos WHERE code=?", (code,)).fetchone():
            raise ApiError(409, "DUPLICATE_CODE")
        cur = self.db.execute("INSERT INTO promos (code,percent,valid_from,valid_to,min_nights,max_uses) VALUES "
                              "(?,?,?,?,?,?)", (code, pct, vf.isoformat(), vt.isoformat(), mn, mu))
        self.db.commit()
        return {"id": cur.lastrowid, "code": code, "percent": pct, "validFrom": vf.isoformat(),
                "validTo": vt.isoformat(), "minNights": mn, "maxUses": mu}

    # ---------- pricing ----------
    def multiplier(self, d: dt.date) -> Decimal:
        r = self.db.execute("SELECT mult FROM seasons WHERE d_from<=? AND d_to>=?", (d.isoformat(), d.isoformat())).fetchone()
        return Decimal(r["mult"]) if r else Decimal(1)

    def quote(self, check_in: dt.date, check_out: dt.date, plan: str, items: list[tuple], promo: str | None,
              pct: int) -> dict:
        n = (check_out - check_in).days
        out_items, net, tax = [], Decimal(0), Decimal(0)
        for rt, guests in items:
            nightly, charge = [], Decimal(0)
            for i in range(n):
                d = check_in + dt.timedelta(days=i)
                wk = Decimal("1.20") if d.weekday() in (4, 5) else Decimal(1)
                amount = rnd(Decimal(rt["base_rate"]) * self.multiplier(d) * wk) + Decimal(25) * max(0, guests - 2)
                nightly.append({"date": d.isoformat(), "amount": num(amount)})
                charge += amount
            disc = rnd(charge * PLANS[plan])
            t = Decimal("2.50") * guests * n
            net += charge - disc
            tax += t
            out_items.append({"roomType": rt["code"], "guests": guests, "nightly": nightly, "roomCharge": num(charge),
                              "planDiscount": num(disc), "touristTax": num(t)})
        promo_disc = rnd(net * pct / 100)
        revenue = net - promo_disc
        return {"checkIn": check_in.isoformat(), "checkOut": check_out.isoformat(), "nights": n, "ratePlan": plan,
                "promoCode": promo, "items": out_items, "promoDiscount": num(promo_disc), "roomRevenue": num(revenue),
                "touristTax": num(tax), "total": num(revenue + tax)}

    # ---------- inventory ----------
    def active_holds(self):
        return [h for h in self.db.execute("SELECT * FROM holds WHERE status='held'").fetchall()
                if dt.datetime.fromisoformat(h["expires_at"].replace("Z", "+00:00")) > self.now()]

    def usage(self, code: str, night: dt.date, exclude_res: int | None = None) -> int:
        used = 0
        sources = [json.loads(h["quote"]) for h in self.active_holds()]
        sources += [json.loads(r["quote"]) for r in self.db.execute(
            "SELECT * FROM reservations WHERE status='confirmed' AND id IS NOT ?", (exclude_res,)).fetchall()]
        for q in sources:
            if dt.date.fromisoformat(q["checkIn"]) <= night < dt.date.fromisoformat(q["checkOut"]):
                used += sum(1 for it in q["items"] if it["roomType"] == code)
        return used

    def check_availability(self, check_in, check_out, items, exclude_res=None) -> None:
        wanted: dict[str, int] = {}
        types = {}
        for rt, _ in items:
            wanted[rt["code"]] = wanted.get(rt["code"], 0) + 1
            types[rt["code"]] = rt
        for i in range((check_out - check_in).days):
            night = check_in + dt.timedelta(days=i)
            for code, count in wanted.items():
                rt = types[code]
                sellable = rt["inventory"] * (100 + rt["overbooking"]) // 100
                if self.usage(code, night, exclude_res) + count > sellable:
                    raise ApiError(409, "NO_AVAILABILITY")

    def check_dates(self, b: dict) -> tuple[dt.date, dt.date]:
        ci, co = pdate(b.get("checkIn")), pdate(b.get("checkOut"))
        n = (co - ci).days
        if not (1 <= n <= 30) or ci < self.today():
            raise bad()
        return ci, co

    # ---------- holds ----------
    def create_hold(self, user: str, b: dict) -> dict:
        ci, co = self.check_dates(b)
        plan, items_in, promo = b.get("ratePlan"), b.get("items"), b.get("promoCode")
        if plan not in PLANS or not isinstance(items_in, list) or not 1 <= len(items_in) <= 5:
            raise bad()
        if promo is not None and not isinstance(promo, str):
            raise bad()
        for it in items_in:
            if not isinstance(it, dict):
                raise bad()
            integer(it.get("guests"), 1)
        items = []
        for it in items_in:
            rt = self.db.execute("SELECT * FROM room_types WHERE code=?", (it.get("roomType"),)).fetchone()
            if not rt:
                raise ApiError(404, "NOT_FOUND")
            items.append((rt, it["guests"]))
        if any(g > rt["capacity"] for rt, g in items):
            raise bad()
        n = (co - ci).days
        if plan == "LONGSTAY" and n < 7:
            raise ApiError(409, "RATE_PLAN_NOT_ELIGIBLE")
        pct = 0
        if promo is not None:
            p = self.db.execute("SELECT * FROM promos WHERE code=?", (promo,)).fetchone()
            today = self.today().isoformat()
            if not p or not p["valid_from"] <= today <= p["valid_to"] or n < p["min_nights"] or \
                    self.promo_uses(promo) >= p["max_uses"]:
                raise ApiError(409, "PROMO_INVALID")
            pct = p["percent"]
        self.check_availability(ci, co, items)
        q = self.quote(ci, co, plan, items, promo, pct)
        expires = self.now() + dt.timedelta(minutes=15)
        cur = self.db.execute("INSERT INTO holds (user_id,status,expires_at,quote,promo) VALUES (?, 'held', ?, ?, ?)",
                              (user, iso(expires), json.dumps(q), promo))
        self.db.commit()
        return self.hold_json(self.db.execute("SELECT * FROM holds WHERE id=?", (cur.lastrowid,)).fetchone())

    def promo_uses(self, code: str) -> int:
        holds = sum(1 for h in self.active_holds() if h["promo"] == code)
        res = self.db.execute("SELECT COUNT(*) FROM reservations WHERE promo=? AND NOT (status='cancelled' AND fee='0')",
                              (code,)).fetchone()[0]
        return holds + res

    def hold_status(self, h) -> str:
        if h["status"] == "held" and dt.datetime.fromisoformat(h["expires_at"].replace("Z", "+00:00")) <= self.now():
            return "expired"
        return h["status"]

    def hold_json(self, h) -> dict:
        return {"id": h["id"], "status": self.hold_status(h), "userId": h["user_id"], "expiresAt": h["expires_at"],
                "quote": json.loads(h["quote"])}

    def visible(self, table: str, user: str, role: str, key: str):
        if not key.isdigit():
            raise ApiError(404, "NOT_FOUND")
        row = self.db.execute(f"SELECT * FROM {table} WHERE id=?", (int(key),)).fetchone()
        if not row or (role != "admin" and row["user_id"] != user):
            raise ApiError(404, "NOT_FOUND")
        return row

    def release(self, h) -> None:
        st = self.hold_status(h)
        if st == "confirmed":
            raise ApiError(409, "ALREADY_CONFIRMED")
        if st != "held":
            raise ApiError(409, "HOLD_EXPIRED")
        self.db.execute("UPDATE holds SET status='released' WHERE id=?", (h["id"],))
        self.db.commit()

    def confirm(self, h, b: dict) -> dict:
        name = text(b.get("guestName"), 1, 100)
        st = self.hold_status(h)
        if st == "confirmed":
            raise ApiError(409, "ALREADY_CONFIRMED")
        if st != "held":
            raise ApiError(409, "HOLD_EXPIRED")
        q = json.loads(h["quote"])
        pct = 0
        if h["promo"]:
            pct = self.db.execute("SELECT percent FROM promos WHERE code=?", (h["promo"],)).fetchone()[0]
        self.db.execute("UPDATE holds SET status='confirmed' WHERE id=?", (h["id"],))
        cur = self.db.execute("INSERT INTO reservations (hold_id,user_id,guest_name,status,quote,promo,promo_percent,"
                              "fee,refund) VALUES (?,?,?, 'confirmed', ?,?,?, '0','0')",
                              (h["id"], h["user_id"], name, json.dumps(q), h["promo"], pct))
        self.db.commit()
        return self.res_json(self.db.execute("SELECT * FROM reservations WHERE id=?", (cur.lastrowid,)).fetchone())

    # ---------- reservations ----------
    def res_json(self, r) -> dict:
        q = json.loads(r["quote"])
        return {**q, "id": r["id"], "holdId": r["hold_id"], "userId": r["user_id"], "guestName": r["guest_name"],
                "status": r["status"], "cancellationFee": num(r["fee"]), "refund": num(r["refund"])}

    def deadline(self, plan: str, check_in: dt.date) -> dt.datetime | None:
        if plan == "FLEX":
            return local_to_utc(check_in - dt.timedelta(days=1), 18)
        if plan == "LONGSTAY":
            return local_to_utc(check_in - dt.timedelta(days=14), 0)
        return None

    def cancel(self, r) -> dict:
        if r["status"] == "cancelled":
            raise ApiError(409, "ALREADY_CANCELLED")
        q = json.loads(r["quote"])
        ci = dt.date.fromisoformat(q["checkIn"])
        if self.today() >= ci:
            raise ApiError(409, "ALREADY_STARTED")
        revenue = Decimal(str(q["roomRevenue"]))
        plan, now = q["ratePlan"], self.now()
        if plan == "NONREF":
            fee = revenue
        elif now < self.deadline(plan, ci):
            fee = Decimal(0)
        elif plan == "FLEX":
            first = sum(Decimal(str(it["nightly"][0]["amount"])) for it in q["items"])
            fee = rnd(first * (1 - Decimal(r["promo_percent"]) / 100))
        else:
            fee = rnd(revenue * Decimal("0.30"))
        refund = Decimal(str(q["total"])) - fee
        self.db.execute("UPDATE reservations SET status='cancelled', fee=?, refund=? WHERE id=?",
                        (str(rnd(fee)) if fee else "0", str(rnd(refund)), r["id"]))
        self.db.commit()
        return self.res_json(self.db.execute("SELECT * FROM reservations WHERE id=?", (r["id"],)).fetchone())

    def modify(self, r, b: dict) -> dict:
        if r["status"] == "cancelled":
            raise ApiError(409, "ALREADY_CANCELLED")
        q = json.loads(r["quote"])
        plan = q["ratePlan"]
        if plan == "NONREF":
            raise ApiError(409, "NOT_MODIFIABLE")
        if self.now() >= self.deadline(plan, dt.date.fromisoformat(q["checkIn"])):
            raise ApiError(409, "DEADLINE_PASSED")
        ci, co = self.check_dates(b)
        if plan == "LONGSTAY" and (co - ci).days < 7:
            raise ApiError(409, "RATE_PLAN_NOT_ELIGIBLE")
        items = []
        for it in q["items"]:
            rt = self.db.execute("SELECT * FROM room_types WHERE code=?", (it["roomType"],)).fetchone()
            items.append((rt, it["guests"]))
        self.check_availability(ci, co, items, exclude_res=r["id"])
        new = self.quote(ci, co, plan, items, q["promoCode"], r["promo_percent"])
        self.db.execute("UPDATE reservations SET quote=? WHERE id=?", (json.dumps(new), r["id"]))
        self.db.commit()
        out = self.res_json(self.db.execute("SELECT * FROM reservations WHERE id=?", (r["id"],)).fetchone())
        out["priceDifference"] = num(Decimal(str(new["total"])) - Decimal(str(q["total"])))
        return out

    # ---------- report ----------
    def report(self, query: dict) -> dict:
        f, t = pdate(query.get("from")), pdate(query.get("to"))
        days = (t - f).days + 1
        if f > t or days > 92:
            raise bad()
        types = {r["code"]: r for r in self.db.execute("SELECT * FROM room_types ORDER BY code").fetchall()}
        by = {c: {"n": 0, "rev": Decimal(0)} for c in types}
        fees = Decimal(0)
        for r in self.db.execute("SELECT * FROM reservations").fetchall():
            q = json.loads(r["quote"])
            if r["status"] == "cancelled":
                if Decimal(r["fee"]) > 0 and f <= dt.date.fromisoformat(q["checkIn"]) <= t:
                    fees += Decimal(r["fee"])
                continue
            entries = [(it["roomType"], dt.date.fromisoformat(n["date"]), Decimal(str(n["amount"])))
                       for it in q["items"] for n in it["nightly"]]
            gross = sum(a for _, _, a in entries)
            revenue = Decimal(str(q["roomRevenue"]))
            allocated = [rnd(a * revenue / gross) for _, _, a in entries[:-1]]
            allocated.append(revenue - sum(allocated))
            for (code, d, _), rev in zip(entries, allocated):
                if f <= d <= t:
                    by[code]["n"] += 1
                    by[code]["rev"] += rev
        sold = sum(v["n"] for v in by.values())
        revenue = sum(v["rev"] for v in by.values())
        return {"from": f.isoformat(), "to": t.isoformat(), "roomNightsSold": sold, "roomRevenue": num(revenue),
                "cancellationFees": num(fees), "adr": num(rnd(revenue / sold)) if sold else 0,
                "byRoomType": {c: {"roomNightsSold": v["n"], "roomRevenue": num(v["rev"]),
                                   "occupancy": float((Decimal(100 * v["n"]) / (types[c]["inventory"] * days))
                                                      .quantize(TENTH, rounding=ROUND_HALF_UP))}
                               for c, v in by.items()}}


def make_handler(eng: Engine):
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *args):
            pass

        def send(self, status: int, body=None) -> None:
            data = json.dumps(body).encode() if body is not None else b""
            self.send_response(status)
            if body is not None:
                self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def body(self) -> dict:
            length = int(self.headers.get("Content-Length") or 0)
            try:
                data = json.loads(self.rfile.read(length) if length else b"null", parse_float=Decimal)
            except (ValueError, UnicodeDecodeError):
                raise bad() from None
            if not isinstance(data, dict):
                raise bad()
            return data

        def auth(self):
            u = USERS.get(self.headers.get("X-User-Token") or "")
            if not u:
                raise ApiError(401, "UNAUTHORIZED")
            return u

        def admin(self):
            u = self.auth()
            if u[1] != "admin":
                raise ApiError(403, "FORBIDDEN")
            return u

        def handle_any(self, method: str) -> None:
            url = urlparse(self.path)
            query = {k: v[0] for k, v in parse_qs(url.query).items()}
            p = [x for x in url.path.split("/") if x]
            try:
                if method == "GET" and p == ["health"]:
                    return self.send(200, {"status": "ok"})
                with eng.lock:
                    status, body = self.route(method, p, query)
                self.send(status, body)
            except ApiError as e:
                self.send(e.status, {"error": e.code})

        def route(self, m, p, q):
            if p == ["test", "clock"]:
                if m == "PUT":
                    now = self.body().get("now")
                    if not isinstance(now, str) or not TS_RE.match(now):
                        raise bad()
                    eng.fixed = dt.datetime.fromisoformat(now.replace("Z", "+00:00"))
                    return 204, None
                if m == "DELETE":
                    eng.fixed = None
                    return 204, None
            if p == ["room-types"]:
                if m == "POST":
                    self.admin()
                    return 201, eng.add_room_type(self.body())
                if m == "GET":
                    self.auth()
                    return 200, [eng.room_type_json(r) for r in
                                 eng.db.execute("SELECT * FROM room_types ORDER BY code").fetchall()]
            if p == ["seasons"] and m == "POST":
                self.admin()
                return 201, eng.add_season(self.body())
            if p == ["promo-codes"] and m == "POST":
                self.admin()
                return 201, eng.add_promo(self.body())
            if p == ["holds"] and m == "POST":
                user, _ = self.auth()
                return 201, eng.create_hold(user, self.body())
            if len(p) == 2 and p[0] == "holds":
                user, role = self.auth()
                h = eng.visible("holds", user, role, p[1])
                if m == "GET":
                    return 200, eng.hold_json(h)
                if m == "DELETE":
                    eng.release(h)
                    return 204, None
            if len(p) == 3 and p[0] == "holds" and p[2] == "confirm" and m == "POST":
                user, role = self.auth()
                h = eng.visible("holds", user, role, p[1])
                return 201, eng.confirm(h, self.body())
            if p == ["reservations"] and m == "GET":
                user, role = self.auth()
                rows = eng.db.execute("SELECT * FROM reservations" + ("" if role == "admin" else " WHERE user_id=?"),
                                      () if role == "admin" else (user,)).fetchall()
                out = [eng.res_json(r) for r in rows]
                return 200, sorted(out, key=lambda r: (r["checkIn"], r["id"]))
            if len(p) == 2 and p[0] == "reservations":
                user, role = self.auth()
                r = eng.visible("reservations", user, role, p[1])
                if m == "GET":
                    return 200, eng.res_json(r)
                if m == "PATCH":
                    return 200, eng.modify(r, self.body())
            if len(p) == 3 and p[0] == "reservations" and p[2] == "cancel" and m == "POST":
                user, role = self.auth()
                return 200, eng.cancel(eng.visible("reservations", user, role, p[1]))
            if p == ["reports", "revenue"] and m == "GET":
                self.admin()
                return 200, eng.report(q)
            raise ApiError(404, "NOT_FOUND")

        def do_GET(self):
            self.handle_any("GET")

        def do_POST(self):
            self.handle_any("POST")

        def do_PUT(self):
            self.handle_any("PUT")

        def do_PATCH(self):
            self.handle_any("PATCH")

        def do_DELETE(self):
            self.handle_any("DELETE")

    return Handler


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, required=True)
    ap.add_argument("--db", required=True)
    a = ap.parse_args()
    ThreadingHTTPServer(("127.0.0.1", a.port), make_handler(Engine(a.db))).serve_forever()


if __name__ == "__main__":
    main()
