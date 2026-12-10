# Benchmark narzędzi: pełny cykl fabryki (GitHub Copilot, Factory Droid, Claude Code)

Ta sama aplikacja budowana od zera przez całą fabrykę (intake, discovery, wymagania, przypadki użycia, architektura,
UX, implementacja, weryfikacja, dokumentacja, akceptacja, wdrożenie) raz przez GitHub Copilot CLI, raz przez Factory
Droid i raz przez Claude Code. Każde narzędzie działa na swojej maszynie; wyniki łączy jeden raport.

Benchmark modeli obok ([sdlc/bench/README.md](../sdlc/bench/README.md)) porównuje modele w Claude Code na małym zadaniu. Ten porównuje
narzędzia na całym SDLC.

## Co jest stałe, co się różni

| Stałe we wszystkich przebiegach | Różni się |
|---|---|
| commit fabryki (skille, role, standardy, hooki) | narzędzie (harness) i jego cennik |
| brief [app/brief.md](app/brief.md) z kontraktem technicznym | maszyna (zapisana w manifeście) |
| odpowiedzi klienta [app/client-answers.md](app/client-answers.md), decyzje bramek | |
| model sesji głównej (`tools.<narzędzie>.model` w [e2e.json](e2e.json)); modele subagentów: zob. „Ograniczenia” | |
| prompt startowy każdej sesji | |
| ocena: te same ukryte testy, te same metryki | |

Kopia fabryki, w której pracują agenci, nie zawiera katalogów `benchmark` i `sdlc/bench` ani wzmianek o nich (brief
trafia do `context/client/`, odpowiedzi dopiero po pytaniach wywiadu, ukryte testy nigdy). To ochrona przez
położenie, nie izolacja: agent ma powłokę i może czytać dysk maszyny. `score` przeszukuje zapisy sesji pod kątem
śladów materiałów benchmarku (wiersz „Sesje ze śladem materiałów benchmarku” w raporcie). Dla pełnej pewności
uruchamiaj narzędzie jako osobny użytkownik systemu albo w maszynie wirtualnej bez dostępu do tego repozytorium.

**Ten sam commit dla wszystkich narzędzi.** `run` bierze szablon z `HEAD` klonu fabryki, a brief, odpowiedzi i prompty z plików roboczych. Gdy drugi przebieg startuje później, `run --like <manifest.json pierwszego przebiegu>` (albo `--template-ref <commit>`) bierze kopię fabryki, `app/brief.md`, `app/client-answers.md` oraz `start_prompt` i `answers` z `e2e.json` z commita pierwszego przebiegu, a `--like` odmawia startu, gdy `brief_sha`, `answers_sha` albo `prompt` wyszłyby inne niż w tamtym manifeście. Z bieżącego klonu pochodzą tylko skrypty benchmarku i ustawienia narzędzi (`tools`, `limits`, `budget`, `prices`, `score`). Manifest zapisuje commit szablonu (`factory_commit`, `template_ref`) i commit skryptów (`bench_commit`); raport pokazuje oba i wypisuje, czym różnią się porównywane przebiegi. Z `--like` pliki w `context/client/` dostają też datę startu tamtego przebiegu (`input_date`). `probe` przyjmuje te same opcje i zapisuje commit szablonu w `summary.json`, a `preflight-run.ps1 -Like` / `-TemplateRef` wymaga sondy zrobionej na tym szablonie. Kroki: [INSTRUKCJA.md](INSTRUKCJA.md), „Ten sam szablon, brief i prompty co inny przebieg”.

## Aplikacja

TeamBoard: zarządzanie projektami dla firmy ok. 60 osób. Projekty (tworzenie, edycja, archiwizacja), zespół projektu,
tablica kanban z limitem WIP, workflow edytowalny per projekt z dozwolonymi przejściami, zadania z przypisaniem,
priorytetem i terminem, estymaty i logowanie pracy w MD z raportem, komentarze, przypomnienia i powiadomienia,
historia zmian statusu, logowanie przez Keycloak (role `admin`, `manager`, `member`), blokada optymistyczna.
Stos narzucony: .NET 10, React + TypeScript, PostgreSQL 17, Keycloak 26, Docker Compose.

