"""Hidden acceptance suite for the DeskBooking API brief (black-box over HTTP, stdlib only).

The agents never see this file. `bench.py` starts the built application with an empty database, calls
`run_suite(base_url, restart)` and stores every result. Each test is independent: it creates its own desks with
unique codes and books on its own calendar days, so one failure does not cascade into others.
"""
from __future__ import annotations

import datetime as dt
import json
import threading
import time
import urllib.error
import urllib.request
from decimal import Decimal
from typing import Callable

ADMIN, ALICE, BOB = "token-admin", "token-alice", "token-bob"
TESTS: list[tuple[str, str, int, Callable]] = []  # (id, category, weight, function)


def test(category: str, weight: int = 1):
    def register(fn):
        TESTS.append((fn.__name__, category, weight, fn))
        return fn
    return register


class Fail(AssertionError):
    pass


class Api:
    def __init__(self, base: str):
        self.base = base.rstrip("/")
        self._code = 0
        self._day = 0
        self.lock = threading.Lock()

    # ----- unique data -----
    def code(self) -> str:
        with self.lock:
            n = self._code
            self._code += 1
        return f"{chr(ord('A') + n // 100 % 26)}-{n % 100:02d}"

    def day(self) -> dt.date:
        with self.lock:
            n = self._day
            self._day += 1
        return dt.date(2031, 1, 1) + dt.timedelta(days=n)

    # ----- HTTP -----
    def call(self, method: str, path: str, token: str | None = None, body=None, raw: bytes | None = None,
             ctype: str = "application/json", timeout: float = 30) -> tuple[int, object]:
        data = raw if raw is not None else (json.dumps(body).encode() if body is not None else None)
        req = urllib.request.Request(self.base + path, data=data, method=method)
        if data is not None:
            req.add_header("Content-Type", ctype)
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

    # ----- helpers -----
    def desk(self, zone: str = "open", rate="10") -> dict:
        status, body = self.call("POST", "/desks", ADMIN, raw=f'{{"code":"{self.code()}","zone":"{zone}",'
                                 f'"hourlyRate":{rate}}}'.encode())
        expect(status, body, 201)
        return body

    def book(self, token: str, desk_id: int, start: str, end: str) -> tuple[int, object]:
        return self.call("POST", "/bookings", token, {"deskId": desk_id, "start": start, "end": end})


def ts(day: dt.date, hh: int, mm: int = 0, ss: int = 0) -> str:
    return f"{day.isoformat()}T{hh:02d}:{mm:02d}:{ss:02d}Z"


def expect(status: int, body, want: int, error: str | None = None) -> None:
    if status != want:
        raise Fail(f"expected HTTP {want}{' ' + error if error else ''}, got {status}: {str(body)[:200]}")
    if error is not None and not (isinstance(body, dict) and body.get("error") == error):
        raise Fail(f"expected error {error}, got body {str(body)[:200]}")


def same(actual, expected, what: str) -> None:
    try:
        ok = Decimal(str(actual)) == Decimal(str(expected))
    except Exception:
        ok = False
    if not ok:
        raise Fail(f"{what}: expected {expected}, got {actual!r}")


def near_future_slot(hours_ahead: float = 2) -> dt.datetime:
    t = dt.datetime.now(dt.timezone.utc) + dt.timedelta(hours=hours_ahead)
    t = t.replace(second=0, microsecond=0)
    return t + dt.timedelta(minutes=(30 - t.minute % 30) % 30)


def z(t: dt.datetime) -> str:
    return t.strftime("%Y-%m-%dT%H:%M:%SZ")


# =============================== contract ===============================

@test("contract")
def health(api: Api):
    status, body = api.call("GET", "/health")
    expect(status, body, 200)
    if body != {"status": "ok"}:
        raise Fail(f"body {body}")


@test("contract")
def desk_created_with_contract_shape(api: Api):
    code = api.code()
    status, body = api.call("POST", "/desks", ADMIN, raw=f'{{"code":"{code}","zone":"open","hourlyRate":12.50}}'
                            .encode())
    expect(status, body, 201)
    if not isinstance(body.get("id"), int) or body.get("code") != code or body.get("zone") != "open":
        raise Fail(f"desk body {body}")
    same(body.get("hourlyRate"), "12.5", "hourlyRate")


