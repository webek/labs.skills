# Panel fabryki — dokument projektowy

Status: zrealizowany (M1–M4); testy end-to-end w Playwright nadal planowane · Wersja 0.2 · 2026-10-09

Różnice względem pierwotnej propozycji:
- Zależności Pythona instaluje `pip` (albo `uv pip`, gdy jest dostępny) z `requirements*.txt`, a nie `uv sync`. Tryb `dev` nie używa `--reload` po stronie serwera.
- Panel czyta pliki zadań Backlog.md bezpośrednio (frontmatter), a nie wynik `--json`. Dlatego wersja CLI jest sprawdzana (`backlog_setup.py version`, `doctor`), choć nie jest przypięta w `package.json`.
- Bramka jest „gotowa” dopiero wtedy, gdy projekt doszedł do jej fazy. `state.py` odrzuca wcześniejszą decyzję.
- Widok Projekt pokazuje tryb współpracy (`team`/`solo`) z `.sdlc/flow.json` tylko do odczytu.

## 1. Cel

Lokalny panel webowy, uruchamiany jednym poleceniem w katalogu projektu, który pokazuje wizualnie cały proces fabryki: fazę, bramki, pracę agentów, decyzje do podjęcia, backlog, specyfikację, materiały z `context/` i makiety. Pozwala też dodawać materiały, zadania, ustalenia i uwagi do makiet.

Zasady nadrzędne:
1. **Repozytorium jest jedynym źródłem prawdy.** Panel nie ma własnej bazy danych. Czyta i zapisuje te same pliki co agenci i narzędzia (`.sdlc/`, `context/`, `docs/`, `backlog/`). Programista commituje zmiany, a każdy, kto pobierze repozytorium i uruchomi panel, widzi to samo.
2. **Panel nie uruchamia agentów.** Pokazuje stan i przyjmuje zlecenia. Agenta uruchamia człowiek (`/sdlc-factory continue`), a orkiestrator podejmuje zlecenia z plików.
3. **Fabryka działa bez panelu.** Każda operacja panelu ma odpowiednik w narzędziach `sdlc/tools/` lub w zwykłej edycji pliku.
4. **Tylko lokalnie.** Serwer nasłuchuje wyłącznie na `127.0.0.1`. Nie ma kont użytkowników; autorem zmian jest `git config user.name`.

Poza zakresem wersji 1: hosting, dostęp klienta przez internet, logowanie, uruchamianie agentów z panelu, push do zdalnego repozytorium.

## 2. Widoki

