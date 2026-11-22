# DeskBooking API: client brief

A coworking space rents desks by the hour. Desks belong to zones (`quiet`, `open`, `meeting`). Members book desks; an
administrator manages desks and sees revenue. Build the back-end REST API.

## Technical contract (fixed; acceptance tests depend on it)

- .NET 10, ASP.NET Core. Solution file at the repository root (`DeskBooking.slnx` or `DeskBooking.sln`).
- The web application project is exactly `src/DeskBooking.Api/DeskBooking.Api.csproj` and its assembly name is
  `DeskBooking.Api`. Test projects live under `tests/`.
- `dotnet build` and `dotnet test` run from the repository root succeed.
- The listen address comes from the standard ASP.NET Core settings (`--urls` or `ASPNETCORE_URLS`). Do not hard-code
  a port or force HTTPS redirection.
- Storage: SQLite. The database file path comes from the environment variable `APP_DB_PATH`; create the file and
  the schema on start when they are missing. Data must survive a restart of the process.
- Allowed NuGet packages: `Microsoft.*`, `System.*`, `xunit*`, `coverlet.collector`. No other packages.
- JSON uses camelCase property names. Timestamps are ISO 8601 UTC with a `Z` suffix, for example
  `2030-01-15T09:00:00Z`. Money values are JSON numbers with at most 2 decimal places.
- Money uses exact decimal arithmetic. Rounding: to 2 decimal places, half away from zero (5.005 -> 5.01).
- Every error response has the body `{"error": "<CODE>"}` with one of the codes below.

| HTTP | Code | When |
|---|---|---|
| 400 | `VALIDATION_ERROR` | malformed JSON, missing or invalid fields, invalid query parameters |
| 401 | `UNAUTHORIZED` | missing or unknown token |
| 403 | `FORBIDDEN` | authenticated, but the role does not allow the action |
| 404 | `NOT_FOUND` | the resource does not exist or the caller may not see it |
| 409 | `DUPLICATE_CODE`, `DESK_TAKEN`, `LIMIT_REACHED`, `ALREADY_CANCELLED`, `ALREADY_STARTED` | business rule conflicts |

## Users and authentication

Every endpoint except `GET /health` requires the header `X-User-Token`. The users are fixed and configured in the
application (no registration):

| Token | userId | Role |
|---|---|---|
| `token-alice` | `alice` | member |
| `token-bob` | `bob` | member |
| `token-admin` | `admin` | admin |

## Endpoints

### `GET /health`
`200 {"status": "ok"}`, no authentication.

### Desks

`POST /desks` (admin only) with body `{"code": "A-01", "zone": "open", "hourlyRate": 12.50}`
- `code` matches `^[A-Z]-[0-9]{2}$` and is unique; `zone` is one of `quiet`, `open`, `meeting`;
  `hourlyRate` is greater than 0, at most 500, with at most 2 decimal places.
- `201` with the desk `{"id": 1, "code": "A-01", "zone": "open", "hourlyRate": 12.5}`; `409 DUPLICATE_CODE` when the
  code exists; `400` on invalid input; `403` for members.

`GET /desks?zone=<zone>` (any user): all desks, or only the given zone, sorted by `code` ascending. An unknown zone
is a `400`.

`POST /desks/import` (admin only), content type `text/csv`, body is a CSV file:
- The first line is exactly `code,zone,hourlyRate`; otherwise `400` and nothing is imported.
- Every following non-empty line is one desk. Valid lines are imported; invalid lines are skipped and reported.
  Empty lines are ignored but still count for line numbers. Lines may end with `\n` or `\r\n`.
- A line is invalid when a field breaks the desk rules (`VALIDATION_ERROR`, also for a wrong number of fields) or
  its code already exists in the database or on an earlier line of the same file (`DUPLICATE_CODE`).
- `200 {"imported": 2, "errors": [{"line": 3, "error": "VALIDATION_ERROR"}]}`; `line` is the 1-based line number in
  the file (the header is line 1); errors are sorted by line.

### Bookings

A booking: `{"id": 7, "deskId": 1, "userId": "alice", "start": "2030-01-15T09:00:00Z", "end": "2030-01-15T11:30:00Z",
"price": 31.25, "status": "active", "cancellationFee": 0}`. `status` is `active` or `cancelled`.

`POST /bookings` (member or admin) with body `{"deskId": 1, "start": "...", "end": "..."}`. Checks in this order:
1. Validation (`400 VALIDATION_ERROR`): both timestamps valid UTC; `start` < `end`; both on a full or half hour
   (minutes 00 or 30, seconds 0); duration from 30 minutes to 8 hours inclusive; `start` not earlier than the
   current server time.
2. The desk exists (`404 NOT_FOUND`).
3. No overlap with an active booking of the same desk (`409 DESK_TAKEN`). Intervals are half-open: a booking ending at
   10:00 does not overlap one starting at 10:00. Two simultaneous requests for the same slot must never both succeed.
4. The user has fewer than 3 active bookings starting on the same UTC calendar day as the new one
   (`409 LIMIT_REACHED`).

Price: `hours` = duration in hours. In the `meeting` zone at least 1 hour is billed. `price = hourlyRate * billed
hours`; a booking of 6 hours or longer gets a 20% discount. Round as defined above. Response `201` with the booking.

`GET /bookings/{id}`: the owner or an admin gets `200` with the booking. Any other member gets `404 NOT_FOUND`, the same
as for an id that does not exist (do not reveal that it exists).

`GET /bookings`: a member gets their own bookings (active and cancelled); an admin gets all bookings. Optional
`?userId=<id>` filter: allowed for an admin, and for a member only with their own id (another id: `403`). Sorted by
`start` ascending, then `id`.

`POST /bookings/{id}/cancel`: the owner or an admin. Another member gets `404`. A cancelled booking gives
`409 ALREADY_CANCELLED`; a booking whose start is not in the future gives `409 ALREADY_STARTED`. The cancellation fee
is 50% of the price (rounded as above) when the start is less than 24 hours away, otherwise 0. Response `200` with
the booking (`status: "cancelled"`, `cancellationFee` set). A cancelled booking frees its slot and does not count
for the daily limit.

### Reports

`GET /reports/revenue?from=YYYY-MM-DD&to=YYYY-MM-DD` (admin only): bookings whose start falls on a UTC date from
`from` to `to` inclusive. Response `200 {"from": "2030-01-01", "to": "2030-01-31", "bookings": 4, "revenue": 120.5,
"byZone": {"quiet": 0, "open": 90.5, "meeting": 30}}`, where `bookings` counts active bookings and `revenue` is the
sum of the prices of active bookings plus the cancellation fees of cancelled ones; `byZone` splits the revenue and
always lists the three zones. Missing or invalid dates, or `from` after `to`: `400`.

## Quality expectations

- Business rules are covered by automated tests in `tests/`.
- No secrets in the repository; no personal data in logs.
- Keep the code simple: small methods, no speculative abstractions.
