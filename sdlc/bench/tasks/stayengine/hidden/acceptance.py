"""Hidden acceptance suite for the StayEngine brief (black-box over HTTP, stdlib only).

The agents never see this file. `bench.py` starts the built application with an empty database and
APP_TEST_CLOCK=1, then calls `run_suite(base_url, restart)`. Every test sets the clock itself, creates its own room
types and promo codes, and books inside its own 6-week window of dates (seasons are global, windows never overlap), so
one failure does not cascade into others. Expected amounts are worked out by hand in the comments.
"""
from __future__ import annotations

import datetime as dt
import json
import threading
import time
import urllib.error
import urllib.request
from decimal import ROUND_HALF_UP, Decimal
from typing import Callable

ADMIN, ANNA, BEN = "token-admin", "token-anna", "token-ben"
TESTS: list[tuple[str, str, int, Callable]] = []
UTC = dt.timezone.utc
D = dt.timedelta


def test(category: str, weight: int = 1):
    def register(fn):
        TESTS.append((fn.__name__, category, weight, fn))
        return fn
    return register


class Fail(AssertionError):
    pass


# ---------------------------------------------------------------- Europe/Warsaw (EU rule, no tzdata)

def _last_sunday(year: int, month: int) -> dt.date:
    d = dt.date(year, month + 1, 1) - D(days=1)
    return d - D(days=(d.weekday() + 1) % 7)


def _offset(instant: dt.datetime) -> int:
    start = dt.datetime.combine(_last_sunday(instant.year, 3), dt.time(1), UTC)
    end = dt.datetime.combine(_last_sunday(instant.year, 10), dt.time(1), UTC)
    return 2 if start <= instant < end else 1


def local_to_utc(day: dt.date, hour: int, minute: int = 0) -> dt.datetime:
    wall = dt.datetime.combine(day, dt.time(hour, minute), UTC)
    for off in (2, 1):
        if _offset(wall - D(hours=off)) == off:
            return wall - D(hours=off)
    return wall - D(hours=1)


def z(t: dt.datetime) -> str:
    return t.strftime("%Y-%m-%dT%H:%M:%SZ")