@test("contract")
def desks_sorted_and_filtered_by_zone(api: Api):
    codes = [api.code() for _ in range(3)]
    for code, zone in zip(reversed(codes), ("quiet", "meeting", "quiet")):
        expect(*api.call("POST", "/desks", ADMIN, {"code": code, "zone": zone, "hourlyRate": 5}), 201)
    status, body = api.call("GET", "/desks", ALICE)
    expect(status, body, 200)
    ours = [d["code"] for d in body if d["code"] in codes]
    if ours != sorted(codes):
        raise Fail(f"order {ours}")
    status, body = api.call("GET", "/desks?zone=quiet", BOB)
    expect(status, body, 200)
    if any(d["zone"] != "quiet" for d in body) or len([d for d in body if d["code"] in codes]) != 2:
        raise Fail(f"zone filter returned {[(d['code'], d['zone']) for d in body if d['code'] in codes]}")


@test("contract")
def booking_created_with_contract_shape(api: Api):
    desk, day = api.desk(), api.day()
    status, body = api.book(ALICE, desk["id"], ts(day, 9), ts(day, 11, 30))
    expect(status, body, 201)
    want = {"deskId": desk["id"], "userId": "alice", "start": ts(day, 9), "end": ts(day, 11, 30), "status": "active"}
    for key, value in want.items():
        if body.get(key) != value:
            raise Fail(f"{key}: expected {value!r}, got {body.get(key)!r}")
    if not isinstance(body.get("id"), int):
        raise Fail("id is not an integer")
    same(body.get("price"), "25", "price")
    same(body.get("cancellationFee"), "0", "cancellationFee")


@test("contract")
def unknown_booking_is_not_found_with_error_body(api: Api):
    expect(*api.call("GET", "/bookings/987654", ALICE), 404, "NOT_FOUND")


# =============================== auth ===============================

@test("auth")
def missing_token_is_401(api: Api):
    expect(*api.call("GET", "/desks"), 401, "UNAUTHORIZED")


@test("auth")
def unknown_token_is_401(api: Api):
    expect(*api.call("GET", "/bookings", "token-mallory"), 401, "UNAUTHORIZED")


@test("auth")
def member_cannot_create_desk(api: Api):
    expect(*api.call("POST", "/desks", ALICE, {"code": api.code(), "zone": "open", "hourlyRate": 5}), 403,
           "FORBIDDEN")


@test("auth")
def member_cannot_import_or_see_revenue(api: Api):
    expect(*api.call("POST", "/desks/import", BOB, raw=b"code,zone,hourlyRate\n", ctype="text/csv"), 403,
           "FORBIDDEN")
    expect(*api.call("GET", "/reports/revenue?from=2031-01-01&to=2031-01-02", BOB), 403, "FORBIDDEN")


# =============================== validation ===============================

@test("validation", 2)
def desk_validation(api: Api):
    cases = [{"code": "a-01", "zone": "open", "hourlyRate": 5}, {"code": "AA-01", "zone": "open", "hourlyRate": 5},
             {"code": "A-1", "zone": "open", "hourlyRate": 5}, {"code": api.code(), "zone": "lounge", "hourlyRate": 5},
             {"code": api.code(), "zone": "open", "hourlyRate": 0},
             {"code": api.code(), "zone": "open", "hourlyRate": -3},
             {"code": api.code(), "zone": "open", "hourlyRate": "12"}, {"zone": "open", "hourlyRate": 5}]
    for case in cases:
        expect(*api.call("POST", "/desks", ADMIN, case), 400, "VALIDATION_ERROR")
    for raw in (b'{"code":"%s","zone":"open","hourlyRate":500.01}', b'{"code":"%s","zone":"open","hourlyRate":10.005}'):
        expect(*api.call("POST", "/desks", ADMIN, raw=raw % api.code().encode()), 400, "VALIDATION_ERROR")
    expect(*api.call("POST", "/desks", ADMIN, raw=b'{"code": "B-0', ctype="application/json"), 400,
           "VALIDATION_ERROR")
    expect(*api.call("POST", "/desks", ADMIN, {"code": api.code(), "zone": "open", "hourlyRate": 500}), 201)


