#!/usr/bin/env python3
"""Reference implementation of the DeskBooking API brief (stdlib only).

It exists only to check the hidden acceptance suite itself (`bench.py selftest`): every hidden test must pass
against it. It is never shown to the agents under test and is not the expected .NET solution.

  python reference_app.py --port 5055 --db /tmp/ref.db
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import sqlite3
import threading
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

USERS = {"token-alice": ("alice", "member"), "token-bob": ("bob", "member"), "token-admin": ("admin", "admin")}
ZONES = ("quiet", "open", "meeting")
CODE_RE = re.compile(r"^[A-Z]-[0-9]{2}$")
TS_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d+)?Z$")
CENT = Decimal("0.01")


class ApiError(Exception):
    def __init__(self, status: int, code: str):
        super().__init__(code)
        self.status, self.code = status, code


def money(value: Decimal) -> Decimal:
    return value.quantize(CENT, rounding=ROUND_HALF_UP)  # half away from zero for positive values


def num(value: Decimal) -> float | int:
    value = money(value)
    return int(value) if value == value.to_integral_value() else float(value)


def iso(ts: dt.datetime) -> str:
    return ts.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_ts(value) -> dt.datetime:
    if not isinstance(value, str) or not TS_RE.match(value):
        raise ApiError(400, "VALIDATION_ERROR")
    try:
        return dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        raise ApiError(400, "VALIDATION_ERROR") from None


def valid_rate(value) -> Decimal:
    if isinstance(value, bool) or not isinstance(value, (int, Decimal)):
        raise ApiError(400, "VALIDATION_ERROR")
    rate = Decimal(value)
    if rate <= 0 or rate > 500 or rate.as_tuple().exponent < -2 and rate != money(rate):
        raise ApiError(400, "VALIDATION_ERROR")
    return rate


class Store:
    def __init__(self, path: str):
        self.lock = threading.Lock()
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(
            "CREATE TABLE IF NOT EXISTS desks (id INTEGER PRIMARY KEY, code TEXT UNIQUE, zone TEXT, rate TEXT);"
            "CREATE TABLE IF NOT EXISTS bookings (id INTEGER PRIMARY KEY, desk_id INTEGER, user_id TEXT,"
            " start TEXT, end TEXT, price TEXT, status TEXT, fee TEXT);")
        self.db.commit()

    # desks
    def desk_json(self, row) -> dict:
        return {"id": row["id"], "code": row["code"], "zone": row["zone"], "hourlyRate": num(Decimal(row["rate"]))}

    def add_desk(self, code, zone, rate) -> dict:
        if not isinstance(code, str) or not CODE_RE.match(code) or zone not in ZONES:
            raise ApiError(400, "VALIDATION_ERROR")
        rate = valid_rate(rate)
        if self.db.execute("SELECT 1 FROM desks WHERE code=?", (code,)).fetchone():
            raise ApiError(409, "DUPLICATE_CODE")
        cur = self.db.execute("INSERT INTO desks (code, zone, rate) VALUES (?,?,?)", (code, zone, str(rate)))
        self.db.commit()
        return self.desk_json(self.db.execute("SELECT * FROM desks WHERE id=?", (cur.lastrowid,)).fetchone())

    # bookings
    def booking_json(self, row) -> dict:
        return {"id": row["id"], "deskId": row["desk_id"], "userId": row["user_id"], "start": row["start"],
                "end": row["end"], "price": num(Decimal(row["price"])), "status": row["status"],
                "cancellationFee": num(Decimal(row["fee"]))}

    def add_booking(self, user: str, body: dict) -> dict:
        desk_id = body.get("deskId")
        start, end = parse_ts(body.get("start")), parse_ts(body.get("end"))
        if isinstance(desk_id, bool) or not isinstance(desk_id, int):
            raise ApiError(400, "VALIDATION_ERROR")
        now = dt.datetime.now(dt.timezone.utc)
        minutes = (end - start).total_seconds() / 60
        aligned = all(t.minute in (0, 30) and t.second == 0 and t.microsecond == 0 for t in (start, end))
        if not (start < end and aligned and 30 <= minutes <= 480 and start >= now):
            raise ApiError(400, "VALIDATION_ERROR")
        desk = self.db.execute("SELECT * FROM desks WHERE id=?", (desk_id,)).fetchone()
        if not desk:
            raise ApiError(404, "NOT_FOUND")
        s, e = iso(start), iso(end)
        if self.db.execute("SELECT 1 FROM bookings WHERE desk_id=? AND status='active' AND start<? AND end>?",
                           (desk_id, e, s)).fetchone():
            raise ApiError(409, "DESK_TAKEN")
        day = s[:10]
        count = self.db.execute("SELECT COUNT(*) FROM bookings WHERE user_id=? AND status='active' AND "
                                "substr(start,1,10)=?", (user, day)).fetchone()[0]
        if count >= 3:
            raise ApiError(409, "LIMIT_REACHED")
        hours = Decimal(int(minutes)) / Decimal(60)
        billed = max(hours, Decimal(1)) if desk["zone"] == "meeting" else hours
        price = Decimal(desk["rate"]) * billed
        if hours >= 6:
            price = price * Decimal("0.8")
        cur = self.db.execute("INSERT INTO bookings (desk_id,user_id,start,end,price,status,fee) "
                              "VALUES (?,?,?,?,?, 'active', '0')", (desk_id, user, s, e, str(money(price))))
        self.db.commit()
        return self.booking_json(self.db.execute("SELECT * FROM bookings WHERE id=?", (cur.lastrowid,)).fetchone())

    def visible_booking(self, user: str, role: str, booking_id: str):
        if not booking_id.isdigit():
            raise ApiError(404, "NOT_FOUND")
        row = self.db.execute("SELECT * FROM bookings WHERE id=?", (int(booking_id),)).fetchone()
        if not row or (role != "admin" and row["user_id"] != user):
            raise ApiError(404, "NOT_FOUND")
        return row

    def cancel(self, user: str, role: str, booking_id: str) -> dict:
        row = self.visible_booking(user, role, booking_id)
        if row["status"] == "cancelled":
            raise ApiError(409, "ALREADY_CANCELLED")
        start = parse_ts(row["start"])
        now = dt.datetime.now(dt.timezone.utc)
        if start <= now:
            raise ApiError(409, "ALREADY_STARTED")
        fee = money(Decimal(row["price"]) * Decimal("0.5")) if start - now < dt.timedelta(hours=24) else Decimal(0)
        self.db.execute("UPDATE bookings SET status='cancelled', fee=? WHERE id=?", (str(fee), row["id"]))
        self.db.commit()
        return self.booking_json(self.db.execute("SELECT * FROM bookings WHERE id=?", (row["id"],)).fetchone())


def make_handler(store: Store):
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *args):  # quiet
            pass

        def send(self, status: int, body) -> None:
            data = json.dumps(body).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def body_bytes(self) -> bytes:
            length = int(self.headers.get("Content-Length") or 0)
            return self.rfile.read(length) if length else b""

        def json_body(self) -> dict:
            try:
                data = json.loads(self.body_bytes() or b"null", parse_float=Decimal)
            except (ValueError, UnicodeDecodeError):
                raise ApiError(400, "VALIDATION_ERROR") from None
            if not isinstance(data, dict):
                raise ApiError(400, "VALIDATION_ERROR")
            return data

        def auth(self):
            user = USERS.get(self.headers.get("X-User-Token") or "")
            if not user:
                raise ApiError(401, "UNAUTHORIZED")
            return user

        def admin(self):
            user, role = self.auth()
            if role != "admin":
                raise ApiError(403, "FORBIDDEN")
            return user, role

        def handle_any(self, method: str) -> None:
            url = urlparse(self.path)
            query = {k: v[0] for k, v in parse_qs(url.query).items()}
            parts = [p for p in url.path.split("/") if p]
            try:
                if method == "GET" and parts == ["health"]:
                    return self.send(200, {"status": "ok"})
                with store.lock:
                    status, body = self.route(method, parts, query)
                self.send(status, body)
            except ApiError as e:
                self.send(e.status, {"error": e.code})

        def route(self, method, parts, query):
            if parts == ["desks"] and method == "POST":
                self.admin()
                b = self.json_body()
                return 201, store.add_desk(b.get("code"), b.get("zone"), b.get("hourlyRate"))
            if parts == ["desks"] and method == "GET":
                self.auth()
                zone = query.get("zone")
                if zone is not None and zone not in ZONES:
                    raise ApiError(400, "VALIDATION_ERROR")
                rows = store.db.execute("SELECT * FROM desks" + (" WHERE zone=?" if zone else "") + " ORDER BY code",
                                        (zone,) if zone else ()).fetchall()
                return 200, [store.desk_json(r) for r in rows]
            if parts == ["desks", "import"] and method == "POST":
                self.admin()
                return 200, self.import_csv(self.body_bytes().decode("utf-8", "replace"))
            if parts == ["bookings"] and method == "POST":
                user, _ = self.auth()
                return 201, store.add_booking(user, self.json_body())
            if parts == ["bookings"] and method == "GET":
                user, role = self.auth()
                wanted = query.get("userId")
                if role != "admin" and wanted not in (None, user):
                    raise ApiError(403, "FORBIDDEN")
                if role != "admin":
                    wanted = user
                rows = store.db.execute("SELECT * FROM bookings" + (" WHERE user_id=?" if wanted else "")
                                        + " ORDER BY start, id", (wanted,) if wanted else ()).fetchall()
                return 200, [store.booking_json(r) for r in rows]
            if len(parts) == 2 and parts[0] == "bookings" and method == "GET":
                user, role = self.auth()
                return 200, store.booking_json(store.visible_booking(user, role, parts[1]))
            if len(parts) == 3 and parts[0] == "bookings" and parts[2] == "cancel" and method == "POST":
                user, role = self.auth()
                return 200, store.cancel(user, role, parts[1])
            if parts == ["reports", "revenue"] and method == "GET":
                self.admin()
                return 200, self.revenue(query)
            raise ApiError(404, "NOT_FOUND")

        def import_csv(self, text: str) -> dict:
            lines = text.replace("\r\n", "\n").split("\n")
            if not lines or lines[0].strip() != "code,zone,hourlyRate":
                raise ApiError(400, "VALIDATION_ERROR")
            imported, errors, seen = 0, [], set()
            for number, line in enumerate(lines[1:], start=2):
                if not line.strip():
                    continue
                fields = line.split(",")
                try:
                    if len(fields) != 3:
                        raise ApiError(400, "VALIDATION_ERROR")
                    code, zone, rate_text = (f.strip() for f in fields)
                    try:
                        rate = Decimal(rate_text)
                    except InvalidOperation:
                        raise ApiError(400, "VALIDATION_ERROR") from None
                    if code in seen:
                        raise ApiError(409, "DUPLICATE_CODE")
                    store.add_desk(code, zone, rate)
                    seen.add(code)
                    imported += 1
                except ApiError as e:
                    if e.code == "DUPLICATE_CODE":
                        seen.add(fields[0].strip())
                    errors.append({"line": number, "error": e.code})
            return {"imported": imported, "errors": errors}

        def revenue(self, query: dict) -> dict:
            try:
                start = dt.date.fromisoformat(query.get("from", ""))
                end = dt.date.fromisoformat(query.get("to", ""))
            except ValueError:
                raise ApiError(400, "VALIDATION_ERROR") from None
            if start > end:
                raise ApiError(400, "VALIDATION_ERROR")
            rows = store.db.execute("SELECT b.*, d.zone FROM bookings b JOIN desks d ON d.id=b.desk_id "
                                    "WHERE substr(b.start,1,10) BETWEEN ? AND ?",
                                    (start.isoformat(), end.isoformat())).fetchall()
            by_zone = {z: Decimal(0) for z in ZONES}
            count = 0
            for r in rows:
                amount = Decimal(r["price"]) if r["status"] == "active" else Decimal(r["fee"])
                count += r["status"] == "active"
                by_zone[r["zone"]] += amount
            return {"from": start.isoformat(), "to": end.isoformat(), "bookings": count,
                    "revenue": num(sum(by_zone.values())), "byZone": {z: num(v) for z, v in by_zone.items()}}

        def do_GET(self):
            self.handle_any("GET")

        def do_POST(self):
            self.handle_any("POST")

    return Handler


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--port", type=int, required=True)
    p.add_argument("--db", required=True)
    a = p.parse_args()
    server = ThreadingHTTPServer(("127.0.0.1", a.port), make_handler(Store(a.db)))
    server.serve_forever()


if __name__ == "__main__":
    main()