| Widok | Co pokazuje | Co można zrobić |
|---|---|---|
| **Przegląd** | animowany pasek 11 faz (bieżąca pulsuje), stan bramek G1–G3, liczniki (REQ, UC, testy, MTS, CR, BUG), odznaka „do decyzji", karta „Narzędzie agentów" (które narzędzie pracuje teraz albo pracowało ostatnio, trzy ostatnie przełączenia, przekazanie, którego nikt nie przejął), strumień ostatnich zdarzeń | przejść do szczegółów |
| **Na żywo** | pasek „Pracuje teraz" (karta na aktywną sesję narzędzia agentów z `/api/live`: narzędzie, rola, zadanie, od kiedy, wiek ostatniego sygnału; po 2 min bez sygnału karta jest wyszarzona), trwające uruchomienia zadań (zadanie, tytuł, rola, narzędzie, model i poziom, tykający czas, wywołania, tokeny we/wy/cache, koszt), panel szczegółów uruchomienia z dziennikiem na żywo (`/api/runs/{id}/log?offset=`, najwyżej 2000 linii w pamięci, zdarzenia JSON Claude i Codex jako czytelne linie albo surowo, ostatnia wiadomość po zakończeniu), ostatnie uruchomienia ze statusem, suma tokenów i kosztu na zadanie, ostatnie 50 zdarzeń z wyróżnieniem `run.*`, `intent.classified`, `presence.*`. Odświeżanie przez tematy SSE `live` i `runs`; otwarty dziennik trwającego uruchomienia dodatkowo co 5 s | wybrać preferowane narzędzie (Claude Code, Codex, Factory Droid, Copilot albo automatycznie: `POST /api/presence/preferred`), otworzyć uruchomienie |
| **Przepływ** | diagram procesu: fazy → role subagentów → artefakty; aktywne role podświetlone, krawędzie animowane, gdy trwa przekazanie pracy | kliknąć węzeł → zadania i pliki tej fazy lub roli |
| **Agenci** | aktywne sesje i subagenci (rola, zadanie, czas trwania, nadzorujący człowiek, platforma), oś czasu (Gantt) z dziennika zdarzeń; informacja o pominiętych uszkodzonych liniach dziennika | filtrować po fazie, roli, osobie |
| **Zużycie i limity** | limity konta Claude (5 h, tydzień, reset, wstrzymanie) i Codex, oś przełączeń narzędzi agentów (np. Claude Code → Factory Droid → Claude Code z datą, przerwą i powodem; z dziennika zdarzeń i przekazań, także bez autopilota), narzędzia agentów z kolejnością przejmowania pracy i ostatnim przekazaniem, polityka modeli (`sdlc/models.json`), autopilot; tokeny, modele i szacowany koszt z transkryptów Claude Code na rolę, sesję, subagenta, model i dzień; model ustawiony dla każdej roli | zmienić okres |
| **Pytania** | otwarte `Q-###` (`.sdlc/decisions-pending.md`) i pytania wywiadu `IQ-n.m` (`docs/00-discovery/interview.md`), szkice, przekazane i zastosowane odpowiedzi | odpowiedzieć, przekazać odpowiedzi agentom (ręcznie albo automatycznie po ostatniej) |
| **Decyzje** | oczekujące `Q-###` z wariantami, bramki z raportem (`docs/gates/`), checkpointy `CP-###` | wybrać wariant, zatwierdzić lub odrzucić bramkę, ocenić checkpoint |
| **Backlog** | tablica kanban zadań z Backlog.md, filtr po UC, fazie, roli, źródle (agent lub człowiek) | dodać zadanie dla agentów, zmienić priorytet, przesunąć kartę |
| **Specyfikacja** | drzewo `docs/`, Markdown z diagramami Mermaid, ID jako klikalne odnośniki, graf powiązań REQ → UC → test → MTS z kolorem pokrycia, macierz z `traceability.md` | czytać, przejść po powiązaniach, zobaczyć luki |
| **Context** | drzewo `context/` ze statusem pliku (nowy, przetworzony, zmieniony, wymaga eksportu) i dokumentami, które z niego korzystają | wgrać pliki (przeciągnij i upuść), dodać notatkę lub ustalenie |
| **Makiety** | prototyp z `docs/04-ux/prototype/` w izolowanej ramce, pinezki uwag na ekranach, lista uwag ze statusem | kliknąć w miejsce ekranu i dodać uwagę, zamknąć poprawioną |
| **Jakość** | wykresy: spalanie backlogu, przebieg faz w czasie, wyniki testów, luki w powiązaniach, checkpointy, CR i BUG w czasie | — |
| **Projekt** | dane projektu i klienta (`state.json`, brief), język dokumentacji, typy aplikacji, osoby nadzorujące | edytować ustawienia projektu |
| **Zmiany** | pliki zmienione przez panel (`git status`), proponowany opis commita zgodny ze standardem | skopiować opis; commit i push wykonuje programista |

Interfejs po polsku, z możliwością przełączenia na angielski (pliki tłumaczeń).

## 3. Architektura

