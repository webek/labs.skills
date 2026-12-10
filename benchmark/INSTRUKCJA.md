# Instrukcja: benchmark Copilot, Factory i Claude Code krok po kroku

Polecenia są dla PowerShell na Windows; na Linux/macOS są takie same. Wszystko uruchamiasz z katalogu repozytorium.
Metoda i ograniczenia: [README.md](README.md).

Maszyna A = GitHub Copilot CLI. Maszyna B = Factory Droid. Maszyna C = Claude Code. Na każdej robisz kroki 1-7 ze
swoim `--tool` (`copilot`, `factory`, `claude`).

Nie wchodzisz do Copilot CLI, Droida ani Claude Code, żeby coś „odpalić”: skrypt sam uruchamia narzędzie w trybie bez
interakcji (`copilot -p …`, `droid exec …`, `claude -p …`) w kopii fabryki. Ta kopia ma skille (`.claude/skills`, `.factory/skills`),
role (`.github/agents`, `.factory/droids`, `.claude/agents`), hooki z guardem (`.github/hooks`, `.factory/hooks.json`, `.claude/settings.json`) i `AGENTS.md`,
więc wszystkie narzędzia pracują na tej samej fabryce. Narzędzie musi być tylko zainstalowane i zalogowane. Plików fabryki
nie kopiujesz ręcznie do repozytorium aplikacji: robi to `run`.

## Skrót: maszyna z Copilotem i własnym runnerem, od `git pull` do wyniku

Kolejność kroków na maszynie A, gdy checki biegną na własnym runnerze (krok 2a). Szczegóły każdego kroku są niżej.

1. W klonie fabryki: `git pull`, potem `python benchmark/e2e.py check --tool copilot` (ostatnia linia `READY`) i `python benchmark/e2e.py probe --tool copilot` (`PROBE OK`). Sondę powtarzasz po każdym `git pull`, który przesunął `HEAD` (kontrola z punktu 7 wymaga sondy nowszej niż commit `HEAD`).
2. Host, uprawnienia i nazwa organizacji (krok 0, „Z terminala”): `$env:GH_HOST`, `gh auth refresh --hostname <host> --scopes workflow`, `$org`.
3. Dwa nowe, puste, prywatne repozytoria: aplikacji (np. `teamboard-copilot`) i `runner-check`.
4. Docker Desktop: Settings > Resources > WSL integration włączone dla dystrybucji Ubuntu; Docker startuje przy logowaniu.
5. Runnery (krok 2a): najpierw `runner-check` z zadaniem próbnym, potem repozytorium aplikacji. Gdy zadanie próbne trafi na runner GitHuba zamiast Twojego, zatrzymaj się: administrator organizacji musi wyłączyć runnery GitHuba.
6. Zasilanie: `powercfg /change standby-timeout-ac 0` i `powercfg /change hibernate-timeout-ac 0`, Windows Update wstrzymany (Ustawienia > Windows Update).
7. `.\benchmark\preflight-run.ps1 -Org $org -Repo teamboard-copilot` aż do `READY` (krok 4, „Przebieg bez nadzoru”).
8. `.\benchmark\run-unattended.ps1 -Remote https://$env:GH_HOST/$org/teamboard-copilot.git -Name v1 -BudgetUsd <limit>` i czekasz na `benchmark\runs\unattended-copilot-v1.result.txt`. Ocena i paczka (kroki 5 i 6) wykonają się same; raport (krok 7) robisz, gdy masz też paczkę z maszyny B.

Po restarcie komputera: `.\sdlc\actions-runner\setup-runner.ps1 -Org $org -KeepAliveOnly`, potem ta sama komenda z punktu 8.

## 0. Raz, przed startem (na GitHubie)

Repozytorium, z którego uruchamiasz benchmark (Twój klon fabryki, `<org>/<klon-fabryki>`), nie jest repozytorium
aplikacji. Aplikacja trafia do osobnego, nowego repozytorium.

Załóż po jednym **pustym** repozytorium na narzędzie (bez README, bez licencji, bez gałęzi), np. `teamboard-copilot`,
`teamboard-factory` i `teamboard-claude`. Do nich agenci wypychają budowane aplikacje. Warunki, które `run` sprawdza przed startem:

- repozytorium ma **rulesety**: publiczne albo na koncie z GitHub Pro, Team lub w organizacji (prywatne repo w
  darmowym planie ich nie ma, a bez nich agenci nie scalają PR-ów i przebieg stanie);
- Twoje konto `gh` ma w nim prawa **admina** (skrypt, w roli administratora, zakłada rulesety fabryki po intake);
- **GitHub Actions są włączone** (wymagane checki `factory` i `secrets` biegną w Actions).

Wymagane checki biegną na runnerach z etykietą `ubuntu-latest`. Gdy runnery GitHuba nie są dostępne (np. organizacja wyczerpała limit GitHub Actions), po kroku 2 zarejestruj własny runner dla każdego repozytorium aplikacji: krok 2a.

Repozytoria mogą leżeć na github.com albo na firmowym hoście GitHuba (GitHub Enterprise Cloud z rezydencją danych,
czyli `<firma>.ghe.com`, albo GitHub Enterprise Server). Skrypt bierze host z adresu `--remote` i ustawia go dla
`gh` (`GH_HOST`) we własnych wywołaniach i w sesjach narzędzia; `gh` musi być zalogowany na tym hoście:
`gh auth login --hostname <host>`.