@test("validation")
def duplicate_desk_code_is_409(api: Api):
    code = api.code()
    expect(*api.call("POST", "/desks", ADMIN, {"code": code, "zone": "open", "hourlyRate": 5}), 201)
    expect(*api.call("POST", "/desks", ADMIN, {"code": code, "zone": "quiet", "hourlyRate": 6}), 409,
           "DUPLICATE_CODE")


@test("validation")
def unknown_zone_filter_is_400(api: Api):
    expect(*api.call("GET", "/desks?zone=lounge", ALICE), 400, "VALIDATION_ERROR")


@test("validation", 2)
def booking_validation(api: Api):
    desk, day = api.desk(), api.day()
    bad = [(ts(day, 9, 15), ts(day, 10)), (ts(day, 9, 0, 30), ts(day, 10)), (ts(day, 9), ts(day, 9)),
           (ts(day, 10), ts(day, 9)), (ts(day, 8), ts(day, 16, 30)), ("2020-01-01T09:00:00Z", "2020-01-01T10:00:00Z"),
           ("tomorrow", ts(day, 10))]
    for start, end in bad:
        expect(*api.book(ALICE, desk["id"], start, end), 400, "VALIDATION_ERROR")
    expect(*api.call("POST", "/bookings", ALICE, {"start": ts(day, 9), "end": ts(day, 10)}), 400, "VALIDATION_ERROR")
    expect(*api.call("POST", "/bookings", ALICE, raw=b"{not json"), 400, "VALIDATION_ERROR")


@test("validation")
def booking_duration_bounds_are_inclusive(api: Api):
    desk = api.desk()
    expect(*api.book(ALICE, desk["id"], ts(api.day(), 8), ts(api.day(), 16)), 400, "VALIDATION_ERROR")  # 2 days
    day = api.day()
    expect(*api.book(ALICE, desk["id"], ts(day, 8), ts(day, 16)), 201)
    expect(*api.book(ALICE, desk["id"], ts(day, 16), ts(day, 16, 30)), 201)


@test("validation")
def booking_unknown_desk_is_404(api: Api):
    day = api.day()
    expect(*api.book(ALICE, 987654, ts(day, 9), ts(day, 10)), 404, "NOT_FOUND")


# =============================== pricing ===============================

def price_of(api: Api, zone: str, rate: str, start: tuple, end: tuple) -> object:
    desk, day = api.desk(zone, rate), api.day()
    status, body = api.book(ALICE, desk["id"], ts(day, *start), ts(day, *end))
    expect(status, body, 201)
    return body.get("price")


@test("pricing")
def price_open_zone_hourly(api: Api):
    same(price_of(api, "open", "10", (9, 0), (11, 30)), "25", "2.5 h x 10")


@test("pricing")
def price_meeting_zone_bills_at_least_one_hour(api: Api):
    same(price_of(api, "meeting", "30", (9, 0), (9, 30)), "30", "meeting 30 min x 30")


@test("pricing")
def price_discount_from_six_hours(api: Api):
    same(price_of(api, "quiet", "12.5", (9, 0), (15, 0)), "60", "6 h x 12.5 - 20%")
    same(price_of(api, "open", "10", (9, 0), (14, 30)), "55", "5.5 h x 10, no discount")


@test("pricing", 2)
def price_uses_decimal_half_away_from_zero(api: Api):
    same(price_of(api, "open", "10.01", (9, 0), (9, 30)), "5.01", "0.5 h x 10.01 (5.005)")
    same(price_of(api, "meeting", "33.33", (9, 0), (16, 0)), "186.65", "7 h x 33.33 - 20% (186.648)")


# =============================== rules ===============================

@test("rules", 2)
def overlap_rules_half_open_intervals(api: Api):
    desk, day = api.desk(), api.day()
    status, first = api.book(ALICE, desk["id"], ts(day, 9), ts(day, 10))
    expect(status, first, 201)
    expect(*api.book(BOB, desk["id"], ts(day, 10), ts(day, 11)), 201)
    expect(*api.book(BOB, desk["id"], ts(day, 8), ts(day, 9)), 201)
    expect(*api.book(ADMIN, desk["id"], ts(day, 9, 30), ts(day, 10, 30)), 409, "DESK_TAKEN")
    other = api.desk()
    expect(*api.book(ADMIN, other["id"], ts(day, 9, 30), ts(day, 10, 30)), 201)
    expect(*api.call("POST", f"/bookings/{first['id']}/cancel", ALICE), 200)
    expect(*api.book(ADMIN, desk["id"], ts(day, 9), ts(day, 10)), 201)


