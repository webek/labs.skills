# Instrukcja pracy z fabryką oprogramowania

Dla ludzi: kierownika projektu, analityka, architekta, programisty. Agenci czytają `AGENTS.md` i skille, nie ten plik.

## 1. Jak to działa w skrócie

Jedno repozytorium to jeden projekt klienta. Orkiestrator (skill `sdlc-factory`) prowadzi projekt przez 11 faz i przekazuje pracę subagentom ról (analityk, architekt, UX, programista, reviewer, QA, audytor bezpieczeństwa, technical writer, DevOps). Zatrzymuje się tylko wtedy, gdy potrzebuje człowieka:

| Stop | Kiedy | Co robisz |
|---|---|---|
| Wywiad | koniec analizy materiałów | odpowiadasz na pytania (częściowo też można) |
| **G1** | po specyfikacji, architekturze i prototypie | akceptujesz zakres, technologię, koszt, makiety |
| Decyzja `Q-###` | sprawa nieodwracalna (koszt, licencja, produkcja, dane) | wybierasz wariant |
| **G2** | po testach akceptacyjnych (UAT) | potwierdzasz, że aplikacja działa zgodnie ze specyfikacją |
| **G3** | plan wdrożenia gotowy i sprawdzony na stagingu | zgadzasz się na produkcję |

Checkpointy `CP-###` nie zatrzymują pracy. To fragmenty aplikacji gotowe do obejrzenia, a uwagi zgłaszasz w dowolnym momencie.

## 2. Jednorazowa konfiguracja (repozytorium szablonu fabryki)