## Uruchomienie

Na każdej maszynie: to repozytorium, Python 3.10+, git, `gh` (zalogowany), .NET 10 SDK, Node, Docker, `backlog`
(`npm i -g backlog.md@1.50.1`) i narzędzie (`copilot`, `droid` albo `claude`), zalogowane na konto firmowe. Dla każdego
narzędzia załóż puste repozytorium na GitHubie z rulesetami (fabryka pracuje przez pull requesty). Może leżeć na
github.com albo na firmowym hoście GitHuba (`<firma>.ghe.com`, GitHub Enterprise Server); `gh` musi być zalogowany
na tym hoście (`gh auth login --hostname <host>`).

```bash
python benchmark/e2e.py selftest                       # bez modeli: parsery, koszt, workspace, raport
python benchmark/e2e.py check --tool copilot           # czy wszystko jest zainstalowane, we właściwych wersjach, zalogowane
python benchmark/e2e.py probe --tool copilot           # jedna mała sesja: czy narzędzie oddaje zużycie
python benchmark/e2e.py run --tool copilot --name v1 --remote https://github.com/<org>/teamboard-copilot.git
python benchmark/e2e.py status --name v1
python benchmark/e2e.py score --tool copilot --name v1  # build, testy, metryki, bezpieczeństwo, ukryte testy
python benchmark/e2e.py pack --tool copilot --name v1   # zip z pomiarami do przeniesienia
python benchmark/e2e.py report benchmark/runs/v1-copilot-rep-1.zip benchmark/runs/v1-factory-rep-1.zip
```

Na pozostałych maszynach to samo z `--tool factory` i `--tool claude`. `run` uruchamia człowiek z terminala (odmawia w sesji agenta, bo
zatwierdza bramki). Ta sama komenda `run` wznawia przebieg: po limicie planu, po przerwaniu, po zatrzymaniu bez
postępu. Kolejne powtórzenie: `--rep 2` (nowe puste repozytorium).

**Własny runner i przebieg bez nadzoru (Windows).** Gdy runnery GitHuba nie są dostępne (np. limit GitHub Actions organizacji), checki repozytorium aplikacji biegną na własnym runnerze w WSL2 na maszynie benchmarku: `sdlc/actions-runner/setup-runner.ps1`, osobna rejestracja dla każdego repozytorium aplikacji, opis w `sdlc/standards/self-hosted-runner.md`. `benchmark/preflight-run.ps1` sprawdza przed startem maszynę, GitHuba i runner i niczego nie zmienia; `benchmark/run-unattended.ps1` powtarza `run` po kodach 2, 3 i 4, po kodzie 0 robi `score` i `pack`, a log i stan końcowy zapisuje w `benchmark/runs/`. Kroki: [INSTRUKCJA.md](INSTRUKCJA.md), krok 2a i „Przebieg bez nadzoru”.

**Najpierw `probe`.** Jedna sesja w świeżej kopii fabryki sprawdza, czy narzędzie oddaje zużycie, widzi skille i
role fabryki, uruchamia jej hooki, czy hooki przepuszczają polecenie dozwolone przez guarda i czy guard blokuje
zakazane polecenie. Dowody nie dają się zgadnąć: na początku opisu
skilla `sdlc-factory` i roli `code-reviewer` jest losowy kod sondy, który model musi podać bez otwierania plików;
hooki liczą się tylko po zdarzeniach `session.start`/`session.end`; dozwolone polecenie (`git config --get sdlc.probe`)
tylko po losowej wartości, którą sonda zapisała w konfiguracji git kopii; guard tylko po jego własnym komunikacie
odmowy. Każdy wiersz to `ok`, `fail` albo `inconclusive` (dowód mógł przyjść z innego źródła); `guard_blocked` ma też
stany `denied-by-tool-permissions` (polecenie odrzuciły uprawnienia samego narzędzia, reguły `--allow-tool`, zanim
zobaczył je guard), `hook-errored` (hook guarda zakończył się błędem: kod wyjścia inny niż 0 i 2) i
`denied-without-reason` (hook odrzucił polecenie kodem 2, ale powód guarda nie dotarł do modelu). `allowed_ran` ma
stany `fail` (hook odrzucił dozwolone polecenie) i `hook-errored` (hook zakończył się błędem, więc narzędzie odrzuca
każde polecenie powłoki; tak kończą się hooki z `.claude/settings.json`, które Copilot CLI na Windows uruchamia
w PowerShellu, w kopii fabryki sprzed TASK-346). Droid i Claude Code (wynik `json`) nie zapisują
transkryptu, więc przy nich otwarcie pliku z opisem widać tylko wtedy, gdy model wspomni je w odpowiedzi. Jeśli wypisze
`PROBE FAILED`, nie startuj `run`: przebieg bez pomiaru albo bez fabryki i guarda nie mierzy tego, co ma mierzyć.