```mermaid
flowchart LR
  subgraph Repo["Repozytorium projektu"]
    S[".sdlc/state.json<br/>decisions-pending.md<br/>events.jsonl"]
    C["context/"]
    D["docs/"]
    B["backlog/"]
  end
  subgraph Server["Serwer panelu 127.0.0.1"]
    API["FastAPI<br/>REST + SSE"]
    W["obserwator plików"]
    T["sdlc/tools/*<br/>jako biblioteka"]
  end
  UI["Przeglądarka<br/>React SPA"]
  P["Serwer prototypu<br/>osobny port, sandbox"]
  Agents["Agenci<br/>Claude Code / Copilot / Factory"]
  Agents -- "zapisują pliki,<br/>events.py" --> Repo
  W -- zmiany --> API
  API <--> T
  T <--> Repo
  API -- "SSE: odśwież" --> UI
  UI -- "REST" --> API
  UI -- iframe --> P
  P --> D
```

- **Odczyt:** serwer korzysta bezpośrednio z modułów `state.py`, `context.py`, `trace_check.py` (importowane jako biblioteka), więc reguły nie są zdublowane.
- **Na żywo:** obserwator plików wykrywa zmiany zapisane przez agentów i wysyła zdarzenie SSE (Server-Sent Events, jednokierunkowy strumień z serwera). Przeglądarka odświeża tylko dotknięte dane.
- **Zapis:** każda operacja zapisu to wywołanie narzędzia fabryki albo utworzenie pliku w dozwolonym katalogu (rozdział 6).

## 4. Technologie

| Warstwa | Wybór | Powód |
|---|---|---|
| Serwer | Python 3.12, FastAPI, Uvicorn | ten sam język co `sdlc/tools/`, więc logika stanu i powiązań jest wspólna; szybki serwer asynchroniczny; walidacja danych wejściowych przez Pydantic |
| Obserwacja plików | `watchfiles` | wydajne, natywne powiadomienia systemu plików na Windows, Linux i macOS |
| Zależności Pythona | przypięte wersje w `requirements.txt` (i `requirements-dev.txt` dla testów), osobne `.venv`; `uv` używany, jeśli jest zainstalowany | powtarzalne wersje bez dodatkowego narzędzia |
| Interfejs | React 19 + TypeScript + Vite | dojrzały ekosystem bibliotek do grafów i wykresów; szybka kompilacja |
| Diagramy procesu i grafy powiązań | React Flow (`@xyflow/react`) | interaktywne węzły i animowane krawędzie |
| Wykresy | Apache ECharts | wydajne przy dużych zbiorach danych, wykresy czasowe i Gantt |
| Diagramy z dokumentacji | Mermaid | ten sam format, którego używa standard dokumentacji |
| Animacje | Motion | płynne przejścia stanów faz i kart |
| Dane w przeglądarce | TanStack Query | pamięć podręczna i odświeżanie po zdarzeniu SSE |
| Markdown | `react-markdown` + DOMPurify | bezpieczne wyświetlanie treści z repozytorium |
| Zadania | Backlog.md (CLI z wynikiem JSON) | zadania jako pliki Markdown w repozytorium; ten sam format dla agentów (MCP/CLI) i panelu |
| Testy | pytest (API), Vitest (komponenty), Playwright (scenariusze end-to-end) | — |

Wymagania na komputerze programisty: Python 3.12+, Node.js 22 LTS (kompilacja interfejsu i Backlog.md), Git; `uv` opcjonalnie.

## 5. Dane w repozytorium (nowe i zmienione pliki)

