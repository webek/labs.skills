# Instrukcja: benchmark Copilot vs Factory krok po kroku

Polecenia są dla PowerShell na Windows; na Linux/macOS są takie same. Wszystko uruchamiasz z katalogu repozytorium.
Metoda i ograniczenia: [README.md](README.md).

Maszyna A = GitHub Copilot CLI. Maszyna B = Factory Droid. Na każdej robisz kroki 1-7 ze swoim `--tool`.

## 0. Raz, przed startem (na GitHubie)

Załóż dwa **puste, prywatne** repozytoria (bez README, bez licencji), np. `teamboard-copilot` i
`teamboard-factory`. Do nich trafią zbudowane aplikacje.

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

Na maszynie B: `--tool factory`. Wynik to tabela `OK / WARN / FAIL` z wersją znalezioną i wymaganą; ostatnia linia
mówi `READY` albo `NOT READY`. `FAIL` trzeba naprawić, `WARN` przeczytać.

Czego brakuje najczęściej:

| Wiersz | Naprawa |
|---|---|
| `backlog` | `npm i -g backlog.md@1.50.1` |
| `gh signed in` | `gh auth login` |
| `docker engine running` | uruchom Docker Desktop |
| `copilot` | zainstaluj GitHub Copilot CLI 1.0.119 lub nowszy i zaloguj się (`copilot`, potem `/login`) |
| `factory (droid)` | zainstaluj Factory (aplikacja lub CLI) i zaloguj się (`droid`) |
| `git identity` | `git config --global user.name "..."` i `git config --global user.email "..."` |

Potem test samego benchmarku (bez modeli, około minuty):

```powershell
python benchmark/e2e.py selftest
```

## 3. Sonda pomiaru (probe)

Jedna mała sesja („odpowiedz OK”), kosztuje grosze. Sprawdza, czy narzędzie oddaje dane o zużyciu.

```powershell
python benchmark/e2e.py probe --tool copilot
```

Wypisuje podsumowanie (tokeny, jednostki narzędzia, czas) i ścieżkę do paczki:
`benchmark/runs/probe-copilot.zip` (na maszynie B `probe-factory.zip`).

**Tu wróć do Claude'a.** Przynieś:

1. plik `benchmark/runs/probe-<narzędzie>.zip` z każdej maszyny (skopiuj go do katalogu `benchmark/runs/` na
   maszynie, na której rozmawiasz z Claude'em, i podaj ścieżkę),
2. to, co `probe` wypisał w terminalu,
3. wynik `python benchmark/e2e.py check` z tej maszyny.

W paczce są: prompt, surowe wyjście narzędzia, plik telemetrii (`001.otel.jsonl`, tylko Copilot), transkrypt,
`summary.json` (co skrypt odczytał, maszyna, wersje) oraz `help.txt` i `help-exec.txt` (opcje narzędzia w Twojej
wersji). Na tej podstawie parser zostanie dopasowany do faktycznego formatu, zanim wydasz pieniądze na pełny
przebieg. Zajrzyj do paczki przed przekazaniem: telemetria może zawierać login lub identyfikator konta.

Jeśli `probe` wypisze `NO USAGE DATA`, **nie rób kroku 4**.

## 4. Pełny przebieg

```powershell
python benchmark/e2e.py run --tool copilot --name v1 --remote https://github.com/<org>/teamboard-copilot.git
```

Na maszynie B:

```powershell
python benchmark/e2e.py run --tool factory --name v1 --remote https://github.com/<org>/teamboard-factory.git
```

Uruchamiasz to sam, w zwykłym terminalu (nie przez agenta). Przebieg trwa wiele godzin; nie zamykaj terminala i
wyłącz usypianie komputera. Skrypt sam odpowiada na pytania agenta i zatwierdza bramki.

Kody zakończenia:

| Kod | Znaczenie | Co zrobić |
|---|---|---|
| 0 | skończone (G3 zatwierdzone) | krok 5 |
| 2 | limit planu narzędzia | po resecie limitu ta sama komenda (bez `--remote`) |
| 3 | 3 rundy bez postępu | przeczytaj ostatni `benchmark/runs/v1/<narzędzie>/rep-1/sessions/NNN.stdout.txt`, potem ta sama komenda |
| 4 | limit rund | ta sama komenda |

Wznowienie zawsze tą samą komendą:

```powershell
python benchmark/e2e.py run --tool copilot --name v1
```

Postęp w drugim terminalu:

```powershell
python benchmark/e2e.py status --name v1
```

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
bundle). Przenieś zip z obu maszyn w jedno miejsce.

## 7. Raport

```powershell
python benchmark/e2e.py report benchmark/runs/v1-copilot-rep-1.zip benchmark/runs/v1-factory-rep-1.zip
```

Wynik: `benchmark/runs/report.md`, `report.html`, `report.json`.

## Gdzie co leży

| Co | Gdzie |
|---|---|
| Sesje, tokeny, czasy, pytania i odpowiedzi | `benchmark/runs/v1/<narzędzie>/rep-1/` |
| Zbudowana aplikacja | `~/sdlc-bench/e2e/v1/<narzędzie>/rep-1/workspace` i repozytorium na GitHubie |
| Paczki i raport | `benchmark/runs/` |

`benchmark/runs/` jest ignorowany przez git: wyniki nie trafiają do repozytorium fabryki.

## Kolejne powtórzenie

Nowe puste repozytorium na GitHubie i `--rep 2` we wszystkich poleceniach (`run`, `score`, `pack`); raport przyjmie
dowolną liczbę paczek.