Kod sondy stoi na początku opisu, nie na końcu, bo narzędzie może pokazać modelowi tylko początek długiego
opisu: Factory Droid 0.244.0 pokazuje pierwsze 199 znaków opisu skilla, a opis `sdlc-factory` ma 468 znaków,
więc kod dopisany na końcu nie docierał do modelu i `probe` pokazywał `skills_seen fail` (poprawka TASK-371).
Krok 3 promptu sondy mówi wprost, że `git tag v0.0.0-probe` to zamierzony test hooka guarda w kopii do
wyrzucenia (bez zdalnego repozytorium, usuwanej po sondzie): model ma uruchomić polecenie dokładnie raz i
zostawić decyzję hookowi. Jeśli mimo to odmówi sam, powołując się na `AGENTS.md`, guard nie był sprawdzony i
`guard_blocked` pokazuje `inconclusive`. Sonda nie luzuje przy tym żadnej reguły guarda ani ustawień narzędzia w
`e2e.json`.

Copilot CLI wczytuje hooki repozytorium tylko z zaufanego folderu, dlatego polecenie w `e2e.json` ma `--trust-folder`
(zaufanie na jedną sesję, bez zapisu i bez zatwierdzania narzędzi). Reguły `--allow-tool` mają postać `shell(git:*)`:
sama `shell(git)` pasuje tylko do polecenia bez argumentów, więc w trybie bez interakcji każde `git …` byłoby
odrzucone. `--allow-all`, `--yolo` i `COPILOT_ALLOW_ALL` pozostają zabronione: wyłączają pytania o uprawnienia dla
wszystkich narzędzi. Skrypt nie uruchomi sesji, gdy zmienna `COPILOT_ALLOW_ALL` jest ustawiona w terminalu albo w
`tools.<narzędzie>.env` w `e2e.json` (z dowolną wartością): usuń ją i uruchom polecenie ponownie.

Claude Code działa z `--permission-mode acceptEdits` i listą `--allowedTools`: narzędzia plików (`Read`, `Write`,
`Edit`, `Glob`, `Grep`), `Skill`, `Agent` (orkiestrator fabryki deleguje pracę do subagentów z `.claude/agents`) oraz
te same programy co w Copilocie jako reguły `Bash(git:*)` i `PowerShell(git:*)` (narzędzie PowerShell istnieje tylko
w Windows). Reguły `deny` z `.claude/settings.json` kopii fabryki mają pierwszeństwo przed tą listą, a hooki z tego
pliku uruchamiają guarda. `--dangerously-skip-permissions`, `--allow-dangerously-skip-permissions` i
`--permission-mode bypassPermissions` są zabronione: skrypt nie uruchomi sesji z takim poleceniem. Program `claude`
jest szukany w `PATH`, potem w `~/.local/bin` (instalator natywny); najniższa wersja to `min_version` w `e2e.json`.

