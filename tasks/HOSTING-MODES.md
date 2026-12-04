# Tryby pracy fabryki bez GitHub Actions i bez GitHuba (TASK-307 … TASK-323)

Plan gotowy do realizacji w innym narzędziu (GitHub Copilot CLI, Factory Droid, Claude Code). Tu nic nie jest
zaimplementowane; są tylko specyfikacje zadań w tym katalogu.

## Po co

Benchmark ([benchmark/](../benchmark/)) i każdy projekt fabryki zakładają dziś GitHuba z Actions i rulesetami:
agenci otwierają PR-y przez `gh`, a scala GitHub, gdy wymagane checki są zielone. Bez dostępu do GitHuba, z
wyłączonymi Actions albo na prywatnym repo w darmowym planie (brak rulesetów, więc `github_setup.py check` nie
przechodzi i agenci nie włączają auto-merge) nic się nie scala i przebieg staje.

Po tych zadaniach tryb wybiera się przy starcie (`.sdlc/flow.json`, a w benchmarku `run --mode`):

| Tryb | `forge` | `checks` | Checki | Kto scala |
|---|---|---|---|---|
| `github` (domyślny, jak dziś) | github | github | GitHub Actions + rulesety | GitHub (auto-merge) |
| `github-local-checks` | github | local | lokalnie, wynik jako status commita | `pr.py merge` po zielonych checkach i przeglądzie |
| `local` | local | local | lokalnie | `pr.py merge` do lokalnego gołego repo `origin.git` |

Domyślny tryb działa po każdym zadaniu tak samo jak dziś.

## Decyzje właściciela (2026-12-04)

1. Zmianę guarda (TASK-315) nakłada człowiek według kroków niżej; agent przygotowuje łatkę.
2. Siedem narzędzi PR (`pr.py`, `pr_gate.py`, `pr_checks.py`, `pr_sync.py`, `forge_local.py`, `forge_github.py`,
   `ci_local.py`) po TASK-315 może zmieniać tylko człowiek, tak jak guard.
3. Na maszynach benchmarku będzie zainstalowany gitleaks 8.18+ (check `secrets` w trybach z lokalnymi checkami).
4. Realizacja wszystkich 17 zadań po kolei, każde w świeżej sesji, każde z przeglądem i osobnym PR-em.

## Kolejność

| Zadanie | Co | Zależy od | Przegląd |
|---|---|---|---|
| TASK-307 | klucze `forge` i `checks` w `flow.py` | – | quick |
| TASK-308 | lokalny backend PR (magazyn PR-ów, gołe repo) | 307 | quick |
| TASK-309 | `pr.py`, wiersz poleceń PR | 308 | quick |
| TASK-310 | backend GitHub dla `pr.py` (przez `gh`) | 309 | quick |
| TASK-311 | `ci_local.py`, wymagane checki jako polecenia | 307 | quick |
| TASK-312 | `pr.py run-checks` | 310, 311 | deep |
| TASK-313 | `pr.py merge` z bramką scalania | 312 | deep |
| TASK-314 | `pr.py sync` (rebase otwartego PR-a) | 313 | deep |
| TASK-315 | reguły guarda (**łatkę nakłada człowiek**) | 314 | deep |
| TASK-316 | `github_setup`, `state status`, dashboard znają tryb | 307 | quick |
| TASK-317 | brief zadań i role deweloperów przez `pr.py` | 314 | quick |
| TASK-318 | standardy: trzy tryby i przepływ `pr.py` | 317 | quick |
| TASK-319 | pozostałe standardy, REFERENCE, retrospektywa | 315, 318 | quick |
| TASK-320 | role recenzentów, devops, audytora; skille factory i implementation | 319 | deep |
| TASK-321 | skille faz: co działa bez Actions i bez GitHuba | 320 | quick |
| TASK-322 | benchmark: `run --mode`, `check --mode` | 307 | quick |
| TASK-323 | benchmark: `score`, `status`, raport w każdym trybie | 313, 322 | quick |

Po scaleniu 307 równolegle mogą iść 311, 316 i 322 obok łańcucha 308–310. Łańcuch 317–321 musi iść po kolei
(każde zadanie regeneruje kopie adapterów).

## Jak uruchomić jedno zadanie w innym narzędziu

To repozytorium nie ma tablicy Backlog.md, więc `runner.py` i `spec.py ready` nie zadziałają; zadanie startuje się z
briefu. Najpierw sprawdź, czy zadania z kolumny „Zależy od” są już w `main`.

```powershell
git switch main
```

```powershell
git pull --ff-only
```

Zapisz brief w UTF-8 do `.sdlc/runs/` (katalog ignorowany przez git, wewnątrz repozytorium, więc narzędzie
przeczyta go bez pytania o dostęp). Zwykłe `| Out-File` psuje znaki spoza ASCII, dlatego przez `cmd`:

