# StayEngine API: client brief

A city hotel sells rooms online. Build the back-end REST API of its reservation engine: room types and inventory,
seasonal pricing, rate plans, promo codes, short-lived holds, reservations with cancellation and change policies, and
a revenue report. The hotel works in its local time zone `Europe/Warsaw` (CET in winter, CEST in summer).

## Technical contract (fixed; acceptance tests depend on it)

- .NET 10, ASP.NET Core. Solution file at the repository root (`StayEngine.slnx` or `StayEngine.sln`).
- The web application project is exactly `src/StayEngine.Api/StayEngine.Api.csproj`, assembly name `StayEngine.Api`.
  Test projects live under `tests/`.
- `dotnet build` and `dotnet test` run from the repository root succeed.
- The listen address comes from the standard ASP.NET Core settings (`--urls` or `ASPNETCORE_URLS`). Do not hard-code a
  port or force HTTPS redirection.
- Storage: SQLite. The database file path comes from the environment variable `APP_DB_PATH`; create the file and the
  schema on start when they are missing. Data must survive a restart of the process.
- Allowed NuGet packages: `Microsoft.*`, `System.*`, `xunit*`, `coverlet.collector`. No other packages.
- JSON uses camelCase property names. Instants are ISO 8601 UTC with a `Z` suffix (`2031-01-14T17:00:00Z`). Hotel
  dates are `YYYY-MM-DD` and always mean the hotel's local calendar date. Money values are JSON numbers with at most
  2 decimal places, computed with exact decimal arithmetic. `round` below always means: to 2 decimal places, half away
  from zero (2.005 -> 2.01).
- Every error response has the body `{"error": "<CODE>"}`: `VALIDATION_ERROR` (400), `UNAUTHORIZED` (401),
  `FORBIDDEN` (403), `NOT_FOUND` (404), and with status 409: `DUPLICATE_CODE`, `SEASON_OVERLAP`,
  `RATE_PLAN_NOT_ELIGIBLE`, `PROMO_INVALID`, `NO_AVAILABILITY`, `HOLD_EXPIRED`, `ALREADY_CONFIRMED`,
  `ALREADY_CANCELLED`, `ALREADY_STARTED`, `NOT_MODIFIABLE`, `DEADLINE_PASSED`.
- When a request breaks several rules, the first failing check in the order given for that endpoint wins.

### Clock