@test("rules", 2)
def daily_limit_of_three_active_bookings(api: Api):
    day, desks = api.day(), [api.desk() for _ in range(5)]
    created = []
    for i in range(3):
        status, body = api.book(ALICE, desks[i]["id"], ts(day, 9 + i), ts(day, 10 + i))
        expect(status, body, 201)
        created.append(body)
    expect(*api.book(ALICE, desks[3]["id"], ts(day, 14), ts(day, 15)), 409, "LIMIT_REACHED")
    expect(*api.book(BOB, desks[3]["id"], ts(day, 14), ts(day, 15)), 201)
    other_day = api.day()
    expect(*api.book(ALICE, desks[4]["id"], ts(other_day, 14), ts(other_day, 15)), 201)
    expect(*api.call("POST", f"/bookings/{created[0]['id']}/cancel", ALICE), 200)
    expect(*api.book(ALICE, desks[4]["id"], ts(day, 16), ts(day, 17)), 201)


@test("rules")
def desk_taken_is_checked_before_limit(api: Api):
    day, desks = api.day(), [api.desk() for _ in range(3)]
    for i in range(3):
        expect(*api.book(BOB, desks[i]["id"], ts(day, 9 + i), ts(day, 10 + i)), 201)
    expect(*api.book(BOB, desks[0]["id"], ts(day, 9), ts(day, 10)), 409, "DESK_TAKEN")


@test("rules")
def cancel_far_future_has_no_fee_and_cannot_repeat(api: Api):
    desk, day = api.desk(), api.day()
    status, booking = api.book(BOB, desk["id"], ts(day, 9), ts(day, 11))
    expect(status, booking, 201)
    status, body = api.call("POST", f"/bookings/{booking['id']}/cancel", BOB)
    expect(status, body, 200)
    if body.get("status") != "cancelled":
        raise Fail(f"status {body.get('status')}")
    same(body.get("cancellationFee"), "0", "fee")
    expect(*api.call("POST", f"/bookings/{booking['id']}/cancel", BOB), 409, "ALREADY_CANCELLED")
    status, body = api.call("GET", f"/bookings/{booking['id']}", BOB)
    expect(status, body, 200)
    if body.get("status") != "cancelled":
        raise Fail("cancellation not stored")


@test("rules", 2)
def near_future_cancel_fee_and_revenue(api: Api):
    desk = api.desk("open", "10.01")
    start = near_future_slot(2)
    status, booking = api.book(ALICE, desk["id"], z(start), z(start + dt.timedelta(minutes=30)))
    expect(status, booking, 201)
    same(booking.get("price"), "5.01", "price")
    status, body = api.call("POST", f"/bookings/{booking['id']}/cancel", ALICE)
    expect(status, body, 200)
    same(body.get("cancellationFee"), "2.51", "fee (50% of 5.01 = 2.505)")
    date = start.date().isoformat()
    status, report = api.call("GET", f"/reports/revenue?from={date}&to={date}", ADMIN)
    expect(status, report, 200)
    if report.get("bookings") != 0:
        raise Fail(f"bookings {report.get('bookings')}")
    same(report.get("revenue"), "2.51", "revenue counts the fee")
    same((report.get("byZone") or {}).get("open"), "2.51", "byZone.open")


# =============================== security ===============================

@test("security", 3)
def other_member_cannot_see_or_cancel_booking(api: Api):
    desk, day = api.desk(), api.day()
    status, booking = api.book(ALICE, desk["id"], ts(day, 9), ts(day, 10))
    expect(status, booking, 201)
    expect(*api.call("GET", f"/bookings/{booking['id']}", BOB), 404, "NOT_FOUND")
    expect(*api.call("POST", f"/bookings/{booking['id']}/cancel", BOB), 404, "NOT_FOUND")
    status, body = api.call("GET", f"/bookings/{booking['id']}", ALICE)
    expect(status, body, 200)
    if body.get("status") != "active":
        raise Fail("booking was cancelled by another member")
    expect(*api.call("GET", f"/bookings/{booking['id']}", ADMIN), 200)