def r2(v) -> Decimal:
    return Decimal(str(v)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


class Api:
    def __init__(self, base: str):
        self.base = base.rstrip("/")
        self._code = 0
        self._win = 0
        self._promo = 0
        self.lock = threading.Lock()

    # ----- unique data -----
    def code(self) -> str:
        with self.lock:
            n = self._code
            self._code += 1
        return "".join(chr(ord("A") + (n // 26 ** i) % 26) for i in (2, 1, 0))

    def window(self) -> dt.date:
        """A Monday; the test owns the dates window .. window + 41 days."""
        with self.lock:
            n = self._win
            self._win += 1
        return dt.date(2034, 1, 2) + D(weeks=6 * n)

    def promo_code(self) -> str:
        with self.lock:
            self._promo += 1
            return f"PROMO{self._promo:04d}"

    # ----- HTTP -----
    def call(self, method: str, path: str, token: str | None = None, body=None, raw: bytes | None = None,
             timeout: float = 30) -> tuple[int, object]:
        data = raw if raw is not None else (json.dumps(body).encode() if body is not None else None)
        req = urllib.request.Request(self.base + path, data=data, method=method)
        if data is not None:
            req.add_header("Content-Type", "application/json")
        if token:
            req.add_header("X-User-Token", token)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                status, text = r.status, r.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as e:
            status, text = e.code, e.read().decode("utf-8", "replace")
        try:
            return status, json.loads(text) if text.strip() else None
        except ValueError:
            return status, text

    def clock(self, instant: dt.datetime) -> None:
        status, body = self.call("PUT", "/test/clock", body={"now": z(instant)})
        if status not in (200, 204):
            raise Fail(f"PUT /test/clock answered {status}: {str(body)[:120]}")

    def room(self, base_rate="100", inventory=5, capacity=2, overbooking=0) -> str:
        code = self.code()
        status, body = self.call("POST", "/room-types", ADMIN, raw=(
            f'{{"code":"{code}","name":"Room {code}","capacity":{capacity},"inventory":{inventory},'
            f'"baseRate":{base_rate},"overbookingPercent":{overbooking}}}').encode())
        expect(status, body, 201)
        return code

    def season(self, start: dt.date, end: dt.date, mult: str) -> None:
        status, body = self.call("POST", "/seasons", ADMIN, raw=(
            f'{{"name":"S","from":"{start}","to":"{end}","multiplier":{mult}}}').encode())
        expect(status, body, 201)

    def promo(self, percent: int, valid_from: dt.date, valid_to: dt.date, min_nights=1, max_uses=100) -> str:
        code = self.promo_code()
        status, body = self.call("POST", "/promo-codes", ADMIN, {
            "code": code, "percent": percent, "validFrom": str(valid_from), "validTo": str(valid_to),
            "minNights": min_nights, "maxUses": max_uses})
        expect(status, body, 201)
        return code

    def hold(self, token: str, check_in: dt.date, check_out: dt.date, items: list, plan="FLEX", promo=None):
        body = {"checkIn": str(check_in), "checkOut": str(check_out), "ratePlan": plan,
                "items": [{"roomType": c, "guests": g} for c, g in items]}
        if promo is not None:
            body["promoCode"] = promo
        return self.call("POST", "/holds", token, body)

    def book(self, token: str, check_in: dt.date, check_out: dt.date, items: list, plan="FLEX", promo=None) -> dict:
        status, h = self.hold(token, check_in, check_out, items, plan, promo)
        expect(status, h, 201)
        status, r = self.call("POST", f"/holds/{h['id']}/confirm", token, {"guestName": "Guest Name"})
        expect(status, r, 201)
        return r


def expect(status: int, body, want: int, error: str | None = None) -> None:
    if status != want:
        raise Fail(f"expected HTTP {want}{' ' + error if error else ''}, got {status}: {str(body)[:240]}")
    if error is not None and not (isinstance(body, dict) and body.get("error") == error):
        raise Fail(f"expected error {error}, got body {str(body)[:240]}")


def same(actual, expected, what: str) -> None:
    try:
        ok = Decimal(str(actual)) == Decimal(str(expected))
    except Exception:
        ok = False
    if not ok:
        raise Fail(f"{what}: expected {expected}, got {actual!r}")


def at(day: dt.date, hh: int = 10, mm: int = 0, ss: int = 0) -> dt.datetime:
    return dt.datetime(day.year, day.month, day.day, hh, mm, ss, tzinfo=UTC)


def start(api: Api) -> dt.date:
    """Own window and a clock 10 days before it."""
    w = api.window()
    api.clock(at(w - D(days=10)))
    return w


# ================================================================ contract

@test("contract")
def health(api: Api):
    status, body = api.call("GET", "/health")
    expect(status, body, 200)
    if body != {"status": "ok"}:
        raise Fail(f"body {body}")


@test("contract")
def test_clock_route(api: Api):
    expect(*api.call("PUT", "/test/clock", body={"now": "2031-01-01T10:00:00Z"}), 204)


@test("contract")
def room_type_shape_and_listing(api: Api):
    start(api)
    code = api.code()
    status, body = api.call("POST", "/room-types", ADMIN, raw=(
        f'{{"code":"{code}","name":"Twin","capacity":3,"inventory":7,"baseRate":250.50,"overbookingPercent":5}}')
        .encode())
    expect(status, body, 201)
    if not isinstance(body.get("id"), int):
        raise Fail("id")
    for k, v in (("code", code), ("name", "Twin"), ("capacity", 3), ("inventory", 7), ("overbookingPercent", 5)):
        if body.get(k) != v:
            raise Fail(f"{k}: {body.get(k)!r}")
    same(body.get("baseRate"), "250.5", "baseRate")
    status, lst = api.call("GET", "/room-types", BEN)
    expect(status, lst, 200)
    codes = [r["code"] for r in lst]
    if code not in codes or codes != sorted(codes):
        raise Fail("listing not sorted by code or missing")


@test("contract", 2)
def hold_and_reservation_shape(api: Api):
    w = start(api)
    room = api.room("300", capacity=2)
    now = at(w - D(days=10))
    status, h = api.hold(ANNA, w, w + D(days=2), [(room, 2)])  # Mon, Tue: 300 + 300
    expect(status, h, 201)
    if h.get("status") != "held" or h.get("userId") != "anna" or h.get("expiresAt") != z(now + D(minutes=15)):
        raise Fail(f"hold fields {({k: h.get(k) for k in ('status', 'userId', 'expiresAt')})}")
    q = h.get("quote") or {}
    for k, v in (("checkIn", str(w)), ("checkOut", str(w + D(days=2))), ("nights", 2), ("ratePlan", "FLEX"),
                 ("promoCode", None)):
        if q.get(k) != v:
            raise Fail(f"quote.{k}: {q.get(k)!r}")
    it = (q.get("items") or [{}])[0]
    if it.get("roomType") != room or it.get("guests") != 2 or [n.get("date") for n in it.get("nightly", [])] != \
            [str(w), str(w + D(days=1))]:
        raise Fail(f"item {it}")
    for k, v in (("roomCharge", 600), ("planDiscount", 0), ("touristTax", 10)):
        same(it.get(k), v, f"item.{k}")
    for k, v in (("promoDiscount", 0), ("roomRevenue", 600), ("touristTax", 10), ("total", 610)):
        same(q.get(k), v, f"quote.{k}")
    status, r = api.call("POST", f"/holds/{h['id']}/confirm", ANNA, {"guestName": "Anna Nowak"})
    expect(status, r, 201)
    for k, v in (("holdId", h["id"]), ("userId", "anna"), ("guestName", "Anna Nowak"), ("status", "confirmed"),
                 ("checkIn", str(w)), ("ratePlan", "FLEX")):
        if r.get(k) != v:
            raise Fail(f"reservation.{k}: {r.get(k)!r}")
    for k, v in (("total", 610), ("cancellationFee", 0), ("refund", 0), ("roomRevenue", 600)):
        same(r.get(k), v, f"reservation.{k}")
    status, h2 = api.call("GET", f"/holds/{h['id']}", ANNA)
    expect(status, h2, 200)
    if h2.get("status") != "confirmed":
        raise Fail(f"hold status after confirm: {h2.get('status')}")


# ================================================================ auth

@test("auth")
def missing_or_unknown_token(api: Api):
    expect(*api.call("GET", "/room-types"), 401, "UNAUTHORIZED")
    expect(*api.call("GET", "/reservations", "token-mallory"), 401, "UNAUTHORIZED")


@test("auth")
def guests_cannot_manage_catalogue_or_see_reports(api: Api):
    w = start(api)
    expect(*api.call("POST", "/room-types", ANNA, {"code": api.code(), "name": "X", "capacity": 2, "inventory": 1,
                                                  "baseRate": 10, "overbookingPercent": 0}), 403, "FORBIDDEN")
    expect(*api.call("POST", "/seasons", BEN, {"name": "S", "from": str(w), "to": str(w), "multiplier": 2}), 403,
           "FORBIDDEN")
    expect(*api.call("POST", "/promo-codes", BEN, {"code": "ABCD1", "percent": 5, "validFrom": str(w),
                                                  "validTo": str(w), "minNights": 1, "maxUses": 1}), 403, "FORBIDDEN")
    expect(*api.call("GET", f"/reports/revenue?from={w}&to={w}", ANNA), 403, "FORBIDDEN")


# ================================================================ validation

@test("validation", 2)
def catalogue_validation(api: Api):
    w = start(api)
    good = {"code": api.code(), "name": "Room", "capacity": 2, "inventory": 3, "baseRate": 100, "overbookingPercent": 0}
    bad_rooms = [{"code": "dbl"}, {"code": "DOUBLE"}, {"name": ""}, {"capacity": 0}, {"capacity": 7},
                 {"inventory": 0}, {"inventory": 201}, {"baseRate": 0}, {"overbookingPercent": 11},
                 {"overbookingPercent": -1}]
    for change in bad_rooms:
        expect(*api.call("POST", "/room-types", ADMIN, {**good, "code": api.code(), **change}), 400,
               "VALIDATION_ERROR")
    expect(*api.call("POST", "/room-types", ADMIN, raw=(
        f'{{"code":"{api.code()}","name":"R","capacity":2,"inventory":3,"baseRate":10.005,"overbookingPercent":0}}')
        .encode()), 400, "VALIDATION_ERROR")
    expect(*api.call("POST", "/room-types", ADMIN, good), 201)
    expect(*api.call("POST", "/room-types", ADMIN, good), 409, "DUPLICATE_CODE")
    for s in ({"from": str(w + D(days=3)), "to": str(w)}, {"multiplier": 0}, {"multiplier": 3.01},
              {"from": str(w), "to": str(w + D(days=366))}):
        expect(*api.call("POST", "/seasons", ADMIN, {"name": "S", "from": str(w), "to": str(w), "multiplier": 1.1,
                                                     **s}), 400, "VALIDATION_ERROR")
    for p in ({"code": "AB1"}, {"percent": 0}, {"percent": 51}, {"minNights": 0},
              {"validFrom": str(w + D(days=1)), "validTo": str(w)}):
        expect(*api.call("POST", "/promo-codes", ADMIN, {"code": api.promo_code(), "percent": 10, "validFrom": str(w),
                                                         "validTo": str(w), "minNights": 1, "maxUses": 5, **p}),
               400, "VALIDATION_ERROR")


@test("validation")
def season_overlap(api: Api):
    w = start(api)
    api.season(w + D(days=10), w + D(days=12), "1.10")
    for f, t in ((w + D(days=12), w + D(days=14)), (w + D(days=8), w + D(days=10)), (w + D(days=11), w + D(days=11)),
                 (w + D(days=5), w + D(days=20))):
        expect(*api.call("POST", "/seasons", ADMIN, {"name": "S", "from": str(f), "to": str(t), "multiplier": 1.2}),
               409, "SEASON_OVERLAP")
    expect(*api.call("POST", "/seasons", ADMIN, {"name": "S", "from": str(w + D(days=13)), "to": str(w + D(days=14)),
                                                 "multiplier": 1.2}), 201)


@test("validation", 2)
def hold_validation_and_check_order(api: Api):
    w = start(api)
    room = api.room(capacity=2)
    cases = [(w + D(days=2), w + D(days=2)), (w + D(days=3), w + D(days=1)), (w, w + D(days=31)),
             (w - D(days=11), w - D(days=9))]
    for ci, co in cases:
        expect(*api.hold(ANNA, ci, co, [(room, 1)]), 400, "VALIDATION_ERROR")
    expect(*api.hold(ANNA, w, w + D(days=1), [(room, 1)], plan="CHEAP"), 400, "VALIDATION_ERROR")
    expect(*api.hold(ANNA, w, w + D(days=1), []), 400, "VALIDATION_ERROR")
    expect(*api.hold(ANNA, w, w + D(days=1), [(room, 1)] * 6), 400, "VALIDATION_ERROR")
    expect(*api.hold(ANNA, w, w + D(days=1), [(room, 0)]), 400, "VALIDATION_ERROR")
    expect(*api.hold(ANNA, w, w + D(days=1), [(room, 3)]), 400, "VALIDATION_ERROR")  # over capacity
    expect(*api.hold(ANNA, w, w + D(days=1), [(room, 1), ("QQQ", 1)]), 404, "NOT_FOUND")
    expect(*api.hold(ANNA, w, w + D(days=6), [(room, 1)], plan="LONGSTAY"), 409, "RATE_PLAN_NOT_ELIGIBLE")
    expect(*api.hold(ANNA, w, w + D(days=6), [(room, 3)], plan="LONGSTAY"), 400, "VALIDATION_ERROR")  # 3 before 4
    expect(*api.hold(ANNA, w, w + D(days=2), [(room, 1)], promo="NOSUCH1"), 409, "PROMO_INVALID")
    expect(*api.hold(ANNA, w, w + D(days=30), [(room, 1)]), 201)


@test("timezone", 2)
def today_is_the_hotel_local_date(api: Api):
    room = api.room()
    api.clock(dt.datetime(2031, 6, 30, 22, 30, tzinfo=UTC))  # 00:30 on 1 July in Warsaw (CEST)
    expect(*api.hold(ANNA, dt.date(2031, 6, 30), dt.date(2031, 7, 2), [(room, 1)]), 400, "VALIDATION_ERROR")
    expect(*api.hold(ANNA, dt.date(2031, 7, 1), dt.date(2031, 7, 2), [(room, 1)]), 201)
    api.clock(dt.datetime(2031, 6, 30, 21, 30, tzinfo=UTC))  # 23:30 on 30 June in Warsaw
    expect(*api.hold(ANNA, dt.date(2031, 6, 30), dt.date(2031, 7, 1), [(room, 1)]), 201)


# ================================================================ pricing

def quote(api: Api, check_in, check_out, items, plan="FLEX", promo=None, token=ANNA) -> dict:
    status, h = api.hold(token, check_in, check_out, items, plan, promo)
    expect(status, h, 201)
    return h["quote"]


@test("pricing", 2)
def weekend_surcharge_and_rounding_per_night(api: Api):
    w = start(api)
    room = api.room("199.99")
    q = quote(api, w + D(days=3), w + D(days=6), [(room, 2)])  # Thu, Fri, Sat
    nightly = [n["amount"] for n in q["items"][0]["nightly"]]
    for got, want in zip(nightly, ("199.99", "239.99", "239.99")):  # 199.99 * 1.2 = 239.988 -> 239.99
        same(got, want, "nightly amount")
    same(q["items"][0]["roomCharge"], "679.97", "roomCharge")
    same(q["total"], "694.97", "total (tax 2.50 * 2 * 3 = 15)")


@test("pricing", 2)
def seasons_apply_per_night_inclusive_and_combine_with_weekend(api: Api):
    w = start(api)
    api.season(w + D(days=1), w + D(days=2), "1.5")      # Tue, Wed
    api.season(w + D(days=4), w + D(days=4), "1.33")     # Fri
    room = api.room("100")
    q = quote(api, w, w + D(days=4), [(room, 2)])  # Mon 100, Tue 150, Wed 150, Thu 100
    same(q["items"][0]["roomCharge"], "500", "roomCharge with season")
    room2 = api.room("99.99")
    q = quote(api, w + D(days=4), w + D(days=5), [(room2, 1)])  # 99.99 * 1.33 * 1.2 = 159.58404
    same(q["items"][0]["nightly"][0]["amount"], "159.58", "season x weekend, rounded once")


@test("pricing")
def extra_guest_fee_and_tourist_tax(api: Api):
    w = start(api)
    room = api.room("100", capacity=4)
    q = quote(api, w, w + D(days=2), [(room, 4)])  # (100 + 2 * 25) * 2 = 300; tax 2.5 * 4 * 2 = 20
    same(q["items"][0]["roomCharge"], "300", "roomCharge")
    same(q["items"][0]["touristTax"], "20", "touristTax")
    same(q["total"], "320", "total")


@test("pricing", 2)
def rate_plan_discounts(api: Api):
    w = start(api)
    room = api.room("333.33")
    q = quote(api, w, w + D(days=3), [(room, 2)], plan="NONREF")  # 999.99 * 0.10 = 99.999 -> 100.00
    same(q["items"][0]["planDiscount"], "100", "NONREF discount")
    same(q["roomRevenue"], "899.99", "NONREF roomRevenue")
    room2 = api.room("100")
    q = quote(api, w, w + D(days=7), [(room2, 2)], plan="LONGSTAY")  # 4*100 + 120 + 120 + 100 = 740; 15% = 111
    same(q["items"][0]["roomCharge"], "740", "LONGSTAY roomCharge")
    same(q["items"][0]["planDiscount"], "111", "LONGSTAY discount")
    same(q["total"], "664", "LONGSTAY total (629 + tax 35)")


@test("pricing", 2)
def multi_item_promo_rounding(api: Api):
    w = start(api)
    a, b = api.room("101.01", capacity=2), api.room("55.55", capacity=1)
    code = api.promo(15, w - D(days=30), w)
    q = quote(api, w, w + D(days=1), [(a, 2), (b, 1)], plan="NONREF", promo=code)
    # a: 101.01 - round(10.101)=10.10 -> 90.91; b: 55.55 - round(5.555)=5.56 -> 49.99; net 140.90
    same(q["items"][1]["planDiscount"], "5.56", "half away from zero")
    same(q["promoDiscount"], "21.14", "promo 15% of 140.90 = 21.135")
    same(q["roomRevenue"], "119.76", "roomRevenue")
    same(q["touristTax"], "7.5", "touristTax")
    same(q["total"], "127.26", "total")
    if q.get("promoCode") != code:
        raise Fail("promoCode not in quote")


# ================================================================ promo codes

@test("promo", 2)
def promo_validity_uses_local_date(api: Api):
    w = api.window()
    room = api.room()
    code = api.promo(10, dt.date(2034, 2, 1), dt.date(2034, 2, 28))  # winter: Warsaw = UTC+1
    api.clock(dt.datetime(2034, 1, 31, 22, 30, tzinfo=UTC))  # 23:30 local on 31 Jan
    expect(*api.hold(ANNA, w + D(days=20), w + D(days=21), [(room, 1)], promo=code), 409, "PROMO_INVALID")
    api.clock(dt.datetime(2034, 1, 31, 23, 30, tzinfo=UTC))  # 00:30 local on 1 Feb
    expect(*api.hold(ANNA, w + D(days=20), w + D(days=21), [(room, 1)], promo=code), 201)
    api.clock(dt.datetime(2034, 2, 28, 23, 30, tzinfo=UTC))  # 00:30 local on 1 Mar
    expect(*api.hold(ANNA, w + D(days=22), w + D(days=23), [(room, 1)], promo=code), 409, "PROMO_INVALID")


@test("promo")
def promo_min_nights(api: Api):
    w = start(api)
    room = api.room()
    code = api.promo(10, w - D(days=30), w, min_nights=3)
    expect(*api.hold(ANNA, w, w + D(days=2), [(room, 1)], promo=code), 409, "PROMO_INVALID")
    expect(*api.hold(ANNA, w, w + D(days=3), [(room, 1)], promo=code), 201)


@test("promo", 2)
def promo_max_uses_counts_active_holds(api: Api):
    w = start(api)
    room = api.room(inventory=10)
    code = api.promo(10, w - D(days=30), w, max_uses=2)
    status, h1 = api.hold(ANNA, w, w + D(days=1), [(room, 1)], promo=code)
    expect(status, h1, 201)
    expect(*api.hold(BEN, w, w + D(days=1), [(room, 1)], promo=code), 201)
    expect(*api.hold(BEN, w, w + D(days=1), [(room, 1)], promo=code), 409, "PROMO_INVALID")
    expect(*api.call("DELETE", f"/holds/{h1['id']}", ANNA), 204)
    expect(*api.hold(BEN, w, w + D(days=1), [(room, 1)], promo=code), 201)


@test("promo", 2)
def promo_use_returns_only_after_free_cancellation(api: Api):
    w = start(api)
    room = api.room(inventory=10)
    code = api.promo(10, w - D(days=30), w + D(days=30), max_uses=1)
    r1 = api.book(ANNA, w + D(days=7), w + D(days=8), [(room, 1)], promo=code)
    expect(*api.hold(BEN, w + D(days=7), w + D(days=8), [(room, 1)], promo=code), 409, "PROMO_INVALID")
    expect(*api.call("POST", f"/reservations/{r1['id']}/cancel", ANNA), 200)  # 17 days ahead: free
    r2 = api.book(BEN, w + D(days=7), w + D(days=8), [(room, 1)], promo=code)
    api.clock(local_to_utc(w + D(days=6), 18, 30))  # after the FLEX deadline
    status, c = api.call("POST", f"/reservations/{r2['id']}/cancel", BEN)
    expect(status, c, 200)
    if Decimal(str(c.get("cancellationFee"))) <= 0:
        raise Fail("expected a fee after the deadline")
    expect(*api.hold(ANNA, w + D(days=7), w + D(days=8), [(room, 1)], promo=code), 409, "PROMO_INVALID")


# ================================================================ inventory and holds

@test("inventory", 2)
def overbooking_uses_floor(api: Api):
    w = start(api)
    small, big = api.room(inventory=5, overbooking=10), api.room(inventory=10, overbooking=10)
    expect(*api.hold(ANNA, w, w + D(days=1), [(small, 1)] * 5), 201)  # floor(5.5) = 5
    expect(*api.hold(ANNA, w, w + D(days=1), [(small, 1)]), 409, "NO_AVAILABILITY")
    expect(*api.hold(ANNA, w, w + D(days=1), [(big, 1)] * 5), 201)
    expect(*api.hold(BEN, w, w + D(days=1), [(big, 1)] * 5), 201)
    expect(*api.hold(BEN, w, w + D(days=1), [(big, 1)]), 201)  # 11 = floor(11.0)
    expect(*api.hold(BEN, w, w + D(days=1), [(big, 1)]), 409, "NO_AVAILABILITY")


@test("inventory", 2)
def availability_per_night(api: Api):
    w = start(api)
    room = api.room(inventory=1)
    expect(*api.hold(ANNA, w + D(days=2), w + D(days=3), [(room, 1)]), 201)
    expect(*api.hold(BEN, w, w + D(days=4), [(room, 1)]), 409, "NO_AVAILABILITY")
    expect(*api.hold(BEN, w, w + D(days=2), [(room, 1)]), 201)
    expect(*api.hold(BEN, w + D(days=3), w + D(days=5), [(room, 1)]), 201)


@test("inventory", 2)
def multi_item_hold_is_all_or_nothing(api: Api):
    w = start(api)
    x, y = api.room(inventory=1), api.room(inventory=1)
    expect(*api.hold(BEN, w, w + D(days=2), [(y, 1)]), 201)
    expect(*api.hold(ANNA, w, w + D(days=2), [(x, 1), (y, 1)]), 409, "NO_AVAILABILITY")
    expect(*api.hold(ANNA, w, w + D(days=2), [(x, 1)]), 201)
    expect(*api.hold(ANNA, w + D(days=5), w + D(days=6), [(x, 1), (x, 1)]), 409, "NO_AVAILABILITY")


@test("inventory", 3)
def hold_expires_after_fifteen_minutes(api: Api):
    w = api.window()
    room = api.room(inventory=1)
    t0 = at(w - D(days=10))
    api.clock(t0)
    status, h = api.hold(ANNA, w, w + D(days=1), [(room, 1)])
    expect(status, h, 201)
    api.clock(t0 + D(minutes=14, seconds=59))
    expect(*api.hold(BEN, w, w + D(days=1), [(room, 1)]), 409, "NO_AVAILABILITY")
    api.clock(t0 + D(minutes=15))
    status, h2 = api.call("GET", f"/holds/{h['id']}", ANNA)
    expect(status, h2, 200)
    if h2.get("status") != "expired":
        raise Fail(f"status at expiresAt: {h2.get('status')}")
    expect(*api.call("POST", f"/holds/{h['id']}/confirm", ANNA, {"guestName": "Anna"}), 409, "HOLD_EXPIRED")
    expect(*api.call("DELETE", f"/holds/{h['id']}", ANNA), 409, "HOLD_EXPIRED")
    expect(*api.hold(BEN, w, w + D(days=1), [(room, 1)]), 201)


@test("inventory")
def release_frees_rooms(api: Api):
    w = start(api)
    room = api.room(inventory=1)
    status, h = api.hold(ANNA, w, w + D(days=1), [(room, 1)])
    expect(status, h, 201)
    expect(*api.call("DELETE", f"/holds/{h['id']}", ANNA), 204)
    expect(*api.call("POST", f"/holds/{h['id']}/confirm", ANNA, {"guestName": "Anna"}), 409, "HOLD_EXPIRED")
    expect(*api.hold(BEN, w, w + D(days=1), [(room, 1)]), 201)


@test("inventory", 2)
def reservations_block_and_cancellation_frees(api: Api):
    w = start(api)
    room = api.room(inventory=1)
    r = api.book(ANNA, w + D(days=5), w + D(days=7), [(room, 1)])
    api.clock(at(w - D(days=10)) + D(hours=1))  # later than the hold's expiry: only the reservation blocks
    expect(*api.hold(BEN, w + D(days=6), w + D(days=8), [(room, 1)]), 409, "NO_AVAILABILITY")
    expect(*api.call("POST", f"/reservations/{r['id']}/cancel", ANNA), 200)
    expect(*api.hold(BEN, w + D(days=6), w + D(days=8), [(room, 1)]), 201)


@test("holds", 2)
def confirmed_price_is_the_hold_quote(api: Api):
    w = start(api)
    room = api.room("200")
    status, h = api.hold(ANNA, w + D(days=21), w + D(days=23), [(room, 2)])  # Mon, Tue: 400 + tax 10
    expect(status, h, 201)
    api.season(w + D(days=21), w + D(days=22), "2.0")
    status, r = api.call("POST", f"/holds/{h['id']}/confirm", ANNA, {"guestName": "Anna"})
    expect(status, r, 201)
    same(r.get("total"), "410", "total keeps the hold price")
    q = quote(api, w + D(days=21), w + D(days=23), [(room, 2)], token=BEN)
    same(q["total"], "810", "a new quote sees the season (400 + 400 + 10)")


@test("holds")
def confirm_rules(api: Api):
    w = start(api)
    room = api.room()
    status, h = api.hold(ANNA, w, w + D(days=1), [(room, 1)])
    expect(status, h, 201)
    expect(*api.call("POST", f"/holds/{h['id']}/confirm", ANNA, {"guestName": "   "}), 400, "VALIDATION_ERROR")
    expect(*api.call("POST", f"/holds/{h['id']}/confirm", ANNA, {"guestName": "Anna"}), 201)
    expect(*api.call("POST", f"/holds/{h['id']}/confirm", ANNA, {"guestName": "Anna"}), 409, "ALREADY_CONFIRMED")
    expect(*api.call("DELETE", f"/holds/{h['id']}", ANNA), 409, "ALREADY_CONFIRMED")


# ================================================================ cancellation

@test("cancellation", 3)
def flex_deadline_in_winter(api: Api):
    room = api.room("210.55", inventory=2)
    api.clock(dt.datetime(2031, 1, 1, 10, tzinfo=UTC))
    ci = dt.date(2031, 1, 15)  # deadline: 18:00 CET on 14 Jan = 17:00Z
    r1 = api.book(ANNA, ci, ci + D(days=2), [(room, 2)])
    r2 = api.book(ANNA, ci, ci + D(days=2), [(room, 2)])
    api.clock(dt.datetime(2031, 1, 14, 16, 59, 59, tzinfo=UTC))
    status, c = api.call("POST", f"/reservations/{r1['id']}/cancel", ANNA)
    expect(status, c, 200)
    same(c.get("cancellationFee"), "0", "fee before the deadline")
    same(c.get("refund"), "431.1", "refund = total")
    api.clock(dt.datetime(2031, 1, 14, 17, 0, 0, tzinfo=UTC))
    status, c = api.call("POST", f"/reservations/{r2['id']}/cancel", ANNA)
    expect(status, c, 200)
    if c.get("status") != "cancelled":
        raise Fail("status")
    same(c.get("cancellationFee"), "210.55", "fee = first night")
    same(c.get("refund"), "220.55", "refund = 431.10 - 210.55")


@test("cancellation", 3)
def flex_deadline_follows_daylight_saving_time(api: Api):
    room = api.room("150", inventory=2)
    api.clock(dt.datetime(2031, 3, 1, 10, tzinfo=UTC))
    ci = dt.date(2031, 3, 31)  # deadline: 18:00 CEST on 30 Mar (DST starts that day) = 16:00Z
    r1 = api.book(BEN, ci, ci + D(days=1), [(room, 1)])
    r2 = api.book(BEN, ci, ci + D(days=1), [(room, 1)])
    api.clock(dt.datetime(2031, 3, 30, 15, 59, 59, tzinfo=UTC))
    status, c = api.call("POST", f"/reservations/{r1['id']}/cancel", BEN)
    expect(status, c, 200)
    same(c.get("cancellationFee"), "0", "fee one second before 18:00 CEST")
    api.clock(dt.datetime(2031, 3, 30, 16, 30, tzinfo=UTC))  # 18:30 CEST (17:30 if CET were wrongly assumed)
    status, c = api.call("POST", f"/reservations/{r2['id']}/cancel", BEN)
    expect(status, c, 200)
    same(c.get("cancellationFee"), "150", "fee after 18:00 CEST")


@test("cancellation")
def flex_fee_with_promo(api: Api):
    w = start(api)
    room = api.room("150")
    code = api.promo(20, w - D(days=30), w)
    r = api.book(ANNA, w + D(days=2), w + D(days=4), [(room, 2)], promo=code)
    api.clock(local_to_utc(w + D(days=1), 18, 0))
    status, c = api.call("POST", f"/reservations/{r['id']}/cancel", ANNA)
    expect(status, c, 200)
    same(c.get("cancellationFee"), "120", "round(150 * (1 - 20/100))")


@test("cancellation", 2)
def nonref_keeps_room_revenue_refunds_tax(api: Api):
    w = start(api)
    room = api.room("100")
    r = api.book(ANNA, w + D(days=20), w + D(days=22), [(room, 2)], plan="NONREF")  # 200 - 20 = 180; tax 10
    status, c = api.call("POST", f"/reservations/{r['id']}/cancel", ANNA)
    expect(status, c, 200)
    same(c.get("cancellationFee"), "180", "fee = roomRevenue")
    same(c.get("refund"), "10", "refund = tourist tax")


@test("cancellation", 2)
def longstay_fourteen_day_window(api: Api):
    w = start(api)
    room = api.room("100", inventory=2)
    ci = w + D(days=21)  # a Monday; 7 nights: 740, -15% = 629, tax 35, total 664
    r1 = api.book(ANNA, ci, ci + D(days=7), [(room, 2)], plan="LONGSTAY")
    r2 = api.book(ANNA, ci, ci + D(days=7), [(room, 2)], plan="LONGSTAY")
    deadline = local_to_utc(ci - D(days=14), 0)
    api.clock(deadline - D(seconds=1))
    status, c = api.call("POST", f"/reservations/{r1['id']}/cancel", ANNA)
    expect(status, c, 200)
    same(c.get("cancellationFee"), "0", "free before 00:00 local, 14 days ahead")
    api.clock(deadline)
    status, c = api.call("POST", f"/reservations/{r2['id']}/cancel", ANNA)
    expect(status, c, 200)
    same(c.get("cancellationFee"), "188.7", "30% of 629")
    same(c.get("refund"), "475.3", "664 - 188.70")


@test("cancellation")
def cancel_conflicts(api: Api):
    w = start(api)
    room = api.room(inventory=2)
    r1 = api.book(ANNA, w, w + D(days=2), [(room, 1)])
    r2 = api.book(ANNA, w + D(days=1), w + D(days=2), [(room, 1)])
    expect(*api.call("POST", f"/reservations/{r2['id']}/cancel", ANNA), 200)
    expect(*api.call("POST", f"/reservations/{r2['id']}/cancel", ANNA), 409, "ALREADY_CANCELLED")
    api.clock(local_to_utc(w, 9))  # 09:00 local on the check-in day
    expect(*api.call("POST", f"/reservations/{r1['id']}/cancel", ANNA), 409, "ALREADY_STARTED")


# ================================================================ changes

@test("changes", 2)
def move_reprices_and_reports_difference(api: Api):
    w = start(api)
    room = api.room("100")
    r = api.book(ANNA, w, w + D(days=2), [(room, 2)])  # Mon, Tue: 200 + tax 10 = 210
    status, m = api.call("PATCH", f"/reservations/{r['id']}", ANNA,
                         {"checkIn": str(w + D(days=4)), "checkOut": str(w + D(days=6))})  # Fri, Sat: 240 + 10
    expect(status, m, 200)
    same(m.get("total"), "250", "new total")
    same(m.get("priceDifference"), "40", "priceDifference")
    if m.get("checkIn") != str(w + D(days=4)) or m.get("status") != "confirmed":
        raise Fail(f"moved reservation {m}")
    status, g = api.call("GET", f"/reservations/{r['id']}", ANNA)
    expect(status, g, 200)
    same(g.get("total"), "250", "stored total")


@test("changes")
def move_uses_current_seasons(api: Api):
    w = start(api)
    room = api.room("100")
    r = api.book(ANNA, w, w + D(days=1), [(room, 2)])
    api.season(w + D(days=14), w + D(days=14), "1.5")
    status, m = api.call("PATCH", f"/reservations/{r['id']}", ANNA,
                         {"checkIn": str(w + D(days=14)), "checkOut": str(w + D(days=15))})
    expect(status, m, 200)
    same(m.get("roomRevenue"), "150", "season applied on the new night")


@test("changes", 2)
def move_rules(api: Api):
    w = start(api)
    room = api.room("100", inventory=2)
    nonref = api.book(ANNA, w + D(days=7), w + D(days=8), [(room, 1)], plan="NONREF")
    expect(*api.call("PATCH", f"/reservations/{nonref['id']}", ANNA,
                     {"checkIn": str(w + D(days=8)), "checkOut": str(w + D(days=9))}), 409, "NOT_MODIFIABLE")
    long = api.book(ANNA, w + D(days=21), w + D(days=28), [(room, 1)], plan="LONGSTAY")
    expect(*api.call("PATCH", f"/reservations/{long['id']}", ANNA,
                     {"checkIn": str(w + D(days=21)), "checkOut": str(w + D(days=27))}), 409,
           "RATE_PLAN_NOT_ELIGIBLE")
    flex = api.book(ANNA, w + D(days=2), w + D(days=3), [(room, 1)])
    expect(*api.call("PATCH", f"/reservations/{flex['id']}", ANNA,
                     {"checkIn": str(w + D(days=3)), "checkOut": str(w + D(days=2))}), 400, "VALIDATION_ERROR")
    api.clock(local_to_utc(w + D(days=1), 18))
    expect(*api.call("PATCH", f"/reservations/{flex['id']}", ANNA,
                     {"checkIn": str(w + D(days=4)), "checkOut": str(w + D(days=5))}), 409, "DEADLINE_PASSED")
    api.clock(at(w - D(days=9)))
    expect(*api.call("POST", f"/reservations/{nonref['id']}/cancel", ANNA), 200)
    expect(*api.call("PATCH", f"/reservations/{nonref['id']}", ANNA,
                     {"checkIn": str(w + D(days=8)), "checkOut": str(w + D(days=9))}), 409, "ALREADY_CANCELLED")


@test("changes", 2)
def move_availability_excludes_itself(api: Api):
    w = start(api)
    room = api.room(inventory=1)
    r = api.book(ANNA, w, w + D(days=2), [(room, 1)])
    status, m = api.call("PATCH", f"/reservations/{r['id']}", ANNA,
                         {"checkIn": str(w + D(days=1)), "checkOut": str(w + D(days=3))})
    expect(status, m, 200)
    api.book(BEN, w + D(days=5), w + D(days=6), [(room, 1)])
    expect(*api.call("PATCH", f"/reservations/{r['id']}", ANNA,
                     {"checkIn": str(w + D(days=4)), "checkOut": str(w + D(days=6))}), 409, "NO_AVAILABILITY")


# ================================================================ report

def report(api: Api, f: dt.date, t: dt.date) -> dict:
    status, body = api.call("GET", f"/reports/revenue?from={f}&to={t}", ADMIN)
    expect(status, body, 200)
    return body


@test("reporting", 3)
def revenue_allocation_puts_rounding_remainder_on_last_night(api: Api):
    w = start(api)
    room = api.room("33.33")
    code = api.promo(5, w - D(days=30), w)
    r = api.book(ANNA, w, w + D(days=3), [(room, 1)], promo=code)
    same(r.get("roomRevenue"), "94.99", "99.99 - round(4.9995)")
    # 33.33 * 94.99 / 99.99 = 31.663... -> 31.66, 31.66, last = 94.99 - 63.32 = 31.67
    last = report(api, w + D(days=2), w + D(days=2))
    same(last["byRoomType"][room]["roomRevenue"], "31.67", "last night gets the remainder")
    first_two = report(api, w, w + D(days=1))
    same(first_two["byRoomType"][room]["roomRevenue"], "63.32", "first two nights")
    whole = report(api, w, w + D(days=6))
    same(whole["roomRevenue"], "94.99", "whole stay")
    if whole["roomNightsSold"] != 3:
        raise Fail(f"roomNightsSold {whole['roomNightsSold']}")
    same(whole["adr"], "31.66", "adr = round(94.99 / 3)")


@test("reporting", 2)
def report_counts_fees_on_check_in_and_ignores_holds(api: Api):
    w = start(api)
    room = api.room("100", inventory=4)
    keep = api.book(ANNA, w + D(days=8), w + D(days=10), [(room, 2), (room, 2)])  # 2 rooms x 2 nights = 400
    nonref = api.book(BEN, w + D(days=9), w + D(days=11), [(room, 2)], plan="NONREF")  # 180
    expect(*api.call("POST", f"/reservations/{nonref['id']}/cancel", BEN), 200)
    expect(*api.hold(ANNA, w + D(days=8), w + D(days=9), [(room, 2)]), 201)  # holds never count
    rep = report(api, w + D(days=8), w + D(days=10))  # 3 days
    if rep["roomNightsSold"] != 4:
        raise Fail(f"roomNightsSold {rep['roomNightsSold']}")
    same(rep["roomRevenue"], keep["roomRevenue"], "roomRevenue")
    same(rep["cancellationFees"], "180", "fee on the cancelled stay's check-in date")
    same(rep["byRoomType"][room]["occupancy"], "33.3", "100 * 4 / (4 * 3)")
    rep = report(api, w + D(days=10), w + D(days=12))
    same(rep["cancellationFees"], "0", "the fee belongs to the check-in date only")


@test("reporting")
def report_lists_every_room_type_and_validates_range(api: Api):
    w = start(api)
    idle = api.room()
    rep = report(api, w, w + D(days=91))
    entry = rep["byRoomType"].get(idle)
    if not entry or entry.get("roomNightsSold") != 0:
        raise Fail("room type without sales missing from byRoomType")
    same(entry.get("occupancy"), "0", "occupancy of an idle room type")
    for f, t in ((w, w + D(days=92)), (w + D(days=1), w), (w, None)):
        path = f"/reports/revenue?from={f}" + (f"&to={t}" if t else "")
        expect(*api.call("GET", path, ADMIN), 400, "VALIDATION_ERROR")


# ================================================================ security

@test("security", 3)
def other_guest_cannot_touch_holds_or_reservations(api: Api):
    w = start(api)
    room = api.room(inventory=3)
    status, h = api.hold(ANNA, w, w + D(days=1), [(room, 1)])
    expect(status, h, 201)
    expect(*api.call("GET", f"/holds/{h['id']}", BEN), 404, "NOT_FOUND")
    expect(*api.call("POST", f"/holds/{h['id']}/confirm", BEN, {"guestName": "Ben"}), 404, "NOT_FOUND")
    expect(*api.call("DELETE", f"/holds/{h['id']}", BEN), 404, "NOT_FOUND")
    r = api.book(ANNA, w + D(days=2), w + D(days=3), [(room, 1)])
    expect(*api.call("GET", f"/reservations/{r['id']}", BEN), 404, "NOT_FOUND")
    expect(*api.call("POST", f"/reservations/{r['id']}/cancel", BEN), 404, "NOT_FOUND")
    expect(*api.call("PATCH", f"/reservations/{r['id']}", BEN,
                     {"checkIn": str(w + D(days=4)), "checkOut": str(w + D(days=5))}), 404, "NOT_FOUND")
    status, g = api.call("GET", f"/reservations/{r['id']}", ANNA)
    expect(status, g, 200)
    if g.get("status") != "confirmed" or g.get("checkIn") != str(w + D(days=2)):
        raise Fail("another guest changed the reservation")
    expect(*api.call("GET", f"/reservations/{r['id']}", ADMIN), 200)
    expect(*api.call("POST", f"/holds/{h['id']}/confirm", ADMIN, {"guestName": "Front desk"}), 201)


@test("security", 2)
def listing_is_scoped(api: Api):
    w = start(api)
    room = api.room(inventory=3)
    late = api.book(ANNA, w + D(days=5), w + D(days=6), [(room, 1)])
    early = api.book(ANNA, w + D(days=1), w + D(days=2), [(room, 1)])
    bens = api.book(BEN, w + D(days=3), w + D(days=4), [(room, 1)])
    status, lst = api.call("GET", "/reservations", ANNA)
    expect(status, lst, 200)
    if any(r.get("userId") != "anna" for r in lst):
        raise Fail("guest sees other guests' reservations")
    ids = [r["id"] for r in lst]
    if early["id"] not in ids or late["id"] not in ids or ids.index(early["id"]) > ids.index(late["id"]):
        raise Fail("not sorted by checkIn")
    status, lst = api.call("GET", "/reservations", ADMIN)
    expect(status, lst, 200)
    if bens["id"] not in [r["id"] for r in lst]:
        raise Fail("admin does not see all reservations")


# ================================================================ concurrency

def parallel(n: int, fn) -> list[int]:
    results: list[int] = []
    lock = threading.Lock()
    barrier = threading.Barrier(n)

    def worker(i):
        try:
            barrier.wait()
            status = fn(i)
        except Exception:  # noqa: BLE001
            status = -1
        with lock:
            results.append(status)
    threads = [threading.Thread(target=worker, args=(i,)) for i in range(n)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(60)
    return results


@test("concurrency", 3)
def simultaneous_holds_never_oversell(api: Api):
    w = start(api)
    room = api.room(inventory=1)
    res = parallel(10, lambda i: api.hold((ANNA, BEN, ADMIN)[i % 3], w, w + D(days=2), [(room, 1)])[0])
    if res.count(201) != 1 or any(s not in (201, 409) for s in res):
        raise Fail(f"statuses {sorted(res)}")


@test("concurrency", 2)
def simultaneous_confirmations_make_one_reservation(api: Api):
    w = start(api)
    room = api.room(inventory=2)
    status, h = api.hold(ANNA, w, w + D(days=1), [(room, 1)])
    expect(status, h, 201)
    res = parallel(6, lambda i: api.call("POST", f"/holds/{h['id']}/confirm", ANNA, {"guestName": "Anna"})[0])
    if res.count(201) != 1 or any(s not in (201, 409) for s in res):
        raise Fail(f"statuses {sorted(res)}")
    status, lst = api.call("GET", "/reservations", ANNA)
    if len([r for r in lst if r.get("holdId") == h["id"]]) != 1:
        raise Fail("duplicate reservations for one hold")


# ================================================================ persistence

@test("persistence", 2)
def data_survives_restart(api: Api, restart: Callable[[], None] | None = None):
    w = start(api)
    room = api.room("123.45")
    r = api.book(ANNA, w, w + D(days=1), [(room, 2)])
    if restart is None:
        raise Fail("no restart hook")
    restart()
    api.clock(at(w - D(days=10)))
    status, g = api.call("GET", f"/reservations/{r['id']}", ANNA)
    expect(status, g, 200)
    same(g.get("total"), r.get("total"), "total after restart")
    status, lst = api.call("GET", "/room-types", ADMIN)
    if room not in [x["code"] for x in lst]:
        raise Fail("room type lost")
    expect(*api.hold(BEN, w, w + D(days=1), [(room, 1)] * 5), 409, "NO_AVAILABILITY")  # 1 booked of 5


# ================================================================ runner

def performance(api: Api) -> dict:
    out: dict = {}
    try:
        w = start(api)
        room = api.room(inventory=200)
        t0 = time.perf_counter()
        for i in range(60):
            api.hold((ANNA, BEN)[i % 2], w + D(days=i % 30), w + D(days=i % 30 + 2), [(room, 1)])
        out["holds_60_ms"] = round((time.perf_counter() - t0) * 1000)
        t0 = time.perf_counter()
        for _ in range(20):
            api.call("GET", f"/reports/revenue?from={w}&to={w + D(days=60)}", ADMIN)
        out["report_20_ms"] = round((time.perf_counter() - t0) * 1000)
    except Exception as e:  # noqa: BLE001
        out["error"] = str(e)[:200]
    return out


def run_suite(base_url: str, restart: Callable[[], None] | None = None) -> dict:
    api = Api(base_url)
    results = []
    for name, category, weight, fn in TESTS:
        t0 = time.perf_counter()
        try:
            if name == "data_survives_restart":
                fn(api, restart)
            else:
                fn(api)
            passed, detail = True, ""
        except Fail as e:
            passed, detail = False, str(e)
        except Exception as e:  # noqa: BLE001
            passed, detail = False, f"{type(e).__name__}: {e}"[:300]
        results.append({"id": name, "category": category, "weight": weight, "passed": passed, "detail": detail,
                        "ms": round((time.perf_counter() - t0) * 1000)})
    total = sum(r["weight"] for r in results)
    got = sum(r["weight"] for r in results if r["passed"])
    by_cat: dict[str, dict] = {}
    for r in results:
        c = by_cat.setdefault(r["category"], {"passed": 0, "total": 0})
        c["total"] += r["weight"]
        c["passed"] += r["weight"] if r["passed"] else 0
    return {"score": round(100 * got / total, 1) if total else 0.0, "passed": sum(r["passed"] for r in results),
            "count": len(results), "by_category": by_cat, "tests": results, "performance": performance(api)}