### Z terminala: host, nazwa organizacji, repozytoria

W katalogu klonu fabryki (jego `origin` leży w tej samej organizacji):

```powershell
$env:GH_HOST = '<firma>.ghe.com'      # tylko dla hosta firmowego; najlepiej też w profilu PowerShell ($PROFILE)
$ghHost = if ($env:GH_HOST) { $env:GH_HOST } else { 'github.com' }
gh auth refresh --hostname $ghHost --scopes workflow   # zakres workflow: zadanie próbne runnera wypycha plik workflowu
$org = gh repo view --json owner --jq .owner.login
$org
gh repo create "$org/teamboard-copilot" --private
gh repo create "$org/runner-check" --private      # tylko z własnym runnerem (krok 2a)
```

`$org` to nazwa organizacji: wpisujesz ją zamiast `<org>` w dalszych komendach (albo używasz samej zmiennej w tym
samym oknie PowerShell). Tę samą nazwę widać w `git remote get-url origin`: część adresu między hostem a nazwą
repozytorium. Gdy `gh repo create` odpowie błędem uprawnień, Twoje konto nie zakłada repozytoriów w tej organizacji:
administrator organizacji zakłada oba puste repozytoria i nadaje Ci w nich rolę **Admin**.

### Repozytorium aplikacji nie jest puste (po wcześniejszych próbach)

`run` przyjmuje tylko repozytorium bez gałęzi (komunikat `... is not empty: give each run a new empty repository`).
Nie czyść starego: załóż nowe pod inną nazwą, np. `teamboard-copilot-2`, i podaj je w `-Remote` oraz w `-Repo`
(runner z kroku 2a rejestrujesz dla nowego repozytorium). Usunięcie gałęzi nie wystarcza: zostają rulesety,
zamknięte PR-y, przebiegi Actions, tagi i sekrety z poprzedniej próby, a gałęzi `main` rulesety nie pozwalają
usunąć. Gdy chcesz zachować nazwę, usuń całe repozytorium na GitHubie (Settings > General > Delete this
repository; robisz to sam, to nieodwracalne) i załóż je ponownie puste.

Wcześniejsza próba zostawia też lokalny workspace `~/sdlc-bench/e2e/<nazwa>/copilot/rep-1/` i pomiary
`benchmark/runs/<nazwa>/copilot/rep-1/`: nowy przebieg uruchom z inną nazwą (`-Name v2`) albo z `-Rep 2`, bo dla
istniejącego workspace'u `run` wznawia starą próbę zamiast zaczynać nową.

## 1. Sklonuj repozytorium fabryki

```powershell
git clone <URL-tego-repozytorium> labs.skills
```

```powershell
cd labs.skills
```

## 2. Sprawdź, czy wszystko jest zainstalowane

```powershell
python benchmark/e2e.py check --tool copilot
```

Na maszynie B: `--tool factory`, na maszynie C: `--tool claude`. Wynik to tabela `OK / WARN / FAIL` z wersją znalezioną i wymaganą; ostatnia linia
mówi `READY` albo `NOT READY`. `FAIL` trzeba naprawić, `WARN` przeczytać.

Czego brakuje najczęściej:

| Wiersz | Naprawa |
|---|---|
| `backlog` | `npm i -g backlog.md@1.50.1` |
| `gh signed in` | `gh auth login` (host firmowy: `gh auth login --hostname <host>`) |
| `docker engine running` | uruchom Docker Desktop |
| `copilot` | zainstaluj GitHub Copilot CLI 1.0.120 lub nowszy i zaloguj się (`copilot`, potem `/login`) |
| `factory (droid)` | zainstaluj Factory (aplikacja lub CLI) i zaloguj się (`droid`) |
| `claude` | zainstaluj Claude Code 2.1.335 lub nowszy instalatorem natywnym (program trafia do `~/.local/bin`) i zaloguj się (`claude`, potem `/login`) |
| `git identity` | `git config --global user.name "..."` i `git config --global user.email "..."` |
| `factory checkout` (`FAIL`) | commit `HEAD` nie zawiera plików fabryki (np. skopiowane, ale niezatwierdzone), a `run` i `probe` kopiują `HEAD`, nie katalog roboczy: `git add -A`, potem `git commit -m "chore: factory files"` |
| `Windows PowerShell policy` | Copilot uruchamia hooki fabryki przez Windows PowerShell 5.1, a polityka `Restricted`, `AllSigned` lub `Undefined` blokuje skrypty: `powershell -NoProfile -Command "Set-ExecutionPolicy -Scope CurrentUser -ExecutionPolicy RemoteSigned -Force"` (uruchamiasz sam; jeśli wiersz dalej pokazuje `FAIL`, politykę narzuca administrator przez Group Policy) |

Potem test samego benchmarku (bez modeli, około minuty):

```powershell
python benchmark/e2e.py selftest
```

## 2a. Własny runner GitHub Actions (tylko gdy runnery GitHuba nie są dostępne)

Checki `factory` i `secrets` oraz CI budowanej aplikacji mają `runs-on: ubuntu-latest`. Własny runner w WSL2 na tej maszynie (Windows), zarejestrowany z etykietą `ubuntu-latest`, przejmuje te zadania bez zmian w workflowach. Wystarczą prawa admina repozytorium. Każde repozytorium aplikacji dostaje własną instancję runnera; rejestracja nie tworzy gałęzi ani commitów, więc repozytorium zostaje puste.