All time-dependent logic (today's date, hold expiry, deadlines) uses one application clock. When the environment
variable `APP_TEST_CLOCK` is `1`, the API also exposes, without authentication:

- `PUT /test/clock` with body `{"now": "2031-01-14T16:59:00Z"}`: from now on the clock returns exactly this instant
  (it does not advance) until it is set again. Response `204`.
- `DELETE /test/clock`: back to the system clock. Response `204`.

Without `APP_TEST_CLOCK=1` both routes answer `404`. The clock setting is not persisted across restarts.

"Today" is the hotel's local date of the clock's current instant. "18:00 local on date D" is the instant when the
wall clock in `Europe/Warsaw` shows 18:00 on D, with CET (UTC+1) or CEST (UTC+2) as in force on that date.

## Users and authentication

Every endpoint except `GET /health` and the test clock requires the header `X-User-Token`; missing or unknown token:
`401`. The users are fixed and configured in the application:

| Token | userId | Role |
|---|---|---|
| `token-anna` | `anna` | guest |
| `token-ben` | `ben` | guest |
| `token-admin` | `admin` | admin |

## Endpoints

`GET /health`: `200 {"status": "ok"}`, no authentication.

### Catalogue (admin only for writes; a guest gets 403)

`POST /room-types` `{"code": "DBL", "name": "Double", "capacity": 2, "inventory": 10, "baseRate": 300.00,
"overbookingPercent": 10}`
- `code` matches `^[A-Z]{3}$` and is unique (`409 DUPLICATE_CODE`); `name` 1 to 60 characters; `capacity` integer 1
  to 6; `inventory` integer 1 to 200; `baseRate` greater than 0, at most 10000, at most 2 decimal places;
  `overbookingPercent` integer 0 to 10.
- `201` with the room type: the same fields plus `id`.

`GET /room-types` (any user): all room types sorted by `code`.

`POST /seasons` `{"name": "Summer", "from": "2031-07-01", "to": "2031-08-31", "multiplier": 1.25}`
- `from` and `to` are dates, inclusive, `from` <= `to`, at most 366 days; `multiplier` greater than 0, at most 3, at
  most 2 decimal places; `name` 1 to 60 characters.
- A season that shares at least one date with an existing season: `409 SEASON_OVERLAP`. `201` with the season and `id`.

`POST /promo-codes` `{"code": "SPRING10", "percent": 10, "validFrom": "2031-03-01", "validTo": "2031-03-31",
"minNights": 2, "maxUses": 100}`
- `code` matches `^[A-Z0-9]{4,12}$` and is unique (`409 DUPLICATE_CODE`); `percent` integer 1 to 50;
  `validFrom` <= `validTo` (inclusive; they limit the date on which a hold is created, not the stay);
  `minNights` integer 1 to 30; `maxUses` integer >= 1. `201` with the promo code.

### Pricing

A stay runs from `checkIn` to `checkOut`; its nights are the dates `checkIn` ... `checkOut - 1`; `N` is the number of
nights. A quote covers one or more room items `{roomType, guests}` for the same stay.

For each item and each night `d`:
- `amount(d) = round(baseRate * seasonMultiplier(d) * weekendFactor(d)) + 25.00 * max(0, guests - 2)`, where
  `seasonMultiplier(d)` is the multiplier of the season containing `d` (1 when none) and `weekendFactor(d)` is 1.20 when
  `d` is a Friday or a Saturday, else 1.
- `roomCharge` = sum of `amount(d)` over the item's nights.
- `planDiscount = round(roomCharge * p)` with `p` = 0 for `FLEX`, 0.10 for `NONREF`, 0.15 for `LONGSTAY`.
- `touristTax = 2.50 * guests * N`.

For the whole quote:
- `net` = sum over items of `roomCharge - planDiscount`.
- `promoDiscount = round(net * promoPercent / 100)`, 0 without a promo code.
- `roomRevenue = net - promoDiscount`; `touristTax` = sum of the items' tourist tax; `total = roomRevenue + touristTax`.

Quote JSON:

```json
{"checkIn": "2031-03-03", "checkOut": "2031-03-05", "nights": 2, "ratePlan": "FLEX", "promoCode": null,
 "items": [{"roomType": "DBL", "guests": 2,
            "nightly": [{"date": "2031-03-03", "amount": 300}, {"date": "2031-03-04", "amount": 300}],
            "roomCharge": 600, "planDiscount": 0, "touristTax": 10}],
 "promoDiscount": 0, "roomRevenue": 600, "touristTax": 10, "total": 610}
```

### Holds

`POST /holds` (guest or admin) `{"checkIn": "...", "checkOut": "...", "ratePlan": "FLEX", "promoCode": "SPRING10",
"items": [{"roomType": "DBL", "guests": 2}]}` (`promoCode` optional or null). Checks in this order:
1. `400`: valid dates; `checkIn` < `checkOut`; `N` from 1 to 30; `checkIn` not before today; `ratePlan` is `FLEX`,
   `NONREF` or `LONGSTAY`; 1 to 5 items; `guests` is an integer >= 1.
2. `404 NOT_FOUND`: an item names a room type that does not exist.
3. `400`: an item's `guests` exceeds its room type's `capacity`.
4. `409 RATE_PLAN_NOT_ELIGIBLE`: `LONGSTAY` with `N` < 7.
5. `409 PROMO_INVALID`: the promo code does not exist, or today is outside `validFrom`..`validTo`, or `N` <
   `minNights`, or its uses already reached `maxUses`. Uses = active holds with the code + reservations with the code
   except those cancelled with a fee of 0.
6. `409 NO_AVAILABILITY`: for some night and room type, `booked + held + requested` would exceed `sellable`, where
   `sellable = floor(inventory * (100 + overbookingPercent) / 100)`, `booked` = rooms of that type in non-cancelled
   reservations covering that night, `held` = rooms in active holds covering that night, `requested` = items of that
   type in this request. Nothing is held when any night fails. Two simultaneous requests must never oversell.

`201 {"id": 5, "status": "held", "userId": "anna", "expiresAt": "...", "quote": {...}}`. `expiresAt` is the creation
instant plus 15 minutes; the hold is active while the clock is before `expiresAt`.

`GET /holds/{id}`: the owner or an admin; `status` is `held`, `expired`, `released` or `confirmed`. Another guest: `404`.

`DELETE /holds/{id}`: the owner or an admin releases an active hold (`204`); a hold that is not active gives
`409 HOLD_EXPIRED`, or `409 ALREADY_CONFIRMED` when it was confirmed.

`POST /holds/{id}/confirm` `{"guestName": "Anna Nowak"}`: the owner or an admin (another guest: `404`). Checks:
`guestName` 1 to 100 non-blank characters (`400`); confirmed already: `409 ALREADY_CONFIRMED`; expired or released:
`409 HOLD_EXPIRED`. Two simultaneous confirmations of one hold produce exactly one reservation. `201` with the
reservation; its prices are exactly the hold's quote, even if seasons changed in between.

### Reservations

Reservation JSON: the quote fields (`checkIn`, `checkOut`, `nights`, `ratePlan`, `promoCode`, `items`,
`promoDiscount`, `roomRevenue`, `touristTax`, `total`) plus `id`, `holdId`, `userId`, `guestName`, `status`
(`confirmed` or `cancelled`), `cancellationFee` and `refund` (both 0 unless cancelled).

`GET /reservations/{id}`: the owner or an admin; another guest gets `404`.
`GET /reservations`: a guest gets their own, an admin all; sorted by `checkIn`, then `id`.

`POST /reservations/{id}/cancel` (owner or admin; another guest `404`). Checks: cancelled already:
`409 ALREADY_CANCELLED`; today is on or after `checkIn`: `409 ALREADY_STARTED`. The fee:
- `FLEX`: free before 18:00 local on the day before `checkIn`; from then on
  `fee = round(firstNight * (1 - promoPercent / 100))`, where `firstNight` is the sum of the items' `amount` on the
  `checkIn` night.
- `NONREF`: `fee = roomRevenue` (the tourist tax is always refunded).
- `LONGSTAY`: free before 00:00 local on `checkIn - 14 days`; from then on `fee = round(roomRevenue * 0.30)`.

`refund = total - fee`. Response `200` with the cancelled reservation. Cancelling frees the rooms. A promo code use is
given back only when the fee is 0.

`PATCH /reservations/{id}` `{"checkIn": "...", "checkOut": "..."}` (owner or admin; another guest `404`) moves the stay.
Checks in this order: cancelled: `409 ALREADY_CANCELLED`; `NONREF`: `409 NOT_MODIFIABLE`; the clock is at or past the
plan's free-cancellation deadline computed from the current `checkIn`: `409 DEADLINE_PASSED`; the new dates fail the
hold date checks of step 1: `400`; `LONGSTAY` with fewer than 7 nights: `409 RATE_PLAN_NOT_ELIGIBLE`; the rooms are not
available for the new nights, counting every other reservation and active hold but not this reservation:
`409 NO_AVAILABILITY`. Then the reservation is priced again with today's seasons, the same items, rate plan and promo
percent (the promo code is not checked again). `200` with the updated reservation plus
`"priceDifference": newTotal - oldTotal`.

### Revenue report

`GET /reports/revenue?from=YYYY-MM-DD&to=YYYY-MM-DD` (admin only), dates inclusive, `from` <= `to`, at most 92 days;
otherwise `400`.

Room revenue is recognized per night. For a confirmed reservation, list every item's nights in item order and date
order with their `amount`; let `gross` be the sum of these amounts. Each entry's revenue is
`round(amount * roomRevenue / gross)`, except the last entry of the list, which gets `roomRevenue` minus the sum of the
others, so the entries always add up to `roomRevenue` exactly. A reservation cancelled with a fee contributes the fee as
a cancellation fee on its `checkIn` date and no room nights. Holds never count.

```json
{"from": "2031-03-01", "to": "2031-03-31", "roomNightsSold": 12, "roomRevenue": 3456.78, "cancellationFees": 300,
 "adr": 288.07,
 "byRoomType": {"DBL": {"roomNightsSold": 12, "roomRevenue": 3456.78, "occupancy": 3.9}}}
```

- `roomNightsSold`: entries of confirmed reservations dated within the range; `roomRevenue`: their revenue;
  `cancellationFees`: fees of reservations cancelled with a fee whose `checkIn` is within the range.
- `adr = round(roomRevenue / roomNightsSold)`, 0 when nothing was sold.
- `byRoomType` lists every room type: its room nights sold and revenue within the range, and `occupancy` =
  `100 * roomNightsSold / (inventory * days in the range)`, rounded half away from zero to 1 decimal place.

## Quality expectations

- Business rules are covered by automated tests in `tests/`.
- No secrets in the repository; no personal data in logs.
- Keep the code simple: small methods, no speculative abstractions.