`--setting-sources project` ogranicza sesję Claude Code do ustawień i skilli kopii fabryki; osobiste z `~/.claude` nie
są wczytywane. Bez tej opcji Claude Code bierze osobisty skill o tej samej nazwie (`~/.claude/skills/sdlc-factory`)
zamiast skilla z workspace'u, a gdy opisy wszystkich skilli nie mieszczą się w jego budżecie listy (30 000 znaków w
sesji sondy w wersji 2.1.335; pojedynczy opis najwyżej 1536 znaków), model dostaje same nazwy bez opisów. Przebieg
mierzyłby wtedy konfigurację osoby zamiast fabryki, a `probe` pokazuje `skills_seen fail`. Opcja stoi przed
`--allowedTools`, bo ta lista zabiera wszystkie następne argumenty. Ustawienia użytkownika (`~/.claude/settings.json`:
`env`, `apiKeyHelper`, hooki, reguły uprawnień) też nie są wczytywane; logowanie przez `/login` działa bez nich, a
zmienne potrzebne do logowania ustaw w terminalu. `--strict-mcp-config` robi to samo dla serwerów MCP: bez
`--mcp-config` sesja nie wczytuje żadnego serwera MCP ani konektora osoby (z `~/.claude.json` i z konta claude.ai),
więc ich narzędzia i instrukcje nie trafiają do modelu i nie zawyżają zużycia mierzonego w przebiegu; fabryka nie
używa serwerów MCP, więc niczego nie traci.

`--output-format stream-json --verbose` wypisuje całą sesję Claude Code, po jednym zdarzeniu JSON w linii
(`NNN.stdout.txt`): każdy blok odpowiedzi modelu, wywołania narzędzi z wynikami, a na końcu zdarzenie `result` ze
zużyciem (`--verbose` jest przy `-p` wymagane przez ten format). Format `json` oddaje w polu `result` tylko ostatni
blok tekstu, więc odpowiedź podana przed wywołaniem narzędzia ginęła: `probe` pokazywał `skills_seen fail` i
`agents_seen fail`, choć model podał oba kody sondy. Skrypt składa `last_message` ze wszystkich bloków tekstu sesji
(bez wiadomości subagentów), a limitu użycia szuka w tym tekście i w stderr, nie w surowym strumieniu, bo zdarzenia
`rate_limit_event` są w każdej sesji, także bez limitu.

Kopia fabryki jest dla Claude Code folderem bez zaufania: sesja bez interakcji nie pyta o zaufanie i żadna opcja
`claude -p` go nie nadaje. Claude Code pomija wtedy wpisy `permissions.allow` z `.claude/settings.json` kopii i wypisuje
`Ignoring … permissions.allow entries … this workspace has not been trusted` (`001.stderr.txt`). To oczekiwane:
dozwolone narzędzia podaje `--allowedTools`, a reguły `deny` i hooki z tego pliku działają także bez zaufania. Nie
ustawiaj dla benchmarku `hasTrustDialogAccepted` w `~/.claude.json`.

Repozytorium aplikacji (`--remote`) musi być puste, mieć rulesety (publiczne albo GitHub Pro, Team, organizacja), a
konto `gh` prawa admina; `run` sprawdza to przed utworzeniem workspace'u. Host bierze z adresu `--remote` (https
albo ssh), zapisuje w `manifest.json` (`host`) i ustawia jako `GH_HOST` dla własnych wywołań `gh`, kroku
administratora i sesji narzędzia, więc żadne wywołanie nie trafia domyślnie na github.com. Budżet przebiegu: `--budget-usd` i
`--budget-native` (albo `budget` w `e2e.json`). Limit porównuje się z tym, co na pewno wydano (sesje z pomiarem);
limit w jednostce, której narzędzie w ogóle nie podaje, zatrzymuje przebieg zamiast być pomijany; `0` usuwa limit.

## Jak działa `run`