```powershell
New-Item -ItemType Directory -Force .sdlc\runs | Out-Null
```

```powershell
$env:PYTHONUTF8 = "1"
```

```powershell
cmd /c "python sdlc\tools\spec.py brief TASK-307 > .sdlc\runs\brief-TASK-307.md"
```

Potem otwórz narzędzie interaktywnie w katalogu repozytorium (zatwierdzasz jego działania sam; nie używaj trybów
wyłączających pytania o zgodę):

```powershell
copilot
```

albo

```powershell
droid
```

i wpisz jako pierwszą wiadomość (podmień numer zadania):

```text
Read the file .sdlc/runs/brief-TASK-307.md and do exactly what it says. This repository has no Backlog board: skip Backlog steps. Run tests through python sdlc/tools/run_capture.py. Open the PR with gh pr create and do not merge it.
```

Po PR-ze: przegląd innym agentem niż autor (zadania z kolumną „deep”: rola `code-reviewer`, pozostałe:
`quick-reviewer`), który publikuje komentarz i status `sdlc/review`. Scalasz Ty, gdy checki i przegląd są zielone:

```powershell
gh pr merge <numer> --squash --delete-branch
```

## TASK-315: zmiana guarda krok po kroku (dla człowieka)

Guard nie pozwala agentom zmieniać `sdlc/tools/guard_command.py` ani `sdlc/hooks/pre-push`. Dlatego:

1. Gdy TASK-314 jest w `main`, uruchom TASK-315 jak każde inne zadanie (sekcja wyżej). Agent na gałęzi
   `feature/TASK-315-guard-hosting-modes` dopisze test `sdlc/tools/tests/test_guard_modes.py` i fragment changelogu,
   a zmianę obu chronionych plików zapisze jako łatkę `..\TASK-315-guard.patch` (katalog nad repozytorium). Jeśli
   agent pracował w osobnym worktree, poda w raporcie pełną ścieżkę łatki; użyj jej w krokach 2 i 3.
2. Przejrzyj łatkę. Musi zawierać tylko to, co opisuje sekcja `contract` w [TASK-315.yaml](TASK-315.yaml):
   funkcję `local_checks()`, regułę `update-ref` w `check_git`, dwie reguły w `check_gh`, osiem wpisów
   `TOOL_ONLY_FILES`, zmieniony powód wpisu `flow.py`, jedno zdanie w docstringu i komentarz w linii 4 `pre-push`.

   ```powershell
   git apply --stat ..\TASK-315-guard.patch
   ```

3. Nałóż ją na gałęzi zadania:

   ```powershell
   git switch feature/TASK-315-guard-hosting-modes
   ```

   ```powershell
   git apply ..\TASK-315-guard.patch
   ```

4. Uruchom testy z sekcji `acceptance`:

   ```powershell
   python -m unittest discover -s sdlc/tools/tests -p "test_guard_modes.py"
   ```

   ```powershell
   python -m unittest discover -s sdlc/tools/tests -p "test_tools.py" -k Guard
   ```

   ```powershell
   python sdlc/tools/guard_command.py "git update-ref refs/heads/main abc"
   ```

   Pierwsze dwa: `OK`. Trzecie: kod wyjścia 2 i „Blocked by factory guard”.
5. Zatwierdź i wypchnij (hook `commit-msg` sprawdzi nagłówek):

   ```powershell
   git add sdlc/tools/guard_command.py sdlc/hooks/pre-push
   ```

   ```powershell
   git commit -m "feat(guard): gate merges and protected refs with local checks [TASK-315]"
   ```

   ```powershell
   git push
   ```

6. PR otwiera agent albo Ty (`gh pr create --fill`); przegląd `code-reviewer`; scalasz po zielonych checkach.

## Otwarte sprawy z planowania

- `git.md` i `documentation.md` mówią, że check `factory` odrzuca PR bez fragmentu changelogu, ale
  `sdlc-checks.yml` nie ma kroku `changelog.py check`. `ci_local.py` odwzorowuje workflow, więc lokalnie fragmentu też
  nikt nie wymusi. Jeśli dodasz krok do workflow, test zgodności (TASK-311) wymusi to samo lokalnie.
- `forge: local` działa tylko z profilem `solo` (lokalny magazyn nie ma wiarygodnego zapisu zgody innej osoby).
- Wyniki benchmarku są porównywalne tylko między przebiegami w tym samym trybie.
- Plany TASK-322 i TASK-323 odświeżone 2026-12-04 po TASK-324 i TASK-325: nowe zakresy linii w `e2e.py`, a w trybie
  `github-local-checks` `run` nie wymaga rulesetów ani praw admina (wystarczą prawa push) i nie zakłada konfiguracji
  GitHuba; krok administratora działa tylko w trybie `github`. Budżet, checkpointy i `probe` zostają bez zmian.
