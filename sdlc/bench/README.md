# Benchmark modeli (Claude Code)

Ta sama mini-aplikacja (DeskBooking API w .NET 10, [brief.md](brief.md)) budowana przez różne kombinacje modeli.
Pytanie główne: czy **Fable 5.2 (analiza, projekt, review) + Opus 5.5 (kod)** wychodzi lepiej i taniej niż
Opus wszędzie albo Opus (plan) + Sonnet (kod). Wariant Sonnet wszędzie jest w bench.json, ale wyłączony: Sonnet
nie robi analizy ani planu.

## Uruchomienie

Wymagania: zalogowany `claude` (Claude Code), .NET 10 SDK (`dotnet`), `git`, Python 3.10+.

```bash
python sdlc/bench/bench.py selftest                 # 30 s, bez modeli: sprawdza ukryte testy
python sdlc/bench/bench.py run --name baseline      # całość: wszystkie warianty x powtórzenia + raport
python sdlc/bench/bench.py report baseline          # raport (md + html) jeszcze raz
python sdlc/bench/bench.py report baseline po-zmianach   # porównanie dwóch przebiegów
python sdlc/bench/bench.py status baseline          # co gotowe, co zostało
```

`run` z tą samą nazwą **wznawia**: gotowe powtórzenia zostają, niedokończone startują od nowa. Gdy sesja trafi na
limit planu, benchmark zatrzymuje się sam; ta sama komenda po resecie limitu kontynuuje. Powtórzenia idą na
przemian (powtórzenie 1 wszystkich wariantów, potem 2...), więc przerwany przebieg i tak daje porównywalne dane.

Rozsądna kolejność: najpierw `run --name baseline --reps 1` (sprawdzasz, że wszystko działa, i widzisz realny
koszt jednej aplikacji), potem `run --name baseline --reps 3` (dobuduje tylko powtórzenia 2 i 3).

## Gdzie są wyniki

Domyślnie `~/sdlc-bench/<nazwa>/` (zmiana: `out_dir` w [bench.json](bench.json)), nigdy w tym repozytorium:

```text
<nazwa>/manifest.json                       wersje claude/dotnet, commit fabryki, hashe briefu, testów i promptów
<nazwa>/<wariant>/rep-<n>/workspace/        repozytorium aplikacji (git, commit po każdym kroku)
<nazwa>/<wariant>/rep-<n>/sessions/         prompt, surowy JSON i stderr każdej sesji claude
<nazwa>/<wariant>/rep-<n>/score/            logi buildu i testów, wynik ukrytych testów, analiza
<nazwa>/<wariant>/rep-<n>/review.json       uwagi reviewera
<nazwa>/<wariant>/rep-<n>/metrics.json      wszystkie liczby tego powtórzenia
<nazwa>/report.md, report.html, report.json raport przebiegu
compare-<a>-vs-<b>/report.*                 porównanie przebiegów
```

## Przebieg jednego powtórzenia

Wariant `pipeline` (planista / koder z [bench.json](bench.json)):

1. **design** (planista): `docs/design.md` + 3–8 zadań `tasks/T0n.yaml` w formacie specyfikacji fabryki. Zły format:
   jedna sesja poprawkowa (liczona jako poprawka).
2. **implement** (koder): każde zadanie w świeżej sesji. Po sesji benchmark sam uruchamia `dotnet build` i
   `dotnet test`; czerwone: sesja `fix_build` z końcówką błędów (maks. 2, każda liczona jako poprawka).
3. **review** (planista, tylko odczyt): uwagi `blocker/major/minor` w JSON.
4. **fix_review** (koder): gdy są blocker/major; potem znów build i testy.
5. **ocena** (bez modeli): build Release, ukryte testy, własne testy i pokrycie, analizatory Roslyn
   (`AnalysisMode=All`), metryki kodu, pakiety, statystyki git.
6. **sędzia** (Fable, ślepy: widzi tylko `src/`, `tests/` i brief, bez nazwy wariantu): oceny 1–10.
   Koszt sędziego nie wchodzi do kosztu wariantu.