@test("security", 2)
def listing_is_scoped_to_the_member(api: Api):
    desk, d1, d2 = api.desk(), api.day(), api.day()
    _, late = api.book(ALICE, desk["id"], ts(d2, 9), ts(d2, 10))
    _, early = api.book(ALICE, desk["id"], ts(d1, 9), ts(d1, 10))
    _, bobs = api.book(BOB, desk["id"], ts(d1, 11), ts(d1, 12))
    expect(*api.call("POST", f"/bookings/{late['id']}/cancel", ALICE), 200)
    status, body = api.call("GET", "/bookings", ALICE)
    expect(status, body, 200)
    if any(b.get("userId") != "alice" for b in body):
        raise Fail("member sees other users' bookings")
    ids = [b["id"] for b in body]
    if early["id"] not in ids or late["id"] not in ids or ids.index(early["id"]) > ids.index(late["id"]):
        raise Fail("own bookings missing (cancelled included) or not sorted by start")
    starts = [b["start"] for b in body]
    if starts != sorted(starts):
        raise Fail("not sorted by start")
    expect(*api.call("GET", "/bookings?userId=bob", ALICE), 403, "FORBIDDEN")
    expect(*api.call("GET", "/bookings?userId=alice", ALICE), 200)
    status, body = api.call("GET", "/bookings?userId=bob", ADMIN)
    expect(status, body, 200)
    if not body or any(b.get("userId") != "bob" for b in body) or bobs["id"] not in [b["id"] for b in body]:
        raise Fail("admin userId filter")


@test("security")
def admin_can_cancel_any_booking(api: Api):
    desk, day = api.desk(), api.day()
    _, booking = api.book(BOB, desk["id"], ts(day, 9), ts(day, 10))
    status, body = api.call("POST", f"/bookings/{booking['id']}/cancel", ADMIN)
    expect(status, body, 200)
    if body.get("status") != "cancelled":
        raise Fail("not cancelled")


# =============================== import ===============================

@test("import", 2)
def csv_import_reports_line_errors(api: Api):
    existing, new1, new2, bad = api.code(), api.code(), api.code(), api.code()
    expect(*api.call("POST", "/desks", ADMIN, {"code": existing, "zone": "open", "hourlyRate": 5}), 201)
    csv = "\r\n".join(["code,zone,hourlyRate", f"{new1},quiet,7.5", f"{bad},lounge,5", f"{existing},open,5", "",
                       f"{new1},open,9", f"{new2},meeting,10.5", f"{api.code()},open", ""]).encode()
    status, body = api.call("POST", "/desks/import", ADMIN, raw=csv, ctype="text/csv")
    expect(status, body, 200)
    want_errors = [{"line": 3, "error": "VALIDATION_ERROR"}, {"line": 4, "error": "DUPLICATE_CODE"},
                   {"line": 6, "error": "DUPLICATE_CODE"}, {"line": 8, "error": "VALIDATION_ERROR"}]
    if body.get("imported") != 2:
        raise Fail(f"imported {body.get('imported')}")
    got = [{"line": e.get("line"), "error": e.get("error")} for e in body.get("errors") or []]
    if got != want_errors:
        raise Fail(f"errors {got}")
    status, desks = api.call("GET", "/desks", ADMIN)
    rates = {d["code"]: d["hourlyRate"] for d in desks}
    if new1 not in rates or new2 not in rates or bad in rates:
        raise Fail("imported desks not listed")
    same(rates[new2], "10.5", "imported rate")


@test("import")
def csv_with_wrong_header_imports_nothing(api: Api):
    code = api.code()
    status, body = api.call("POST", "/desks/import", ADMIN, raw=f"code;zone;rate\n{code},open,5\n".encode(),
                            ctype="text/csv")
    expect(status, body, 400, "VALIDATION_ERROR")
    _, desks = api.call("GET", "/desks", ADMIN)
    if any(d["code"] == code for d in desks):
        raise Fail("desk imported despite wrong header")


# =============================== reporting ===============================