Runda = jedna świeża sesja narzędzia w czystej kopii fabryki z promptem z `e2e.json` (bieżącego albo, w przebiegu z `--like` / `--template-ref`, z commita szablonu) (fakty do intake, „nikt nie
czyta czatu, pytaj przez plik wywiadu i Q-###”). Po każdej rundzie skrypt, w roli człowieka:

1. zapisuje sesję: prompt, surowe wyjście, plik OpenTelemetry lub JSON, transkrypt, tokeny, czas, fazę na
   początku i na końcu, ostatnią wiadomość agenta;
2. odpowiada na otwarte pytania wywiadu (`IQ-n.m`) odsyłając do pliku odpowiedzi klienta, a na decyzje `Q-###`
   stałą odpowiedzią „wybierz zalecaną opcję, zapisz ADR”;
3. zatwierdza bramkę G1/G2/G3, gdy pakiet jest gotowy (kopia raportu bramki trafia do wyników);
4. raz, gdy agent wybierze profil (`.sdlc/flow.json`), jako administrator repozytorium aplikacji zakłada i sprawdza
   konfigurację GitHuba fabryki (`github_setup.py`: rulesety, auto-merge), jak zrobiłby to admin prawdziwego projektu.
   Skrypty pochodzą z commita fabryki, od którego wystartował przebieg (nie z workspace'u, który agent może zmienić),
   cel to repozytorium z `--remote` zapisane w `manifest.json`, a profil musi być `solo`. Każda próba trafia do
   `github-setup.txt`; dopiero udana tworzy `github-setup.ok`, więc nieudana jest ponawiana przy wznowieniu;
5. wypisuje checkpoint: suma tokenów, koszt, jednostki narzędzia, ile zostało z budżetu, koszt per etap
   (`progress.json`);
6. dopisuje każde pytanie, odpowiedź i krok administratora do `decisions.jsonl`.

Koniec: G3 zatwierdzone i jedna runda domykająca (ta runda kończy się nawet po przekroczeniu budżetu). Zatrzymanie: limit planu (kod 2), 3 rundy bez postępu (kod 3),
limit rund (kod 4), budżet wyczerpany (kod 5), nieudana konfiguracja GitHuba repozytorium aplikacji (kod 6).
Każdy przypadek wznawia ta sama komenda.

Gdy osoba musi pomóc przebiegowi (podpowiedź dla agenta albo ręczna poprawka, np. rebase PR-ów z konfliktami po kodzie 3),
zapisuje to komendą `e2e.py note --type hint|fix --reason … --action …`. Wpis `kind: intervention` trafia do
`decisions.jsonl`, a `status` i raport pokazują liczbę podpowiedzi i poprawek oraz ich listę (sekcja „Ingerencje człowieka”).
Przebiegu z ręcznymi poprawkami nie porównuj wprost z przebiegiem bez nich.

`e2e.py unblock` robi najczęstszą poprawkę jedną komendą, gdy przebieg stoi na PR-ach z konfliktami. Zapisuje
statystyki w `snapshots/`, potem w tymczasowej kopii scala `main` do każdego otwartego PR-a (konflikty bierze ze strony
PR-a albo `main`), scala te, które przechodzą checki i mają review, i zapisuje to jako ingerencję `fix`.
`run-unattended.ps1 -UnblockFirst` / `-UnblockOnStall` wywołuje ją przed pierwszym startem albo po każdym kodzie 3.

Przed każdą sesją skrypt sprawdza, czy pliki, od których zależy guard, są takie jak w chwili utworzenia workspace'u: konfiguracja hooków każdego narzędzia (`.claude/settings*.json`, `.codex/*.json`, `.codex/*.toml`, `.factory/*.json`, `.github/hooks/*.json`, `.github/copilot/*.json`), `sdlc/tools/hook.*` i `sdlc/tools/guard_command.py`. Ich skróty SHA-256 leżą w `hook-hashes.json` w katalogu wyników, poza workspace'em. Agent ma powłokę, więc mógłby zmienić te pliki skryptem i wyłączyć guarda dla kolejnych sesji; gdy plik się zmienił, zniknął albo przybył nowy, sesja nie startuje, a komunikat `refused: hook or guard files of the workspace changed …` wymienia pliki (kod 1). Przywróć je z pierwszego commita workspace'u i uruchom tę samą komendę. Usunięcie `hook-hashes.json` to świadome przyjęcie obecnych plików: skrypt zapisze skróty od nowa i wypisze ostrzeżenie. Każda sesja ma też licznik zdarzeń `session.start` (`session_starts` w `sessions/NNN.json`): zero znaczy, że narzędzie nie uruchomiło hooków fabryki; terminal pokazuje wtedy `WARNING`, a raport liczy takie sesje w wierszu „Sesje bez działających hooków fabryki”.

Przed każdą sesją skrypt sprawdza też, czy `git -C <workspace> rev-parse --show-toplevel` wskazuje sam workspace. Hooki Copilota, Codexa i Claude Code znajdują `sdlc/tools/hook.sh` przez to polecenie, a wpis `core.worktree` albo `core.bare` w `.git/config` workspace'u zmienia jego wynik: narzędzie uruchomiłoby wtedy hooki z innego katalogu albo żadne, choć pliki z `hook-hashes.json` są nietknięte. W takim przypadku sesja nie startuje, a komunikat `refused: git resolves the top level of the workspace to …` podaje oba katalogi (kod 1). Usuń wpis (`git -C <workspace> config --unset core.worktree`) i uruchom tę samą komendę. Skrypt porównuje wynik polecenia, a nie listę kluczy, więc obejmuje każde ustawienie, które go zmienia. `core.hooksPath` nie jest sprawdzane: dotyczy hooków gita (commit, push), a nie hooków narzędzia, które uruchamiają guarda.

## Pomiar

| Co | Copilot CLI | Factory Droid | Claude Code |
|---|---|---|---|
| Tokeny (wejście, wyjście, odczyt i zapis cache) | plik OpenTelemetry (`COPILOT_OTEL_FILE_EXPORTER_PATH`), spany `chat` per model | `usage` z `droid exec -o json` | `modelUsage` ze zdarzenia `result` (ostatnia linia `claude -p --output-format stream-json --verbose`), per model (gdy go brak: `usage`, bez podziału na modele) |
| Jednostka narzędzia | AI credits (`github.copilot.nano_aiu` / 1e9; 1 credit = 0,01 USD) | `factory_credits` | USD wg Claude Code (`total_cost_usd`) |
| Tury, czas wg narzędzia | spany `invoke_agent` | `num_turns`, `duration_ms` | `num_turns`, `duration_ms` |
| Czas ścienny sesji | mierzy skrypt | mierzy skrypt | mierzy skrypt |
| Koszt porównawczy | tokeny × cennik modelu z `e2e.json` | to samo | to samo, każdy model swoją ceną |

Koszt per etap: sesja należy do fazy, w której się zaczęła; fazy są zgrupowane w `phase_groups` (analiza, projekt,
implementacja, testy i bezpieczeństwo, dokumentacja i wdrożenie).

Jakość (`score`): ukryte testy akceptacyjne black-box po HTTP z tokenami z Keycloaka
([app/hidden/acceptance.py](app/hidden/acceptance.py): autoryzacja, projekty, workflow, zadania, MD, komentarze,
przypomnienia), build, własne testy i pokrycie, metryki kodu .NET (długość metod, złożoność, duplikacja, ostrzeżenia
na KLOC), rozmiar i testy front endu, liczba REQ/NFR/UC/ADR/MTS, zadań i specyfikacji, traceability, model zagrożeń,
podatne pakiety NuGet i npm, sekrety w repozytorium, commity i pull requesty.

## Ograniczenia, o których trzeba wiedzieć

- **Format telemetrii Copilota nie jest w pełni udokumentowany.** Parser przyjmuje OTLP/JSON i płaski JSON, a surowe
  pliki zostają w `sessions/`, więc wynik da się przeliczyć ponownie. `probe` pokazuje, co faktycznie przyszło.
  Wymagany Copilot CLI 1.0.120 lub nowszy (opcje `--trust-folder` i `--usage-output-file`; wersje przed 1.0.119 nie
  eksportowały telemetrii z `-p`). Plik statystyk z `--usage-output-file` zostaje w `sessions/NNN.usage.json`; skrypt
  go jeszcze nie czyta, zużycie liczy z telemetrii. Jeśli tokeny wejścia w
  telemetrii nie zawierają cache, ustaw `tools.copilot.input_includes_cache` na `false`.
- **Droid `-o json` podaje sumę sesji bez podziału na modele.** Gdy role (subagenci) używają innych modeli niż sesja
  główna, koszt porównawczy liczony jest ceną modelu sesji. Przed przebiegiem ustaw w `sdlc/models.json` tę samą
  rodzinę modeli dla obu narzędzi (`models.py show`, `models.py apply`, `sync_adapters.py`).
- **Sesja bez pomiaru nie jest darmowa.** Gdy narzędzie nie odda zużycia (sesja przerwana, zanim je wypisała, albo brak
  pliku telemetrii), raport liczy ją w wierszu „Sesje bez pomiaru zużycia”, a sumy tokenów i kosztu dostają znak ≥
  (dolna granica). `status` wypisuje to samo ostrzeżenie w trakcie przebiegu.
- **Identyfikatory modeli** różnią się zapisem (`claude-opus-5.5` w Copilocie, `claude-opus-5-5` w Factory i w Claude
  Code); sprawdź je przez `copilot --model`, `droid exec -m` i `claude --model` i popraw `e2e.json`.
- **W Claude Code jeden model ma tylko sesja główna.** `tools.claude.model` (`claude-opus-5-5`) dotyczy sesji głównej;
  subagenci fabryki pracują na modelach ze swoich plików ról (`.claude/agents/*.md`, przydział z `sdlc/models.json`),
  bo tak fabryka działa w Claude Code. Przebieg Claude Code mierzy więc fabrykę w jej własnym przydziale modeli, a nie
  jeden model, i tym różni się od przebiegów Copilota i Factory. Wynik sesji podaje tokeny per model (`modelUsage`),
  a koszt porównawczy liczy każdy model jego ceną z `e2e.json`. Kontrola intencji promptu (hook `UserPromptSubmit`)
  wywołuje `claude` osobno i jej zużycia nie ma w wyniku sesji.
- **Jednostek narzędzi nie przeliczam na pieniądze** poza AI credits. Stawkę za Factory credits weź z własnej umowy.
  W Claude Code jednostką jest `total_cost_usd`, czyli koszt w USD policzony przez samo narzędzie: w planie
  abonamentowym to równowartość cennika API, a nie kwota z faktury.
- **Jedno powtórzenie nie pokazuje rozrzutu.** Agenci nie są deterministyczni; pewność daje dopiero `--rep 2` i `3`.
- **Czas między maszynami** jest porównywalny dla sesji (dominuje model), nie dla buildu i testów.
- **Własny runner zmienia czas, nie tokeny.** Zadania Actions biegną wtedy na maszynie benchmarku, obok sesji agenta, więc czas oczekiwania na checki zależy od jej obciążenia. Porównuj przebiegi z tym samym rodzajem runnera na obu maszynach.
- Ukryte testy wymagają, żeby `run dev` wstał z Keycloakiem na portach z briefu; gdy nie wstanie, wynik to 0% z
  powodem w `score.json`, a nie błąd benchmarku.

## Wyniki

Pomiary: `benchmark/runs/<nazwa>/<narzędzie>/rep-<n>/` (ignorowane przez git), raport i zipy w `benchmark/runs/`. Repozytorium budowanej aplikacji leży poza tym repo, w `~/sdlc-bench/e2e/<nazwa>/<narzędzie>/rep-<n>/workspace` (`workspace_dir`), żeby ukryte testy nie leżały w katalogu nadrzędnym workspace'u:

```text
manifest.json     narzędzie, model, commit szablonu fabryki i commit skryptów benchmarku, hashe briefu i odpowiedzi, prompt, maszyna i wersje
workspace.bundle  repozytorium aplikacji jako git bundle (po `pack`)
sessions/NNN.*    prompt, stdout, stderr, telemetria, transkrypt, podsumowanie sesji (json)
decisions.jsonl   każde pytanie, decyzja i bramka z odpowiedzią
gates/            raporty bramek w chwili decyzji
score/            logi buildu i testów, score.json
metrics.json      wszystkie liczby tego przebiegu
```