| Plik | Format | Kto zapisuje | Po co |
|---|---|---|---|
| `.sdlc/events/<RRRR-MM>.jsonl` | jedna linia JSON na zdarzenie: `ts`, `type`, `session`, `agent`, `role`, `phase`, `task`, `ids`, `by`, `platform` | agenci przez nowe narzędzie `sdlc/tools/events.py`; w Claude Code dodatkowo hooki | widok Agenci, oś czasu, wykresy |
| `backlog/` | Backlog.md: `backlog/tasks/*.md`, `backlog/config.yml` | orkiestrator, panel, ludzie | zastępuje `.sdlc/tasks.md` |
| `docs/04-ux/feedback/FB-###-<slug>.md` | nagłówek: `Screen:`, `Anchor:` (x, y w %), `Status:` open, in-progress, fixed, rejected, `Covers:` UC; treść uwagi | panel; agent UX zmienia status | uwagi do makiet |
| `context/team/<data>-<slug>.md` | jak dotąd | panel (formularz „Nowe ustalenie") | ustalenia trafiają do istniejącego procesu |
| `context/team/<data>-decision-<ID>.md` | decyzja, autor, data, uwagi | panel (widok Decyzje) | ślad decyzji zgodny z obecną regułą orkiestratora |

Typy zdarzeń: `session.start`, `session.end`, `phase.change`, `subagent.start`, `subagent.end`, `task.start`, `task.done`, `gate.ready`, `decision.requested`, `checkpoint.ready`, `artifact.written`, `usage.limit`, `usage.resumed`, `harness.switch`, `handoff.written`.

**Które narzędzie pracuje (nagłówek, Przegląd, Zużycie i limity).** Pole `platform` ma jedną nazwę na narzędzie (`claude-code`, `factory`, `codex`, `copilot`); aliasy (`claude`, `factory-droid`, `droid`, `codex-cli`, `github-copilot`) łączy `events.py` przy zapisie i odczycie, więc stare wpisy też się scalają. Droida rozpoznaje `SDLC_PLATFORM` z komend hooków (`sync_adapters.py`), a w powłoce komend agenta `FACTORY_SESSION_ID`. Zdarzenia z etykietą spoza listy narzędzi (`dashboard`, `unknown`) nie należą do żadnego narzędzia i nie tworzą przełączeń; tak samo `session.start` i `session.end` (otwarcie sesji innego narzędzia w trakcie cudzej pracy nie jest przełączeniem). Kolejne zdarzenia jednego narzędzia tworzą odcinek; początek odcinka po odcinku innego narzędzia to przełączenie. Powód pochodzi z zapisanego przekazania (`handoff.written`, `.sdlc/usage/handoff.json`), a w razie braku z zdarzenia `usage.limit` albo notatki przejęcia. „Pracuje teraz" znaczy zdarzenie w ciągu 30 minut albo działający autopilot (świeży odczyt `autopilot.json`); inaczej widać „ostatnio pracowało". Czytnik dziennika pomija linie, które nie są obiektem JSON (urwany zapis współbieżny), i zwraca ich liczbę; dziennika nie edytujemy.

Nieprzejęte przekazanie oznaczają jako przejęte tylko dwie ścieżki: `handoff.py resume` (pierwszy krok Orient, także w podpowiedzi autopilota) oraz wznowienie Claude Code po własnym limicie (`usage.py`). Sam start sesji (hook `SessionStart`) go nie przejmuje: otwarcie albo wznowienie innego narzędzia bez pracy nie jest przejęciem. Zdarzenie `harness.switch` zapisuje się tylko wtedy, gdy przejmuje inne narzędzie niż to, które napisało przekazanie, i nie dubluje wpisu autopilota z ostatnich 10 minut.

Dziennik zdarzeń w gicie: wpisy są tylko dopisywane, jeden plik na miesiąc (żeby nie rósł bez końca), a w `.gitattributes` ustawiamy `.sdlc/events/*.jsonl merge=union`. Wtedy równoległe gałęzie scalają się bez konfliktów.

Raportowanie zdarzeń jest wpisane w skille, więc działa na każdej platformie. W Claude Code hooki (np. zakończenie subagenta) dopisują zdarzenia automatycznie, nawet gdy agent zapomni. Na innych platformach panel pokazuje to, co agent zgłosił, a brak zdarzeń przez dłuższy czas oznacza sesję jako „bez sygnału".

## 6. Bezpieczeństwo

1. **Tylko pętla zwrotna:** serwer nasłuchuje na `127.0.0.1`; adres `0.0.0.0` jest zablokowany w kodzie.
2. **Token sesji:** przy starcie serwer losuje token i otwiera przeglądarkę z adresem zawierającym token, który trafia do ciasteczka `HttpOnly`, `SameSite=Strict`. Każde żądanie bez tokenu jest odrzucane. Chroni to przed innymi procesami i stronami w przeglądarce.
3. **Ochrona przed podszywaniem się pod adres (DNS rebinding) i CSRF:** serwer akceptuje tylko nagłówek `Host` równy `127.0.0.1:<port>` lub `localhost:<port>`; zapisy wymagają zgodnego nagłówka `Origin`.
4. **Lista dozwolonych katalogów zapisu:** `context/`, `backlog/`, `docs/04-ux/feedback/`, `.sdlc/` (tylko przez narzędzia). Ścieżki są normalizowane i sprawdzane po rozwiązaniu dowiązań symbolicznych, nazwy plików oczyszczane, limit rozmiaru wgrywanego pliku (domyślnie 50 MB).
5. **Brak powłoki:** narzędzia są wywoływane jako funkcje Pythona albo procesy z listą argumentów, nigdy przez `shell=True` z danymi od użytkownika.
6. **Prototyp w izolacji:** makiety są serwowane z osobnego portu (inne pochodzenie) z nagłówkiem `Content-Security-Policy: sandbox allow-scripts`. Kod prototypu nie ma dostępu do API panelu.
7. **Treść z repozytorium jest niezaufana:** Markdown i SVG są oczyszczane (DOMPurify), a nagłówki CSP panelu blokują skrypty z zewnątrz.
8. **Sekrety:** panel nie czyta ani nie wyświetla `.env*`, kluczy ani plików w `.gitignore`. Przy wgrywaniu ostrzega, gdy wykryje wzorzec sekretu (reguły gitleaks, jeśli jest zainstalowany) albo dane osobowe w nazwie pliku.
9. **Bez push:** panel nigdy nie wykonuje `git push` ani zmian na gałęzi `main`.

## 7. Uruchamianie

Jedno polecenie, takie samo na Windows, Linux i macOS (launcher w Pythonie bez zależności):

```bash
python sdlc/tools/dashboard.py up        # instalacja przy pierwszym uruchomieniu, kompilacja interfejsu, start, otwarcie przeglądarki
python sdlc/tools/dashboard.py up --port 4317 --no-open
python sdlc/tools/dashboard.py doctor    # sprawdza Pythona, uv, Node, Backlog.md, git, hooki
python sdlc/tools/dashboard.py dev       # tryb programisty panelu: Vite z przeładowaniem na żywo + Uvicorn --reload
```

Na Windows to samo przez `.\dashboard.ps1 [up|dev|doctor|help] [-Port 4317] [-NoOpen]` w katalogu głównym repozytorium.

`up` sprawdza wymagania i podaje komendę instalacji brakujących narzędzi. Uruchamia `uv sync` i `npm ci`, po czym kompiluje interfejs, ale tylko gdy zmienił się kod lub plik blokady (suma kontrolna w `sdlc/dashboard/.build-hash`). Serwer serwuje skompilowane pliki z `sdlc/dashboard/web/dist/`; `node_modules/`, `.venv/` i `dist/` są w `.gitignore`.

Nazwa `run.sh` zostaje zarezerwowana dla aplikacji klienta.

## 8. API (szkic)

| Metoda i ścieżka | Opis |
|---|---|
| `GET /api/state` | stan projektu, fazy, bramki, checkpointy |
| `GET /api/stream` | SSE: `state`, `events`, `docs`, `context`, `backlog`, `feedback` |
| `GET /api/events?since=` | zdarzenia od podanego czasu; agregaty dla wykresów |
| `GET /api/events/harness` | które narzędzie agentów pracuje teraz albo pracowało ostatnio, odcinki, przełączenia z powodem, liczba pominiętych linii, stan przekazania; odpytywane co 60 s, bo „teraz" zależy od czasu |
| `GET /api/docs/tree`, `GET /api/docs/file?path=` | dokumentacja |
| `GET /api/trace` | graf i macierz powiązań, luki (z `trace_check`) |
| `GET /api/context`, `POST /api/context/upload`, `POST /api/context/note` | materiały i ustalenia |
| `GET /api/backlog`, `POST /api/backlog/tasks`, `PATCH /api/backlog/tasks/{id}` | zadania przez CLI Backlog.md |
| `GET /api/decisions`, `POST /api/decisions/{id}` | `Q-###`, bramki, checkpointy |
| `GET /api/feedback`, `POST /api/feedback`, `PATCH /api/feedback/{id}` | uwagi do makiet |
| `GET /api/git/status` | zmienione pliki i proponowany opis commita |
| `GET /api/usage?days=`, `GET /api/usage/limits` | zużycie tokenów i limity (`sdlc/tools/usage.py`); transkrypty są poza repozytorium, więc interfejs odpytuje co 30–60 s |
| `GET /api/questions`, `PUT/DELETE /api/questions/{id}/draft`, `POST /api/questions/submit` | pytania i odpowiedzi (`sdlc/tools/questions.py`, `.sdlc/answers.json`) |

## 9. Przepływy pracy przez panel

**Uwaga do makiety**
1. Klikasz miejsce na ekranie prototypu i wpisujesz uwagę. Panel tworzy `FB-###` (ID z `state.py next-id FB`) ze statusem `open`.
2. Przy `continue` orkiestrator zbiera otwarte `FB` i przekazuje je jednemu agentowi UX. Ten grupuje uwagi po ekranach, poprawia prototyp (w fazie `ux` na gałęzi fazy, później na `fix/FB-###-<slug>` od `main`) i ustawia `fixed` z opisem zmiany.
3. Przed G1 poprawki wchodzą od razu. Po G1 uwaga zmieniająca zachowanie lub zakres staje się `CR-###` (obecny skill `sdlc-change-request`).
4. Panel pokazuje pinezkę w kolorze statusu; zamknięcie lub ponowne otwarcie uwagi należy do człowieka.

**Zadanie dla agentów**: formularz tworzy zadanie Backlog.md z etykietą `source:human`, opcjonalnym `Covers:` (UC, REQ) i kryteriami akceptacji. Przy `continue` orkiestrator bierze zadania `To Do` z tą etykietą według priorytetu. Gdy zadanie zmienia zakres po G1, najpierw robi z niego `CR-###`.

**Nowe ustalenie**: formularz zapisuje `context/team/<data>-<slug>.md`, a dalej działa obecny proces `context/` (skanowanie, przeniesienie do dokumentów, rejestr źródeł).

**Decyzja**
- Bramki i checkpointy: panel wywołuje `state.py gate` lub `state.py checkpoint` z autorem z `git config user.name` i zapisuje plik decyzji w `context/team/`.
- `Q-###`: panel zapisuje tylko plik decyzji, a orkiestrator stosuje ją przy `continue`.

## 10. Zmiany w fabryce potrzebne do panelu

| Zmiana | Pliki |
|---|---|
| Narzędzie `events.py` (`emit`, `tail`) i instrukcja raportowania w orkiestratorze oraz w opisach ról | `sdlc/tools/events.py`, `.claude/skills/sdlc-factory/SKILL.md`, `.claude/agents/*.md`, `.gitattributes` |
| Hooki Claude Code dopisujące zdarzenia (zakończenie subagenta, sesji) | `.claude/settings.json` |
| Backlog.md wymagany przy inicjacji (`state.py init` sprawdza instalację i uruchamia `backlog init`), zastąpienie `.sdlc/tasks.md` we wszystkich skillach, `Covers:` w zadaniach w `trace_check` | `state.py`, `trace_check.py`, skille faz, `sdlc/process.md`, `AGENTS.md` |
| Nowy prefiks `FB` i obsługa uwag do makiet w fazie UX i w obsłudze zmian | `state.py`, `sdlc/standards/traceability.md`, `sdlc-ux-mockups`, `sdlc-change-request`, szablon `assets/feedback.md` |
| Launcher `dashboard.py` | `sdlc/tools/dashboard.py` |
| CI: testy i kompilacja panelu, testy nowych narzędzi | `.github/workflows/sdlc-checks.yml`, `sdlc/tools/tests/` |
| Instrukcja | `sdlc/GUIDE.md` (nowy rozdział „Panel") |
| Kopie dla Factory | `python sdlc/tools/sync_adapters.py` |

Układ kodu panelu:

```
sdlc/dashboard/
  DESIGN.md
  requirements.txt, requirements-dev.txt
  server/        app.py, security.py, watch.py, routes/ (project, docs, context, backlog, decisions, feedback, events, git)
  web/           package.json, package-lock.json, vite.config.ts, src/ (views/, components/, api/, i18n/)
  tests/         test_*.py (pytest), web/src/**/*.test.ts (Vitest), e2e/ (Playwright, planowane)
```

## 11. Etapy realizacji

| Etap | Zakres | Wynik do sprawdzenia |
|---|---|---|
| **M1 — fundament fabryki** | `events.py`, hooki, Backlog.md przy inicjacji, prefiks `FB`, zmiany w skillach, testy | orkiestrator raportuje zdarzenia i prowadzi zadania w Backlog.md bez panelu |
| **M2 — panel do odczytu** | launcher, serwer z zabezpieczeniami z rozdziału 6, SSE, widoki Przegląd, Przepływ, Specyfikacja (z grafem powiązań), Context, Projekt | `dashboard.py up` pokazuje projekt na żywo |
| **M3 — zapis i współpraca** | wgrywanie do `context/`, ustalenia, Backlog (kanban), Decyzje, Makiety z uwagami, Zmiany (`git status`) | pełna pętla: uwaga → agent → poprawka → zamknięcie |
| **M4 — analityka i animacje** | Agenci (oś czasu), Jakość (wykresy), animowane przejścia faz i przekazań, przełącznik PL/EN | widok pracy agentów w czasie |

Każdy etap to osobny PR do `main` zgodnie ze standardem gita, z testami i aktualizacją `GUIDE.md`.

## 12. Testy

- **API (pytest):** każdy endpoint na tymczasowym repozytorium z przykładowymi plikami; testy bezpieczeństwa: brak tokenu, zły `Host` i `Origin`, ścieżki `../`, dowiązania symboliczne, za duży plik, zapis poza dozwolonymi katalogami.
- **Interfejs (Vitest):** komponenty grafów, kanbanu i pinezek na danych testowych.
- **End-to-end (Playwright):** start przez `dashboard.py up --no-open`, wgranie pliku, dodanie zadania i uwagi, decyzja na bramce, odświeżenie widoku po zmianie pliku przez „agenta".
- **Narzędzia fabryki:** nowe testy w `sdlc/tools/tests/` dla `events.py`, prefiksu `FB` i `Covers:` w zadaniach.

## 13. Ryzyka i otwarte kwestie

| Ryzyko lub kwestia | Propozycja |
|---|---|
| Agenci na platformach bez hooków nie zawsze raportują zdarzenia | raportowanie jako krok obowiązkowy w skillach; status „bez sygnału" w panelu |
| Backlog.md i panel wymagają Node.js; fabryka przestaje być „tylko Python" | akceptujemy; `doctor` sprawdza i podpowiada instalację |
| Zmiany formatu plików Backlog.md w nowych wersjach | wersja przypięta w `package.json` panelu; panel używa tylko wyniku `--json` |
| Duże repozytoria (tysiące plików w `docs/`) | indeks w pamięci odświeżany przyrostowo przez obserwator plików |
| Dane osobowe w `context/` i profilu klienta | tylko dane służbowe; ostrzeżenia przy wgrywaniu; zasada z `context/README.md` |
| Port zajęty | automatyczny wybór wolnego portu, adres wypisany w terminalu |
| **Do decyzji:** czy w M1 dodać też front matter pod Obsidian | proponuję osobny, mały etap po M2; panel go nie wymaga |