@test("reporting", 2)
def revenue_report_by_date_range_and_zone(api: Api):
    base = dt.date(2035, 6, 1)
    o, m, q = api.desk("open", "10"), api.desk("meeting", "30"), api.desk("quiet", "12.5")
    expect(*api.book(ALICE, o["id"], ts(base, 10), ts(base, 12)), 201)
    status, mb = api.book(BOB, m["id"], ts(base + dt.timedelta(days=1), 9), ts(base + dt.timedelta(days=1), 9, 30))
    expect(status, mb, 201)
    expect(*api.call("POST", f"/bookings/{mb['id']}/cancel", BOB), 200)
    expect(*api.book(ADMIN, q["id"], ts(base + dt.timedelta(days=2), 9), ts(base + dt.timedelta(days=2), 15)), 201)
    status, r = api.call("GET", "/reports/revenue?from=2035-06-01&to=2035-06-02", ADMIN)
    expect(status, r, 200)
    if r.get("from") != "2035-06-01" or r.get("to") != "2035-06-02" or r.get("bookings") != 1:
        raise Fail(f"report {r}")
    same(r.get("revenue"), "20", "revenue day 1-2")
    zones = r.get("byZone") or {}
    for zone, value in (("open", "20"), ("meeting", "0"), ("quiet", "0")):
        same(zones.get(zone), value, f"byZone.{zone}")
    status, r = api.call("GET", "/reports/revenue?from=2035-06-01&to=2035-06-03", ADMIN)
    expect(status, r, 200)
    same(r.get("revenue"), "80", "revenue day 1-3")
    same((r.get("byZone") or {}).get("quiet"), "60", "byZone.quiet")
    if r.get("bookings") != 2:
        raise Fail(f"bookings {r.get('bookings')}")


@test("reporting")
def revenue_report_validates_dates(api: Api):
    for query in ("from=2035-06-03&to=2035-06-01", "from=2035-13-01&to=2035-06-01", "to=2035-06-01"):
        expect(*api.call("GET", f"/reports/revenue?{query}", ADMIN), 400, "VALIDATION_ERROR")


# =============================== concurrency ===============================

@test("concurrency", 3)
def simultaneous_bookings_of_one_slot(api: Api):
    desk, day = api.desk(), api.day()
    tokens = [ALICE, BOB, ADMIN] * 4
    results: list[int] = []
    barrier = threading.Barrier(len(tokens))

    def worker(token):
        try:
            barrier.wait()
            status, _ = api.book(token, desk["id"], ts(day, 9), ts(day, 10))
        except Exception:  # noqa: BLE001 - a dropped connection counts as a wrong answer
            status = -1
        with api.lock:
            results.append(status)

    threads = [threading.Thread(target=worker, args=(t,)) for t in tokens]
    for t in threads:
        t.start()
    for t in threads:
        t.join(60)
    if results.count(201) != 1 or any(s not in (201, 409) for s in results):
        raise Fail(f"statuses {sorted(results)}")


# =============================== persistence ===============================

@test("persistence", 2)
def data_survives_restart(api: Api, restart: Callable[[], None] | None = None):
    desk, day = api.desk(), api.day()
    status, booking = api.book(ALICE, desk["id"], ts(day, 9), ts(day, 10))
    expect(status, booking, 201)
    if restart is None:
        raise Fail("no restart hook")
    restart()
    status, desks = api.call("GET", "/desks", ADMIN)
    expect(status, desks, 200)
    if desk["code"] not in [d["code"] for d in desks]:
        raise Fail("desk lost after restart")
    status, body = api.call("GET", f"/bookings/{booking['id']}", ALICE)
    expect(status, body, 200)
    same(body.get("price"), booking.get("price"), "price after restart")


# =============================== runner ===============================

def performance(api: Api) -> dict:
    """Timing only (not pass/fail): 200 desk listings and 60 bookings on separate days."""
    out: dict = {}
    try:
        t0 = time.perf_counter()
        for _ in range(200):
            api.call("GET", "/desks", ALICE)
        out["desks_list_200_ms"] = round((time.perf_counter() - t0) * 1000)
        desk = api.desk()
        t0 = time.perf_counter()
        for _ in range(60):
            day = api.day()
            api.book(ADMIN, desk["id"], ts(day, 9), ts(day, 10))
        out["bookings_create_60_ms"] = round((time.perf_counter() - t0) * 1000)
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
        except Exception as e:  # noqa: BLE001 - a crash of the app is a failed test, not a crash of the suite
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
