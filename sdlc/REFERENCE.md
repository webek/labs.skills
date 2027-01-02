# Referencja fabryki: komendy, pliki, reguły

Uzupełnienie [GUIDE.md](GUIDE.md). Tu jest **każda** komenda z opcjami, znaczeniem i kodem wyjścia oraz pełna mapa plików, reguły guarda i zmienne środowiskowe. Wszystkie narzędzia `sdlc/tools/*.py` używają tylko biblioteki standardowej Pythona 3.11+ i drukują pomoc po `--help`.

Oznaczenia w kolumnie „Kto”: **C** człowiek, **A** agent (orkiestrator lub subagent), **CI** GitHub Actions, **H** hook (uruchamiany automatycznie przez platformę agentową lub git).

Kody wyjścia (wspólne): `0` sukces, `1` problem do naprawy (opisany w komunikacie), `2` błędne argumenty albo blokada przez guard.

## Spis treści

1. [Stan projektu: state.py](#1-stan-projektu-statepy)
2. [Tryb współpracy: flow.py](#2-tryb-współpracy-flowpy)
3. [Konfiguracja GitHuba: github_setup.py](#3-konfiguracja-githuba-github_setuppy)
4. [Skrzynka materiałów: context.py](#4-skrzynka-materiałów-contextpy)
5. [Śledzalność: trace_check.py](#5-śledzalność-trace_checkpy)
6. [Dziennik zdarzeń: events.py](#6-dziennik-zdarzeń-eventspy)
7. [Tablica zadań: backlog_setup.py i CLI backlog](#7-tablica-zadań-backlog_setuppy-i-cli-backlog)
8. [Standard gita: git_lint.py](#8-standard-gita-git_lintpy)
9. [Adaptery platform: sync_adapters.py](#9-adaptery-platform-sync_adapterspy)
10. [Panel: dashboard.py, dashboard.ps1](#10-panel-dashboardpy-dashboardps1)
11. [Aktualność platform: platform_watch.py](#11-aktualność-platform-platform_watchpy)
12. [Ewaluacja fabryki: eval_check.py](#12-ewaluacja-fabryki-eval_checkpy)
13. [Hooki i guard](#13-hooki-i-guard)
14. [Skrypt aplikacji: run.sh, run.ps1](#14-skrypt-aplikacji-runsh-runps1)
15. [Workflowy GitHub Actions](#15-workflowy-github-actions)
16. [Komendy gh i git używane w procesie](#16-komendy-gh-i-git-używane-w-procesie)
17. [Identyfikatory](#17-identyfikatory)
18. [Mapa plików](#18-mapa-plików)
19. [Zmienne środowiskowe](#19-zmienne-środowiskowe)

---

## 1. Stan projektu: `state.py`

Plik `.sdlc/state.json` przechowuje fazę, bramki, liczniki ID, checkpointy i blokery. Zawsze leży w głównym checkoucie, także gdy narzędzie działa w worktree subagenta. Zapis jest atomowy, z blokadą `.sdlc/.state.lock`, która po 60 s uznawana jest za porzuconą.

| Komenda | Kto | Co robi |
|---|---|---|
| `state.py init --name "<app>" --client "<klient>" --collaboration team\|solo [--lang pl]` | A (intake) lub C | Zakłada `.sdlc/state.json`, `.sdlc/flow.json` i `.sdlc/decisions-pending.md`, a przez `backlog_setup.py setup` także tablicę `backlog/`. `--collaboration` jest obowiązkowe; agent musi zapytać człowieka. Jeśli `flow.json` już istnieje z innym trybem, kończy się błędem. Istniejącego stanu nie nadpisuje, bo są w nim decyzje ludzi: żeby zacząć od nowa, człowiek najpierw usuwa `.sdlc/state.json`. |
| `state.py status` | C, A | Wypisuje projekt, język dokumentacji, tryb (`auto`/`supervised`), współpracę (`team`/`solo`), bieżącą fazę, status wszystkich faz i bramek, checkpointy czekające na ocenę i blokery z indeksami. |
| `state.py validate` | CI, A | Sprawdza schemat (`1` = błędy). |
| `state.py set-phase <faza>` | A | Wchodzi do fazy: po zatwierdzonej bramce do następnej, po odrzuconej do wskazanej fazy, także bieżącej (ta faza jest wtedy znowu w toku). Poza tym ponowne wejście do bieżącej fazy nic nie zmienia. Odmawia wejścia za bramkę, która nie jest `approved` ani `approved-with-changes` (np. `implementation` bez G1), i pominięcia fazy, która nie jest `done`. Cofnięcie wydanego projektu (`deployment` jest `done`) zaczyna nowe wydanie (dla projektu cofniętego przed wprowadzeniem tej reguły: następne wejście do fazy): G2 i G3 dostają status `reopened` i wymagają nowych raportów i decyzji (`pending` dopiero w fazie bramki), a poprzednie decyzje zostają w polu `earlier`. Zapisuje zdarzenie `phase.change`, gdy faza się zmienia. |
| `state.py complete-phase <faza>` | A | Oznacza osiągniętą fazę jako `done` i wchodzi do następnej (zdarzenie `phase.change`). Odmawia, gdy faza ma niezakończone zadania na tablicy głównego checkoutu (wypisuje je), dla faz, do których projekt jeszcze nie doszedł, i dla `deployment`, dopóki wszystkie bramki nie są zatwierdzone. Nie wchodzi dalej, gdy ta albo wcześniejsza bramka nie jest zatwierdzona (wypisuje ją). |
| `state.py next-id <PREFIKS> [--count N]` | A, C | Przydziela kolejne ID (`UC` → `UC-007`; `ADR` ma 4 cyfry: `ADR-0003`). `--count 5` drukuje blok pięciu ID, po jednym w linii. Prefiksy: `ASM REQ NFR UC ADR RISK CP MTS CR BUG Q FB`. |
| `state.py project [--docs-language pl] [--app-types web,api] [--mode auto\|supervised]` | C, A | Zmienia ustawienia projektu. `supervised` wyłącza hook `Stop`, który zmusza agenta do kontynuacji. Typy aplikacji: `web, mobile, desktop, api, cli, worker`. |
| `state.py gate <G1\|G2\|G3> pending --by orchestrator` | A | Oznacza pakiet bramki jako gotowy do decyzji. |
| `state.py gate <G> approved\|approved-with-changes\|rejected --by "<osoba>" [--notes "..."]` | **tylko C** | Zapisuje decyzję. Wymaga, żeby projekt doszedł do fazy bramki (G1 po `ux`, G2 po `acceptance`, G3 po `deployment`). Guard blokuje to agentom. Zwykle robi to hook z wiadomości `G1 approved` albo panel. |
| `state.py checkpoint add CP-### [--title "..."] [--covers UC-001,UC-002]` | A | Rejestruje checkpoint (status `ready-for-review`, zdarzenie `checkpoint.ready`). |
| `state.py checkpoint set CP-### --status accepted\|rejected [--notes "..."]` | C, A, H | Zapisuje ocenę checkpointu. |
| `state.py blocker add "<opis>"` / `state.py blocker clear <indeks>` | A, C | Dodaje lub usuwa bloker; indeks pokazuje `status`. |

## 2. Tryb współpracy: `flow.py`

Plik `.sdlc/flow.json` przechowuje tylko wybrane wartości, a resztę wylicza z profilu. Bez pliku obowiązuje `solo` (np. w samym repozytorium szablonu).

| Komenda | Kto | Co robi |
|---|---|---|
| `flow.py show` | C, A | Drukuje efektywny profil jako JSON: `collaboration`, `approvals` (main/release), `required_checks`, `prevent_self_review`, `ticket_in_every_title`, `teams`, `org`, `ticket_pattern`, `regulated`, `configured`. |
| `flow.py init --collaboration team\|solo [--org <org>] [--ticket-pattern '<regex>'] [--regulated]` | A (przez `state.py init`) lub C | Tworzy plik. Nie nadpisuje istniejącego. |
| `flow.py set [opcje]` | **tylko C** | Zmienia istniejący profil (guard blokuje to agentom). Opcje: `--collaboration team\|solo`, `--org <org>`, `--ticket-pattern 'ABC-\d+'`, `--regulated` / `--not-regulated` (team: 2 zatwierdzenia na `main`), `--add-check <job>` / `--remove-check <job>` (dodatkowe wymagane checki CI, np. `build`), `--team release_managers=<slug>` (także `developers=`, `prod_approvers=`), `--release-app-id <id>`. Po zmianie uruchom `github_setup.py apply`. |

Profile:

| Wartość | `team` | `solo` |
|---|---|---|
| `approvals.main` / `approvals.release` | 1 (2 przy `--regulated`) / 2 | 0 / 0 |
| `require_code_owner_review`, `require_last_push_approval`, `prevent_self_review` | tak | nie |
| `required_checks` | `factory`, `secrets` + dodatkowe | `factory`, `secrets`, `sdlc/review` + dodatkowe |
| `ticket_in_every_title` | tak | nie (tylko `feat fix refactor perf test`) |

## 3. Konfiguracja GitHuba: `github_setup.py`

Wymaga zalogowanego `gh` (`gh auth login`) z uprawnieniami admina repozytorium (dla `apply`).

| Komenda | Kto | Co robi |
|---|---|---|
| `github_setup.py plan [--repo owner/nazwa] [--evaluate]` | C, A | Drukuje każde wywołanie API, które wykonałby `apply`, bez sieci i bez zmian. W trybie team w miejscu ID zespołów wstawia `<team:slug>`. |
| `github_setup.py check [--repo owner/nazwa]` | C, A, CI | Tylko odczyt. Porównuje ustawienia scalania, rulesety (istnienie, `active`, liczba zatwierdzeń, wymagane checki) i środowiska (istnienie, recenzenci, team: prevent self-review). `1` = różnice z listą. |
| `github_setup.py apply [--repo owner/nazwa] [--evaluate]` | **tylko C (admin)** | Tworzy albo aktualizuje: ustawienia repozytorium, rulesety `protect-main`, `protect-release`, `release-creation`, `protect-tags`, środowiska `test`, `release-tagging`, `production` z politykami gałęzi i tagów oraz etykiety `type:*`. `--evaluate` zakłada rulesety w trybie raportowania (GitHub Enterprise). Idempotentne. |
| `github_setup.py codeowners` | C | Team: zapisuje `.github/CODEOWNERS` (`*` → developers; `.github/`, `infra/`, `config/clients/`, `sdlc/`, `.claude/` → release-managers). Plik commitujesz przez PR. |

## 4. Skrzynka materiałów: `context.py`

Indeks przetworzonych plików jest w `.sdlc/context-index.json` (SHA-256 każdego pliku).

| Komenda | Kto | Co robi |
|---|---|---|
| `context.py scan [--strict]` | C, A | Wypisuje, co jest `new`, `changed` i `removed`, oraz `export` (format nieczytelny dla agentów, np. `.docx` bez eksportu `.md`/`.pdf`) i `unsorted` (plik poza `client/`, `team/`, `reference/`). `--strict`: kod `1`, gdy cokolwiek czeka. |
| `context.py ack <ścieżka>... --used-in "<dokumenty lub ID>" [--note "..."]` | A | Oznacza pliki jako przetworzone i zapisuje, do czego trafiły. |
| `context.py ack --all --used-in "..."` | A | Oznacza wszystko, co czeka. |
| `context.py register` | A, C | Generuje `docs/00-discovery/sources.md` (rejestr źródeł). |

## 5. Śledzalność: `trace_check.py`

| Komenda | Kto | Co robi |
|---|---|---|
| `trace_check.py` | C, A, CI | Sprawdza reguły dla bieżącej fazy (z `state.json`). |
| `--phase <faza>` | | Sprawdza reguły dla podanej fazy zamiast bieżącej. |
| `--write` | A | Dodatkowo generuje `docs/traceability.md` (macierz dla klienta; od fazy `requirements`). |
| `--final` | A | W fazie implementacji wymaga testu dla **każdego** aktywnego UC (wyjście z fazy, bramki). |
| `--require "<tekst>"` | CI, A | Wymaga testów dla UC wymienionych w tekście (CI podaje nazwę gałęzi i tytuł PR). |

Reguły narastają z fazami:

| Od fazy | Reguła |
|---|---|
| zawsze | ID unikalne; `Covers:` w zadaniach i `FB` wskazuje istniejące ID |
| `requirements` | plik wymagań istnieje; każdy REQ/NFR ma `Acceptance:` |
| `use-cases` | każdy REQ pokryty przez UC; każdy UC pokrywa istniejący REQ |
| `architecture` | każdy ADR ma `Status:`; każde RISK ma `Mitigation:` |
| `implementation` | każdy zaimplementowany UC ma test automatyczny (UC jest zaimplementowany, gdy zadanie z `Covers:` tym UC ma status In Review albo Done, albo gdy UC wskazano przez `--require`); z `--final` i od `verification`: każdy UC |
| `acceptance` | każdy UC ma scenariusz `MTS` |

Test „odnosi się” do UC, gdy plik w katalogu testów (`test`, `tests`, `__tests__`, `e2e`, `spec`, `specs`, `acceptance`, `integration`) albo o nazwie testowej (`*.test.*`, `*.spec.*`, `*Tests.cs`, `test_*.py`, `*_test.go`, `*.feature`, `*Test.java`) zawiera `UC-012`, `UC_012` lub `UC012` (także w identyfikatorze, np. `TestUC012`) albo `uc_012`, przed którym nie stoi litera.

## 6. Dziennik zdarzeń: `events.py`

Zdarzenia trafiają do `.sdlc/events/<RRRR-MM>.jsonl`, po jednej linii JSON. Plik jest tylko dopisywany, a git scala go przez `merge=union`.

| Komenda | Kto | Co robi |
|---|---|---|
| `events.py emit --type <typ> [--role <rola>] [--task TASK-012] [--ids UC-007,REQ-002] [--note "..."] [--phase] [--by] [--session] [--agent] [--platform]` | A | Dopisuje zdarzenie. Faza i platforma uzupełniają się same. |
| `events.py tail [-n 20] [--since <ISO czas>] [--type <typ>]` | C | Pokazuje ostatnie zdarzenia. |
| `events.py harness` | C | Pokazuje, które narzędzie agentów (Claude Code, Codex, Copilot) pracuje teraz albo pracowało ostatnio, oraz oś przełączeń między nimi. Nie wymaga autopilota. |
| `events.py hook` | H | Czyta payload hooka (Claude Code, Codex, Copilot), zapisuje start i koniec sesji oraz subagenta. Duplikaty w ciągu 5 s są pomijane. Nigdy nie kończy się błędem. |

Typy: `session.start`, `session.end`, `phase.change`, `subagent.start`, `subagent.end`, `task.start`, `task.done`, `task.created`, `task.updated`, `gate.ready`, `gate.decided`, `decision.requested`, `decision.answered`, `checkpoint.ready`, `checkpoint.reviewed`, `artifact.written`, `feedback.created`, `feedback.updated`, `feedback.fixed`, `context.added`, `usage.limit`, `usage.resumed`, `harness.switch`, `handoff.written`, `note`.

Nazwy platform są ujednolicone przy zapisie i odczycie: `claude` → `claude-code`; `codex-cli` → `codex`; `github-copilot` → `copilot`. Stare wpisy wycofanego narzędzia Factory Droid (`factory`, `droid`) nadal się wyświetlają. Czytnik pomija linie, które nie są obiektem JSON (np. urwany zapis współbieżny), i je zlicza; panel pokazuje tę liczbę.

## 7. Tablica zadań: `backlog_setup.py` i CLI `backlog`

| Komenda | Kto | Co robi |
|---|---|---|
| `backlog_setup.py setup [--name "<app>"]` | A (przez `state.py init`) | Uruchamia `backlog init` (bez dopisywania instrukcji do `AGENTS.md`), zapisuje standardową konfigurację i tworzy kamienie milowe faz (`01 discovery` … `10 deployment + G3`). Wymaga Backlog.md ≥ 1.50.0. |
| `backlog_setup.py check` | CI, A | Sprawdza zgodność `backlog/config.yml` ze standardem (statusy, priorytety, typy, etykiety, DoD, `auto_commit: false`). |
| `backlog_setup.py config` | C | Drukuje standardową konfigurację. |
| `backlog_setup.py version` | C | Porównuje zainstalowane CLI z wersją przetestowaną (1.50.1). |

Najczęściej używane komendy CLI Backlog.md:

```bash
backlog task list --plain                                      # wszystkie zadania
backlog task list -s "To Do" --labels phase:ux --plain          # zadania fazy do zrobienia
backlog task list --labels source:human --plain                 # zadania dodane przez ludzi
backlog task create "UC-007 eksport CSV" -d "Covers: UC-007" --type feature --priority high \
  -l phase:implementation,role:developer,source:human -m "06 implementation" --ac "Eksport 10k wierszy < 3 s"
backlog task edit TASK-012 -s "In Progress" -a @developer --plan "kroki"
backlog task edit TASK-012 --append-notes "ustalenie" --check-ac 1 --check-dod 1 --final-summary "..." -s Done
backlog task edit TASK-012 --add-label blocked --append-notes "Blocked: czeka na klienta"
backlog instructions task-creation | task-execution | task-finalization
backlog browser                                                # tablica w przeglądarce (Backlog.md)
backlog cleanup                                                # przenosi stare zakończone zadania
```

Statusy: `To Do`, `In Progress`, `In Review` (PR otwarty), `Done`. Etykiety: `phase:<faza>`, `role:<rola>`, `source:agent|human|client`, `blocked`, `needs-decision`, `checkpoint`.

## 8. Standard gita: `git_lint.py`

| Komenda | Kto | Co robi |
|---|---|---|
| `git_lint.py commit <plik-z-opisem>` | H (`commit-msg`), CI | Sprawdza nagłówek `typ(zakres): opis`: typ z listy, maks. 72 znaki, mała litera, bez kropki, pusta linia przed treścią, linie treści ≤ 100 znaków. `feat`, `fix`, `refactor`, `perf` i `test` muszą zawierać ID. |
| `git_lint.py title "<tytuł PR>"` | CI | To samo dla tytułu PR. W trybie team ID jest wymagane w każdym tytule. |
| `git_lint.py branch [<nazwa>]` | H (`pre-push`), CI | Dozwolone nazwy: `feature/<ID>-<slug>`, `fix/<ID>-<slug>`, `hotfix/<ID>-<slug>`, `backport/<PR>-to-release/X.Y`, `release/X.Y`, `main`, `dependabot/…`. Slug ma maks. 5 słów. |
| `git_lint.py commit\|title ... --bot` | CI | Dla PR Dependabota (autor `dependabot[bot]` na gałęzi `dependabot/…`): bez limitu 72 znaków nagłówka, bez wymogu ID i bez limitu długości linii treści; typ, zakres i brak kropki nadal obowiązują, temat zaczyna się od małej litery (wyjątek: wielkie „Bump ” Dependabota, TA-298). |
| `git_lint.py release-body <plik>` | CI | PR do `release/*` musi mieć wypełnione `On main: #123` albo `On main: n/a: <powód>`. |

ID w nazwach i tytułach: ID fabryki (`UC-012`, `BUG-031`, `TASK-021`…) oraz, gdy ustawiono `ticket_pattern`, ticket firmowy (`ABC-12`). Typy commitów: `feat fix docs style refactor perf test build ci chore revert`.

## 9. Adaptery platform: `sync_adapters.py`

| Komenda | Kto | Co robi |
|---|---|---|
| `sync_adapters.py` | C (rozwój fabryki) | Generuje pliki z `.claude/`: `.agents/skills/`, `.codex/` (OpenAI Codex), `.github/agents/*.agent.md` i `.github/hooks/sdlc.json` (GitHub Copilot). Usuwa nieaktualne. |
| `sync_adapters.py --check` | CI, H (`pre-push`) | `1`, gdy pliki generowane są nieaktualne; podaje, które. |

Sprawdza też źródła: nazwa skilla = nazwa folderu, opis 1–1024 znaki, nazwa agenta = nazwa pliku, znane nazwy narzędzi.

## 10. Panel: `dashboard.py`, `dashboard.ps1`

| Komenda | Kto | Co robi |
|---|---|---|
| `dashboard.py up [--port 4317] [--no-open]` | C | Przy pierwszym uruchomieniu instaluje zależności (`sdlc/dashboard/.venv`, `npm ci`), buduje UI, gdy zmienił się kod, startuje serwer na `127.0.0.1` i otwiera przeglądarkę z jednorazowym tokenem. Ctrl+C kończy. |
| `dashboard.py dev [--port 4317]` | C (rozwój panelu) | Vite z przeładowaniem na żywo plus serwer API. |
| `dashboard.py doctor` | C | Sprawdza Python ≥ 3.12, Node ≥ 22, npm, git, Backlog.md ≥ 1.50, `uv` (opcjonalnie), repozytorium, `core.hooksPath`, stan projektu, tablicę, tryb współpracy i `gh`. `1` = brak czegoś wymaganego. |
| `.\dashboard.ps1 [up\|dev\|doctor\|help] [-Port 4317] [-NoOpen]` | C (Windows) | To samo z PowerShella. |

## 11. Aktualność platform: `platform_watch.py`

| Komenda | Kto | Co robi |
|---|---|---|
| `platform_watch.py status [--max-age-days 90] [--strict]` | C | Pokazuje, kiedy ostatnio sprawdzono Claude Code, GitHub Copilot i OpenAI Codex względem ich dokumentacji. `--strict`: `1`, gdy coś jest przeterminowane. |
| `platform_watch.py touch claude-code\|github-copilot\|openai-codex [--note "..."]` | A (skill `sdlc-platform-update`) | Zapisuje datę przeglądu w `sdlc/platform-watch.json`. |

## 12. Ewaluacja fabryki: `eval_check.py`

`eval_check.py <katalog-projektu> [--until discovery|requirements|use-cases|architecture|ux]` (C). Ocenia przebieg projektu referencyjnego (`sdlc/eval/README.md`): czy faza została osiągnięta, czy dokumenty każdej fazy istnieją, czy `trace_check` przechodzi, a dla `ux` — czy jest raport G1 i czy każdy UC z interfejsem ma ekran `data-uc`. `1` = któraś kontrola nie przeszła.

## 13. Hooki i guard

### Pliki konfiguracji

| Platforma | Plik | Źródło |
|---|---|---|
| Claude Code | `.claude/settings.json` | edytowany ręcznie (przez człowieka) |
| OpenAI Codex | `.codex/hooks.json` | generowany przez `sync_adapters.py` |
| GitHub Copilot (CLI, agent chmurowy) | `.github/hooks/sdlc.json` | generowany przez `sync_adapters.py` |
| git (każde narzędzie) | `sdlc/hooks/commit-msg`, `sdlc/hooks/pre-push` | `git config core.hooksPath sdlc/hooks` |

Wszystkie hooki platform wołają `sdlc/tools/hook.sh <rodzaj>` (Git Bash, Linux, macOS) albo `sdlc/tools/hook.ps1 <rodzaj>` (Copilot w PowerShellu). Oba uruchamiają każdy interpreter z opcją `-P` (Python 3.11+), więc moduł podłożony w bieżącym folderze, np. `subprocess.py`, nie zastąpi biblioteki standardowej. Rodzaje hooków:

| Rodzaj | Zdarzenie | Skrypt | Gdy brak Pythona albo błąd |
|---|---|---|---|
| `guard` | przed narzędziem (powłoka, edycja i tworzenie pliku) | `guard_command.py` | **blokuje** (exit 2) |
| `prompt` | wiadomość człowieka | `human_input.py` | przepuszcza |
| `stop` | koniec tury agenta | `stop_check.py` | przepuszcza |
| `events` | start i koniec sesji oraz subagenta | `events.py hook` | przepuszcza |

Komendy hooków w `.claude/settings.json` i we frontmatterze ról w `.claude/agents/` to jedna linia, która działa w `sh` i w PowerShellu (`claude_hook_command` w `sync_adapters.py`). `sh` (Claude Code w Git Bashu, na Linuksie i macOS) uruchamia `hook.sh`, a resztę linii czyta jako komentarz; PowerShell pomija część dla `sh` jako komentarz blokowy `<# … #>` i uruchamia `hook.ps1`. PowerShella używają GitHub Copilot CLI na Windows, który oprócz `.github/hooks/sdlc.json` uruchamia też hooki z `.claude/settings.json` (w swoim logu „repo settings”; na Linuksie i macOS w `bash`), oraz Claude Code na Windows bez Git Basha. `sync_adapters.py --check` zgłasza hook w `.claude/settings.json` w innej postaci.

Obie części komendy ustawiają `SDLC_HOOK_SOURCE=claude`, a hooki wygenerowane do `.github/hooks/sdlc.json` i `.codex/hooks.json` ustawiają własną wartość (`github`, `codex`), więc odziedziczona wartość `claude`, np. wyeksportowana w powłoce, żadnej z tych kopii nie wycisza. Każdy hook działa we własnym procesie (Claude Code: sprawdzone; Copilot: dokumentacja nie mówi tego wprost, ale daje każdemu hookowi własne `env`, `cwd` i limit czasu), więc `$env:SDLC_HOOK_SOURCE` z części dla PowerShella nie przechodzi na następny hook. Copilot wysyła pole `timestamp` w ładunku każdego zdarzenia, którego używają hooki fabryki, a Claude Code nie wysyła go nigdy i zawsze wysyła `transcript_path`. Hook z `.claude/settings.json`, który dostaje `timestamp` bez `transcript_path`, uruchomił więc Copilot: `events.py`, `human_input.py`, `stop_check.py` i `model_route.py` niczego wtedy nie zapisują ani nie wypisują (`events.duplicate_hook`), bo to samo zdarzenie obsługuje hook z `.github/hooks/sdlc.json` (`SDLC_PLATFORM=copilot`). Pod Copilotem jest więc jedno zgłoszenie obecności i jeden start sesji w dzienniku, jeden zapis decyzji wpisanej przez człowieka, jedno sprawdzenie Stop i żadnego sprawdzania intencji przez Claude CLI. Wyjątkiem jest `SubagentStop`, w którym Copilot wysyła też `transcript_path`: ta kopia działa, a `events.py` zapisuje zdarzenie najwyżej raz. Guard nigdy nie jest wyciszany: pod Copilotem decyduje w obu źródłach, tak samo; powód odmowy na stdout wypisuje kopia z `.github/hooks/sdlc.json`, a kopia z `.claude/settings.json` tylko wtedy, gdy `SDLC_PLATFORM=copilot` ustawiono dla całego procesu.

Guard zawodzi w stronę blokady. W `sh` komenda kończy się kodem 0 tylko wtedy, gdy `hook.sh` przepuścił wywołanie, a w każdym innym przypadku kodem 2, także gdy brakuje `hook.sh` albo katalogu repozytorium (`sh` zwraca wtedy 127, który Claude Code uznałby za błąd nieblokujący). W PowerShellu komenda przekazuje kod `hook.ps1`, a gdy `hook.ps1` się nie uruchomił, kończy się kodem 1: Copilot odmawia wtedy wywołania, a Claude Code bez Git Basha uznaje każdy kod hooka `PreToolUse` inny niż 0 i 2 za błąd, który blokuje wywołanie. Pozostałe hooki nigdy nie blokują.

Router modeli (`route`) działa tylko w `sh`: `hook.ps1` nie zna tego rodzaju i kończy się kodem 0, więc w Claude Code na Windows bez Git Basha delegacje nie przechodzą na model zastępczy.

`hook.ps1` działa tylko przy polityce wykonywania, która pozwala uruchamiać lokalne skrypty. Claude Code startuje PowerShella z `-NoProfile -NonInteractive -ExecutionPolicy Bypass` (sprawdzone w Claude Code 2.1.335 na Windows), więc polityka nie ma tam znaczenia. Copilot CLI startuje PowerShella z flagami z ustawienia `powershellFlags` (domyślnie `-NoProfile -NoLogo`, bez `-ExecutionPolicy`): przy polityce `Restricted`, `AllSigned` albo `Undefined` każdy hook przez `hook.ps1` kończy się kodem 1, a Copilot odmawia każdego wywołania narzędzia. Naprawa: `powershell -NoProfile -Command "Set-ExecutionPolicy -Scope CurrentUser -ExecutionPolicy RemoteSigned -Force"` albo `-ExecutionPolicy Bypass` w `powershellFlags`.

Komenda hooka nie chroni się przed profilem PowerShella: profil może podmienić każde polecenie z tej linii, także nazwę z modułem, jak `Microsoft.PowerShell.Management\Join-Path`, bo może załadować własny moduł o tej samej nazwie (sprawdzone w PowerShellu 7.6 i 5.1). Obie platformy startują PowerShella bez profilu: Claude Code z `-NoProfile` (sprawdzone), Copilot CLI z domyślnym `-NoProfile` w `powershellFlags` (według dokumentacji Copilota dla jego PowerShella; dla hooków nie sprawdzone). Nie usuwaj `-NoProfile` z `powershellFlags`.

Odmowa guarda to kod wyjścia 2 i powód na stderr (`Blocked by factory guard: …`): tak czytają ją Claude Code i Codex. GitHub Copilot pokazuje agentowi tylko decyzję, którą hook `preToolUse` wypisze na stdout, więc gdy `SDLC_PLATFORM=copilot` (ustawia to `.github/hooks/sdlc.json`), `guard_command.py`, a przy braku Pythona 3.11+ albo błędzie guarda także `hook.sh` i `hook.ps1`, wypisują ten sam powód również tam, jako jeden obiekt JSON `{"permissionDecision": "deny", "permissionDecisionReason": "…"}`; kod 2 i stderr zostają bez zmian. Dozwolone wywołanie nie wypisuje nic.

### Co blokuje guard

| Kategoria | Przykłady |
|---|---|
| Gałęzie chronione | `git push` do `main`, `master`, `develop`, `release/*` (także `HEAD:refs/heads/main`, `git -C . push origin main`, wewnątrz `bash -c`, `$(...)`, `` `...` ``) |
| Force-push | `--force`/`-f` zawsze; `--force-with-lease` tylko na własną gałąź `feature/`, `fix/`, `hotfix/`, `backport/` |
| Omijanie kontroli | `--no-verify`, `git commit -n`, `git -c core.hooksPath=…`, `SDLC_ALLOW_MAIN_PUSH` i `SDLC_SPEC_GATE` (wielkość liter dowolna), `gh pr merge --admin` |
| Konfiguracja pusha | Konfiguracja, która zmienia, dokąd i co wysyła `git push`, podana poza plikiem konfiguracji repozytorium: `git -c <klucz>=… push` i `git --config-env <klucz>=ZMIENNA push` dla kluczy `push.*` (poza `push.autoSetupRemote`), `remote.*`, `branch.*`, `url.*`, `include.path`, `includeIf.*.path`; `git config <klucz> <wartość>` (także `--add`, `--replace-all`) dla `push.*`, `remote.pushDefault`, `remote.*.push`/`pushurl`/`mirror`, `branch.*.pushRemote`/`remote`/`merge`, `url.*.pushInsteadOf`, `include.path`, `includeIf.*.path`; zmienne środowiska `GIT_CONFIG`, `GIT_CONFIG_GLOBAL`, `GIT_CONFIG_SYSTEM` (poza wartością `/dev/null`), `GIT_CONFIG_KEY_<n>` z takim kluczem albo z `core.hooksPath`, `GIT_CONFIG_PARAMETERS`, ustawiane w dowolnej formie (`X=… git push`, `export`, `env`, `$env:X = …`, `Set-Item env:X`, `Copy-Item env:A env:X`, `[Environment]::SetEnvironmentVariable`), także z wartością tworzoną dopiero w czasie działania. Odczyt i usuwanie (`git config --get`, `--list`, `--unset`), `git config user.email …`, `git config core.hooksPath sdlc/hooks` i `git push -u origin feature/…` są dozwolone |
| Usuwanie | `git push --delete` / `:gałąź`, `git push --all/--mirror/--prune/--tags`, `rm -rf` (także `Remove-Item -Recurse`) na `/`, `~`, `.`, `..`, `*`, `C:\`, `.git` |
| Wydania | tworzenie, przesuwanie i usuwanie tagów `v*`, push tagu `v*`, `gh release create/edit/delete`, `gh workflow run` dla workflow, którego nazwa, plik albo parametr (`-f`, `-F`) zawiera `deploy`, `release`, `publish`, `rollback` albo `prod`/`production` (wielkość liter dowolna), albo wskazanego numerem; gałąź podana w `--ref` się nie liczy |
| Decyzje ludzi | `gh pr review --approve`, `state.py gate … approved/approved-with-changes/rejected` (opcje w dowolnej kolejności, także przez `python -m state`), `flow.py set`, `flow.py init --force`, `github_setup.py apply`, `gh repo delete/edit/rename/archive`, `gh secret/variable/ruleset set…`, `gh api` czytane jako żądanie, które wysyła (metoda i pola w każdej formie: `-XDELETE`, `--method=DELETE`, `-fk=v`; ścieżka także jako `https://…`): zapis do rulesetów, środowisk, ochrony gałęzi, współpracowników, zespołów, członków organizacji, zaproszeń, hooków, kluczy, sekretów, zmiennych, uprawnień Actions, refów i plików (`…/contents/`), zmiana i usunięcie repozytorium albo organizacji, przeniesienie repozytorium, scalenie PR, wydanie, recenzja z `event=APPROVE` (pole albo `?query`) albo z `--input`, wdrożenie (`…/deployments`) i jego zatwierdzenie, zdarzenie `repos/…/dispatches`, uruchomienie workflow, którego agent nie uruchomi przez `gh workflow run` albo który jest podany numerem, oraz GraphQL z pliku i mutacje o takim samym skutku (odczyty, komentarze, statusy i nowe PR-y są dozwolone); uruchomienie `human_input.py` albo `hook.sh prompt` przez agenta (decyzje z wiadomości człowieka zapisuje tylko hook; czytanie, edycja i testy są dozwolone); kod za `bash.exe`, `sh.exe`, `zsh.exe` i `dash.exe` guard czyta tak samo jak za `bash`; komendę za `run_capture.py … --` guard sprawdza tak, jakby stała sama |
| Infrastruktura i dane | `terraform`/`tofu apply|destroy`, `pulumi up|destroy`, `kubectl delete|drain`, kasowanie zasobów w az/aws/gcloud, `DROP DATABASE/SCHEMA`; podkomendy `terraform`, `tofu`, `pulumi` i `kubectl` są znajdowane także za opcjami i w formach Windows (`terraform -chdir=infra apply`, `pulumi -C infra up`, `kubectl -n app delete pod x`, `terraform.exe apply`) |
| Publikacja | `npm/pnpm/yarn publish`, `dotnet nuget push`, `twine upload`, `cargo publish`; `publish` jest znajdowane także za opcjami i w formach Windows (`npm --prefix web publish`, `pnpm -r publish`, `yarn --cwd pkg publish`, `yarn npm publish`, `cargo +nightly publish`, `npm.cmd publish`); słowo po opcji, której guard nie zna, liczy się jako możliwa podkomenda |
| Sieć | `python -m http.server … --bind 0.0.0.0` (udostępnianie prototypu w sieci robi człowiek) |
| Token i surowe HTTP | Wypisanie tokenu GitHuba: `gh auth token`, `gh auth git-credential`, `gh auth status --show-token`/`-t` (także z flagą przed akcją: `gh auth -h github.com token`), `git credential fill`, `git credential-<helper> get`, `git-credential-<helper> get`. Zapis do API GitHuba z pominięciem `gh`: `curl`, `wget`, `Invoke-RestMethod`, `Invoke-WebRequest` (także `iwr`, `irm`, `curl.exe`) na `api.github.com` albo `uploads.github.com` z metodą inną niż GET/HEAD/OPTIONS (`-X POST`, `-sXPATCH`, `--request=DELETE`, `-Method Post`) albo z treścią (`-d`, `--data*`, `--json`, `-F`, `-T`, `--post-data`, `--post-file`, `-Body`, `-InFile`, `-Form`). Odczyt (`curl -s https://api.github.com/repos/o/r/pulls/3`), `gh auth status` i zapis na inne hosty są dozwolone; do zapisu w GitHubie służą komendy `gh`, które guard sprawdza |
| Scalanie | `gh pr merge --merge` i `--rebase` (dozwolone tylko `--squash`) |
| gh: flagi i aliasy | Komenda `gh` jest znajdowana tak, jak znajduje ją gh: flagi mogą stać przed grupą i przed akcją (`gh pr -R o/r merge 3 --admin`, `gh -R o/r pr review 3 --approve`, `gh pr --repo "" merge 3 --admin`, `gh -X PUT api …`, w PowerShellu `& gh …`), liczą się aliasy (`gh rs`, `gh secret remove`, `gh variable remove`, `gh release new`) |
| PowerShell: komenda nie na początku instrukcji | Komenda jest czytana także wtedy, gdy w instrukcji PowerShella stoi za innymi słowami bez nawiasu: za operatorem przypisania (`$r = gh pr merge 3 --admin`, `$r=gh …`, `$r += …`, `[string]$r = …`, `$script:r = …`, `$a, $b = …`, `$a = $b = …`, `$o.Out = …`, `@{ Out = … }`; także w bloku `{ }`, po `;`, w nawiasach `for` i `while` oraz w kodzie dla `pwsh -Command`), za `in` w `foreach` (`foreach ($l in gh pr merge 3 --admin) { … }`) oraz za `return`, `throw` i `exit`. Linia zakończona odwrotnym apostrofem jest czytana razem z następną (`` gh pr ` `` i w kolejnej linii `merge 3 --admin`). Odwrotny apostrof przed innym znakiem jest w PowerShellu znakiem ucieczki, więc komenda jest czytana także bez odwrotnych apostrofów (`` g`h pr merge 3 `--admin `` to `gh pr merge 3 --admin`). Przekierowania są czytane tak, jak czyta je bash, i tak, jak czyta je PowerShell: tam `*` przed operatorem oznacza wszystkie strumienie (`gh pr *>&1 merge 3 --admin` to `gh pr merge 3 --admin`), a operator kończący słowo za innym tekstem, także za liczbą inną niż 1–6 (`12>`) i za czymkolwiek przed `<`, jest zwykłym tekstem (`$r = gh pr merge 3 -b x> --admin` przekazuje flagę). Obowiązują wtedy wszystkie reguły z tej tabeli, także reguła o zmiennych `GIT_CONFIG*` (`$null = Set-Item env:GIT_CONFIG_GLOBAL …`). Komenda za takim słowem kończy się tam, gdzie blok, w którym stoi: `if ($c) { $r = git push -u origin feature/x }` jest oceniane jak sama komenda. Guard nie analizuje lewej strony przypisania: każde `=`, `+=`, `-=`, `*=`, `/=`, `%=` i `??=` jako osobne słowo poza cudzysłowami liczy się jako możliwy początek komendy, więc `echo a = gh pr merge 3 --admin` też jest blokowane, a więcej niż 32 takie operatory (albo odczyty za nimi) w jednej komendzie blokują ją bez sprawdzania. Napis w cudzysłowie albo apostrofach za operatorem nie jest komendą (`$r = 'gh'`), a `in` z pętli basha (`for f in a b`, `case $x in …`) nie jest czytane. Blokowane, choć nieszkodliwe: odwrotny apostrof zamykający podstawienie basha tuż przed końcem linii łączy ją z następną (spacja przed końcem linii albo `$( )` tego nie robi), a komenda z przypisaniem w jednoliniowym bloku, za którym stoi `else` albo `catch`, dostaje tę samą odmowę co sama komenda w takim bloku. Otwarte pozostają: klucz tablicy skrótów sklejony z operatorem (`@{a=gh …}`, `@{'a'=gh …}`), operator sklejony z celem, który nie zaczyna się od zmiennej (`[T]::P=gh …`, `($a,$b)=gh …`, `[ValidateSet('a=b')]$r=gh …`; ze spacjami wokół operatora są czytane), koniec linii przed `in` w `foreach`, instrukcja zaraz za klamrą zamykającą blok w tej samej linii (`if ($c) { … } gh pr merge 3 --admin`), program podany w zmiennej (`& $g pr merge …`) albo jako tekst dla cmdletu (`Start-Process gh -ArgumentList …`) i komentarz blokowy przed komendą (`<# … #> gh …`) |
| Pliki tylko dla narzędzi | `.sdlc/state.json`, `.sdlc/flow.json`, `.sdlc/context-index.json`, `.sdlc/answers.json`, `.sdlc/usage/`, `.sdlc/events/`, `docs/traceability.md`, `docs/00-discovery/sources.md`, `.factory/`, `.github/agents/`, `.github/hooks/`, `.agents/skills/`, `.codex/`, `.claude/settings.json`, sam guard (`sdlc/tools/guard_command.py`, `hook.py`, `hook.sh`, `hook.ps1`; zmienia go człowiek), `sdlc/tools/sync_adapters.py` i `sdlc/harnesses.json` (zmienia je człowiek), `backlog/tasks/`, `backlog/completed/`, `.env*` (poza `.env.example`) |
| Zapisy z powłoki do plików tylko dla narzędzi | Pliki i foldery z wiersza wyżej (poza `.env*`) są chronione także przed komendami powłoki: przekierowaniem (`>`, `>>`), `cp`/`mv`/`tee`/`Copy-Item`/`Set-Content`/`Out-File` i podobnymi (także kopią do folderu, w którym plik otrzyma taką nazwę), pobraniem i nadpisaniem (`curl -o`, `wget -O`, `truncate`, `dd of=`), edycją w miejscu (`sed -i`, `perl -i`; także plików guarda i konfiguracji harnessów) oraz kodem Pythona z wywołaniem zapisu, który wymienia taką ścieżkę (`python -c`, heredoc dla Pythona, tekst w potoku do interpretera). Wielkość liter ścieżki nie ma znaczenia; ścieżka jest czytana względem bieżącego folderu i checkoutu, w którym leży (także innego worktree). Ścieżka tworzona dopiero w czasie działania (`"$D/settings.json"`) jest blokowana po samej nazwie pliku guarda albo stanu (`guard_command.py`, `hook.py`, `hook.sh`, `hook.ps1`, `sync_adapters.py`, `harnesses.json`, `settings.json`, `state.json`, `flow.json`). Kod Pythona, który zapisuje inny plik, a taką ścieżkę tylko wymienia albo czyta, też jest blokowany; taki plik zmienia się wtedy narzędziem Edit albo Write. Powód odmowy mówi wtedy, że guard dopasował tekst i nie wie, który plik kod zapisuje, i nie odsyła do wpisu Q. Odczyt (`cat`, `sed -n`, `python -c` bez zapisu) i uruchamianie narzędzi (`python sdlc/tools/sync_adapters.py`) są dozwolone; usuwanie (`rm`) oraz `git checkout`, `git restore` i `git apply` nie są objęte tą regułą |
| Podłożone programy | pliki o nazwie interpretera albo narzędzia z rozszerzeniem wykonywalnym Windows (`python.cmd`, `python3.bat`, `py.exe`, `droid.cmd`, `claude.cmd`…; rozszerzenia z domyślnego `PATHEXT`, `.js` tylko dla nazw interpretera Pythona) zapisywane narzędziem plików, przekierowaniem (`>`), `cp`/`Copy-Item`/`Set-Content`/`New-Item`/`Rename-Item` itp.; `cmd.exe` szuka programu najpierw w bieżącym folderze |
| Konfiguracja harnessów i guard | zapis, przeniesienie, usunięcie i wyczyszczenie plików, z których harness czyta hooki, ich wyłącznik (`disableAllHooks`, `hooksDisabled`) albo uprawnienia: w projekcie `.claude/settings.json`, `.claude/settings.local.json`, `.github/hooks/*.json`, `.github/copilot/settings.json`, `.github/copilot/settings.local.json`, `.factory/settings*.json`, `.factory/hooks.json`, `.codex/config.toml`, `.codex/hooks.json`; w katalogu domowym te same pliki w `.claude/`, `.factory/`, `.codex/` oraz `~/.copilot/settings.json`, `~/.copilot/hooks/*.json`, `~/.copilot/permissions-config.json`; profil PowerShella (`$PROFILE` w każdej pisowni, `Documents/PowerShell/*profile.ps1`, `Documents/WindowsPowerShell/*profile.ps1`, `~/.config/powershell/*profile.ps1`); `sdlc/tools/hook.*` i `guard_command.py`. Dotyczy narzędzi plików, przekierowań, `tee`/`Tee-Object`, `Set-Content`/`Add-Content`/`Out-File`, `Export-Clixml`/`Export-Csv`/`Start-Transcript`, kopiowania i przenoszenia (`cp`, `mv`, `ln`, `install`, `rsync`, `copy`, `xcopy`, `robocopy`, `Copy-Item`, `Move-Item`, `Rename-Item`, `git mv`; także do folderu, z `-t` albo `-rt <folder>`, z `-T`, z klastrem krótkich opcji dowolnej długości (`cp -afrTv`, `cp -afrlv`; z `-T` kopia liczy się na dwa sposoby, jako sam cel i pod nazwą źródła w celu, bo dla `cp` PowerShella `-PassT`, `-PasT` i `-PspaTH` to `-PassThru` i `-PSPath`: `cp evil/.claude . -Recurse -PassT`; `-s` polecenia `ln` liczy się jak dotąd tylko w klastrze do czterech liter, więc `ln -bfvsn .claude/settings.json hl` pozostaje odmową; klaster zakończony na `t` (`cp -rt <folder>`) tylko dodaje pierwszy argument jako cel, więc kopia jednego argumentu nadal trafia do bieżącego folderu, także gdy tak wygląda `-Passt` albo `-Cont` PowerShella: `cp evil/.claude -Recurse -Passt`, `cp evil/.claude -Cont -Recurse`), ze skróconą długą opcją GNU (`--target-dir=`, `--no-target`, `--li`) i z parametrem po celu, np. `-ErrorAction Stop`), twardego dowiązania do takiego pliku (`ln` bez `-s`, `cp -l`), usuwania i czyszczenia (`rm`, `rmdir`, `del`, `Remove-Item`, `git rm`, `truncate`, `Clear-Content`), pobierania (`curl -o`, `wget -O`, `Invoke-WebRequest -OutFile`, `dd of=`) oraz `copilot config <klucz> <wartość>`, `-- <wartość>` i `--rm` (także przez `gh copilot`, `npx @github/copilot@latest`, `copilot.ps1`). Lista PowerShella liczy się jako jej elementy (`Remove-Item a.txt,.claude\settings.json`, `@(a,b)`), także gdy jeden z elementów wygląda jak URL. Dla `rsync` każde słowo i każda wartość opcji liczy się jako zapisywana ścieżka: `-t` oznacza u niego zachowanie czasów, a nie folder docelowy, opcje `--log-file`, `--write-batch` i `--backup-dir` wskazują pliki, które zapisuje, a `--remove-source-files` usuwa źródła. Lista basha w klamrach liczy się jako słowa, które robi z niej bash: komenda jest sprawdzana tak, jak ją zapisano, i drugi raz z każdą listą rozpisaną (`rm {x,.claude/settings.json}`, `cp {evil.json,.claude/settings.local.json}`, `{rm,-rf,.claude}`, `rm .cl{aude,x}/settings.json`, `terraform {apply,-auto-approve}`), także listy zagnieżdżone i sekwencje (`{1..3}`, `{a..c}`), tak jak rozwija je bash 5.3 i tak jak bash do 5.2 (różnią się przy `..`: z `q{/../{a,b}}` starszy robi `q/../a q/../b`); tekst w cudzysłowach, znak po ukośniku odwrotnym i `${nazwa}` nie są rozpisywane, a lista bez zamykającej klamry liczy się do końca słowa. Komenda jest też czytana tak, jak bash czyta ukośnik odwrotny przed cudzysłowem: poza cudzysłowami `\'` i `\"` są zwykłymi znakami i nie otwierają cudzysłowu (w `echo \' ; rm -rf .claude ; echo \'` bash wykonuje środkową komendę), a w `$'...'` znak `\'` go nie zamyka (`$$` to PID powłoki, więc apostrof po nim otwiera zwykły cudzysłów, a `$` tuż przed `\'` jest zwykłym znakiem); odczyt „jak zapisano” zostaje, bo PowerShell otwiera tam cudzysłów. Trzeci odczyt to cała składnia basha (TASK-357): ukośnik odwrotny przed końcem wiersza łączy wiersze, a przed innym znakiem czyni go zwykłym tekstem (`git pu\sh` to `git push`), `#` na początku słowa zaczyna komentarz do końca wiersza, `$'\x2e'` to znak, który oznacza, a w `"..."` tekst `$(...)`, grawisów i `${...}` ma własne cudzysłowy (`echo "$(echo "'")" ; <komenda>`). Granice komend guard czyta też tak jak powłoka: przekierowanie doklejone do słowa albo stojące przed komendą nie jest jej argumentem ani nazwą (`rm .claude/settings.json>/dev/null`, `2>/dev/null git push --force origin main`, także przekierowanie do pliku `-` i nazwany deskryptor: `>- git push`, `{fd}>/dev/null git push`); grupa w środku komendy (`$(...)`, grawisy, `(...)`, `{...}`, także doklejona do słowa: `$x=(...)`, `{...}.Invoke()`) jest osobną listą komend i jednym słowem komendy, w której stoi, więc słowa po niej pozostają jej argumentami (`rm $(echo x) .claude/settings.json`), a `{` i `}` liczą się też jako zwykłe słowa, bo tak czyta je bash w środku komendy; komenda jest czytana także za opcjami wrappera, których wartością może być następne słowo (`sudo -u root`, `env -u X`, `nice -n 5`, `xargs -0`; ponad 32 odczyty jednej komendy to odmowa), i za słowami kluczowymi powłoki (`if x; then`, `while x; do`, `!`, `case x in a)`) oraz za przypisaniem, które bash wykonuje przed komendą (`x+=1`, `x[0]=1`). Czwarty odczyt, dla komendy z `esac`, czyta instrukcję `case` tak jak bash w wersji 4 i nowszej: `)` wzorca kończy wzorzec, a nie `$(...)`, a `(` przed wzorcem nie otwiera grupy (`case x in (x) <komenda>`, `echo "$(case x in x) echo "'";; esac)" ; <komenda>`). Wzorce całych komend czytają też słowa bez cudzysłowów (`terraform 'apply'`). Heredoc jest kodem dla powłoki, gdy powłoka jest którąkolwiek komendą wiersza, który go otwiera, także zapisaną listą (`{bash,} <<EOF`, `cat x | bash <<EOF`, `cat <<EOF | bash`). `git -C <folder> mv` i `git -C <folder> rm` czytają ścieżki z tego folderu, magia pathspec (`:(top)`, `:/`) jest pomijana, a `git rm` z wildcardem w pierwszym członie ścieżki jest odrzucany, bo `*` gita obejmuje też `/`. Odrzucane jest też usunięcie, przeniesienie albo nadpisanie kopią folderu `.claude`, `.github`, `.github/hooks`, `.github/copilot`, `.copilot`, `.copilot/hooks`, `.factory`, `.factory/hooks`, `.codex`, folderu profilu PowerShella, `sdlc` i `sdlc/tools`. Odrzucane jest również kopiowanie, przenoszenie albo dowiązanie, którego celem jest folder harnessu, którego jeszcze nie ma na dysku (`cp -r evil .github/copilot`, `mv`, `Copy-Item -Recurse`, `Move-Item`, `Rename-Item`, `ln -s`, `mklink`, `New-Item`; np. `.github/copilot`, `~/.copilot`, folder profilu PowerShella): źródło stałoby się tym folderem razem z ustawieniami i hookami; kopia do folderu, który istnieje, trafia do jego wnętrza i jest dozwolona. Ścieżka liczy się tak, jak otworzy ją Windows albo powłoka: bez `.` i `..`, bez kropek i spacji na końcu członu, bez `:strumienia`, w dowolnej wielkości liter, z `~`, `$HOME`, `%USERPROFILE%`, w cudzysłowach basha `$'..'` i `$".."`, z ukośnikiem odwrotnym basha w nazwie (`.cl\aude`); wildcard, lista w klamrach (`settings.local.{json,bak}`) albo nazwa 8.3 w ostatnim członie oznacza cały jego folder; nazwy 8.3, dowiązania symboliczne i junctions są rozwiązywane względem katalogu roboczego sesji, a gdy dane hooka go nie podają, względem katalogu roboczego procesu hooka (dowiązań twardych guard nie rozpoznaje). Guard odmawia też, gdy nie zdąży sprawdzić komendy, bo harness przepuszcza wywołanie, kiedy hook przekroczy limit czasu (15 s): kopiowanie albo przenoszenie bez nazwanego celu, w którym liczba możliwych celów razy liczba słów przekracza 2500 (ponad 50 słów; nazwij cel: `cp -t <folder>`, `-Destination <folder>`), listy w klamrach, które w jednej komendzie dodają ponad 1024 słowa albo stoją w słowie dłuższym niż 1024 znaki (`echo {1..5000}`; użyj `seq` albo pętli `for ((...))`), oraz każde sprawdzanie trwające ponad 5 s (wolna ścieżka sieciowa, bardzo długa komenda); po 6 s proces guarda jest kończony także w trakcie jednego długiego dopasowania wyrażenia regularnego, a launcher odmawia z komunikatem `the guard failed (exit 1)`. Kopię roboczą poniżej `.sdlc/runs/` może edytować tylko narzędzie plików (z niej powstaje łatka dla człowieka); zapis powłoką jest tam odrzucany. Odrzucane mimo braku szkody: wildcard albo klamry w folderze harnessu, także w `sdlc/tools` (`rm sdlc/tools/*.pyc`; podaj nazwy plików albo folder `__pycache__`), każdy `xcopy` i `robocopy` do folderu harnessu (użyj `Copy-Item`), kilka plików do folderu harnessu nazwanego bez końcowego `/` (`cp a b .claude`), `git rm '*.log'` (podaj folder), twarde dowiązanie jako kopia zapasowa (`cp -l`), `New-Item -ItemType Directory` dla folderu o nazwie folderu harnessu, którego jeszcze nie ma, także w kopii roboczej (użyj `mkdir`), kopia do istniejącego folderu harnessu zapisanego zmienną PowerShella (`$env:USERPROFILE\.copilot`), `rsync`, którego źródłem jest plik albo folder harnessu (`rsync -a .claude/ backup/`; użyj `cp -r`), kopia folderu harnessu w inne miejsce z `-T` (`cp -rT .claude backup/`: odmowa jak dla `cp -r .claude backup/`; użyj `cp -r .claude/. backup/`), lista w klamrach z plikiem harnessu, której bash nie rozwinie (bez zamykającej klamry; blok skryptu PowerShella `{x,.claude\settings.json}`), heredoc z tekstem dla innej komendy w wierszu, w którym stoi też powłoka (`bash build.sh && cat <<EOF > plik`: jego treść jest czytana jak komendy). Znane granice (guard czyta tekst komendy): `cd` i zapis w jednej komendzie, interpretery (poza kodem Pythona z wiersza `Zapisy z powłoki do plików tylko dla narzędzi`) i wywołania .NET, archiwa (`tar`, `unzip`, `Expand-Archive`), `git checkout`/`git restore`/`git apply`/`git rm -r .`, `Start-Process`, `New-Item -Path folder -Name plik`, opcja z doklejoną wartością (`-oPLIK`, `cp -t<folder>`, `cp -rTS.bak`), wildcard w członie folderu (`.cl*/x`), tekst podany powłoce inaczej niż heredokiem, potokiem albo `-c` (`bash <<< '...'`, `. /dev/stdin <<EOF`, `env -S '...'`), znacznik heredoca w cudzysłowie, w komentarzu albo z myślnikiem lub ukośnikiem odwrotnym, cudzysłów, grawis i komentarz blokowy czytane tak, jak czyta je PowerShell (`"\"`, grawis w słowie komendy, `<# ... #>`), plik dziennika `robocopy /LOG:`, wrapper spoza listy (`stdbuf`, `doas`, `find -exec`), ścieżka wyliczana dopiero w czasie wykonania (zmienna, gdy nazwa pliku nie jest wymieniona w tamtym wierszu, `Join-Path`, nawiasy albo `$(...)`, potok do `xargs rm` albo `Remove-Item`, `find -delete`), znak ucieczki PowerShella (grawis) w nazwie, zmiana uprawnień albo atrybutów pliku (`chmod`, `icacls`, `attrib`), `curl -O` i `wget` bez `-O` w folderze harnessu, plik wyjściowy pobierania zapisany jak URL (`curl -o x://../.claude/settings.json`, gdy istnieje folder `x:`), zawartość przygotowanego folderu skopiowana na katalog projektu (`cp -r evil/. .`), dowiązanie utworzone i użyte do zapisu w tej samej komendzie, dowiązanie leżące już w folderze docelowym pod nazwą kopiowanego pliku, twarde dowiązanie utworzone inaczej niż `ln` i `cp -l`, folder harnessu utworzony programem spoza tej listy (`git clone <url> .github/copilot`, `git worktree add`, `junction.exe`), folder Dokumenty przekierowany poza `Documents` (przekierowanie folderów, OneDrive z nazwą zlokalizowaną) dla profilu PowerShella |

Dozwolone są m.in. push własnych gałęzi roboczych, tagi `cp/CP-###`, `gh pr create`, `gh pr merge --squash --auto`, `gh api …/statuses/<sha>` (status `sdlc/review`) i `state.py gate … pending`.

Decyzje guarda są też zapisane jako dane: pliki `sdlc/tools/tests/guard_cases/*.json` zawierają komendy z oczekiwaną odpowiedzią (dozwolona albo zablokowana, z powodem), a `test_guard_cases.py` pyta o każdą z nich guard. Nową regułę guarda opisuje się tam nowym plikiem. Jak przenieść guard szablonu do projektu, w którym guard rozwijał się osobno, opisuje `sdlc/GUARD-HANDOVER.md`.

Guard sprawdza komendy, nie tekst, który je tylko wymienia, ale wyjmuje taki tekst tylko stamtąd, gdzie żadna powłoka niczego nie rozwija. Zanim zastosuje reguły, wyjmuje z linii komend: napis w apostrofach w jednej linii po `-m`/`-am`/`--message`/`-b`/`--body`/`-t`/`--title` komend `git commit`/`tag`/`notes`/`merge` i `gh pr`/`gh issue` (`git commit -m 'docs: ...'`), w bashu treść heredoca ze znacznikiem w apostrofach, który taka komenda czyta przez `-F -` albo `--body-file -` (`git commit -F - <<'EOF'`, znacznik jako ostatnie słowo linii), a w narzędziu PowerShell także here-string `@'...'@` po tych samych opcjach. Wiadomość w pliku (`git commit -F <plik>`, `gh pr create --body-file <plik>`) przechodzi jak dotąd. Tekst jest wyjmowany tylko z linii zbudowanej wyłącznie z prostych słów (litery, cyfry i `_ . : / + = -`, w bashu także `@`, w PowerShellu `\`), napisów w apostrofach, spacji, `;`, `&&`, `||` i końców linii, w drukowalnym ASCII, w której każda komenda to komenda z wiadomością (z opcjami tylko z zamkniętej listy, każda zapisana w całości, a jej wartość jako osobne słowo: `-a`, `--all`, `--amend`, `--allow-empty`, `--no-edit`, `-s`, `--signoff`, `-q`, `--quiet`, `-F`, `--file`, `--body-file`, `--annotate`, `--no-ff`, `--ff-only`, `--squash`, `--draft`, `--fill`, `--base`, `--head`, `--repo`, `--label`, `--add-label`, `-C`, `-`, `--`; bez `git -c` i bez zmiennej przed komendą), `cd <katalog>` albo `git add`/`status`/`push`/`switch`/`checkout`/`fetch`/`pull`/`restore`/`stash` z opcjami tylko z zamkniętej listy (`-A`, `--all`, `-u`, `--set-upstream`, `-b`, `-B`, `-c`, `-f`, `--force-with-lease`, `--tags`, `--prune`, `--rebase`, `--ff-only`, `--staged`, `--short`, `--porcelain`, `--track`, `--dry-run`, `-q`, `--quiet`, `-v`, `--`). Wyjmowana jest tylko wartość z kilku słów (wartość z jednego słowa może być nazwą, którą czyta reguła), a wszystko, co zostaje, sprawdzają dotychczasowe reguły. Żaden napis w apostrofach w takiej komendzie nie może zaczynać się od `-` (także po spacjach): git i gh dają opcji z wartością następny argument, jakikolwiek jest, więc w `git commit -m -m '-nm tekst'` pierwsze `-m` bierze drugie, a napis jest czytany jako opcje `-n` i `-m` (commit bez hooków); argument, który nie zaczyna się od `-`, nigdy nie jest opcją. Z tego samego powodu `-am` jest opcją z listy tylko dla gita: gh czyta je jako `-a` i `-m`, a `gh pr review -a` zatwierdza. Każda inna linia jest sprawdzana w całości, jak dotąd, więc tekst wymieniający strzeżoną komendę jest w niej odrzucany: w cudzysłowie podwójnym (`-m "..."`), w `"$(cat <<'EOF' ...)"`, w here-stringu `@"..."@`, w `$'...'`, w `--body='...'`, w zmiennej, w napisie w apostrofach rozciągniętym na kilka linii, z tabulatorem albo ze znakiem spoza ASCII, w wiadomości z jednego słowa, w napisie zaczynającym się od `-` (`-m '- punkt listy'`), w heredocu dla `cat`/`tee`, w linii z komentarzem, potokiem, przekierowaniem albo inną komendą (`npm test`, `git log`) oraz w linii z opcją spoza list (`--author`, `-e`, `--no-verify`, zbitka `-qn`, skrót `--no-veri`, `--base=main`): reguły porównują całe słowa, więc opcja musi być zapisana tak, jak ją czytają. W PowerShellu dodatkowo: napis z `"` w środku albo `\` na końcu, napis w apostrofach z jednego słowa (Windows PowerShell 5.1 gubi pusty napis, a po `'--%'` PowerShell przekazuje resztę linii dosłownie) i `&&`/`||` w komendzie wieloliniowej (Windows PowerShell 5.1 ich nie zna). Dla narzędzi innych niż Bash i PowerShell (Execute w Droidzie) i dla Codeksa, który każdą komendę wysyła jako Bash, tekst jest wyjmowany tylko wtedy, gdy bash i PowerShell czytają linię tak samo, czyli bez heredoca i here-stringa. Odmowa komendy z wiadomością w cudzysłowie podwójnym podpowiada formy, które przechodzą. Zmierzone na wygenerowanych komendach uruchamianych z programami-atrapami w Git Bash 5.3 i w bashu 5.2 na Linuksie (także `bash -i`), w pwsh 7.6 (także z `$PSNativeCommandArgumentPassing = 'Legacy'`) i w Windows PowerShell 5.1 (oba także czytane ze standardowego wejścia): programy dostały tylko te słowa, które stoją w linii. Atrapy pokazują, co powłoka przekazuje gitowi i gh, a nie to, jak git i gh czytają opcje; dla tego drugiego jest reguła o napisach zaczynających się od `-`, sprawdzenie, że w zapisanych argumentach każdy argument zaczynający się od `-` jest opcją z zamkniętych list, oraz uruchomienie zapisanych wywołań `git commit`/`tag`/`notes`/`merge` prawdziwym gitem 2.55 w repozytorium roboczym z hookiem zostawiającym znacznik (żaden commit nie powstał z pominięciem hooka). gh nie był uruchamiany. zsh i bash starszy niż 5.2 nie były mierzone; tam obowiązuje sama gramatyka (apostrofy i heredoc ze znacznikiem w apostrofach są dosłowne).

Zakresy zapisu subagentów (tylko Claude Code, hook we frontmatterze): `security-auditor` → `docs/03-architecture/threat-model.md`, `docs/06-quality/security-report.md`, `docs/06-quality/compliance/`; `code-reviewer` → `.claude/agent-memory/code-reviewer/`.

Ręczny test guarda:

```bash
python sdlc/tools/guard_command.py "git push origin main"; echo $?          # 2 + powód
python sdlc/tools/guard_command.py "git push -u origin feature/UC-001-a"; echo $?   # 0
echo '{"tool_name":"Bash","tool_input":{"command":"git push origin main"}}' | sh sdlc/tools/hook.sh guard; echo $?   # 2
```

```powershell
'{"tool_name":"Bash","tool_input":{"command":"git push origin main"}}' | pwsh -NoProfile -File sdlc/tools/hook.ps1 guard; $LASTEXITCODE   # 2
```

### Hook `Stop` (`stop_check.py`)

Gdy agent chce zakończyć turę, a bieżąca faza ma zadania `To Do` lub `In Progress` bez etykiety `blocked` ani `needs-decision`, hook każe mu kontynuować i podaje listę zadań. Nie blokuje, gdy: kontynuacja już wynika z tego hooka (`stop_hook_active`), nie ma stanu projektu, tryb to `supervised`, sesja skończyła swoją sprawę i zapisała następny krok (`handoff.py next`; jeden zapis kończy jedną sesję), albo bramka fazy czeka na decyzję z gotowym raportem.

### Hook wiadomości (`human_input.py`)

Rozpoznaje w wiadomości człowieka:

| Wiadomość | Zapis |
|---|---|
| `G1 approved` / `G2 approved-with-changes: lista` / `G3 rejected: powód` (dalsze linie trafiają do notatek) | `state.py gate` z autorem z `git config user.name` + `context/team/<data>-decision-G1.md` |
| `CP-004 accepted` / `CP-004 rejected: co nie działa` | `state.py checkpoint set` + plik decyzji |
| `Q-003: A, uwagi` | plik decyzji `context/team/<data>-decision-Q-003.md` |

Claude Code i Codex pokazują agentowi potwierdzenie zapisu. Copilot zapisuje bez potwierdzenia.

Liczą się tylko słowa człowieka. Claude Code uruchamia ten sam hook także dla raportu subagenta (`<agent-message from="…">`), wiadomości z innej sesji i powiadomienia o zadaniu w tle. Dlatego słowa człowieka kończą się na pierwszej linii, która zaczyna się od dowolnego znacznika `<nazwa`, także po `[…] ` albo `@… `: dalszego tekstu hook nie zapisuje i nie sprawdza jego intencji. Wyjątkiem są bloki dodawane obok słów człowieka (`<system-reminder>`, `<pasted_content>`, `<artifact-view-context>`): ich treść się nie liczy, a słowa przed nimi i za nimi tak. Decyzję trzeba więc wpisać, a nie wkleić, i to nad wklejonym raportem lub kodem HTML; wklejona lista zmian nie trafi do notatek bramki. Tury, które Claude Code zaczął sam (pole `source`: `loop_wakeup`, `schedule_wakeup`, `system`, `poll_event`), hook pomija w całości. Inny tekst bez znacznika uznaje za słowa człowieka. Gdy w wiadomości, którą mógł napisać człowiek, pominie linię wyglądającą na decyzję, mówi o tym agentowi. Gdy zapis decyzji przerwie błąd, hook też to mówi: do sprawdzenia stanu (`python sdlc/tools/state.py status` i pliki w `context/team/`) nikt nie może uznać decyzji ani za zapisaną, ani za odrzuconą.

### Hooki gita

| Hook | Sprawdza |
|---|---|
| `commit-msg` | `git_lint.py commit` |
| `pre-push` | brak pushy do `main`/`master`/`release/*` i tagów `v*`; `git_lint.py branch`; `sync_adapters.py --check` |

## 14. Skrypt aplikacji: `run.sh`, `run.ps1`

Powstaje w projekcie klienta w checkpoincie `CP-001` (szablony w `.claude/skills/sdlc-implementation/assets/`, kontrakt w `sdlc/standards/run-script.md`).

| Komenda | Co robi |
|---|---|
| `./run.sh setup` | sprawdza narzędzia, tworzy `.env` z `.env.example`, instaluje zależności, uruchamia kontenery, migracje, dane demo |
| `./run.sh dev` | uruchamia wszystko z przeładowaniem, czeka na health checki, drukuje adresy i konto demo |
| `./run.sh test` | testy jednostkowe, integracyjne i akceptacyjne |
| `./run.sh lint` | formatowanie, lint, typy |
| `./run.sh seed` | ponownie ładuje syntetyczne dane |
| `./run.sh reset [--yes]` | usuwa lokalne dane i wolumeny, potem `setup` |
| `./run.sh stop` | zatrzymuje aplikację i kontenery |
| `./run.sh help` | lista komend |

Windows: `.\run.ps1 <komenda>`.

### Przechwycone uruchomienia: `run_capture.py`

Agenci nie strumieniują długich komend lokalnych (testy, lint, build) do sesji — każda tura ponownie je czyta i płaci tokenami. Odpalają je przez narzędzie i czytają mały plik-status JSON.

| Komenda | Kto | Co robi |
|---|---|---|
| `run_capture.py --id <nazwa> [--keep N] [--timeout SEK] -- <komenda...>` | A | Uruchamia komendę, całe wyjście pisze do logu, drukuje dokładnie dwie linie (status + plik wyniku). Status JSON: `success`, `status` (`ok`/`error`/`timeout`/`killed`), `exit`, liczniki testów sumowane po wszystkich rozpoznanych zestawach (pytest, unittest, Jest, Vitest, Maven/Surefire, dotnet, Go), `error_excerpt` (tylko przy błędzie: do 25 linii wyglądających na błąd, w formacie `L<linia>: <tekst>`), `summary_tail`, ścieżki `log`/`result_file` tego uruchomienia. Kod wyjścia: kod komendy; 124 po timeout, 127 gdy programu nie da się uruchomić. |

Pliki (zawsze w głównym checkoucie, także z worktree subagenta): `.sdlc/runs/<id>-<UTC>.json` + `.log` — to uruchomienie; tę ścieżkę narzędzie drukuje i ten plik agent czyta zamiast konsoli (historia przycinana do `--keep` wpisów na id, domyślnie 20; rekordy runnera o pasującym ID pozostają nietknięte, a `spec.py`/`runner.py` oraz widok „Na żywo” panelu pomijają rekordy `kind: capture`). Kopia najnowszego uruchomienia trafia do `.sdlc/runs/latest/<id>.json` + `.log` — dla ludzi i skryptów; równoległe sesje mogą ją podmienić. Pełny log agent otwiera tylko przy statusie innym niż `ok`, w ograniczonych zakresach wokół numerów z `error_excerpt`. Reguła dla agentów: [sdlc/standards/run-script.md](standards/run-script.md).

## 15. Workflowy GitHub Actions

| Workflow | Kiedy | Co robi |
|---|---|---|
| `sdlc-checks.yml` → job `factory` | PR i push do `main`, `release/**` | tytuł PR, nazwa gałęzi, commity, „On main:” dla PR do release, testy narzędzi, adaptery, stan, tablica, `trace_check --require` |
| `sdlc-checks.yml` → job `dashboard` | jw. | testy serwera i UI panelu, build |
| `sdlc-checks.yml` → job `secrets` | jw. | gitleaks na całej historii |
| `ci-preflight.yml` | `ci_preflight.py confirm` | dowód, że runner bierze zadania repozytorium; nie jest wymaganym checkiem |
| `backport.yml` | scalenie PR z etykietą `backport release/X.Y` | otwiera PR `backport/<PR>-to-release/X.Y` z cherry-pickiem; przy konflikcie zostawia komentarz |
| `release-tag.yml` | ręcznie (Run workflow: `version`, `sha`), zatwierdzenie w środowisku `release-tagging` | sprawdza format wersji, gałąź `release/X.Y`, brak tagu i zielone checki; tworzy tag adnotowany i GitHub Release; bez GitHub App uruchamia `deploy-production.yml` |
| `ci.yml`, `build-release.yml`, `deploy-production.yml` | powstają w projekcie (implementacja, wdrożenie) | build i testy aplikacji; build kandydata z `release/**` → TEST; wdrożenie tagu `v*` na PROD |

Sekrety i zmienne: `BACKPORT_TOKEN`, `RELEASE_APP_KEY` (sekrety), `RELEASE_APP_ID` (zmienna). Release app jest opcjonalna w repozytorium osobistym (profil solo), ale wymagana w repozytorium organizacji, jeśli tagi `v*` ma tworzyć workflow wydania.

### Własny runner: `sdlc/actions-runner/`

Wszystkie zadania linuksowe mają `runs-on: ${{ vars.SDLC_RUNS_ON || 'ubuntu-latest' }}`; zmienna `SDLC_RUNS_ON=self-hosted` przenosi je na własny runner bez zmian w plikach. Standard: [standards/self-hosted-runner.md](standards/self-hosted-runner.md). Skrypty PowerShell (5.1 i 7) dla Windows z WSL2. Host GitHuba: `-GhHost`, potem zmienna `GH_HOST`, potem `github.com`.

| Komenda | Kto | Co robi |
|---|---|---|
| `setup-runner.ps1 -Org <org> -Repo <repo> [-TestRepo runner-check]` | **tylko C** (admin repozytorium) | Instaluje runner w WSL (`~/actions-runner-<org>-<repo>`, własna usługa systemd), rejestruje go dla repozytorium z etykietą `ubuntu-latest` i uruchamia podtrzymanie WSL. Z `-TestRepo` wypycha do tego repozytorium `runner-check.yml` i sprawdza, że zadanie wykonał ten runner. Ponowne uruchomienie pomija zrobione kroki. |
| `setup-runner.ps1 -Org <org> [-FixGroup] [-TestRepo runner-check]` | **tylko C** (admin organizacji) | To samo dla całej organizacji (`~/actions-runner-<org>`). `-FixGroup` ustawia w grupie Default dostęp dla wszystkich repozytoriów; dostępu dla repozytoriów publicznych nie zmienia. |
| `setup-runner.ps1 -Org <org> -KeepAliveOnly` | **tylko C** | Po restarcie lub wylogowaniu wznawia ukryty proces `wsl.exe -d <dystrybucja> --exec sleep infinity`, bez którego WSL zatrzymuje usługę runnera. |
| `check-runner.ps1 -Org <org> -Repo <repo> [-TestRepo runner-check] [-SkipRunnerTest]` | C; A tylko z `-SkipRunnerTest` | Tylko odczyt: rejestracja, stan online, etykieta, grupa runnerów, podtrzymanie WSL, usługa, Docker w WSL i zadanie próbne w `-TestRepo`. Kończy `RUNNER READY` (`0`) albo `RUNNER NOT READY` (`1`). |
| `setup-runner-wsl.sh` | — | Pomocnik, który `setup-runner.ps1` uruchamia wewnątrz WSL; nie uruchamia się go ręcznie. |

Pozostałe parametry: `-Distro` (domyślnie `Ubuntu`), `-RunnerName` (domyślnie `<nazwa komputera>-wsl`), `-Labels` (domyślnie `ubuntu-latest`, tylko `setup-runner.ps1`).

### Czy CI może działać: `ci_preflight.py`

| Komenda | Kto | Co robi |
|---|---|---|
| `ci_preflight.py check [--json]` | A, C | Tylko odczyt przez `gh`: czy Actions są włączone, który runner biorą zadania (`SDLC_RUNS_ON`), czy własny runner jest online, czy GitHub uruchamia zadania na swoich runnerach. Gdy czegoś nie da się sprawdzić, mówi to wprost. Wypisuje komendy naprawcze dla człowieka. Kody: `0` gotowe, `1` zablokowane, `3` potrzebny przebieg próbny, `4` nie wiadomo (GitHub nie odpowiedział; spróbuj ponownie). Zielony przebieg liczy się 24 h (`SDLC_CI_PREFLIGHT_HOURS`). Gdy runner właśnie wykonuje zadanie, przebieg próbny nie jest potrzebny (`0`), bo tylko czekałby w kolejce. |
| `ci_preflight.py confirm [--timeout 480]` | A, C | Uruchamia raz `ci-preflight.yml`, czeka na wynik (razem najwyżej 8 minut, potem anuluje przebieg) i zapisuje go w `.sdlc/usage/ci-preflight.json`. Kody: `0` zielony, `1` zablokowane, powtórka nie pomoże (wypisuje, co trzeba zrobić), `4` nie wiadomo (GitHub nie odpowiedział albo przebieg nie był zielony, ale następny może być; wypisuje link do przebiegu, spróbuj ponownie). Gdy GitHub przyjmie nowy przebieg, poprzedni wynik przestaje się liczyć. Nie rejestruje runnera i nie zmienia `SDLC_RUNS_ON`. |
| `ci_preflight.py switch [--back]` | A, C | Jedyny sposób, w jaki agent zmienia `SDLC_RUNS_ON`. Najpierw nowy przebieg próbny; gdy GitHub nadal odmawia z powodu rozliczeń, a repozytorium jest prywatne, forki nie uruchamiają workflowów, runner zarejestrowany dla tego repozytorium jest online i żaden runner organizacji nie ma etykiety `self-hosted` (mógłby przejąć zadania), ustawia w repozytorium `self-hosted` i robi przebieg próbny na tym runnerze (zbędny, gdy runner właśnie wykonuje zadanie). W innym wypadku niczego nie zmienia i podaje powód; tak samo, gdy nie widzi któregoś z tych ustawień. Poprzednią wartość, czas i powód zapisuje w `.sdlc/usage/ci-runner.json` (plik lokalny, poza gitem) i w dzienniku zdarzeń. Po nieudanej zmianie agent nie próbuje drugi raz, dopóki człowiek nie ustawi zmiennej albo nie usunie tego pliku. `--back` przywraca poprzednią wartość i uruchamia przebieg próbny na runnerze GitHuba. Kody jak w `confirm`. |

## 16. Komendy gh i git używane w procesie

| Komenda | Kto | Po co |
|---|---|---|
| `gh pr create --base main --title '<typ(zakres): opis [ID]>' --body-file <plik>` | A, C | PR z szablonem |
| `gh pr merge <n> --squash --auto --delete-branch` | A, C | auto-merge po zielonych checkach i wymaganych zatwierdzeniach |
| `gh pr checks <n>` / `gh pr view <n>` / `gh pr diff <n>` | C, A | stan checków, szczegóły, zmiany |
| `gh pr review <n> --approve` | **tylko C (team, inna osoba)** | zatwierdzenie |
| `gh pr comment <n> --body-file <plik>` | A (reviewer) | wynik recenzji |
| `gh api repos/{owner}/{repo}/statuses/<sha> -f state=success -f context=sdlc/review -f description="approve: …"` | A (reviewer) | status `sdlc/review` |
| `gh pr list --author @me --state all --json number,title,reviewDecision,mergedAt` | A | stan PR przy wznowieniu |
| `gh workflow run release-tag.yml -f version=1.4.0 -f sha=<pełny sha>` | **tylko C (release manager)** | to samo co „Run workflow” |
| `git switch -c feature/UC-007-eksport origin/main` | A, C | nowa gałąź robocza |
| `git fetch origin && git rebase origin/main` + `git push --force-with-lease` | A, C | aktualizacja własnej gałęzi |
| `git switch main && git pull && git switch -c release/1.4 && git push -u origin release/1.4` | **tylko C (release manager)** | odbicie wersji |
| `git cherry-pick -x <sha>` | A, C | ręczna kopia poprawki (scenariusze 5 i 6) |
| `git tag cp/CP-003 origin/main && git push origin cp/CP-003` | A | znacznik checkpointu |

## 17. Identyfikatory

| ID | Znaczenie | Gdzie |
|---|---|---|
| `ASM-###` | założenie bez potwierdzenia klienta | `docs/00-discovery/assumptions.md` |
| `REQ-###`, `NFR-###` | wymaganie funkcjonalne, niefunkcjonalne | `docs/01-requirements/requirements.md` |
| `UC-###` | przypadek użycia | `docs/02-use-cases/UC-###-<slug>.md` |
| `BR-<UC>-<n>` | reguła biznesowa w UC | w pliku UC |
| `ADR-####` | decyzja architektoniczna | `docs/03-architecture/adr/` |
| `RISK-###` | zagrożenie | `docs/03-architecture/threat-model.md` |
| `FB-###` | uwaga do makiety | `docs/04-ux/feedback/` |
| `CP-###` | checkpoint | `docs/05-implementation/checkpoints.md`, tag `cp/CP-###` |
| `MTS-###` | ręczny scenariusz testowy | `docs/07-manual-testing/` |
| `CR-###` | wniosek o zmianę | `docs/changes/` |
| `BUG-###` | defekt | zgłoszenie GitHub + `docs/changes/bugs.md` |
| `Q-###` | decyzja dla człowieka | `.sdlc/decisions-pending.md` |
| `TASK-###` | zadanie | `backlog/tasks/` |
| `ABC-###` | ticket firmowy (tryb team, opcjonalnie) | firmowy tracker |
| `G1`–`G3` | bramki | `docs/gates/G<n>-report.md` |

## 18. Mapa plików

| Ścieżka | Edytuje | Opis |
|---|---|---|
| `AGENTS.md`, `CLAUDE.md` | C (rozwój fabryki) | zasady zawsze ładowane przez agentów |
| `README.md` | C | wejście do repozytorium |
| `sdlc/GUIDE.md`, `sdlc/REFERENCE.md` | C | ten podręcznik i referencja |
| `sdlc/process.md`, `sdlc/standards/*.md` | C | proces, Definition of Done, standardy |
| `sdlc/tools/*.py`, `hook.sh`, `hook.ps1` | C | narzędzia (testy w `sdlc/tools/tests/`) |
| `sdlc/actions-runner/` | C | skrypty własnego runnera GitHub Actions (Windows z WSL2) |
| `sdlc/hooks/` | C | hooki gita |
| `sdlc/dashboard/` | C | panel (serwer FastAPI, UI React) |
| `sdlc/eval/` | C | projekt referencyjny ewaluacji |
| `sdlc/platform-watch.json` | `platform_watch.py` | daty przeglądów platform |
| `.claude/skills/`, `.claude/agents/` | C | skille faz i role (źródło dla wszystkich platform) |
| `.claude/settings.json` | C | hooki, uprawnienia, zmienne Claude Code (źródło hooków dla wszystkich platform) |
| `.agents/skills/`, `.codex/`, `.github/agents/`, `.github/hooks/` | `sync_adapters.py` | **generowane** |
| `.github/workflows/`, `.github/ISSUE_TEMPLATE/`, `.github/pull_request_template.md`, `.github/dependabot.yml` | C, A (DevOps przez PR) | CI/CD i szablony |
| `.github/CODEOWNERS` | `github_setup.py codeowners` | team |
| `context/` | C, panel | materiały; przetworzonych plików nie zmieniamy |
| `.sdlc/state.json`, `.sdlc/flow.json`, `.sdlc/context-index.json`, `.sdlc/events/` | narzędzia | **tylko przez narzędzia** |
| `.sdlc/decisions-pending.md` | A | pytania `Q-###` |
| `backlog/` | CLI `backlog`, panel | tablica zadań |
| `docs/` | A, C przez PR | dokumentacja dla klienta (`traceability.md` i `00-discovery/sources.md` są generowane) |
| `src/`, `tests/`, `infra/` | A, C przez PR | kod aplikacji (układ ustala ADR) |

## 19. Zmienne środowiskowe

| Zmienna | Gdzie | Znaczenie |
|---|---|---|
| `CLAUDE_CODE_MAX_SUBAGENT_SPAWN_DEPTH=1` | `.claude/settings.json` | subagenci nie uruchamiają kolejnych subagentów |
| `CLAUDE_PROJECT_DIR` | Claude Code | katalog projektu w hookach |
| `SDLC_PLATFORM` | hooki Copilota i Codexa, autopilot, `runner.py`, terminal, w którym startuje narzędzie | etykieta platformy w dzienniku (`claude-code`, `codex`, `copilot`; inna wartość, także wycofana, np. `droid`, liczy się jako `unknown`); ma pierwszeństwo przed wykrywaniem, więc nie ustawiaj jej w profilu powłoki |
| `SDLC_DASHBOARD_TOKEN`, `SDLC_DASHBOARD_DEV_ORIGIN` | ustawia `dashboard.py` | token sesji panelu i adres Vite w trybie dev (nie ustawiaj ręcznie) |
| `DASHBOARD_API` | `dashboard.py dev` | adres API dla Vite |