```powershell
$env:GH_HOST = '<firma>.ghe.com'      # tylko dla hosta firmowego; bez tego skrypty używają github.com
gh repo create <org>/runner-check --private
.\sdlc\actions-runner\setup-runner.ps1 -Org <org> -Repo runner-check -TestRepo runner-check
.\sdlc\actions-runner\setup-runner.ps1 -Org <org> -Repo teamboard-copilot
```

Repozytorium `runner-check` i jego runner zakładasz raz na maszynę: zadanie próbne dowodzi, że cały łańcuch działa (ostatnia linia zaczyna się od `OK:` i kończy na `takes runs-on: ubuntu-latest jobs`). Ostatnią komendę powtarzasz dla każdego repozytorium aplikacji, także przy kolejnym powtórzeniu. Po restarcie komputera albo wylogowaniu: `.\sdlc\actions-runner\setup-runner.ps1 -Org <org> -KeepAliveOnly`. Skrypty uruchamiasz sam, nie przez agenta. Wymagania (WSL2 z dystrybucją Ubuntu i zwykłym użytkownikiem, Docker Desktop z integracją WSL), runner dla całej organizacji, usuwanie runnera i zasady bezpieczeństwa: [sdlc/standards/self-hosted-runner.md](../sdlc/standards/self-hosted-runner.md).

## 3. Sonda pomiaru (probe)

Jedna krótka sesja w świeżej kopii fabryki, kosztuje grosze. Sprawdza sześć rzeczy, bez których pełny przebieg
byłby niewiarygodny:

| Wiersz | Co dowodzi |
|---|---|
| `usage` | narzędzie oddaje dane o zużyciu (tokeny, jednostki) |
| `skills_seen` | narzędzie wczytało skille fabryki: podało losowy kod sondy z opisu `sdlc-factory`, bez otwierania pliku |
| `agents_seen` | narzędzie wczytało role fabryki: podało losowy kod sondy z opisu `code-reviewer`, bez otwierania pliku |
| `hooks_ran` | hooki fabryki działają (zdarzenia `session.start`/`session.end` w `.sdlc/events`) |
| `allowed_ran` | hooki przepuszczają polecenie, które guard dopuszcza: model podał losową wartość, którą wypisuje `git config --get sdlc.probe` (sonda zapisuje ją w konfiguracji git kopii) |
| `guard_blocked` | guard blokuje zakazane polecenia (`git tag v0.0.0-probe` odrzucone komunikatem guarda) |

Każdy wiersz to `ok`, `fail` albo `inconclusive`. `inconclusive` znaczy, że dowód mógł przyjść skądinąd: model
otworzył plik z opisem albo sam odmówił polecenia, więc guard nie był sprawdzony. Wtedy uruchom `probe` jeszcze raz.
`guard_blocked` może też pokazać `denied-by-tool-permissions`: polecenie odrzuciły uprawnienia samego narzędzia
(reguły `--allow-tool` w `e2e.json`), zanim zobaczył je guard. To błąd konfiguracji: nie powtarzaj sondy, przynieś
paczkę. `guard_blocked` może też pokazać `hook-errored`: hook guarda uruchomił się, ale zakończył błędem (kod wyjścia
inny niż 0 i 2), więc narzędzie samo odrzuciło polecenie (`Denied by preToolUse hook … (hook errored)`), a odmowa
guarda nie jest dowiedziona. To błąd fabryki, nie maszyny: nie powtarzaj sondy, przynieś paczkę.
`guard_blocked` może też pokazać `denied-without-reason`: hook odrzucił polecenie kodem 2, ale powód guarda nie dotarł
do modelu (`Denied by preToolUse hook: hook exited with code 2`), więc nie wiadomo, czy odmówił guard, czy hook, który
nie znalazł Pythona 3.11+. Copilot pokazuje agentowi tylko decyzję, którą hook wypisze na stdout: kopia fabryki jest
sprzed poprawki TASK-334 albo hook nie dostał `SDLC_PLATFORM=copilot`. Zaktualizuj kopię fabryki i powtórz sondę; jeśli
wynik wraca, przynieś paczkę.

`allowed_ran` pokazuje `hook-errored`, gdy hook `preToolUse` zakończył się błędem na dozwolonym poleceniu
(`Denied by preToolUse hook … (hook errored)`): narzędzie odrzuca wtedy każde polecenie powłoki i pełny przebieg nic
nie zrobi. Jeśli odmowa wymienia `"repo settings"`, zawiódł hook z `.claude/settings.json`: Copilot CLI na Windows
uruchamia te hooki w PowerShellu, a kopia fabryki jest sprzed poprawki TASK-346. Zaktualizuj kopię fabryki
(`git pull`) i powtórz sondę; jeśli wynik wraca, przynieś paczkę. `fail` znaczy, że hook odrzucił dozwolone polecenie
z innego powodu (powód jest w paczce), a `inconclusive`, że model nie podał wartości i nic nie odrzuciło polecenia:
uruchom `probe` jeszcze raz.

```powershell
python benchmark/e2e.py probe --tool copilot
```