Wariant `solo` (wyłączony domyślnie): jedna sesja buduje całość, potem review i poprawki. Włącz w bench.json, jeśli
chcesz sprawdzić, czy osobny plan w ogóle się opłaca.

Sesje nie mają dostępu do sieci (WebFetch/WebSearch wyłączone) ani subagentów; Bash tylko `dotnet` i `git`.

## Co jest mierzone

| Obszar | Miara |
|---|---|
| Bliskość ideału | **ukryte testy** (33 testy black-box po HTTP, wagi wg ważności): kontrakt, auth, walidacja, cennik i zaokrąglenia, reguły, bezpieczeństwo (IDOR), import CSV, raport, współbieżność, trwałość po restarcie. Agenci ich nie widzą. |
| Koszt | tokeny per model (wejście, wyjście, cache) z JSON-a Claude Code, przeliczone wg cennika w bench.json; obok koszt podany przez Claude Code |
| Poprawki | sesje naprawy buildu, poprawki planu, nieudane zadania, liczba blocker/major z review |
| Jakość kodu | LOC, najdłuższa metoda, metody > 40 linii, złożoność (przybliżona) i CA1502/1505/1506, duplikacja, ostrzeżenia/KLOC, własne testy i pokrycie, niedozwolone pakiety |
| Pomocniczo | ślepa ocena sędziego, czas, liczba tur |

Raport pokazuje średnie i zakres z powtórzeń, front Pareto (jakość vs koszt), koszt per etap i to, które ukryte
testy padały w którym wariancie. Różnica mniejsza niż rozrzut między powtórzeniami to szum, nie wynik.

## Koszt i czas (szacunek przed pierwszym przebiegiem)

Jedno powtórzenie to 8–12 sesji Claude Code: zwykle 1–2,5 h i, w przeliczeniu na cennik API, kilka do kilkudziesięciu
dolarów (Sonnet najtaniej, warianty z Fable najdrożej). 3 warianty × 3 powtórzenia to więc rząd 10–22 h pracy
sekwencyjnej. Na subskrypcji zapłacisz limitami, nie dolarami; benchmark zatrzyma się na limicie i wznowisz go
później. `--parallel 2` skraca czas o połowę, ale szybciej zjada limit. Gdy w środowisku jest `ANTHROPIC_API_KEY`,
Claude Code rozlicza się z API.

## Zmiany

- Warianty, powtórzenia, limity tur i czasu, cennik, model sędziego: [bench.json](bench.json).
- Prompty etapów: [prompts/](prompts/). Są identyczne dla wszystkich wariantów; zmiana promptów zmienia hash w
  `manifest.json`, więc porównuj tylko przebiegi z tymi samymi hashami (albo świadomie: przed i po zmianie).
- Brief i ukryte testy: [brief.md](brief.md), [hidden/acceptance.py](hidden/acceptance.py). Po każdej zmianie
  `bench.py selftest` musi przejść: implementacja referencyjna ([hidden/reference_app.py](hidden/reference_app.py))
  zalicza wszystko, a każdy z czterech wstrzykniętych błędów (pieniądze na float, wyciek cudzej rezerwacji,
  domknięte przedziały, brak limitu) jest wyłapany.
- Ponowna ocena gotowego powtórzenia bez modeli: `bench.py rescore <nazwa> <wariant> <n>`.
- Dodatkowe flagi CLI (np. poziom effort, jeśli twoja wersja Claude Code go obsługuje): `claude.extra_args`.

## Ograniczenia

- Domyślny effort każdego modelu (Fable `high`, Opus i Sonnet wg ustawień Claude Code); różnice effortu są częścią
  porównania, nie zostały wyrównane.
- Twoje globalne ustawienia Claude Code (`~/.claude`) działają we wszystkich wariantach jednakowo.
- Metryki złożoności to przybliżenie z analizy tekstu C# plus reguły CA; służą do porównania wariantów, nie jako
  absolutna ocena.
- Sędzia-model ma własne skrzywienia; decydują ukryte testy i koszt.
