# Benchmark modeli (Claude Code)

Ta sama aplikacja budowana przez różne przydziały modeli do trzech ról: **plan** (analiza, projekt, zadania),
**kod** (implementacja i poprawki), **review**. Punkt odniesienia to Opus 5.5 we wszystkich rolach; pozostałe warianty
zmieniają jedną rolę naraz, więc każdy pokazuje, co daje (i ile kosztuje) inny model w tej roli:

| Wariant | Plan | Kod | Review | Pytanie |
|---|---|---|---|---|
| `opus-opus` | Opus | Opus | Opus | punkt odniesienia |
| `fable-plan` | Fable | Opus | Opus | czy Fable jako planista się opłaca? |
| `fable-review` | Opus | Opus | Fable | czy Fable jako reviewer się opłaca? |
| `fable-opus` | Fable | Opus | Fable | obie role naraz |
| `opus-sonnet` | Opus | Sonnet | Opus | czy Sonnet wystarczy do kodu? |

`sonnet-sonnet` i `opus-solo` są w bench.json, ale wyłączone.

## Zadania

| Zadanie | Co to jest | Ukryte testy |
|---|---|---|
| `stayengine` (domyślne, v2) | silnik rezerwacji hotelu: cennik sezonowy i weekendowy, dopłaty za gości, plany taryfowe, kody promocyjne z limitem użyć, blokady pokoi wygasające po 15 min, overbooking, anulacje i zmiany z terminami w strefie Europe/Warsaw (z przejściem na czas letni), rozksięgowanie przychodu na noce z resztą z zaokrągleń, raport | 45 testów, 12 wstrzykniętych błędów |
| `deskbooking` (v1) | prosta rezerwacja biurek | 33 testy, 4 wstrzyknięte błędy; w pierwszym przebiegu wszystkie warianty miały 100%, więc nie rozróżnia modeli |

Zadanie v2 ma kontrakt z zegarem testowym (`PUT /test/clock`, gdy `APP_TEST_CLOCK=1`), żeby ukryte testy mogły
sprawdzić wygasanie blokad, terminy anulacji i zmianę czasu. Brief: [tasks/stayengine/brief.md](tasks/stayengine/brief.md).

## Uruchomienie

Wymagania: Claude Code (natywny instalator), .NET 10 SDK, `git`, Python 3.10+.

```bash
python sdlc/bench/bench.py selftest                                   # ~1 min, bez modeli: oba zestawy testów
python sdlc/bench/bench.py run --name v2 --reps 1    # wszystkie włączone warianty, po jednym razie
python sdlc/bench/bench.py run --name v2 --reps 3    # ta sama nazwa: dobudowuje powtórzenia 2 i 3
python sdlc/bench/bench.py report v2                                  # raport (md + html)
python sdlc/bench/bench.py report baseline v2                         # zestawienie z przebiegiem v1
python sdlc/bench/bench.py status v2                                  # co gotowe, co zostało
```

- Bez `--task` używane jest `task` z [bench.json](bench.json) (`stayengine`). Stare zadanie: `--task deskbooking`.
  Przebieg zapamiętuje swoje zadanie; inne zadanie wymaga innej nazwy (`--name`).
- `run` z tą samą nazwą **wznawia**: gotowe powtórzenia zostają, niedokończone startują od nowa. Na limicie planu
  benchmark zatrzymuje się sam; ta sama komenda po resecie limitu kontynuuje.
- Benchmark sam szuka działającego `claude` (PATH, potem `%USERPROFILE%\.local\bin\claude.exe`) i pomija zepsute
  instalacje z npm; inną ścieżkę wskażesz przez zmienną `BENCH_CLAUDE`.

## Gdzie są wyniki

Domyślnie `~/sdlc-bench/<nazwa>/` (zmiana: `out_dir` w bench.json), nigdy w tym repozytorium:

```text
<nazwa>/manifest.json                       zadanie, wersje claude/dotnet, commit fabryki, hashe briefu, testów, promptów
<nazwa>/<wariant>/rep-<n>/workspace/        repozytorium aplikacji (git, commit po każdym kroku)
<nazwa>/<wariant>/rep-<n>/sessions/         prompt, surowy JSON i stderr każdej sesji claude
<nazwa>/<wariant>/rep-<n>/score/            logi buildu i testów, wynik ukrytych testów (hidden.json), analiza
<nazwa>/<wariant>/rep-<n>/review.json       uwagi reviewera
<nazwa>/<wariant>/rep-<n>/metrics.json      wszystkie liczby tego powtórzenia
<nazwa>/report.md, report.html, report.json raport przebiegu
compare-<a>-vs-<b>/report.*                 zestawienie przebiegów
```

