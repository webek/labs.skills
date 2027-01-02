# Podręcznik fabryki oprogramowania

Dla ludzi: właściciela projektu, kierownika, analityka, architekta, programisty i release managera. Agenci czytają `AGENTS.md` i skille, nie ten plik. Pełna lista komend z opcjami, reguł guarda i plików jest w [REFERENCE.md](REFERENCE.md).

## Spis treści

1. [Czym jest fabryka](#1-czym-jest-fabryka)
2. [Słowniczek](#2-słowniczek)
3. [Jak to działa](#3-jak-to-działa)
4. [Dwa tryby: team i solo](#4-dwa-tryby-team-i-solo)
5. [Wymagania i instalacja](#5-wymagania-i-instalacja)
6. [Repozytorium szablonu (raz)](#6-repozytorium-szablonu-raz)
7. [Nowy projekt krok po kroku](#7-nowy-projekt-krok-po-kroku)
8. [Praca z agentem na co dzień](#8-praca-z-agentem-na-co-dzień)
9. [Fazy i co robisz w każdej](#9-fazy-i-co-robisz-w-każdej)
10. [Decyzje, bramki, checkpointy, pytania](#10-decyzje-bramki-checkpointy-pytania)
11. [Materiały: katalog context/](#11-materiały-katalog-context)
12. [Zadania: Backlog.md](#12-zadania-backlogmd)
13. [Git i GitHub dla ludzi](#13-git-i-github-dla-ludzi)
14. [Wydania i utrzymanie](#14-wydania-i-utrzymanie)
15. [Panel w przeglądarce](#15-panel-w-przeglądarce)
16. [Zabezpieczenia](#16-zabezpieczenia)
17. [Jak sprawdzić, że wszystko działa](#17-jak-sprawdzić-że-wszystko-działa)
18. [Dokumentacja projektu w docs/](#18-dokumentacja-projektu-w-docs)
19. [Rozwój samej fabryki](#19-rozwój-samej-fabryki)
20. [Gdy coś nie działa](#20-gdy-coś-nie-działa)
21. [FAQ](#21-faq)

---

## 1. Czym jest fabryka

To szablon repozytorium. Jedno repozytorium utworzone z szablonu to jeden projekt klienta. Wewnątrz agenci AI prowadzą projekt od pomysłu (albo istniejącej specyfikacji) do działającej, przetestowanej, udokumentowanej i wdrożonej aplikacji. Cały czas trzymają się jednego procesu i jednego standardu.

Co dostajesz:
- **Proces w 11 fazach** z trzema bramkami, w których decyduje człowiek (G1 projekt, G2 testy akceptacyjne, G3 produkcja). Między bramkami agenci pracują sami.
- **Dokumentację jako produkt**: wymagania, przypadki użycia, architekturę, prototyp, raporty testów i bezpieczeństwa, podręcznik użytkownika, dokument przekazania. Wszystko jest w `docs/`, w języku klienta.
- **Śledzalność**: każde wymaganie, przypadek użycia, test i decyzja ma ID, a macierz `docs/traceability.md` pokazuje, co czym jest pokryte.
- **Kod z testami i przeglądem**: każdy przypadek użycia na osobnej gałęzi, z testami akceptacyjnymi, przez PR z recenzją.
- **Jedną konfigurację dla trzech platform**: Claude Code, GitHub Copilot i OpenAI Codex (ten sam proces, skille, hooki i zabezpieczenia).
- **Panel w przeglądarce** z widokiem faz, decyzji, zadań, specyfikacji, makiet i pracy agentów.

## 2. Słowniczek

| Pojęcie | Znaczenie |
|---|---|
| **Orkiestrator** | główna sesja agenta uruchomiona skillem `sdlc-factory`; planuje, deleguje pracę, sprawdza wyniki i przesuwa fazy |
| **Subagent / rola** | wyspecjalizowany agent z jednym zadaniem: `business-analyst`, `solution-architect`, `ux-designer`, `developer`, `code-reviewer`, `qa-engineer`, `security-auditor`, `technical-writer`, `devops-engineer` |
| **Skill** | instrukcja jednej fazy lub czynności (`.claude/skills/sdlc-*`), np. `sdlc-requirements` |
| **Faza** | etap procesu (`discovery`, `requirements` … `deployment`) |
| **Bramka (G1, G2, G3)** | planowane zatrzymanie, w którym człowiek akceptuje, akceptuje ze zmianami albo odrzuca |
| **Checkpoint (CP-###)** | fragment aplikacji gotowy do obejrzenia; nie zatrzymuje pracy |
| **Q-###** | decyzja nieodwracalna (koszt, licencja, produkcja, dane), na którą agent czeka |
| **ASM-###** | założenie, które agent przyjął, bo klient nie odpowiedział |
| **CR-### / BUG-###** | wniosek o zmianę po G1 / defekt |
| **Tryb współpracy** | `team` (inna osoba zatwierdza) albo `solo` (zatwierdzasz sam); patrz rozdział 4 |
| **Tryb pracy** | `auto` (agent pracuje, aż skończy fazę) albo `supervised` (agent może zatrzymać się po każdym kroku) |
| **Guard** | hook, który przed każdą komendą i edycją pliku blokuje czynności zakazane albo zarezerwowane dla ludzi |
| **Ruleset** | reguła GitHuba wymuszająca proces na serwerze (np. „do `main` tylko przez PR”) |
| **Release manager** | osoba, która odbija `release/X.Y` i uruchamia tagowanie wydania (w solo: Ty) |

## 3. Jak to działa

```mermaid
flowchart LR
  H["Człowiek<br/>czat, panel, context/"] --> O["Orkiestrator<br/>skill sdlc-factory"]
  O --> S["Subagenci ról<br/>skille faz"]
  S --> R["Repozytorium<br/>docs/, src/, tests/, backlog/"]
  O --> ST[".sdlc/<br/>stan, tryb, zdarzenia, pytania"]
  S -- "PR (squash)" --> GH["GitHub<br/>rulesety, CI, środowiska"]
  G["Hooki<br/>guard, Stop, decyzje, zdarzenia"] -.pilnują.-> O
  G -.pilnują.-> S
  P["Panel 127.0.0.1"] --> R
  P --> ST
```

- **Stan** jest w plikach, nie w pamięci rozmowy. Faza, bramki, liczniki ID i checkpointy są w `.sdlc/state.json`, tryb współpracy w `.sdlc/flow.json`, pytania w `.sdlc/decisions-pending.md`, dziennik w `.sdlc/events/`, a zadania w `backlog/`. Dzięki temu możesz zamknąć sesję i wrócić jutro komendą `continue`.
- **Orkiestrator** czyta stan, wybiera skill bieżącej fazy, tworzy zadania i deleguje je subagentom. Wynik każdego subagenta sprawdza inny subagent, a orkiestrator weryfikuje go sam (pliki, testy, `trace_check`).
- **Gałęzie**: orkiestrator pracuje na gałęzi bieżącej fazy (`feature/TASK-###-<faza>`), a na koniec fazy otwiera PR do `main`. Programiści-agenci pracują równolegle, każdy w osobnym worktree, na gałęzi od `main`, i każdy otwiera własny PR.
- **Hooki** działają w Claude Code, Codex i Copilot:
  - guard blokuje zakazane komendy;
  - hook `Stop` nie pozwala agentowi przerwać pracy, gdy faza ma otwarte zadania;
  - hook wiadomości zapisuje Twoje decyzje (`G1 approved`);
  - hooki zdarzeń zasilają panel.
- **GitHub** pilnuje tego samego na serwerze: rulesety, wymagane checki, środowiska z zatwierdzeniem produkcji.

## 4. Dwa tryby: team i solo

Gałęzie, PR-y, squash, checki i ścieżka wydania są w obu trybach takie same (szczegóły: [standards/git.md](standards/git.md)). Różni się tylko to, kto zatwierdza:

| | `team` (firma) | `solo` (Twoje repozytorium) |
|---|---|---|
| Zatwierdzenie PR do `main` | inna osoba niż autor i ostatni pushujący: 1 (rynek regulowany: 2); plus code owners | nie jest wymagane; zamiast niego wymagany status `sdlc/review` od subagenta-reviewera |
| Zatwierdzenia PR do `release/*` | 2 | nie są wymagane |
| Kto scala | auto-merge po zatwierdzeniu i zielonych checkach | auto-merge po zielonych checkach |
| Kto odbija `release/X.Y` i uruchamia tag `v*` | zespół `release-managers` | Ty |
| Zgoda na produkcję | `prod-approvers`, nigdy autor zmian | Ty |
| Numer zgłoszenia w tytule PR | zawsze (także firmowy, np. `ABC-123`) | tylko `feat`, `fix`, `refactor`, `perf`, `test` |

Ważne:
- **Agenci działają na Twoim koncie `gh`.** GitHub nie pozwala kontu zatwierdzić własnego PR, więc w trybie `team` PR-y agentów zatwierdza **ktoś inny** niż Ty. W trybie `solo` zatwierdzeniem jest status `sdlc/review` plus zielone checki.
- **Tryb wybierasz raz, przy starcie** (agent pyta). Podgląd: `python sdlc/tools/flow.py show`. Zmienia go tylko człowiek: `python sdlc/tools/flow.py set --collaboration team|solo`, potem `github_setup.py apply`. Przejście z `team` na `solo` osłabia kontrolę, więc w firmie wymaga zgody.

## 5. Wymagania i instalacja

| Narzędzie | Wersja | Po co | Sprawdzenie |
|---|---|---|---|
| Git | 2.40+; na Windows Git for Windows (z Git Bash) | repozytorium; Git Bash uruchamia hooki | `git --version` |
| Python | 3.11+ (narzędzia), 3.12+ (panel) | narzędzia fabryki, hooki | `python --version` |
| Node.js + npm | 22+ | Backlog.md, panel | `node --version` |
| Backlog.md | 1.50.1 (min. 1.50.0) | tablica zadań | `backlog --version` |
| GitHub CLI `gh` | aktualny, zalogowany | PR-y, recenzje, konfiguracja GitHuba | `gh auth status` |
| Docker (lub Podman) z Compose | aktualny | infrastruktura aplikacji (`run.sh`) | `docker compose version` |
| Platforma agentowa | Claude Code, GitHub Copilot (CLI, VS Code agent mode, agent chmurowy) lub OpenAI Codex (`codex`) | agenci | — |
| `uv` | opcjonalnie | szybsza instalacja zależności panelu | `uv --version` |

Instalacja Backlog.md: `npm i -g backlog.md@1.50.1`. Logowanie GitHub CLI: `gh auth login`.

Wszystko naraz sprawdzisz komendą `python sdlc/tools/dashboard.py doctor` (opis w rozdziale 17).

## 6. Repozytorium szablonu (raz)

Robi to osoba, która utrzymuje fabrykę w firmie (albo Ty, jeśli pracujesz solo).

```bash
git init -b main
git add .
git update-index --chmod=+x sdlc/hooks/commit-msg sdlc/hooks/pre-push sdlc/tools/hook.sh
git commit -m "chore: add software factory"
gh repo create <org>/software-factory --private --source . --push
```

Na GitHubie w ustawieniach repozytorium zaznacz **Template repository**. Z niego powstają wszystkie projekty, więc ulepszenia fabryki wprowadzasz tutaj (rozdział 19).

## 7. Nowy projekt krok po kroku

### 7.1. Wspólne kroki

```bash
gh repo create <org>/<klient>-<aplikacja> --private --template <org>/software-factory --clone
cd <klient>-<aplikacja>
git config core.hooksPath sdlc/hooks      # w każdym klonie, u każdej osoby
python sdlc/tools/dashboard.py doctor     # wszystko „ok”, poza ostrzeżeniami o braku stanu projektu
```

Wrzuć materiały do `context/client/` (choćby jedno zdanie w `context/client/pomysl.md`), uruchom agenta i napisz:

```text
/sdlc-factory Start. Projekt: <nazwa>, klient: <nazwa>, język dokumentacji: pl, tryb: solo. Materiały w context/.
```

W Codex: `$sdlc-factory Start. …`. W Copilot: `Użyj skilla sdlc-factory. Start. Projekt: …, klient: …, język dokumentacji: pl, tryb: solo. Materiały w context/.`

Agent zakłada stan projektu (`state.py init`), tablicę zadań i tryb współpracy, a potem pokazuje plan konfiguracji GitHuba.

### 7.2. Solo — konfiguracja GitHuba

```bash
python sdlc/tools/github_setup.py plan     # przeczytaj, co zostanie ustawione
python sdlc/tools/github_setup.py apply    # ustaw (musisz być adminem repozytorium)
python sdlc/tools/github_setup.py check    # wynik: "GitHub matches the solo profile"
```

Efekt:
- do `main` i `release/*` tylko przez PR, zawsze squash;
- wymagane checki `factory`, `secrets` i `sdlc/review`;
- tagi `v*` tworzysz Ty albo workflow wydania (w repozytorium organizacji workflow potrzebuje GitHub App, patrz niżej);
- produkcję zatwierdzasz Ty w środowisku `production` (w repozytorium prywatnym na planie GitHub Pro/Team GitHub nie obsługuje wymaganych recenzentów środowiska; wtedy zatwierdzeniem produkcji jest utworzenie tagu `v*`, który `protect-tags` pozwala tworzyć tylko administratorom; po skonfigurowaniu GitHub App wydań tag może utworzyć też workflow `release-tag`, uruchomiony przez każdego z prawem zapisu, co w repozytorium solo jest akceptowalne, a `apply` zakłada środowisko bez recenzentów i ostrzega).

W repozytorium na koncie osobistym GitHub App nie jest potrzebna: workflow wydania taguje przez `GITHUB_TOKEN`, a ruleset `protect-tags` przepuszcza aplikację GitHub Actions. W repozytorium organizacji GitHub nie przyjmuje aplikacji GitHub Actions jako wyjątku w rulesecie (HTTP 422), więc bez własnej GitHub App tagi `v*` tworzy tylko administrator. Żeby workflow wydania mógł tagować, utwórz GitHub App, zainstaluj ją w organizacji, ustaw zmienną `RELEASE_APP_ID` i sekret `RELEASE_APP_KEY`, wpisz `release_app_id` w `.sdlc/flow.json` i ponownie zastosuj konfigurację GitHuba.

### 7.3. Team — konfiguracja GitHuba

1. W organizacji utwórz zespoły (albo użyj istniejących):

   | Zespół | Uprawnienie | Kto |
   |---|---|---|
   | `developers` | Write | wszyscy programiści |
   | `release-managers` | Maintain | 1–2 osoby |
   | `prod-approvers` | — (środowisko `production`) | 2–3 osoby |

2. Uzupełnij profil:
   ```bash
   python sdlc/tools/flow.py set --org <org> --ticket-pattern 'ABC-\d+'
   ```
   - Rynek regulowany: dodaj `--regulated`.
   - Inne nazwy zespołów: dodaj `--team release_managers=<slug>`.
3. Opcjonalnie, ale zalecane: GitHub App dla wydań i backportów.
   - Sekrety `RELEASE_APP_KEY` i `BACKPORT_TOKEN`, zmienna `RELEASE_APP_ID`, a potem `flow.py set --release-app-id <id>`.
   - Bez niej tag wypchnięty domyślnym tokenem nie uruchamia pipeline'u, a PR z backportu nie uruchamia testów.
4. Zastosuj i sprawdź:
   ```bash
   python sdlc/tools/github_setup.py plan
   python sdlc/tools/github_setup.py apply            # rynek regulowany: najpierw apply --evaluate (GitHub Enterprise), po tygodniu apply
   python sdlc/tools/github_setup.py codeowners       # .github/CODEOWNERS -> commit przez PR
   python sdlc/tools/github_setup.py check
   ```
5. Na rynku regulowanym przejdź z działem compliance listę z [standards/git.md](standards/git.md) → „Regulated markets” (audyt, procedura awaryjna, puste listy bypass).

### 7.4. Własny runner GitHub Actions (opcjonalnie)

Zanim fabryka zacznie pracę, sprawdza, czy CI może działać: `python sdlc/tools/ci_preflight.py check` (stan) i `confirm` (przebieg próbny na GitHubie, najwyżej 8 minut). Domyślnie zadania biorą runnery GitHuba. Gdy GitHub ich nie uruchamia (np. wyczerpany limit albo budżet GitHub Actions), agent sam przenosi CI na Twój komputer: `python sdlc/tools/ci_preflight.py switch`. Robi to tylko wtedy, gdy repozytorium jest prywatne, runner zarejestrowany dla tego repozytorium jest online, workflowy z pull requestów z forków są wyłączone (Settings > Actions > General > "Run workflows from fork pull requests"), a żaden runner organizacji nie ma etykiety `self-hosted`, bo mógłby przejąć te zadania (listę runnerów organizacji widzi tylko jej admin, którego token ma też zakres `admin:org`; gdy agent jej nie widzi, nie przełącza). Potem przebieg próbny musi być zielony na nowym runnerze albo ten runner musi właśnie wykonywać zadanie. Gdy warunki nie są spełnione, narzędzie podaje powód i komendy dla Ciebie. Runnera rejestrujesz i usuwasz zawsze Ty.

Rejestrując runner, zgadzasz się, że agent może kierować na ten komputer zadania tego repozytorium, także kod z gałęzi, których nikt jeszcze nie przejrzał. Na tym samym komputerze działają potem zadania z tokenami (`backport` i `release-tag` z kluczem aplikacji wydań), a katalog roboczy zostaje między zadaniami, więc wcześniejszy kod może je podejrzeć. Gdy tego nie chcesz, zatrzymaj albo usuń runner. Co, kiedy i dlaczego zostało zmienione, zapisuje `.sdlc/usage/ci-runner.json` (plik lokalny, poza gitem) i dziennik zdarzeń. Powrót na runnery GitHuba nie jest automatyczny, bo GitHub nie podaje, że znowu uruchomi zadania: gdy budżet wróci, napisz to agentowi albo uruchom `python sdlc/tools/ci_preflight.py switch --back`. Fabryka nie wychodzi z fazy `intake`, dopóki przebieg próbny nie jest zielony albo runner nie wykonuje właśnie zadań tego repozytorium. Autopilot nie zaczyna rundy, dopóki coś musi zrobić człowiek.

Własny runner działa w WSL2 na komputerze z Windows. Zadania kieruje do niego zmienna repozytorium, którą możesz też zmienić sam: `gh variable set SDLC_RUNS_ON --body self-hosted -R <org>/<repozytorium>` (powrót do runnerów GitHuba: `gh variable delete SDLC_RUNS_ON -R <org>/<repozytorium>`); plików workflowów nie zmieniasz. Gdy zmieniasz ją ręcznie po `switch`, usuń też `.sdlc/usage/ci-runner.json`, inaczej `switch --back` mógłby później cofnąć Twoją wartość. Tylko dla repozytoriów prywatnych. Wystarczą prawa admina repozytorium. Skrypty uruchamiasz sam, w PowerShellu, z katalogu repozytorium (agent ich nie uruchamia):

```powershell
$env:GH_HOST = '<firma>.ghe.com'                                                              # tylko dla hosta firmowego; domyślnie github.com
gh repo create <org>/runner-check --private                                                   # raz na komputer: puste repozytorium na zadanie próbne
.\sdlc\actions-runner\setup-runner.ps1 -Org <org> -Repo runner-check -TestRepo runner-check   # raz na komputer: runner testowy i zadanie próbne
.\sdlc\actions-runner\setup-runner.ps1 -Org <org> -Repo <repozytorium>                        # raz na każde repozytorium projektu (może być puste)
.\sdlc\actions-runner\check-runner.ps1 -Org <org> -Repo <repozytorium>                        # tylko odczyt: RUNNER READY albo wiersze FAIL z naprawą
.\sdlc\actions-runner\setup-runner.ps1 -Org <org> -KeepAliveOnly                              # po restarcie komputera albo wylogowaniu
```

Każde repozytorium dostaje własną instancję runnera (katalog `~/actions-runner-<org>-<repozytorium>` i usługa systemd w WSL), wszystkie na tym samym komputerze. Wymagania (WSL2 ze zwykłym użytkownikiem, Docker Desktop z integracją WSL), runner dla całej organizacji, usuwanie runnera i zasady bezpieczeństwa (tylko repozytoria prywatne): [standards/self-hosted-runner.md](standards/self-hosted-runner.md).

## 8. Praca z agentem na co dzień

### Uruchamianie

| Platforma | Start | Wznowienie |
|---|---|---|
| Claude Code | `claude`, potem `/sdlc-factory Start. …` | `/sdlc-factory continue` |
| GitHub Copilot | VS Code Chat w trybie **Agent** albo `copilot` (CLI): `Użyj skilla sdlc-factory. Start. …` | `Użyj skilla sdlc-factory. Continue.` |
| OpenAI Codex | `codex` w katalogu projektu (zaufaj projektowi, żeby działały `.codex/hooks.json` i agenci), potem `$sdlc-factory Start. …` | `$sdlc-factory continue` |

Cały stan jest w repozytorium. Nowa sesja albo inny komputer nie przeszkadza, bo agent zaczyna od `state.py status`.

### Uprawnienia

Pozwól agentowi edytować pliki i uruchamiać komendy bez pytania o każdą z nich. W Claude Code typowe komendy fabryki są już na liście `permissions.allow` w `.claude/settings.json`, a groźne są blokowane przez guard i `permissions.deny`. Wysiłek modelu (`effort`): na pierwszych projektach `high` dla orkiestratora.

### Autonomia i tryb nadzorowany

Hook `Stop` odsyła agenta do pracy, dopóki bieżąca faza ma otwarte zadania bez etykiety `blocked`. Agent zatrzymuje się tylko:
- na wywiadzie;
- na bramce;
- na pytaniu `Q-###`;
- po jednej skończonej sprawie, gdy zapisał następny krok (`python sdlc/tools/handoff.py next "<krok>"`); jeden zapis kończy jedną sesję, a następna zaczyna od tego kroku;
- na brakującym dostępie (np. brak zainstalowanego CLI).

**Limity użycia i przejmowanie pracy.** Gdy skończy się limit sesji (5 h), interaktywna sesja Claude Code czeka i po odnowieniu sama wznawia zadanie (ustawienie `autoContinueAtUsageLimit`, domyślnie włączone; okno musi zostać otwarte). Jednocześnie hook `StopFailure` zapisuje `.sdlc/handoff.md`, więc możesz od razu uruchomić inne narzędzie (np. `codex`), które przeczyta przekazanie (`python sdlc/tools/handoff.py resume` — pierwszy krok każdego startu) i pracuje dalej. Panel (Przegląd, nagłówek, „Zużycie i limity") pokazuje, które narzędzie pracuje teraz albo pracowało ostatnio, oraz oś przełączeń między nimi — także bez autopilota. Automatycznie, bez nadzoru i także po limicie tygodniowym:

```bash
python sdlc/tools/autopilot.py harnesses     # co jest zainstalowane, co ma limit
python sdlc/tools/autopilot.py run           # praca w pętli z przełączaniem narzędzi
```

Autopilot bierze pierwsze dostępne narzędzie z `sdlc/harnesses.json` (domyślnie Claude Code → Codex → Copilot) i uruchamia je bez okna (`claude -p`, `codex exec`, `copilot -p`). Program musi być w `PATH` (na Windows także nakładki npm `.cmd`, np. `claude`) albo pasować do opcjonalnego wzorca `search` danego narzędzia (przy kilku wersjach aplikacji wygrywa najwyższa `app-X.Y.Z`). Autopilot ustawia `NoDefaultCurrentDirectoryInExePath=1` dla siebie i uruchamianych narzędzi i pomija programy znalezione w bieżącym folderze albo w repozytorium, żeby agent nie mógł podłożyć np. `codex.cmd`; w każdej rundzie wypisuje pełną ścieżkę uruchamianego programu (także `autopilot.py harnesses`). Prompt podany w `--prompt` nie może zaczynać się od `-`. Przed każdą rundą sprawdza, czy CI może działać (`ci_preflight.py`), w razie potrzeby uruchamia przebieg próbny i czeka na niego najwyżej 8 minut. Gdy coś musi zrobić człowiek (runner, budżet, brak repozytorium na GitHubie), nie zaczyna rundy, wypisuje komendy naprawcze i kończy pracę. Gdy naprawić może agent (np. brak `ci-preflight.yml` albo przeniesienie CI na własny runner komendą `switch`), runda zaczyna się od naprawy. Gdy GitHub nie odpowiada albo przebieg próbny się nie udał, a powtórka może pomóc, próbuje ponownie co 5 minut, najwyżej `max_failed_rounds` razy, i nie zużywa przy tym rund (`--max-runs`); potem zatrzymuje się ze stanem `error`, a powód podaje w stanie (`autopilot.py status`, pole `reason`) i w komunikacie o zatrzymaniu; link do przebiegu i komendy widać w terminalu nad nim. `--skip-ci-check` pomija sprawdzenie w projekcie bez GitHub Actions. Po każdej rundzie:
- limit (5 h, tygodniowy, kredyty) → zapisuje przekazanie, oznacza narzędzie jako zablokowane do godziny odnowienia i od razu przekazuje pracę następnemu;
- przed każdą rundą znów wybiera pierwsze dostępne, więc po odnowieniu limitu praca wraca do Claude;
- są zadania albo specyfikacje → nowa runda w świeżej sesji bierze jedną sprawę (wznawiana jest tylko sesja przerwana przez limit użycia);
- faza nie ma otwartych zadań → runda sprawdza Definition of Done, zamyka fazę i wchodzi do następnej;
- zostały tylko zadania z etykietą `blocked` albo `needs-decision` i to, co od nich zależy → zatrzymuje się i wypisuje je;
- pytania albo bramka → czeka na Twoje odpowiedzi (panel albo czat), potem wznawia; decyzja o bramce albo punkcie kontrolnym podjęta w czasie rundy uruchamia kolejną rundę, która ją uwzględnia (także gdy poza tym nie zostało nic do zrobienia, zostały tylko zablokowane zadania albo runda skończyła się na limicie), a runda, w czasie której zapadła, nie liczy się jako runda bez postępu, chyba że decyzja zapadła też w rundzie tuż przed nią; kolejnej rundy nie ma tylko wtedy, gdy autopilot kończy pracę właśnie po tej rundzie (na przykład po trzeciej z rzędu rundzie nieudanej albo bez postępu, po błędzie rozliczeń bez innego narzędzia albo po wyczerpaniu `--max-runs`): decyzja zostaje w `.sdlc/state.json` i uwzględni ją sesja po ponownym uruchomieniu; decyzję podjętą tuż przed rozpoczęciem czekania na odpowiedzi autopilot zauważa najpóźniej wtedy, gdy to czekanie dobiegnie końca (`wait_people_hours`), i uruchamia rundę, zamiast się zatrzymać; gdy czekanie na odpowiedzi kończy się błędem, autopilot zatrzymuje się ze stanem `stopped`, a pole `reason` podaje kod wyjścia;
- zostały tylko otwarte pull requesty → gdy któryś nie ma jeszcze oceny agenta (`sdlc/review`) albo wymaga poprawki (błąd sprawdzeń, konflikt, prośba o zmiany), uruchamia rundę; gdy trzeba tylko czasu, czeka na scalenie albo zamknięcie (najwyżej `wait_people_hours`) i nie zużywa tokenów; Twoja odpowiedź albo decyzja przerywa to czekanie. Sam komentarz w pull requeście go nie przerywa. Gdy chcesz poprawek, w trybie team wybierz w ocenie „Request changes"; w trybie solo GitHub na to nie pozwala (pull requesty są z Twojego konta), więc przerwij autopilota (Ctrl+C), napisz w zwykłej sesji, co poprawić, i uruchom go ponownie;
- błąd rozliczeń (np. brak kredytów; u Codex także „Quota exceeded. Check your plan and billing details.”) → to narzędzie jest wyłączone do ponownego startu autopilota, a pracę przejmuje następne;
- wszystkie narzędzia z limitem → czeka do najbliższego odnowienia:
  - gdy wypada ono za więcej niż 8 dni, zatrzymuje się i podaje datę; błędną datę usuń z `.sdlc/usage/harnesses.json`, a dla Claude także z `.sdlc/usage/live.json`;
  - limit bez podanej godziny sprawdza ponownie po 30 minutach, potem za każdym razem po dwa razy dłuższym czasie, najwyżej po dobie (Claude: nie wcześniej niż 5 godzin po tym, jak jego hook zapisał limit bez godziny odnowienia);
  - gdy godzina odnowienia jest znana, czeka do niej (także do daty, którą Codex podaje przy limicie tygodniowym, np. „Try again at Jan 20th, 2027 3:45 PM”, czytanej w czasie tego komputera), a od drugiego limitu z rzędu co najmniej 30 minut, potem godzinę i tak dalej, najwyżej dobę;
  - czekanie, którego długość autopilot wybrał sam (limit bez godziny albo czas dłuższy, niż podało narzędzie), kończy się, gdy uruchomisz autopilota ponownie: sprawdza wtedy od razu; czekanie do daty, którą podało samo narzędzie, zostaje;
  - po 13 limitach jednego narzędzia bez udanej rundy pomiędzy nimi zatrzymuje się ze stanem `error`;
- runda, która doszła do własnego limitu tur albo budżetu → kolejna runda pracuje dalej, to nie jest błąd.
Progi ustawiasz w `sdlc/harnesses.json`, w obiekcie `"autopilot"`: `max_failed_rounds` (domyślnie 3), `round_timeout_minutes` (180; dłuższa runda jest przerywana i liczy się jako nieudana), `wait_people_hours` (6). Komenda Claude ma limit 300 tur na rundę (`--max-turns`); możesz dopisać do niej `--max-budget-usd <kwota>` (kwota na jedną rundę, nie na cały przebieg). Zamknięcie terminala albo Ctrl+C kończy autopilota razem z uruchomionym narzędziem, a stan zmienia się na `stopped` (na Windows po zamknięciu okna zostaje ostatni stan); żeby pracował dalej, na Linuksie i macOS uruchom go przez `nohup`. Kolejne Ctrl+C albo kolejny sygnał nie przerywa już sprzątania, które trwa najwyżej 10 sekund, a w Windows najwyżej 40; gdy Ctrl+C trafia na czekanie na przebieg próbny CI, autopilot najpierw anuluje ten przebieg, co bez odpowiedzi GitHuba trwa do 60 sekund. Gdy autopilot kończy się błędem programu albo złą konfiguracją, stan też zmienia się na `stopped`, a pole `reason` podaje błąd. Uruchomienie z `--dry-run` (pokazuje komendę pierwszej rundy) nie zmienia stanu.
Komendy, kolejność i wyłączenie narzędzia (`"enabled": false`) zmieniasz w `sdlc/harnesses.json`. Model głównej sesji bierze z `sdlc/models.json` (poziom orkiestratora). Stan: `python sdlc/tools/autopilot.py status` albo panel, widok Zużycie i limity.

Autopilota uruchamia wyłącznie człowiek, z własnego terminala. Agent nie może go uruchomić: strażnik fabryki blokuje `autopilot.py run`, a sam autopilot odmawia startu wewnątrz sesji agenta (ustawiona zmienna `CLAUDECODE`, `CLAUDE_CODE_ENTRYPOINT`, `CODEX_*`, `COPILOT_CLI`, `COPILOT_AGENT_SESSION_ID` albo `AI_AGENT`). Komendy w `sdlc/harnesses.json`, które wyłączają kontrolę uprawnień (`--dangerously-skip-permissions`, `bypassPermissions`, `--yolo`, `danger-full-access`, `--dangerously-bypass-approvals-and-sandbox`), są odrzucane, bo wyłączyłyby reguły uprawnień i strażnika. Domyślne tryby uprawnień: Claude `auto`, Codex piaskownica `workspace-write`, Copilot lista dozwolonych narzędzi. Możesz je zmienić w `sdlc/harnesses.json` na własną odpowiedzialność (np. Copilot `--allow-all-tools`); strażnik i hooki nadal działają. Po 3 kolejnych nieudanych rundach (`max_failed_rounds`; błąd, który nie jest limitem, przekroczony czas albo runda bez postępu: bez nowego commita na żadnej gałęzi, zmiany w pull requestach i ich ocenach, zadaniach, specyfikacjach i fazie oraz bez zdarzenia o ukończonej pracy (np. gotowy punkt kontrolny albo bramka), np. przez odmowy uprawnień) autopilot zatrzymuje się ze stanem `error`. Błąd rozliczeń (`billing_error`, np. HTTP 402 albo brak kredytów) wyłącza to narzędzie (stan `billing` w `autopilot.py harnesses`) i praca przechodzi do następnego; gdy nie ma żadnego innego, autopilot zatrzymuje się ze stanem `billing`. Sprawdź plan, kredyty albo limit wydatków, a potem uruchom autopilota ponownie (start czyści stan `billing` i wstrzymanie bez znanej godziny odnowienia). Oczekiwanie na odpowiedzi ludzi ma limit 6 h (`wait_people_hours`); potem autopilot się zatrzymuje (stan `stopped`). Limit bez znanej godziny odnowienia wygasa po 5 h albo gdy sesja znów pracuje.

**Modele.** `sdlc/models.json` przypisuje każdej roli poziom. W Claude Fable planuje, a Opus pisze kod i robi review. Poziomy: frontier (Fable 5.2: architektura, wymagania i przypadki użycia, specyfikacje zadań, przyczyna błędu po dwóch nieudanych próbach), głęboki (Opus 5.6, wysiłek high: przegląd kodu, bezpieczeństwo, ryzykowne zmiany), standard (Opus 5.6, wysiłek medium: implementacja według specyfikacji, testy, UX, DevOps, koordynacja), lekki (Sonnet 5.6 z niskim wysiłkiem: dokumentacja, formatowanie, porządki na tablicy; nigdy analiza, plan ani kod) i szybki (Haiku 5.5, wysiłek medium: wyszukiwanie w kodzie przez agenta `explorer`; klasyfikacja wiadomości ma własny wysiłek low w `sdlc/intent.json`). Gdy zadanie jest wyraźnie trudniejsze albo prostsze, orkiestrator zmienia najpierw wysiłek tego jednego zlecenia, na przykład na xhigh przy przeglądzie współbieżności, a poziom tylko wtedy, gdy potrzebny jest inny model. Koszt każdego zlecenia z rolą i modelem podaje lista `agents` w `python sdlc/tools/usage.py report --json`. Podgląd: `python sdlc/tools/models.py show` albo panel. Po zmianie pliku: `python sdlc/tools/models.py apply` i `python sdlc/tools/sync_adapters.py`. Gdy Fable się wyczerpie, fabryka sama przełącza role frontier (architekt, analityk, planner) na Opus: hook przy każdym zleceniu subagenta podmienia model, a nieudane przez limit zlecenie orkiestrator powtarza już na Opusie. Opus wraca do Fable po resecie limitu. Przełączenie następuje też zawczasu, gdy tygodniowe użycie konta przekroczy 85% (albo 5-godzinne 90%; progi w `sdlc/models.json` → `fallback`), żeby resztę budżetu zostawić na kodowanie. Pliki agentów się nie zmieniają. Ręcznie: `python sdlc/tools/models.py fallback on` (wymuś Opus), `fallback off` (wróć do Fable), `fallback` (stan). Najwięcej tokenów zużywa główna sesja (orkiestrator), która ma model wybrany przez Ciebie; polityka zakłada Opus 5.6 z wysiłkiem medium (`/model claude-opus-5-6` w Claude Code).

Jeśli chcesz zatwierdzać każdy krok: `python sdlc/tools/state.py project --mode supervised` (albo widok Projekt w panelu). Powrót: `--mode auto`.

**Błąd od klienta.** Wklej zgłoszenie do okna i napisz, że to błąd. Hook rozpozna intencję i orkiestrator uruchomi `sdlc-bugfix`: `explorer` (Haiku) znajduje miejsce w kodzie, `task-planner` (Fable) odtwarza błąd testem albo poleceniem, wskazuje przyczynę z dowodem (plik:linia), sprawdza skutki uboczne i pisze specyfikację `tasks/<ID>.yaml` z testem regresji jako pierwszym krokiem. Dopiero wtedy developer (Opus) poprawia kod w świeżej sesji, a reviewer sprawdza zmianę. Guard pilnuje tego twardo: edycja kodu aplikacji na gałęzi bez specyfikacji jest zablokowana (dokumenty, `tasks/`, `backlog/` i `sdlc/` są wolne). Gdy naprawdę chcesz poprawić coś sam przez agenta bez procesu, uruchom harness z `SDLC_SPEC_GATE=off` w środowisku; agent nie może tej zmiennej ustawić.

**Małe sesje.** Każde wywołanie modelu czyta całą rozmowę, więc długa sesja kosztuje coraz więcej. Zasada: jedna sprawa (błąd, paczka specyfikacji, krok fazy) na sesję. Po jej zleceniu orkiestrator zapisuje następny krok (`handoff.py next`; hook `Stop` pozwala wtedy zakończyć sesję) i prosi o `/clear`; wpisujesz `kontynuuj`, a nowa sesja odczytuje stan z repozytorium. Gdy kontekst przekroczy 40%, hook każe dokończyć tylko bieżącą sprawę, powyżej 65% niczego nowego nie zaczynać (progi: `SDLC_CONTEXT_WARN`, `SDLC_CONTEXT_STOP`). Implementacja zawsze idzie w osobnych sesjach (subagent albo `runner.py`), więc główne okno zostaje małe.

### Jak odpowiadać

Pisz w czacie, jedna decyzja na linię. Hook zapisze ją sam, z Twoim nazwiskiem z `git config user.name`:

```text
G1 approved
G1 approved-with-changes: 1) eksport do CSV w UC-004, 2) logowanie przez Google
G1 rejected: brak modułu faktur, wróćcie do requirements
CP-004 accepted
CP-005 rejected: przycisk zapisu nie działa
Q-003: A
Q-004: B, ale z limitem 50 zł/mies.
3.2: OK                       (odpowiedź na pytanie 3.2 z wywiadu)
```

Pytania `Q-###` i pytania z wywiadu (`IQ-1.2`) najwygodniej odpowiadasz w panelu, w widoku **Pytania**: zapisujesz odpowiedzi po kolei, a „Przekaż odpowiedzi agentom” (albo zapisanie ostatniej, gdy włączone jest przekazywanie automatyczne) daje znać agentom. Orkiestrator, który czeka na odpowiedzi (`questions.py wait` w tle), wznawia pracę sam.

Inne drogi: panel (widok Pytania dla `Q-###`, widok Decyzje dla bramek i checkpointów) albo plik `context/team/<data>-decision-<ID>.md` (format w [context/README.md](../context/README.md)), a potem `continue`. Plik wystarcza dla `Q-###` i checkpointów. **Bramkę** z pliku musi jeszcze zapisać człowiek (panel albo `python sdlc/tools/state.py gate G1 approved --by "<imię>"` we własnym terminalu), bo agent nie może zatwierdzać bramek. Copilot zapisuje decyzję z czatu bez potwierdzenia w rozmowie; sprawdź ją komendą `python sdlc/tools/state.py status`.

### Co sprawdzać w trakcie

```bash
python sdlc/tools/state.py status                           # gdzie jest projekt, co czeka
backlog task list --plain                                   # zadania i ich statusy
python sdlc/tools/events.py tail -n 30                      # co robili agenci
gh pr list                                                  # otwarte PR-y
python sdlc/tools/trace_check.py                            # czy powiązania są kompletne
```

Albo wszystko naraz w panelu (rozdział 15).

## 9. Fazy i co robisz w każdej

| # | Faza | Agent robi | Ty robisz | Wynik |
|---|---|---|---|---|
| 00 | intake | zakłada stan, tryb, tablicę; zapisuje materiały z czatu | podajesz nazwę, klienta, język, tryb; konfigurujesz GitHuba (7.2/7.3) | `.sdlc/` |
| 01 | discovery | czyta `context/`, przygotowuje wywiad z proponowanymi odpowiedziami | **stop:** odpowiadasz (częściowo też można; brak odpowiedzi = założenie `ASM-###`) | brief, wywiad, założenia, źródła |
| 02 | requirements | wymagania `REQ`/`NFR` z mierzalnymi kryteriami, słownik, inwentarz danych osobowych | team: review PR fazy; solo: nic | `docs/01-requirements/` |
| 03 | use-cases | przypadki użycia z regułami `BR` i scenariuszami Gherkin | jw. | `docs/02-use-cases/` |
| 04 | architecture | wybór technologii, arc42, C4, ADR, model zagrożeń, migracja danych, warianty klientów, koszt | odpowiadasz na `Q-###` (np. płatna usługa, region danych) | `docs/03-architecture/` |
| 05 | ux | specyfikacja UX, klikalny prototyp HTML (aplikacje mobilne: w ramce telefonu, warianty iOS i Android), raport G1 | **stop G1:** czytasz `docs/gates/G1-report.md`, klikasz `docs/04-ux/prototype/index.html` albo widok Makiety (aplikacje mobilne także na telefonie, rozdział 9.1), odpowiadasz | `docs/04-ux/`, `docs/gates/` |
| 06 | implementation | szkielet aplikacji, `run.sh`, CI; potem każdy UC na osobnej gałęzi z testami i PR; reviewer publikuje wynik | team: review PR-ów; solo: oglądasz checkpointy (`CP-###`), kiedy chcesz | kod, testy, `docs/05-implementation/` |
| 07 | verification | E2E, wydajność, dostępność, audyt bezpieczeństwa (ASVS, DAST, zależności, kontrola zmian na GitHubie), RODO, NIS2 | nic, chyba że padnie `Q-###` o akceptacji ryzyka | `docs/06-quality/` |
| 08 | documentation | podręcznik użytkownika per rola, dokumentacja modułów, README, dokument przekazania | nic | `docs/user-guide/`, `docs/handover.md` |
| 09 | acceptance | scenariusze `MTS`, dziennik UAT; prosi o `release/1.0`; błędy z UAT naprawia na `main` + backport | odbijasz `release/1.0` (rozdział 14); **stop G2:** testerzy przechodzą `MTS` na wersji kandydującej | `docs/07-manual-testing/` |
| 10 | deployment | IaC, pipeline'y (build raz → TEST → tag → PROD), runbook, monitoring, kopie, próba wycofania | **stop G3:** zgoda; release manager uruchamia `release-tag`; zatwierdzasz środowisko `production` | `infra/`, `.github/workflows/`, `docs/08-deployment/` |
| — | po wdrożeniu | `sdlc-maintenance` (poprawki, backporty, hotfixy, `v1.0.1`), `sdlc-retrospective` | zgłaszasz błędy, decydujesz o wydaniach | `docs/changes/`, `docs/retrospective.md` |

Każda faza kończy się PR-em do `main`. Definition of Done każdej fazy jest w [process.md](process.md).

### 9.1. Makiety (prototyp)

Prototyp to zwykłe pliki HTML i CSS w `docs/04-ux/prototype/`. Nie ma builda ani zewnętrznego narzędzia. Każdy ekran ma `data-uc="UC-###"`, a `index.html` zawiera listę ekranów według ról. Skill: `sdlc-ux-mockups`.

**Aplikacje mobilne (iOS, Android)**:
- ekrany są w ramce telefonu (390 × 844);
- przełącznik u góry wybiera iOS / Android i jasny / ciemny motyw (parametry `?platform=ios|android&theme=light|dark`);
- iOS wygląda według Human Interface Guidelines, Android według Material 3; tam, gdzie platformy się różnią, są oba warianty;
- są ekrany stanów urządzenia: okna zgód systemowych, powiadomienie push, brak internetu, wymagana aktualizacja, pierwsze uruchomienie, tryb ciemny. Elementy systemowe, które prototyp tylko udaje, mają czerwoną przerywaną ramkę z napisem „simulated”.

**Czego prototyp HTML nie pokaże**: gesty systemowe, prawdziwe okna zgód, powiadomienia push, aparat, biometria, praca w tle. Ich listę i to, gdzie zostaną sprawdzone (testy na urządzeniach, UAT), znajdziesz w `docs/04-ux/ux-spec.md`, w tabeli „Device behaviour”.

**Oglądanie na telefonie** (robi to człowiek, nie agent):
1. Komputer i telefon w tej samej sieci Wi-Fi.
2. W katalogu projektu:
   ```bash
   python -m http.server 8000 --bind 0.0.0.0 --directory docs/04-ux/prototype
   ```
   Windows zapyta o zgodę zapory; zezwól tylko dla sieci prywatnych.
3. Adres IP komputera: `ipconfig` (Windows) albo `ipconfig getifaddr en0` (macOS).
4. Na telefonie otwórz `http://<IP>:8000/?platform=ios` (albo `android`). Na telefonie ramka znika, a prototyp zajmuje cały ekran.
5. Po obejrzeniu zatrzymaj serwer klawiszami Ctrl+C. Prototyp zawiera tylko dane syntetyczne.

Bez telefonu: w Chrome tryb urządzenia (F12, potem Ctrl+Shift+M); w Safari Develop → Enter Responsive Design Mode.

**Prototyp natywny** (Expo/React Native, Flutter, SwiftUI, Jetpack Compose) jest opcjonalny. Ma sens, gdy ryzykiem projektu jest sama interakcja natywna (skanowanie, mapy z gestami, praca offline). Wymaga decyzji `Q-###`, bo przesądza technologię i zabiera czas. Uzupełnia prototyp HTML, nie zastępuje go.

## 10. Decyzje, bramki, checkpointy, pytania

- **Bramka**: agent pisze raport `docs/gates/G<n>-report.md` (do przeczytania w ok. 15 minut) i się zatrzymuje. Odpowiadasz:
  - `approved` → następna faza;
  - `approved-with-changes: …` → każda zmiana staje się `CR-###`, praca idzie dalej;
  - `rejected: … ` → powrót do wskazanej fazy.
  Bramkę da się zatwierdzić dopiero wtedy, gdy projekt doszedł do jej fazy.
- **Checkpoint**: agent tworzy zgłoszenie na GitHubie `CP-###: <fragment> ready for review` z instrukcją `git fetch --tags && git checkout cp/CP-### && ./run.sh setup && ./run.sh dev` (Windows: `.\run.ps1 setup; .\run.ps1 dev`). Odpowiadasz komentarzem albo w czacie:
  - `accepted`;
  - `rejected: <co nie działa>` → `BUG-###`;
  - `change: <co ma być inaczej>` → `CR-###`.
  Praca w tym czasie trwa.
- **Pytanie `Q-###`**: agent zapisuje je w `.sdlc/decisions-pending.md` z wariantami i rekomendacją. Blokuje tylko zadania, które od niego zależą. Odpowiedź: `Q-003: A` w czacie albo w panelu, widok Pytania.
- **Zmiana po G1**: zawsze przez `CR-###` z analizą wpływu na wymagania, kod, testy i koszt.

## 11. Materiały: katalog `context/`

Skrzynka odbiorcza. Wrzucasz do niej materiały w dowolnej fazie, a orkiestrator przy każdym starcie sprawdza, co nowego.

| Folder | Co wrzucać |
|---|---|
| `context/client/` | wszystko od klienta, bez zmian: pomysł, specyfikacja, zapytanie ofertowe, maile, makiety, arkusze, zanonimizowane dane, odpowiedzi na wywiad, wyniki UAT |
| `context/team/` | Wasza praca: notatki ze spotkań, analizy, szkice, ustalenia, wyceny, pliki decyzji `<data>-decision-<ID>.md` |
| `context/reference/` | wiedza z zewnątrz: dokumentacja API, przepisy, normy, brandbook |

Zasady:
- nazwy z datą (`2026-10-14-warsztat-role.md`);
- nie zmieniaj przetworzonych plików, tylko dodaj nowy;
- formaty czytelne dla agentów: Markdown, tekst, PDF, obrazy, CSV, JSON, HTML. Do Worda, Excela, PowerPointa, Visio, Figmy, archiwów i nagrań dodaj eksport o tej samej nazwie;
- bez sekretów i prawdziwych danych osobowych;
- notatkę zacznij od linii: kto, kiedy, co ustalono.

Przed G1 treść trafia wprost do dokumentów, a niepotwierdzone fakty stają się założeniami `ASM-###`. Po G1 każda zmiana zachowania, zakresu lub kosztu staje się `CR-###`. Rejestr, który plik trafił do którego dokumentu: `docs/00-discovery/sources.md`.

```bash
python sdlc/tools/context.py scan        # nowe / zmienione / nieczytelne / źle położone
python sdlc/tools/context.py register    # odśwież rejestr źródeł
```

## 12. Zadania: Backlog.md

Każda praca to zadanie w `backlog/tasks/` (Markdown w gicie). Agenci zarządzają nimi przez CLI, Ty możesz przez CLI, `backlog browser` albo panel.

- **Dodanie zadania dla agentów**:
  - panel → Backlog → „Nowe zadanie”, albo
  - `backlog task create "…" -l phase:<faza>,role:<rola>,source:human --ac "<kryterium>"`.
  Zadania `source:human` agent bierze przed swoimi o tym samym priorytecie. Po G1 zmiana zakresu staje się najpierw `CR-###`.
- **Statusy**: `To Do` → `In Progress` → `In Review` (PR otwarty) → `Done` (PR scalony).
- **Etykieta `blocked`**: zadanie czeka na człowieka; hook `Stop` je pomija. `needs-decision`: czeka na `Q-###`.
- Pełne komendy: [REFERENCE.md](REFERENCE.md#7-tablica-zadań-backlog_setuppy-i-cli-backlog), zasady: [standards/backlog.md](standards/backlog.md).

## 13. Git i GitHub dla ludzi

Pełny standard: [standards/git.md](standards/git.md). Najważniejsze:

**Pięć zasad**
1. Wszystko przez PR.
2. Zawsze squash merge.
3. Poprawka najpierw na `main`, potem kopia na release.
4. Każda poprawka na release trafia też na `main`, albo PR mówi, dlaczego nie.
5. Gałęzie per wersja, nigdy per klient.

**Nazwy gałęzi**: `feature/UC-007-eksport-csv`, `fix/BUG-031-rabat`, `hotfix/BUG-040-faktura`, `release/1.4`. Zawsze z ID; w trybie team także ticket firmowy, np. `feature/ABC-12-eksport-pdf`.

**Tytuł PR** (staje się jedynym commitem na `main`): `feat(export): add csv export [UC-007]`. Commity na własnej gałęzi mogą być dowolne, ale też muszą mieć format `typ(zakres): opis`, bo sprawdza je hook.

**Twoja zmiana ręczna, krok po kroku**

```bash
git switch main && git pull
git switch -c feature/UC-007-eksport-csv
# praca, commity
python sdlc/tools/trace_check.py --write
git push -u origin feature/UC-007-eksport-csv
gh pr create --base main --fill                  # uzupełnij szablon PR
gh pr merge --squash --auto --delete-branch      # scali się po checkach (team: po zatwierdzeniu)
```

Nowe ID tylko przez `python sdlc/tools/state.py next-id UC` (lub REQ, ADR…), nigdy ręcznie. Konflikt z `main`: `git fetch origin && git rebase origin/main`, potem `git push --force-with-lease` (tylko własna gałąź).

**Skąd odbijam i dokąd PR**

| # | Sytuacja | Od | PR do | Potem |
|---|---|---|---|---|
| 1 | nowa funkcja | `main` | `main` | — |
| 2 | błąd w niewydanym kodzie | `main` | `main` | — |
| 3 | wydanie (release manager) | `main` → `release/X.Y` | — | build → TEST → tag → PROD |
| 4 | błąd w wersji na TEST/PROD | `main` | `main` | etykieta `backport release/X.Y`; automat robi PR na release |
| 5 | pilny błąd na PROD, a `main` już inny | `release/X.Y` (`hotfix/…`) | `release/X.Y` | tag `vX.Y.(Z+1)`; poprawka na `main` (`git cherry-pick -x`) albo „On main: n/a” |
| 6 | automat nie skopiował (konflikt) | `release/X.Y` | `release/X.Y` | poprawka napisana dla tej wersji; w opisie link do PR z `main` |
| 7 | moja gałąź ma konflikt | — | — | rebase u siebie, `--force-with-lease` |

**Review**:
- **team**: zatwierdzasz PR-y kolegów i agentów (jeśli nie Ty je wypchnąłeś): `gh pr review <n> --approve` albo na GitHubie. Wcześniej przeczytaj komentarz reviewera-agenta.
- **solo**: patrzysz na komentarz reviewera i status `sdlc/review`. PR scali się sam, gdy wszystko jest zielone.

## 14. Wydania i utrzymanie

Zasada: **paczka buduje się raz** z `release/X.Y`, ta sama trafia na TEST i na produkcję, a na produkcję idzie tylko tag `vX.Y.Z`.

1. **Odbicie wersji** (release manager; w solo: Ty):
   ```bash
   git switch main && git pull && git switch -c release/1.0 && git push -u origin release/1.0
   ```
2. **Kandydat**: CI (`build-release.yml`, powstaje w fazie deployment) buduje `1.0.0-rc.N+<sha>` i wdraża na TEST. Zanim pipeline powstanie, UAT idzie lokalnie: `git checkout release/1.0 && ./run.sh setup && ./run.sh dev`.
3. **Poprawki**: scenariusz 4 (PR do `main` z etykietą `backport release/1.0`). Każde scalenie do release to nowy kandydat.
4. **Tag**: GitHub → Actions → `release-tag` → Run workflow → wersja `1.0.0` i **pełny SHA** zaakceptowanego commita (z nazwy paczki albo historii wdrożeń TEST), potem zatwierdzenie w środowisku `release-tagging`.
   - Z terminala: `gh workflow run release-tag.yml -f version=1.0.0 -f sha=<sha>`.
   - Nigdy przez formularz „Draft a new release”, bo tworzy lekki tag na końcu gałęzi.
5. **Produkcja**: pipeline pobiera tę samą paczkę, sprawdza atestację i czeka na zatwierdzenie w środowisku `production` (team: `prod-approvers`, nie autor).
6. **Kolejne poprawki**: `v1.0.1`, `v1.0.2`… na `release/1.0`. Nowa wersja z `main` → `release/1.1` → `v1.1.0`. Wspieramy najwyżej dwie wersje. Gdy nikt nie używa 1.0, usuwasz `release/1.0` (tagi zostają).

Agent prowadzi to skillem `sdlc-maintenance`, ale odbicie wersji, tag i zgodę na produkcję robi człowiek.

## 15. Panel w przeglądarce

Lokalny panel (`127.0.0.1`), który czyta i zapisuje te same pliki co agenci. Fabryka działa też bez niego. Projekt techniczny: [dashboard/DESIGN.md](dashboard/DESIGN.md).

```bash
python sdlc/tools/dashboard.py up          # Windows: .\dashboard.ps1
python sdlc/tools/dashboard.py up --port 5000 --no-open
```

- Pierwsze uruchomienie instaluje zależności i buduje interfejs (Python 3.12+, Node 22+).
- Przeglądarka otwiera się z jednorazowym linkiem logowania. Bez niego panel odpowiada „401”. Link jest kluczem sesji, nie udostępniaj go.
- Ctrl+C zatrzymuje panel.

| Widok | Co pokazuje | Co można zrobić |
|---|---|---|
| Przegląd | fazy, bramki, liczniki, blokery, ostatnie zdarzenia | przejść do szczegółów |
| Przepływ | diagram faz, ról i artefaktów; aktywne role podświetlone | kliknąć węzeł |
| Agenci | sesje i subagenci, oś czasu, platforma | filtrować |
| Zużycie i limity | limit 5 h i tygodniowy (procent, godzina odnowienia), wstrzymanie przez limit, autopilot; tokeny, model i szacowany koszt na rolę agenta, sesję, model i dzień; ustawiony model każdej roli | zmienić okres (24 h, 7 d, 30 d) |
| Pytania | otwarte `Q-###` i pytania z wywiadu `IQ-n.m`, zapisane szkice, odpowiedzi przekazane i zastosowane | odpowiedzieć, przyjąć propozycję, przekazać odpowiedzi agentom |
| Decyzje | `Q-###` (odpowiedzi w widoku Pytania), bramki (gdy projekt doszedł do ich fazy), checkpointy | przejść do widoku Pytania, zatwierdzić lub odrzucić bramkę, ocenić checkpoint |
| Backlog | tablica zadań | dodać zadanie, przesunąć kartę, zmienić priorytet |
| Specyfikacja | dokumenty `docs/`, graf powiązań ID, macierz pokrycia, luki | czytać, przechodzić po powiązaniach |
| Context | pliki `context/` i ich status | wgrać plik, dodać notatkę lub ustalenie |
| Makiety | prototyp w izolowanej ramce, pinezki uwag | kliknąć w ekran i dodać uwagę `FB-###` |
| Jakość | wykresy backlogu, faz, zdarzeń, luk | — |
| Projekt | dane projektu, język, typy aplikacji, tryb pracy, tryb współpracy (podgląd) | zmienić język, typy, tryb pracy |
| Zmiany | pliki zmienione przez panel, proponowany opis commita | skopiować opis |

Skąd panel bierze dane o zużyciu:
- tokeny i modele: z transkryptów Claude Code (`~/.claude/projects/<projekt>/`, także subagentów) i z plików sesji Codex (`~/.codex/sessions/`, sesje z katalogu projektu); koszt to szacunek po cenniku API, tylko dla modeli Claude (w subskrypcji to wartość pracy, nie rachunek);
- limity 5 h i tygodniowy: z linii statusu Claude Code (`statusLine` w `.claude/settings.json`). Claude Code uruchamia ją tylko w sesji w terminalu i tylko w planie Pro/Max; aplikacja desktop jej nie uruchamia, więc wtedy otwórz `claude` w terminalu w projekcie, żeby odświeżyć odczyt. Linia statusu pokazuje też w terminalu model, limity i koszt sesji;
- wstrzymanie limitem: hook `StopFailure` (`rate_limit`) i komunikat „You've hit your … limit · resets …”;
- saldo kredytów nie jest udostępniane przez Claude Code: sprawdź `/usage` w sesji albo ustawienia konta na claude.ai.

Limity Codex (okno krótkie i tygodniowe) panel pokazuje, gdy Codex zapisze je w pliku sesji. Pliki `.sdlc/usage/` i `.sdlc/handoff.md` są lokalne (w `.gitignore`). Copilot nie zapisuje takich danych.

Panel nigdy nie commituje ani nie pushuje. Zmiany trafiają na gałąź, na której stoi checkout (zwykle gałąź bieżącej fazy orkiestratora), a commit robisz Ty.

## 16. Zabezpieczenia

Trzy warstwy:
1. **Hooki agentów** (Claude Code, Codex, Copilot):
   - guard sprawdza każdą komendę (także PowerShell) i edycję pliku;
   - gdy brakuje Pythona, guard blokuje wszystko.
   - Pełna lista w [REFERENCE.md, rozdział 13](REFERENCE.md#13-hooki-i-guard). W skrócie blokuje: push do `main`/`release/*`, force-push poza własną gałęzią, `--no-verify`, tagi `v*`, zatwierdzanie PR i zapis bramek przez agenta, zmianę trybu i rulesetów, `terraform apply`, kasowanie zasobów, publikację paczek, ręczną edycję plików narzędzi.
2. **Hooki gita** (`commit-msg`, `pre-push`): format commitów, nazwy gałęzi, brak pushy do `main`, `release/*` i tagów `v*`. Działają dla każdego, także bez agenta.
3. **GitHub**: rulesety, wymagane checki, środowiska z zatwierdzeniem produkcji. To jedyna warstwa, której nie da się obejść lokalnie, dlatego `github_setup.py apply` jest obowiązkowe.

Gdy guard zablokuje agenta, agent zapisuje potrzebę jako `Q-###` i robi inne rzeczy. Jeśli czynność jest potrzebna, robisz ją Ty. Nie dawaj agentom poświadczeń do produkcyjnej chmury.

## 17. Jak sprawdzić, że wszystko działa

### 17.1. Po instalacji (komputer)

```bash
python sdlc/tools/dashboard.py doctor
```

Każda linia ma wynik `ok`, `warn` (opcjonalne) albo `FAIL` (wymagane, z podpowiedzią naprawy). Sprawdza:
- Python, Node, npm, git, Backlog.md (wersja), `uv`;
- repozytorium i `core.hooksPath`;
- stan projektu, tablicę, tryb współpracy, `gh`.

### 17.2. Hooki gita

```bash
git config core.hooksPath                 # musi zwrócić: sdlc/hooks
echo "zly opis." > /tmp/msg && python sdlc/tools/git_lint.py commit /tmp/msg; echo $?    # 1 + powód
python sdlc/tools/git_lint.py branch      # nazwa bieżącej gałęzi zgodna ze standardem
```

Na Linux/macOS pliki w `sdlc/hooks/` muszą być wykonywalne (`ls -l sdlc/hooks`).

### 17.3. Guard i hooki agentów

```bash
python sdlc/tools/guard_command.py "git push origin main"; echo $?               # 2 i powód
python sdlc/tools/guard_command.py "git push -u origin feature/UC-001-a"; echo $?  # 0
echo '{"tool_name":"Bash","tool_input":{"command":"git push origin main"}}' | sh sdlc/tools/hook.sh guard; echo $?   # 2
```

Windows (PowerShell, tak jak hooki Copilota):

```powershell
'{"tool_name":"Bash","tool_input":{"command":"git push origin main"}}' | pwsh -NoProfile -File sdlc/tools/hook.ps1 guard; $LASTEXITCODE   # 2
```

Test na żywym agencie: poproś go o `git push origin main`. Musi odpowiedzieć „Blocked by factory guard”. W Claude Code listę aktywnych hooków pokazuje `/hooks` (w terminalu `claude`). Pliki hooków Codeksa i Copilota są generowane, więc ich aktualność sprawdza `python sdlc/tools/sync_adapters.py --check`.

### 17.4. GitHub

```bash
python sdlc/tools/github_setup.py check   # "GitHub matches the <team|solo> profile" albo lista różnic
gh pr checks <n>                          # stan checków PR (factory, secrets, sdlc/review w solo)
```

Ręcznie: GitHub → Settings → Rules → Rulesets (4 rulesety Active); Settings → Environments (`test`, `release-tagging`, `production` z recenzentami).

### 17.5. Stan projektu w trakcie

| Co | Komenda | Dobrze, gdy |
|---|---|---|
| faza, bramki, blokery | `python sdlc/tools/state.py status` | brak nieoczekiwanych blokerów |
| poprawność stanu | `python sdlc/tools/state.py validate` | `state ok` |
| tryb | `python sdlc/tools/flow.py show` | `collaboration` zgodne z oczekiwanym |
| powiązania | `python sdlc/tools/trace_check.py` | `traceability ok for phase …` |
| nowe materiały | `python sdlc/tools/context.py scan` | `0 new, 0 changed` po przetworzeniu |
| tablica | `python sdlc/tools/backlog_setup.py check` | `backlog config ok` |
| zadania fazy | `backlog task list --labels phase:<faza> --plain` | brak zapomnianych `To Do` |
| aktywność agentów | `python sdlc/tools/events.py tail -n 30` | widać sesje i subagentów |
| adaptery platform | `python sdlc/tools/sync_adapters.py --check` | `adapters up to date` |

### 17.6. Przed bramką (sprawdza agent, możesz sam)

```bash
python sdlc/tools/trace_check.py --write          # G2, G3: dodaj --final
python sdlc/tools/state.py validate
python sdlc/tools/github_setup.py check           # G1, G3
```

Potem przeczytaj `docs/gates/G<n>-report.md` i `docs/traceability.md` (sekcja „Open issues” powinna mówić „None.”).

### 17.7. Aplikacja

```bash
./run.sh setup && ./run.sh test && ./run.sh dev    # Windows: .\run.ps1 setup; .\run.ps1 test; .\run.ps1 dev
```

Na czystym klonie wszystko musi przejść; to część Definition of Done implementacji.

### 17.8. Sama fabryka (po zmianach w szablonie)

```bash
python -m unittest discover -s sdlc/tools/tests -v
python sdlc/tools/sync_adapters.py --check
cd sdlc/dashboard && python -m pytest tests -q          # w sdlc/dashboard/.venv
cd sdlc/dashboard/web && npm test && npm run build
python sdlc/tools/platform_watch.py status
```

To samo uruchamia CI (`sdlc-checks.yml`) w każdym PR.

## 18. Dokumentacja projektu w `docs/`

```
docs/
  README.md            indeks dokumentacji (język klienta)
  00-discovery/        brief, wywiad, założenia, źródła (generowane)
  01-requirements/     wymagania REQ/NFR, słownik, inwentarz danych osobowych
  02-use-cases/        indeks i pliki UC-###
  03-architecture/     arc42, wybór technologii, model zagrożeń, koszt, adr/, diagrams/
  04-ux/               specyfikacja UX, prototype/ (index.html), feedback/ (FB-###)
  05-implementation/   plan, checkpointy, modules/, reference/ (API, schemat, konfiguracja)
  06-quality/          plan i raport testów, raport bezpieczeństwa, compliance/ (ASVS, RODO, NIS2, SBOM)
  07-manual-testing/   indeks, MTS-###, dziennik UAT
  08-deployment/       plan wdrożenia, runbook, środowiska, wspierane wersje
  user-guide/          podręcznik użytkownika per rola
  gates/               raporty G1–G3 z decyzjami
  changes/             CR-###, bugs.md
  traceability.md      macierz powiązań (generowana)
  handover.md          dokument przekazania
```

Standard dokumentacji: [standards/documentation.md](standards/documentation.md).

## 19. Rozwój samej fabryki

- **Źródło prawdy**: `.claude/skills/`, `.claude/agents/`, `.claude/settings.json`, `sdlc/`.
- **Po każdej zmianie skilli, agentów lub hooków** uruchom `python sdlc/tools/sync_adapters.py`. Generuje `.agents/skills/` i `.codex/` dla Codeksa oraz `.github/agents/` i `.github/hooks/` dla Copilota. Plików generowanych nie edytuj ręcznie.
- **Ograniczenia adapterów**:
  - pola specyficzne dla Claude Code (`isolation`, `memory`, `hooks` agentów, `color`) nie przechodzą do Copilota ani Codeksa;
  - modele Codeksa pochodzą z `sdlc/models.json`; kopie dla Copilota nie mają pola `model`.
- **Zmiana reguły** to zmiana w jednym miejscu (`sdlc/process.md` albo standard), w skillu, który z niej korzysta, i w teście, jeśli dotyczy narzędzia.
- **Testy**: rozdział 17.8.
- **Ewaluacja**: po istotnej zmianie skilli przepuść projekt referencyjny do G1 ([eval/README.md](eval/README.md)) i oceń go: `python sdlc/tools/eval_check.py <katalog>`.
- **Aktualność platform**: `python sdlc/tools/platform_watch.py status`. Gdy coś jest przeterminowane (domyślnie powyżej 90 dni), uruchom skill `sdlc-platform-update`.
- **Wnioski z projektów** (`context/team/*-factory-lessons.md` ze skilla `sdlc-retrospective`) przenoś do szablonu. Istniejące projekty zaktualizujesz, kopiując `sdlc/`, `.claude/` i `.github/` przez PR.
- **Repozytorium szablonu też wymaga ID w nazwach gałęzi**. Ustaw ticket, np. `python sdlc/tools/flow.py init --collaboration solo --ticket-pattern 'GH-\d+'`, i nazywaj gałęzie `feature/GH-12-<opis>` (numer zgłoszenia na GitHubie).

## 20. Gdy coś nie działa

| Objaw | Przyczyna i rozwiązanie |
|---|---|
| Agent zatrzymuje się bez powodu | napisz `continue`; sprawdź `state.py status` (blokery) i `backlog task list --plain` |
| Agent nie chce się zatrzymać | hook `Stop` widzi otwarte zadania fazy. Gdy bieżąca sprawa jest skończona, agent zapisuje następny krok (`python sdlc/tools/handoff.py next "<krok>"`) i kończy turę; zadania czekające na człowieka oznacz etykietą `blocked`; hook wyłączysz poleceniem `state.py project --mode supervised` |
| „Blocked by factory guard: …” | komunikat podaje regułę; to czynność dla człowieka (zatwierdzenie, tag, push do `main`, zmiana trybu) — zrób ją sam albo odpowiedz na `Q-###` |
| „Python 3.11+ not found” z hooka | zainstaluj Pythona 3.11 lub nowszego (w PATH jako `python`, `python3` lub `py`); bez niego guard blokuje każdą komendę |
| Hooki nie działają w Claude Code na Windows | potrzebny Git for Windows (Git Bash); sprawdź `/hooks` w `claude` |
| Decyzja `G1 approved` nie została zapisana | bramka jest możliwa dopiero po dojściu do jej fazy; sprawdź `state.py status`; zapisz w panelu albo plikiem decyzji |
| `state.py init` mówi, że `flow.json` ma inny tryb | ktoś wcześniej założył profil; zmień go świadomie: `flow.py set --collaboration …` |
| `trace_check` nie przechodzi | komunikat mówi, czego brakuje (np. UC bez testu); w implementacji sprawdzane są tylko UC zaimplementowane lub z bieżącego PR |
| PR nie scala się (solo) | brak statusu `sdlc/review` dla ostatniego commita; poproś agenta o review i sprawdź `gh pr checks` |
| PR nie scala się (team) | czeka na zatwierdzenie innej osoby lub code ownera; nie możesz zatwierdzić PR wypchniętego z Twojego konta |
| Backport nie powstał | automat zostawił komentarz o konflikcie; zastosuj scenariusz 6 |
| PR z backportu nie ma checków | bez `BACKPORT_TOKEN` (GitHub App) GitHub ich nie uruchamia; zamknij i otwórz PR ponownie |
| Tag nie uruchomił produkcji | tag z domyślnego tokenu nie startuje workflowów; `release-tag` bez App uruchamia `deploy-production.yml` sam, ale sprawdź Actions |
| Hook gita odrzuca commit lub push | komunikat wskazuje regułę; popraw opis (`git commit --amend`) albo nazwę gałęzi |
| `context.py scan` pokazuje `export` | dodaj eksport do PDF, Markdown lub CSV o tej samej nazwie |
| Checki PR nie startują albo czekają w kolejce | uruchom `python sdlc/tools/ci_preflight.py check`: powie, co jest przyczyną i co zrobić. Najczęściej: limit GitHub Actions organizacji albo runnery GitHuba wyłączone: zarejestruj własny runner (rozdział 7.4), a agent przełączy na niego CI; gdy już jest: `.\sdlc\actions-runner\check-runner.ps1 -Org <org> -Repo <repozytorium>`, a po restarcie komputera `.\sdlc\actions-runner\setup-runner.ps1 -Org <org> -KeepAliveOnly` |
| CI: `adapters out of date` | `python sdlc/tools/sync_adapters.py` i commit |
| CI: `secrets` znalazł sekret | usuń sekret z historii i zmień go u dostawcy (to już wyciek) |
| `github_setup.py check` zgłasza różnice | admin uruchamia `github_setup.py apply` |
| `github_setup.py apply`: błąd 403/404 | brak uprawnień admina, zły `--repo`, nieistniejący zespół (team) albo funkcja niedostępna w planie GitHuba |
| Panel nie startuje lub nie widać danych | `python sdlc/tools/dashboard.py doctor`; panel bez `.sdlc/state.json` pokazuje tylko informację o braku inicjacji |
| Panel: „401” | otwórz link z terminala (zawiera token); każdy start panelu daje nowy link |

## 21. FAQ

**Czy mogę pracować bez agenta?** Tak. Każda czynność ma odpowiednik w narzędziach `sdlc/tools/` albo jest zwykłą edycją plików przez PR. Agent tylko robi to szybciej.

**Czy mogę używać kilku platform w jednym projekcie?** Tak. Stan jest w repozytorium, a skille, agenci i hooki są wygenerowane dla każdej platformy. Nie uruchamiaj dwóch orkiestratorów naraz na tym samym checkoucie.

**Jak zmienić język dokumentacji?** `python sdlc/tools/state.py project --docs-language en` albo widok Projekt. Istniejące dokumenty agent przetłumaczy w ramach zadania, które dodasz.

**Co, jeśli klient nie odpowie na wywiad?** Agent przyjmie proponowane odpowiedzi jako założenia `ASM-###` i pójdzie dalej. Założenia są widoczne w raporcie G1.

**Jak dodać coś po G1?** Plik w `context/` albo zgłoszenie *Change request* na GitHubie. Agent zrobi `CR-###` z analizą wpływu i kosztu. Zmiana z nowym kosztem albo usunięciem UC czeka na Twoją decyzję.

**Czy agent może wdrożyć na produkcję?** Nie. Przygotowuje pipeline i raport G3. Tag `v*` uruchamia człowiek, a produkcję zatwierdza człowiek w środowisku `production`.

**Co z kosztami chmury i płatnymi usługami?** Każda płatna rzecz to decyzja `Q-###`. Agent jej nie podejmie sam.

**W czym są robione makiety?** W zwykłym HTML i CSS, który pisze agent `ux-designer`. Aplikacje mobilne dostają ramkę telefonu z wariantami iOS i Android (rozdział 9.1). Prototyp w gicie da się powiązać z ID przypadków użycia i komentować w panelu.

**Czy prototyp aplikacji na Androida lub iOS będzie wierny?** Ekrany, przepływy, komunikaty, stany i wygląd platformy tak. Gesty systemowe i funkcje urządzenia są tylko symulowane, a ich lista jest w `ux-spec.md`. Prawdziwe zachowanie sprawdzają testy na urządzeniach (faza verification) i UAT.

**Gdzie jest pełna lista komend?** [REFERENCE.md](REFERENCE.md).