Wymagania na komputerze: Git, Python 3.10+, Docker (lub Podman), [GitHub CLI](https://cli.github.com) `gh` zalogowane (`gh auth login`) oraz co najmniej jedna platforma agentowa: Claude Code, GitHub Copilot (VS Code, tryb agenta) lub Factory (`droid`).

```bash
git init -b main
git add .
git update-index --chmod=+x sdlc/hooks/commit-msg sdlc/hooks/pre-push   # hooki wykonywalne na Linux/macOS
git commit -m "chore: add software factory"
gh repo create <org>/software-factory --private --source . --push
```

Na GitHubie w ustawieniach repozytorium zaznacz **Template repository**. Każdy projekt klienta powstaje z tego szablonu, więc ulepszenia fabryki wprowadzasz tutaj.

## 3. Nowy projekt klienta

```bash
gh repo create <org>/<klient>-<aplikacja> --private --template <org>/software-factory --clone
cd <klient>-<aplikacja>
git config core.hooksPath sdlc/hooks          # w każdym klonie, także u każdego członka zespołu
git switch -c develop && git push -u origin develop
python sdlc/tools/state.py --help             # test: Python działa
```

Ustawienia repozytorium na GitHubie (raz na projekt):
1. **Branch protection** dla `main` i `develop`: wymagany PR, wymagany zielony check `sdlc-checks`, zakaz force-push.
2. **Environments**: `staging` oraz `production` z *Required reviewers*, czyli wdrożenie na produkcję wymaga kliknięcia człowieka.
3. **Labels**: `type:checkpoint`, `type:bug`, `type:change-request`, `type:decision`, których używają szablony zgłoszeń.

## 4. Katalog `context/` — wszystko, co wiemy o projekcie

To skrzynka odbiorcza. Wrzucasz do niej materiały **w dowolnej fazie**, a orkiestrator przy każdym starcie i wznowieniu sprawdza, co nowego, i przenosi to do dokumentacji.

| Folder | Co wrzucać |
|---|---|
| `context/client/` | wszystko od klienta, bez zmian: opis pomysłu, specyfikacja, zapytanie ofertowe, maile, istniejąca dokumentacja, makiety, arkusze, zanonimizowane przykładowe dane, odpowiedzi na wywiad |
| `context/team/` | Wasza praca: notatki ze spotkań i warsztatów, ręczne analizy, szkice ekranów, ustalenia telefoniczne, wyceny, własne propozycje wymagań |
| `context/reference/` | wiedza z zewnątrz: dokumentacja API integracji, przepisy, normy, zrzuty konkurencji, brandbook |

Zasady:
- **Nazwy z datą** dla rzeczy w czasie: `2026-10-14-warsztat-role.md`, `2026-10-20-mail-zmiana-cennika.pdf`.
- **Nie poprawiaj przetworzonych plików.** Dopisz nowy plik, wtedy historia ustaleń jest czytelna. Zmieniony plik też zostanie wykryty, ale nowy jest jaśniejszy.
- **Formaty**: agenci czytają Markdown, tekst, PDF, obrazy, CSV, JSON, HTML. Dla Worda, Excela, PowerPointa, Visio, Figmy, archiwów i nagrań dodaj obok eksport o tej samej nazwie (`spec.docx` + `spec.pdf` lub `spec.md`). Narzędzie podpowie, czego brakuje.
- **Bez sekretów i prawdziwych danych osobowych**, bo katalog jest w gicie.
- Notatkę zespołu zacznij od jednej linii: kto, kiedy, co ustalono.

Co dzieje się z materiałem:
- **Przed G1** treść trafia bezpośrednio do dokumentów (brief, wymagania, przypadki użycia, ADR). Fakty niepotwierdzone przez klienta stają się założeniami `ASM-###`.
- **Po G1** każda zmiana zachowania, zakresu lub kosztu staje się wnioskiem o zmianę `CR-###` z analizą wpływu.
- Rejestr źródeł, czyli który plik trafił do którego dokumentu, jest w `docs/00-discovery/sources.md`.

Komendy (możesz uruchamiać sam):
```bash
python sdlc/tools/context.py scan        # co nowe / zmienione / nieczytelne
python sdlc/tools/context.py register    # odśwież docs/00-discovery/sources.md
```

## 5. Start pracy

1. Wrzuć materiały do `context/` (może to być nawet jedno zdanie w `context/client/pomysl.md`).
2. Uruchom agenta w katalogu projektu:

| Platforma | Jak uruchomić |
|---|---|
| Claude Code | `claude`, potem `/sdlc-factory Start. Projekt: <nazwa>, klient: <nazwa>, język dokumentacji: pl. Materiały w context/.` |
| GitHub Copilot | VS Code → Chat w trybie **Agent** → `Użyj skilla sdlc-factory. Start. Projekt: …, klient: …, materiały w context/.` |
| Factory | `droid`, potem ta sama wiadomość co w Copilot |

3. Pozwól agentowi edytować pliki i uruchamiać komendy bez pytania o każdą z nich (tryb automatycznej akceptacji edycji lub lista dozwolonych komend na danej platformie). Zabezpieczenia: w Claude Code hook `guard_command.py` blokuje push do `main`, force-push, `terraform apply`, kasowanie zasobów i publikację paczek. Na każdej platformie push do `main` blokują hook gita `pre-push` i branch protection na GitHubie. W Copilot i Factory nie dawaj agentowi poświadczeń do chmury produkcyjnej.
4. Wysiłek modelu (`effort`): na pierwszych projektach ustaw `high` dla sesji orkiestratora i porównaj z `medium`, gdy proces będzie już sprawdzony.

**Wznowienie pracy** (nowa sesja, następny dzień, po odpowiedzi klienta): `/sdlc-factory continue`, a w Copilot i Factory: `Użyj skilla sdlc-factory. Continue.`. Cały stan jest w `.sdlc/` i w repozytorium, więc pamięć rozmowy nie jest potrzebna. `python sdlc/tools/state.py status` pokazuje, gdzie projekt jest.

## 6. Praca na każdym etapie

| # | Faza | Agent robi | Ty robisz | Wynik w repo |
|---|---|---|---|---|
| 00 | intake | zakłada stan projektu, zapisuje materiały z czatu w `context/client/` | podajesz nazwę projektu, klienta i język dokumentacji | `.sdlc/state.json` |
| 01 | discovery | czyta `context/`, przygotowuje wywiad: pytania pogrupowane, z priorytetem i **proponowaną odpowiedzią** | **stop:** odpowiadasz w czacie (`3.2: OK`, `4.1: tylko web`) albo wrzucasz odpowiedzi klienta jako plik do `context/client/` i piszesz `continue`; brak odpowiedzi = założenie `ASM-###` | `docs/00-discovery/` brief, wywiad, założenia, źródła |
| 02 | requirements | wymagania `REQ`/`NFR` z mierzalnymi kryteriami, słownik pojęć, inwentarz danych osobowych | nic (możesz czytać PR do `develop`) | `docs/01-requirements/` |
| 03 | use-cases | przypadki użycia `UC` z regułami biznesowymi `BR` i scenariuszami Gherkin | nic | `docs/02-use-cases/` |
| 04 | architecture | technologie, arc42, C4, ADR, model zagrożeń, koszt miesięczny | odpowiadasz na `Q-###`, jeśli padną (np. płatna usługa, region danych) | `docs/03-architecture/` |
| 05 | ux | klikalny prototyp HTML dla każdego UC z ekranem, raport G1 | **stop G1:** czytasz `docs/gates/G1-report.md`, otwierasz `docs/04-ux/prototype/index.html`, odpowiadasz | `docs/04-ux/`, `docs/gates/` |
| 06 | implementation | szkielet aplikacji, `run.sh`/`run.ps1`, CI, potem każdy UC na osobnej gałęzi z testami, dokumentacją i PR; reviewer kodu sprawdza każdy PR | oglądasz checkpointy, kiedy chcesz; scalasz PR-y do `develop`, jeśli tak ustawiłeś ochronę gałęzi | kod, testy, `docs/05-implementation/` |
| 07 | verification | testy E2E i wydajności, audyt bezpieczeństwa (ASVS, DAST, zależności, licencje), RODO, NIS2 | nic, chyba że padnie `Q-###` o akceptacji ryzyka | `docs/06-quality/` |
| 08 | documentation | podręcznik użytkownika per rola, dokumentacja modułów zgodna z kodem, dokument przekazania | nic | `docs/user-guide/`, `docs/handover.md` |
| 09 | acceptance | scenariusze testów ręcznych `MTS`, dziennik UAT, wersja kandydująca | **stop G2:** testerzy klienta przechodzą `MTS` i wpisują wyniki do `docs/07-manual-testing/uat-log.md` lub przysyłają je (plik w `context/client/`); potem decyzja | `docs/07-manual-testing/` |
| 10 | deployment | IaC, pipeline'y, runbook, monitoring, kopie, próba wdrożenia i wycofania na stagingu | **stop G3:** zgoda; potem scalasz `develop`→`main` i zatwierdzasz wdrożenie w środowisku `production` na GitHubie | `infra/`, `.github/workflows/`, `docs/08-deployment/` |

### Formaty odpowiedzi

```text
G1 approved
G1 approved-with-changes: 1) dodać eksport do CSV w UC-004, 2) logowanie przez Google
G1 rejected: brak modułu faktur, wróćcie do requirements
Q-003: A
Q-004: B, ale z limitem 50 zł/mies.
```

Decyzje możesz podać w czacie albo zapisać jako plik w `context/team/` (np. `2026-11-02-decyzja-G1.md`) i napisać `continue`. W raporcie każdej bramki jest zapisane, kto i kiedy zdecydował.

### Checkpointy (bez zatrzymania)

Agent tworzy zgłoszenie na GitHubie `CP-###: <fragment> ready for review` z instrukcją: `git checkout cp/CP-### && ./run.sh setup && ./run.sh dev` (Windows: `.\run.ps1 setup; .\run.ps1 dev`). Odpowiadasz komentarzem:
- `accepted`,
- `rejected: <co nie działa>`, co agent zamienia w `BUG-###`,
- `change: <co ma być inaczej>`, co agent zamienia w `CR-###`.

Agent zbiera te komentarze przy każdym wznowieniu.

## 7. Praca ręczna zespołu obok agentów

- **Wiedza i ustalenia** → plik w `context/team/`. To najprostsza i zalecana droga.
- **Bezpośrednia edycja dokumentu lub kodu** jest możliwa, jeśli trzymasz się standardu:
  - gałąź według `sdlc/standards/git.md` (np. `docs/CR-004-nowe-pole`, `feat/UC-007-eksport-csv`);
  - commity `typ(zakres): opis [ID]` (hook `commit-msg` sprawdzi);
  - nowe ID tylko przez `python sdlc/tools/state.py next-id REQ` (lub UC, ADR…), nigdy ręcznie;
  - PR do `develop` z wypełnionym szablonem i `python sdlc/tools/trace_check.py --write` przed PR.
- Po G1 zmiany zakresu wpisuj jako `CR-###` (zgłoszenie *Change request* na GitHubie albo plik w `context/`). Agent policzy wpływ na wymagania, kod, testy i koszt.
- Nie edytuj ręcznie: `docs/traceability.md`, `docs/00-discovery/sources.md`, `.factory/`, bo są generowane.

## 8. Panel fabryki (przeglądarka)

Panel pokazuje stan projektu na żywo i pozwala wykonać część pracy bez agenta. Działa tylko na Twoim komputerze (`127.0.0.1`), czyta i zapisuje te same pliki co agenci. Fabryka działa także bez panelu. Projekt techniczny: `sdlc/dashboard/DESIGN.md`.

- **Start:** `.\dashboard.ps1` w PowerShell (z katalogu głównego repozytorium) albo `python sdlc/tools/dashboard.py up`. Opcje skryptu: `-Port 4317`, `-NoOpen`; komendy `up` (domyślna), `dev`, `doctor`, `help`. Zatrzymanie: Ctrl+C. Pierwsze uruchomienie instaluje zależności i kompiluje interfejs (wymaga Python 3.12+, Node.js 22+). Przeglądarka otwiera się z jednorazowym linkiem logowania; bez niego panel odpowiada „401".
- **Sprawdzenie środowiska:** `.\dashboard.ps1 doctor` (lub `python sdlc/tools/dashboard.py doctor`).
- **Widoki:**
  - **Przegląd** – fazy, bramki, liczniki, blokery, ostatnie zdarzenia;
  - **Przepływ** – diagram faz, ról i artefaktów; aktywne role są podświetlone;
  - **Agenci** – aktywne sesje i subagenci, oś czasu;
  - **Decyzje** – odpowiedzi na `Q-###`, decyzje na bramkach G1–G3, ocena checkpointów `CP-###`;
  - **Backlog** – tablica zadań Backlog.md; dodawanie zadań dla agentów, przesuwanie kart, priorytety;
  - **Specyfikacja** – dokumenty z `docs/`, graf powiązań ID, macierz pokrycia;
  - **Context** – wgrywanie plików do `context/` i notatki zespołu;
  - **Makiety** – prototyp w izolowanej ramce; kliknięcie w ekran dodaje uwagę `FB-###`, którą agent UX poprawia przy wznowieniu;
  - **Jakość** – wykresy backlogu, faz, zdarzeń i luk w powiązaniach;
  - **Projekt** – dane projektu, język dokumentacji, typy aplikacji, tryb pracy;
  - **Zmiany** – pliki zmienione przez panel i proponowany opis commita.
- **Commit i push** zawsze wykonuje programista; panel nigdy nie commituje.
- **Widok Agenci** zależy od zdarzeń zgłaszanych przez agentów (`sdlc/tools/events.py`). W Claude Code robią to hooki automatycznie; w innych narzędziach brak sygnału przez dłuższy czas jest oznaczany jako „bez sygnału".

## 9. Ściąga komend

```bash
python sdlc/tools/dashboard.py up                 # panel fabryki w przeglądarce (Windows: .\dashboard.ps1)
python sdlc/tools/state.py status                 # faza, bramki, checkpointy, blokery
python sdlc/tools/context.py scan                 # nowe materiały w context/
python sdlc/tools/trace_check.py --write          # powiązania ID + docs/traceability.md
python sdlc/tools/git_lint.py branch              # czy nazwa gałęzi jest zgodna ze standardem
./run.sh setup | dev | test | lint | seed | reset | stop     # aplikacja lokalnie (Windows: .\run.ps1)
```

## 10. Rozwój samej fabryki (repozytorium szablonu)

- Źródło prawdy: `.claude/skills/`, `.claude/agents/`, `sdlc/`. Po każdej zmianie skilli lub agentów: `python sdlc/tools/sync_adapters.py` (generuje `.factory/` dla Factory Droid **i** `.github/agents/*.agent.md` dla niestandardowych agentów GitHub Copilot). Nigdy nie edytuj ręcznie `.factory/` ani `.github/agents/` — są generowane.
- `.claude/skills/` to jedyny katalog czytany natywnie przez obie platformy (Claude Code i Copilot). `.claude/agents/` to format Claude Code — Copilot go nie czyta, dlatego subagenci ról są dodatkowo generowani do `.github/agents/`.
- Testy narzędzi: `python -m unittest discover -s sdlc/tools/tests -v`; CI uruchamia je w każdym PR.
- Rozwój panelu: `python sdlc/tools/dashboard.py dev` (interfejs z przeładowaniem na żywo). Testy: `pytest sdlc/dashboard/tests` (w `sdlc/dashboard/.venv`) oraz `npm test` i `npm run build` w `sdlc/dashboard/web`.
- Zmiana reguły w procesie = zmiana w jednym miejscu (`sdlc/process.md` lub standard) + skill, który z niej korzysta + test, jeśli dotyczy narzędzia.
- Ulepszenia z projektów klientów przenoś do szablonu; istniejące projekty możesz zaktualizować, kopiując `sdlc/`, `.claude/` i `.github/` z szablonu przez PR.
- **Aktualność platform:** `python sdlc/tools/platform_watch.py status` pokazuje, kiedy ostatni raz sprawdzono Claude Code, GitHub Copilot i Factory Droid względem ich bieżącej dokumentacji i modeli. Gdy coś jest przeterminowane (domyślnie >90 dni) albo gdy chcesz ręcznie sprawdzić, czy fabryka nadąża za nowymi praktykami i modelami, uruchom skill `sdlc-platform-update` (w dowolnej z trzech platform — to zwykła ręczna konserwacja, nie faza SDLC). Skill sam zapisuje datę przeglądu przez `platform_watch.py touch <platforma>`.

## 11. Gdy coś nie działa

| Objaw | Co zrobić |
|---|---|
| Agent zatrzymuje się bez powodu | napisz `continue`; jeśli się powtarza, sprawdź `backlog task list --plain` i `state.py status` (blokery) |
| `trace_check` nie przechodzi | komunikat mówi, którego powiązania brakuje (np. UC bez testu); agent poprawi przy `continue` |
| Hook odrzuca commit lub push | komunikat wskazuje regułę z `sdlc/standards/git.md`; popraw opis (`git commit --amend`) lub nazwę gałęzi |
| `context.py scan` pokazuje `export` | dodaj obok pliku eksport do PDF, Markdown lub CSV o tej samej nazwie |
| Hooki gita nie działają | `git config core.hooksPath` musi zwracać `sdlc/hooks`; na Linux/macOS pliki muszą być wykonywalne |
| CI: `adapters out of date` | `python sdlc/tools/sync_adapters.py` i commit |
| Panel nie startuje lub nie widać danych | `python sdlc/tools/dashboard.py doctor`; panel bez `.sdlc/state.json` pokazuje tylko informację o braku inicjacji |