## Przebieg jednego powtórzenia

Wariant `pipeline` (role z bench.json):

1. **design** (planista): `docs/design.md` + zadania `tasks/T0n.yaml` (v2: 4–10, v1: 3–8). Zły format: jedna
   sesja poprawkowa; dalej zły: koder buduje całość w jednej sesji (odnotowane w `notes`).
2. **implement** (koder): każde zadanie w świeżej sesji. Po sesji benchmark sam uruchamia `dotnet build` i
   `dotnet test`; czerwone: sesja `fix_build` z końcówką błędów (maks. 2, liczone jako poprawki).
3. **review** (reviewer, tylko odczyt): uwagi `blocker/major/minor` w JSON.
4. **fix_review** (koder): gdy są blocker/major; potem znów build i testy.
5. **ocena** (bez modeli): build Release, ukryte testy, własne testy i pokrycie, analizatory Roslyn, metryki kodu,
   pakiety, statystyki git.
6. **sędzia** (Fable, ślepy: widzi tylko `src/`, `tests/` i brief): oceny 1–10. Nie wchodzi do kosztu wariantu.

Wariant `solo` (wyłączony): jedna sesja buduje całość, potem review i poprawki.

Sesje nie mają sieci (WebFetch/WebSearch wyłączone) ani subagentów; Bash tylko `dotnet` i `git`.

## Co jest mierzone

| Obszar | Miara |
|---|---|
| Bliskość ideału | **ukryte testy** black-box po HTTP z wagami; agenci ich nie widzą |
| Koszt | tokeny per model z JSON-a Claude Code, przeliczone wg cennika w bench.json (obok koszt podany przez Claude Code) |
| Poprawki | sesje naprawy buildu, poprawki planu, nieudane zadania, blocker/major z review |
| Jakość kodu | LOC, najdłuższa metoda, metody > 40 linii, złożoność, duplikacja, istotne ostrzeżenia/KLOC (kompilator, reguły niezawodności i bezpieczeństwa, metryki utrzymywalności; bez reguł stylu), własne testy i pokrycie, niedozwolone pakiety |
| Pomocniczo | ślepa ocena sędziego, czas, tury |

Raport: średnie i zakres z powtórzeń, front Pareto (jakość vs koszt), koszt per etap, które ukryte testy padały w
którym wariancie. Różnica mniejsza niż rozrzut między powtórzeniami to szum.

## Koszt i czas

Przebieg v1 (3 warianty × 3 powtórzenia) kosztował w przeliczeniu na API 69 USD budowy + 7,5 USD sędziego;
aplikacja kosztowała 5–11,5 USD. Zadanie v2 jest kilka razy większe: licz się z 2–4 h i rzędem 15–40 USD na jedno
powtórzenie. Pięć wariantów to więc 10–20 h i rząd 100–200 USD na rundę powtórzeń; pełne 3 powtórzenia to
30–60 h. Dlatego najpierw `--reps 1`.

## Zmiany

- Warianty, powtórzenia, domyślne zadanie, limity, cennik, sędzia: [bench.json](bench.json); limity specyficzne dla
  zadania: `tasks/<zadanie>/task.json`.
- Prompty etapów: [prompts/](prompts/), wspólne dla wszystkich zadań i wariantów; ich hashe są w `manifest.json`.
- Nowe zadanie: `tasks/<nazwa>/` z `brief.md`, `hidden/acceptance.py` (funkcja `run_suite`),
  `hidden/reference_app.py` i `task.json` (projekt, dll, zmienne środowiska aplikacji, liczba zadań w planie, limity,
  mutacje). `bench.py selftest` musi przejść: referencja zalicza wszystko, każda mutacja jest wyłapana.
- Ponowna ocena gotowego powtórzenia bez modeli: `bench.py rescore <nazwa> <wariant> <n>`.

## Ograniczenia

- Domyślny effort każdego modelu; różnice effortu są częścią porównania.
- Globalne ustawienia Claude Code (`~/.claude`) działają we wszystkich wariantach jednakowo; nie zmieniaj ich w trakcie.
- Metryki złożoności to przybliżenie z analizy tekstu C# plus reguły CA; służą do porównania wariantów.
- Sędzia to Fable, więc może lekko faworyzować kod powstały z planu Fable; decydują ukryte testy i koszt.