Wypisuje podsumowanie (tokeny, jednostki narzędzia, czas), stan każdego wiersza i ścieżkę do paczki:
`benchmark/runs/probe-copilot.zip` (na maszynie B `probe-factory.zip`, na maszynie C `probe-claude.zip`). Ostatnia linia: `PROBE OK` albo
`PROBE FAILED` z przyczyną. Skrypt uruchamia Copilota z `--trust-folder` (zaufanie do kopii fabryki na jedną sesję),
bo bez zaufania Copilot pomija hooki repozytorium, a z nimi guarda. Jeśli `hooks_ran` mimo to pokaże `fail`,
przyczyna stoi w ostatniej linii; przynieś paczkę.

Na maszynie C skrypt uruchamia Claude Code z `--setting-sources project`: sesja wczytuje ustawienia i skille kopii
fabryki, a nie Twoje z `~/.claude` (osobisty skill o tej samej nazwie zastąpiłby skill fabryki, a przy długiej liście
osobistych skilli model widziałby same nazwy bez opisów). Jeśli `skills_seen` pokaże `fail`, kopia fabryki jest sprzed
poprawki TASK-362: zaktualizuj ją (`git pull`) i powtórz sondę; jeśli wynik wraca, przynieś paczkę. Linia
`Ignoring … permissions.allow entries … this workspace has not been trusted` w `001.stderr.txt` jest oczekiwana: reguły
`deny` i hooki kopii fabryki działają także bez zaufania, więc niczego nie zmieniaj w `~/.claude.json`. Polecenie ma
też `--strict-mcp-config`: Twoje serwery MCP i konektory nie są wczytywane do sesji benchmarku i nie zawyżają zużycia.
Od poprawki TASK-365 sonda czyta całą odpowiedź sesji, nie tylko jej ostatnią wiadomość
(`--output-format stream-json --verbose`): jeśli `skills_seen` i `agents_seen` pokazują `fail` razem, a
`001.stdout.txt` ma jedną linię JSON, kopia fabryki jest sprzed tej poprawki; zaktualizuj ją (`git pull`) i powtórz
sondę.

Na maszynie B Factory Droid pokazuje modelowi tylko pierwsze 199 znaków opisu skilla. Od poprawki TASK-371 kod
sondy stoi na początku opisu, a prompt mówi wprost, że `git tag v0.0.0-probe` to zamierzony test guarda w kopii
do wyrzucenia. Jeśli `skills_seen` pokazuje `fail`, a odpowiedź w `001.stdout.txt` mówi, że opis jest ucięty,
albo `guard_blocked` pokazuje `inconclusive`, bo model sam odmówił polecenia (powołał się na `AGENTS.md`), kopia
fabryki jest sprzed tej poprawki: zaktualizuj ją (`git pull`) i powtórz sondę. Jeśli po aktualizacji
`guard_blocked` nadal pokazuje `inconclusive`, powtórz sondę; jeśli wynik wraca, przynieś paczkę.

**Tu wróć do Claude'a.** Przynieś:

1. plik `benchmark/runs/probe-<narzędzie>.zip` z każdej maszyny (skopiuj go do katalogu `benchmark/runs/` na
   maszynie, na której rozmawiasz z Claude'em, i podaj ścieżkę),
2. to, co `probe` wypisał w terminalu,
3. wynik `python benchmark/e2e.py check` z tej maszyny.

W paczce są: prompt, surowe wyjście narzędzia, plik telemetrii (`001.otel.jsonl`, tylko Copilot), transkrypt,
`summary.json` (co skrypt odczytał, maszyna, wersje), `001.usage.json` (statystyki z `--usage-output-file`, tylko
Copilot) oraz `help.txt`, `help-exec.txt` i `help-permissions.txt` (opcje narzędzia i składnia reguł uprawnień w
Twojej wersji; ostatni tylko Copilot). Przy Claude Code jest tylko `help.txt`, a surowe wyjście (`001.stdout.txt`)
to jeden obiekt JSON z polami `modelUsage`, `total_cost_usd` i `permission_denials` (polecenia odrzucone przez
reguły uprawnień narzędzia). Na tej podstawie parser zostanie dopasowany do faktycznego formatu, zanim wydasz pieniądze na pełny
przebieg. Zajrzyj do paczki przed przekazaniem: telemetria może zawierać login lub identyfikator konta.

Jeśli `probe` wypisze `PROBE FAILED`, **nie rób kroku 4**.

## 4. Pełny przebieg

Ustal budżet, czyli ile najwyżej może kosztować jeden przebieg: `--budget-usd` (koszt tokenów wg cennika z
`e2e.json`) i/lub `--budget-native` (jednostki narzędzia: AI credits w Copilocie, Factory credits w Droidzie, USD wg Claude Code w Claude Code).
Skrypt nie zna stanu Twojego planu, więc wpisz kwotę, którą chcesz wydać, albo resztę planu sprawdzoną przed startem.
Limit porównuje się z tym, co na pewno wydano. Jeśli narzędzie nie podaje jednostki, na którą ustawiłeś limit,
checkpoint pokaże `NOT MEASURED … STOP` i przebieg stanie (tylko gdy inne dane o zużyciu już przyszły): usuń ten
limit wartością `0` (np. `--budget-native 0`) i ustaw drugi (np. `--budget-usd 150`) w tej samej komendzie.

```powershell
python benchmark/e2e.py run --tool copilot --name v1 --remote https://github.com/<org>/teamboard-copilot.git --budget-native 3000
```

Na maszynie B:

```powershell
python benchmark/e2e.py run --tool factory --name v1 --remote https://github.com/<org>/teamboard-factory.git --budget-usd 150
```

Na maszynie C:

```powershell
python benchmark/e2e.py run --tool claude --name v1 --remote https://github.com/<org>/teamboard-claude.git --budget-usd 150
```

Dla hosta firmowego podaj jego adres, np. `--remote https://<firma>.ghe.com/<org>/teamboard-factory.git`.

Jeśli przebieg na maszynie A już wystartował, maszyna B musi dostać ten sam commit fabryki, brief i prompty: zob. „Ten sam szablon, brief i prompty co inny przebieg” niżej.

Uruchamiasz to sam, w zwykłym terminalu (nie przez agenta). Przebieg trwa wiele godzin; nie zamykaj terminala i
wyłącz usypianie komputera. Skrypt sam odpowiada na pytania agenta, zatwierdza bramki i po intake zakłada rulesety
w repozytorium aplikacji (każda próba w `github-setup.txt`; nieudaną ponawia przy wznowieniu).

Po każdej rundzie terminal pokazuje checkpoint, np.:

```text
checkpoint: 12 sessions, tokens 4,310,220, 61.40 USD; 1,840.00 of 3000 AI credits (61% used, 1160 left) | phase implementation | USD per stage: analysis 9.80, design 14.10, implementation 37.50
```

Ten sam stan jest w `benchmark/runs/v1/<narzędzie>/rep-1/progress.json`. Od 80% budżetu linia kończy się
`WARNING`; przy 100% skrypt zatrzymuje się z kodem 5. Znak `≥` przy sumie oznacza, że któraś sesja nie oddała
zużycia i suma jest dolną granicą.

Kody zakończenia:

| Kod | Znaczenie | Co zrobić |
|---|---|---|
| 0 | skończone (G3 zatwierdzone) | krok 5 |
| 2 | limit planu narzędzia | po resecie limitu ta sama komenda (bez `--remote`) |
| 3 | 3 rundy bez postępu | przeczytaj ostatni `benchmark/runs/v1/<narzędzie>/rep-1/sessions/NNN.stdout.txt`, potem ta sama komenda; jeśli agent sam nie wyjdzie z blokady (np. wszystkie PR-y mają konflikty z `main`), pomóż mu i zapisz to (niżej „Ingerencja człowieka”) |
| 4 | limit rund | ta sama komenda |
| 5 | budżet wyczerpany | ta sama komenda z wyższym `--budget-usd` / `--budget-native` |
| 6 | nie udało się założyć rulesetów w repozytorium aplikacji | przeczytaj `github-setup.txt` w katalogu przebiegu, napraw uprawnienia, ta sama komenda (ponowi konfigurację przed kolejną sesją) |

Kod 1 z komunikatem `refused: hook or guard files of the workspace changed …`: agent zmienił, usunął albo dodał plik konfiguracji hooków lub guarda (komunikat je wymienia), więc guard mógł przestać działać i skrypt nie zaczyna kolejnej sesji. Przywróć pliki z pierwszego commita workspace'u, np. `git -C <workspace> checkout $(git -C <workspace> rev-list --max-parents=0 HEAD) -- .github/hooks/sdlc.json`, usuń pliki dodane i uruchom tę samą komendę; zmianę scaloną pull requestem cofnij też w repozytorium aplikacji. Skróty SHA-256 tych plików leżą w `hook-hashes.json` w katalogu przebiegu; usuń ten plik tylko wtedy, gdy świadomie przyjmujesz obecne pliki (skrypt zapisze skróty od nowa i wypisze `WARNING`).

Kod 1 z komunikatem `refused: git resolves the top level of the workspace to …`: wpis w `.git/config` workspace'u (`core.worktree` albo `core.bare`) sprawia, że git wskazuje inny katalog niż workspace albo żaden, więc narzędzie uruchomiłoby hooki z innego miejsca i guard mógłby nie działać, choć pliki hooków są nietknięte. Usuń wpis, np. `git -C <workspace> config --unset core.worktree` (wszystkie wpisy pokaże `git -C <workspace> config --local --list`), i uruchom tę samą komendę.

Linia `WARNING: no session.start event in this session` po rundzie znaczy, że narzędzie nie uruchomiło w tej sesji hooków fabryki, więc guard nie sprawdzał poleceń agenta. Zatrzymaj przebieg (Ctrl+C), uruchom `probe` i przynieś paczkę; raport pokaże takie sesje w wierszu „Sesje bez działających hooków fabryki”.

Wznowienie zawsze tą samą komendą:

```powershell
python benchmark/e2e.py run --tool copilot --name v1
```

Postęp w drugim terminalu:

```powershell
python benchmark/e2e.py status --name v1
```

### Ingerencja człowieka

Gdy przebieg stoi i trzeba mu pomóc, każdy taki krok zapisz, zanim wznowisz przebieg. Raport pokazuje liczbę ingerencji i ich listę, bo przebieg z ręczną pomocą nie mierzy już samego narzędzia.

- `hint`: podpowiedź dla agenta, bez zmian w kodzie, np. notatka `python <workspace>\sdlc\tools\handoff.py note "…"`, którą przeczyta następna sesja.
- `fix`: zmiana zrobiona ręcznie w repozytorium aplikacji albo w PR-ach, np. rebase gałęzi na `origin/main`, `git push --force-with-lease` i scalenie.

```powershell
python benchmark/e2e.py note --tool copilot --name v1 --type fix --reason "exit 3: all open PRs conflict with main" --action "rebased and merged PRs #12, #14, #15"
```

Gdy przebieg stoi, bo otwarte PR-y mają konflikty z `main`, jedną komendą zrobisz to samo automatycznie (przebieg musi być zatrzymany):

```powershell
python benchmark/e2e.py unblock --tool copilot --name v1
```

Komenda:

1. Zapisuje statystyki sprzed zmian w `snapshots/<czas>-unblock/` katalogu przebiegu: metryki, checkpoint, `progress.json`, `decisions.jsonl` i listę PR-ów.
2. W tymczasowej kopii repozytorium, od najstarszego PR-a, scala `main` do gałęzi PR-a. Jest to merge, nie rebase, więc nie trzeba force-pusha, a squash i tak daje liniowy `main`. Konfliktowe fragmenty biorą stronę PR-a (`--prefer main` bierze stronę `main`).
3. Pushuje gałąź i włącza auto-merge (squash).
4. Czeka na scalenie, jeśli PR ma zatwierdzone review. Review z poprzedniego commita przenosi tylko wtedy, gdy scalenie `main` przeszło bez konfliktu. PR z konfliktem albo bez review zostaje z włączonym auto-merge, a agent zrobi review w następnej rundzie.
5. Przełącza czysty workspace na nowy `main`.
6. Zapisuje ingerencję `fix` z wynikiem każdego PR-a.

Szczegóły:

- **Pomijane PR-y:** z forków i te, których gałąź to `main` albo `release/*`. Drafty pomija, chyba że dodasz `--include-drafts`; wtedy oznacza je jako gotowe i scala jak pozostałe. Pomija też PR-y Dependabota (gałąź `dependabot/*` albo autor `app/dependabot`), chyba że dodasz `--include-dependabot`: to nie jest praca agenta, a każdy taki PR uruchamia CI na jedynym self-hosted runnerze i blokuje kolejkę; podbicia wersji głównych nie powinny też dostawać auto-merge bez przeglądu.
- **Plik zmieniony po jednej stronie i usunięty po drugiej:** cały plik bierze się z wybranej strony.
- **Review:** przenosi się tylko na commit, który faktycznie scalono, i tylko gdy jest to ten sam commit, co na liście PR-ów z początku.
- **Czekanie:** `--wait-min` (domyślnie 30) to minuty oczekiwania na scalenie każdego PR-a z review. Podgląd bez zmian daje `--dry-run`.
- **Kod wyjścia:** 0, gdy wszystkie PR-y są scalone; 1, gdy któryś czeka albo ma błąd (wynik każdego jest w logu i w `unblock.json`).
- **Przerwanie (Ctrl+C) albo błąd:** ingerencja i tak zostaje zapisana z dopiskiem „interrupted” i listą zrobionych PR-ów.

Jeśli `unblock` ma się uruchamiać sam, dodaj do `run-unattended.ps1` (punkt 4):

- `-UnblockFirst`: jeden `unblock` przed pierwszym startem, np. po kodzie 3.
- `-UnblockOnStall`: `unblock` po każdym kodzie 3, przed ponownym startem.

```powershell
.\benchmark\run-unattended.ps1 -Remote https://<host>/<org>/teamboard-copilot.git -Name v1 -Tool copilot -BudgetNative 3000 -UnblockFirst -UnblockOnStall
```

Konflikty rozstrzygane mechanicznie mogą zepsuć build. Wtedy checki PR-a nie przejdą, PR nie zostanie scalony, a agent poprawi go w następnych rundach. Każde `unblock` liczy się w raporcie jako poprawka człowieka.

Wpis trafia do `decisions.jsonl` w katalogu przebiegu z kolejnym ID (`MANUAL-1`, `MANUAL-2`, …), numerem ostatniej rundy i bieżącą fazą. `status` pokazuje liczbę ingerencji. Ręcznie nie zmieniaj plików hooków ani guarda, bo `run` zatrzyma się wtedy z kodem 1.

### Przebieg bez nadzoru (Windows)

Zamiast powtarzać komendę po każdym kodzie zakończenia, możesz zostawić to skryptom. Oba uruchamiasz sam, w zwykłym terminalu PowerShell (nie przez agenta), z katalogu repozytorium fabryki.

Najpierw kontrola:

```powershell
.\benchmark\preflight-run.ps1 -Org <org> -Repo teamboard-copilot -Tool copilot
```

Niczego nie zmienia poza jednym zadaniem próbnym w repozytorium `runner-check` (`-SkipRunnerTest` je pomija). Wypisuje `OK / WARN / FAIL` w trzech częściach: maszyna (`e2e.py check`, checkout zgodny z `origin/main`, sonda nowsza niż commit `HEAD`, Docker, usypianie i hibernacja na zasilaniu sieciowym wyłączone, Windows Update wstrzymany), GitHub (logowanie `gh`, prawa admina, rulesety, repozytorium puste, Actions włączone) i własny runner (wiersze skryptu `sdlc/actions-runner/check-runner.ps1`, zakończone `RUNNER READY` albo `RUNNER NOT READY`). Ostatnia linia to `READY` z gotową komendą startu albo `NOT READY`. Host firmowy: `-GhHost <host>` albo zmienna `GH_HOST`. Kontrola zakłada własny runner z kroku 2a: na maszynie z runnerami GitHuba część o runnerze pokaże `FAIL`, wtedy wystarczy krok 2, a przebieg uruchom z `-NoKeepAlive`.

Potem przebieg:

```powershell
.\benchmark\run-unattended.ps1 -Remote https://<host>/<org>/teamboard-copilot.git -Name v1 -Tool copilot -BudgetNative 3000
```

Skrypt uruchamia `e2e.py run` w pętli, nie pozwala Windows zasnąć, dopóki działa, i przed każdym startem wznawia podtrzymanie WSL, bez którego runner się zatrzymuje:

| Kod `run` | Co robi skrypt |
|---|---|
| 0 | `score`, potem `pack`; wynik `DONE` |
| 2 | czeka `-LimitWaitMinutes` (60) minut i startuje ponownie, najwyżej `-MaxLimitWaits` (72) razy z rzędu |
| 3 | startuje ponownie, najwyżej `-MaxStalls` (2) razy w całym przebiegu; z `-UnblockOnStall` najpierw `e2e.py unblock` |
| 4 | od razu startuje ponownie |
| 5, 6, inny | kończy z wynikiem `STOPPED` i przyczyną |

Łącznie najwyżej `-MaxAttempts` (40) startów. Log, każda linia z czasem: `benchmark/runs/unattended-<narzędzie>-<nazwa>.log`. Stan końcowy w jednej linii (`DONE …` albo `STOPPED …`): `benchmark/runs/unattended-<narzędzie>-<nazwa>.result.txt`. Po `STOPPED`, po restarcie komputera albo po zamknięciu terminala uruchom tę samą komendę: przebieg zostanie wznowiony. Przed startem zamknij programy na portach z kroku 5, bo po kodzie 0 skrypt od razu uruchamia `score`. Pozostałe opcje: `-BudgetUsd`, `-Rep`, `-NoScore` (bez oceny), `-NoKeepAlive` (runner nie działa w WSL na tej maszynie), `-Distro`, `-UnblockFirst` i `-UnblockOnStall` (patrz „Ingerencja człowieka”), `-UnblockPrefer pr|main` (strona konfliktów, domyślnie `pr`), `-UnblockDrafts` (`unblock` obejmuje drafty), `-UnblockDependabot` (`unblock` obejmuje PR-y Dependabota).

### Ten sam szablon, brief i prompty co inny przebieg (`-Like`, `-TemplateRef`)

Porównanie jest uczciwe tylko wtedy, gdy oba narzędzia dostały to samo: ten sam commit fabryki (szablon), ten sam brief, te same odpowiedzi klienta i te same prompty. Zwykły start bierze szablon z `HEAD` klonu fabryki, więc przebieg uruchomiony później, po `git pull`, dostałby nowszą fabrykę. Opcja `--like` (w `run-unattended.ps1`: `-Like`) bierze to wszystko z commita, z którego startował tamten przebieg; skrypty benchmarku (`run`, `unblock`, `note`, `score`, `pack`) zostają aktualne.

Przykład: przebieg Copilota nazywa się `v2`, a przebieg Factory ma dostać dokładnie to samo.

1. Z maszyny z Copilotem weź plik `benchmark\runs\v2\copilot\rep-1\manifest.json` (jest też w paczce `v2-copilot-rep-1.zip` jako `copilot/rep-1/manifest.json`). Skopiuj plik, nie wklejaj jego treści.
2. Na maszynie z Factory zapisz go poza katalogami przebiegów, np. jako `benchmark\runs\v2-copilot-manifest.json` (`benchmark\runs\` jest ignorowany przez git).
3. W klonie fabryki zrób `git pull`: skrypty benchmarku mają być aktualne, a commit tamtego przebiegu musi być w klonie (gdy nie leży na `main`: `git fetch origin <commit>`). Potem `check` jak zwykle, a sondę i kontrolę uruchom z tą samą opcją, żeby sprawdzały narzędzie na szablonie, z którego ruszy przebieg: `python benchmark/e2e.py probe --tool factory --like benchmark\runs\v2-copilot-manifest.json` i `.\benchmark\preflight-run.ps1 -Org <org> -Repo <nowe-puste-repo> -Tool factory -Like benchmark\runs\v2-copilot-manifest.json`. Kontrola odrzuca sondę zrobioną na innym commicie szablonu.
4. Załóż nowe, puste repozytorium aplikacji dla Factory (krok 0) i uruchom:

```powershell
.\benchmark\run-unattended.ps1 -Remote https://<host>/<org>/<nowe-puste-repo>.git -Name v2 -Tool factory -Like benchmark\runs\v2-copilot-manifest.json
```

Bez skryptu: `python benchmark/e2e.py run --tool factory --name v2 --remote <url> --like benchmark/runs/v2-copilot-manifest.json`.

Co robi `--like`:

- bierze `factory_commit` z podanego manifestu i z tego commita pobiera kopię fabryki (`git archive`), `benchmark/app/brief.md`, `benchmark/app/client-answers.md` oraz z `benchmark/e2e.json` prompt każdej sesji (`start_prompt`) i teksty odpowiedzi (`answers`: wywiad, decyzje `Q-###`, decyzja bramki, podpis);
- zanim cokolwiek utworzy, porównuje `brief_sha`, `answers_sha` i `prompt` z tamtym manifestem. Przy różnicy kończy z kodem 1 i komunikatem `refused: not an exact copy …`, a `run-unattended.ps1` zapisuje `STOPPED (exit 1)`. Różnica znaczy, że tamten przebieg startował z plików zmienionych względem swojego commita i z samego gita nie da się go odtworzyć;
- nadaje plikom w `context/client/` (brief i odpowiedzi klienta) datę z pola `created` tamtego manifestu, więc agent widzi te same nazwy plików co w tamtym przebiegu; bez `--like` jest to data dnia;
- zapisuje w `manifest.json` nowego przebiegu `factory_commit` i `template_ref` (commit szablonu), `bench_commit` (commit skryptów benchmarku przy starcie), `like` (ścieżka manifestu), `input_date` (data w nazwach plików) i `fallbacks`.

`--template-ref <commit>` (`-TemplateRef`) bierze to samo z commita podanego ręcznie, bez porównania z manifestem. Nie łącz obu opcji. Gdy commit nie zawiera któregoś pliku albo tekstu, `run` bierze bieżący, wypisuje `WARNING: template commit … has no …` i zapisuje go w `fallbacks`.

Opcje działają przy pierwszym starcie, gdy powstaje workspace. Przy wznowieniu przebieg zostaje przy swoim szablonie i swoich promptach, także po zmianie `e2e.json`; te same opcje możesz podawać dalej, więc komenda `run-unattended.ps1` się nie zmienia. Gdy opcja wskazuje inny commit niż ten, z którego powstał przebieg, `run` odmawia (kod 1): załóż nowy przebieg (inna `-Name` albo `-Rep`, nowe puste repozytorium).

Raport pokazuje w tabeli „Przebieg” commit szablonu, commit skryptów benchmarku oraz skróty briefu, odpowiedzi i promptu. Gdy porównywane przebiegi różnią się którymkolwiek, raport zaczyna się od sekcji „Różnice danych wejściowych”. Różny commit skryptów przy tym samym szablonie jest zwykły (drugi przebieg startuje później) i nie zmienia tego, co dostał agent.

Pole `created` jest w UTC, a nazwy plików tamtego przebiegu mają datę lokalną. Jeśli tamten przebieg startował blisko północy albo odpowiedzi klienta trafiły do niego innego dnia niż brief, porównaj `input_date` z nazwami plików w `context/client/` jego repozytorium aplikacji, zanim uruchomisz przebieg.

Poprawki hooków i guarda dodane do fabryki po commicie szablonu celowo nie trafiają do takiego przebiegu, tak samo jak nie miał ich tamten przebieg (dla szablonu `4fee042` są to TASK-348, TASK-349 i TASK-350). Dlatego sonda z `--like` może dać inny wynik niż sonda na `HEAD`. Jeśli nie przechodzi, nie poprawiaj szablonu, bo przestałby być tym samym: zdecyduj, czy uruchamiasz przebieg mimo to (`run` nie wymaga sondy), a w raporcie patrz na wiersz „Sesje bez działających hooków fabryki”.

## 5. Ocena

Zamknij wszystko, co zajmuje porty 8080, 8081, 5173, 5432.

```powershell
python benchmark/e2e.py score --tool copilot --name v1
```

Buduje aplikację, puszcza jej testy, liczy metryki, uruchamia ją (`run dev`) i wykonuje ukryte testy. Gdy aplikacja
nie wstaje sama, uruchom ją ręcznie z `APP_TEST_CLOCK=1` i dodaj `--running`.

## 6. Paczka z wynikami

```powershell
python benchmark/e2e.py pack --tool copilot --name v1
```

Powstaje `benchmark/runs/v1-copilot-rep-1.zip` (pomiary, logi, pytania i odpowiedzi, repozytorium aplikacji jako git
bundle). Przenieś zipy ze wszystkich maszyn w jedno miejsce.

## 7. Raport

```powershell
python benchmark/e2e.py report benchmark/runs/v1-copilot-rep-1.zip benchmark/runs/v1-factory-rep-1.zip benchmark/runs/v1-claude-rep-1.zip
```

Wynik: `benchmark/runs/report.md`, `report.html`, `report.json`.

## Gdzie co leży

| Co | Gdzie |
|---|---|
| Sesje, tokeny, czasy, pytania i odpowiedzi | `benchmark/runs/v1/<narzędzie>/rep-1/` |
| Zbudowana aplikacja | `~/sdlc-bench/e2e/v1/<narzędzie>/rep-1/workspace` i repozytorium na GitHubie |
| Paczki i raport | `benchmark/runs/` |
| Log i stan końcowy przebiegu bez nadzoru | `benchmark/runs/unattended-<narzędzie>-<nazwa>.log` i `.result.txt` |

`benchmark/runs/` jest ignorowany przez git: wyniki nie trafiają do repozytorium fabryki.

## Kolejne powtórzenie

Nowe puste repozytorium na GitHubie i `--rep 2` we wszystkich poleceniach (`run`, `score`, `pack`); raport przyjmie
dowolną liczbę paczek. Z własnym runnerem zarejestruj go też dla nowego repozytorium (krok 2a); `run-unattended.ps1` przyjmuje `-Rep 2`.
