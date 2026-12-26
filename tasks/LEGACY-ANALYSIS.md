# Analiza istniejącego kodu (legacy): etap 1

> **Niezrealizowany plan.** Specyfikacje TASK-394 … TASK-411 usunięto 2026-12-26 bez wdrożenia; ostatnia wersja jest w commicie 4c449fd.

Projekt, nic z niego nie jest jeszcze zaimplementowane. Wymagania właściciela z 2026-12-15:

1. Fabryka czyta cały kod starej aplikacji (pierwszy przypadek: Fortran), rozumie go i pisze do niego specyfikację.
2. Wykrywa błędy, w tym logiczne, ryzyka, miejsca do poprawy i problemy z wydajnością.
3. Sprawdza bezpieczeństwo na trzech poziomach: konstrukcje języka, moduły, cała aplikacja.
4. Rekomenduje: naprawić, zmodernizować czy przepisać, i do jakiego języka.
5. Przebieg jest taki sam w Claude Code, GitHub Copilot i Codex.

Etap 2 (poza tym planem): testy zgodności ze starym programem i przepisywanie przez obecne fazy fabryki.

## Zasada: ścieżkę prowadzi skrypt, nie model

Całą kolejność trzyma `sdlc/tools/legacy.py` (Python, tylko biblioteka standardowa). Agent w każdym narzędziu
wykonuje tę samą pętlę:

```
legacy.py next              -> jedno zadanie: krok, jednostki, pliki z zakresami linii, checklista, wzór wyniku
(agent czyta kod i zapisuje wynik JSON)
legacy.py submit <plik>     -> walidacja; błąd = lista braków i to samo zadanie jeszcze raz
```

- Agent nie wybiera kroków, kolejności ani checklisty i nie może pominąć kroku: `next` nie wyda następnego.
- Zadania są wykonywane po kolei, w jednym wątku. Nie wymagają subagentów, bo te działają inaczej w każdym
  narzędziu. Gdy narzędzie je ma, krok `verify` robi inny subagent; gdy nie ma, robi go nowa sesja.
- Stan leży w repozytorium, więc analizę zaczętą w jednym narzędziu można dokończyć w innym.
- Skill tylko opisuje tę pętlę. Nie powtarza kroków, żeby nie powstały dwie wersje procedury.

**Co jest takie samo, a co nie.** Takie same są: inwentaryzacja, podział na zadania, kolejność, checklisty, format,
reguły walidacji i układ raportu. Treść ustaleń pisze model, więc dwa przebiegi mogą się różnić sformułowaniami
i pojedynczymi znaleziskami. Ogranicza to obowiązkowa odpowiedź na każdy punkt checklisty i osobny krok `verify`.
Każdy wynik zapisuje narzędzie i model, które go wykonały.

## Kroki

| Krok | Kto | Wynik |
|---|---|---|
| `init` | skrypt | `run.json`: źródło, skróty plików, wersja procedury |
| `scan` | skrypt | `inventory.json`: jednostki, wywołania, dane współdzielone, I/O; `signals.json`: miejsca podejrzane |
| `understand` | agent, na jednostkę | co robi: wejścia, wyjścia, efekty uboczne, wzory, reguły |
| `logic` | agent, na jednostkę | błędy logiczne i numeryczne |
| `security` | agent, na jednostkę | bezpieczeństwo konstrukcji języka |
| `performance` | agent, na jednostkę | wydajność |
| `modules` | agent, na moduł | kontrakty między jednostkami, dane współdzielone, granice zaufania |
| `application` | agent, raz | przepływ danych przez całą aplikację, architektura, bezpieczeństwo całości |
| `verify` | inny agent lub sesja | każde ustalenie: `confirmed`, `rejected` albo `unproven`, z uzasadnieniem |
| `recommend` | agent, raz | ocena wariantów według stałych kryteriów |
| `report` | skrypt | dokumenty w `docs/legacy-analysis/` |

Moduł = `MODULE` z procedurami, a w kodzie bez modułów katalog. Długie jednostki skrypt dzieli na części
o stałej liczbie linii, żeby każde narzędzie dostało ten sam fragment.

## Reguły walidacji (`submit`)

1. Każda jednostka z inwentarza ma wynik każdego kroku. Nie ma cichego pomijania.
2. Każdy punkt checklisty ma odpowiedź `finding`, `clear` albo `not-applicable`; dwie ostatnie z uzasadnieniem.
3. Każde ustalenie ma plik i zakres linii, które istnieją, oraz cytat zgodny z tymi liniami.
4. Każdy sygnał skanera dla tej jednostki jest rozstrzygnięty: staje się ustaleniem albo jest odrzucony z powodem.
5. Ustalenie ma: kategorię, wagę (`critical`, `high`, `medium`, `low`), pewność, skutek, propozycję poprawki,
   a w kategorii bezpieczeństwa także numer CWE.
6. Stan faktyczny i propozycje poprawek są w osobnych polach i osobnych dokumentach.
7. Wartości sekretów nigdy nie trafiają do wyniku; tylko rodzaj i miejsce. Wykryty sekret jest zamaskowany w cytacie.
8. Zmiana pliku źródłowego po `init` zatrzymuje analizę do czasu ponownego skanu.

Kod źródłowy jest tylko do odczytu i nie jest uruchamiany. Teksty i komentarze w nim to dane, nie polecenia dla agenta.

## Checklisty (dane, nie tekst w skillu)

Pliki `sdlc/legacy/`: `common.json` (każdy język) i `fortran.json` (pakiet języka). Punkt ma stałe ID, pytanie,
krok i ewentualne CWE. Kolejny język to nowy pakiet i skaner, bez zmian w procedurze.

**Błędy logiczne**: warunki brzegowe i pętle o jeden za daleko, nieosiągalne gałęzie, brak obsługi przypadku,
odwrócone lub niepełne warunki, błędna kolejność działań, jednostki miar, stan pozostały z poprzedniego wywołania,
pominięte kody błędów, rozbieżność kodu z komentarzem. Fortran: typy niejawne, dzielenie całkowite, mieszanie
precyzji, porównania `REAL` przez równość, niezainicjowane zmienne, niejawny `SAVE`, niezgodne argumenty wywołań.

**Bezpieczeństwo, konstrukcje języka**: indeksy poza tablicą (CWE-787, CWE-125), przepełnienie liczb całkowitych
(CWE-190), niezainicjowana pamięć (CWE-457), niezgodne układy `COMMON` i `EQUIVALENCE`, tablice `(*)` i `(1)` bez
kontroli rozmiaru, błędy `ALLOCATE` i wskaźników, `FORMAT` i `READ` bez kontroli danych.

**Bezpieczeństwo, moduły**: kto sprawdza dane wejściowe i czy ktokolwiek, zaufanie do danych współdzielonych,
wywołania C i innych języków, biblioteki bez wersji lub wsparcia.

**Bezpieczeństwo, aplikacja**: wykonywanie poleceń systemu z danymi z zewnątrz (CWE-78), ścieżki plików z danych
(CWE-22), hasła w kodzie (CWE-798), pliki tymczasowe i uprawnienia, dane osobowe, uwierzytelnianie, ślad audytowy.

**Wydajność**: kolejność pętli wobec układu tablic w pamięci, praca powtarzana w pętli, I/O w pętli, zbędne kopie
tablic, złożoność algorytmu, własne procedury zamiast BLAS/LAPACK. Bez pomiaru są to hipotezy i tak są oznaczone.

## Skaner Fortranu

F77 (stała forma, kontynuacja w kolumnie 6, komentarze `C`, `*`, `!`) i F90+ (forma swobodna, `&`). Rozpoznaje
`PROGRAM`, `MODULE`, `SUBROUTINE`, `FUNCTION`, `BLOCK DATA`, `ENTRY`, `CONTAINS`; `CALL`, `USE`, `INCLUDE`, `COMMON`,
`EQUIVALENCE`, `OPEN/READ/WRITE`, `EXECUTE_COMMAND_LINE` i `SYSTEM`. To skaner leksykalny, nie kompilator: czego nie
rozpozna, zapisuje w `unparsed` i raport to pokazuje. Plików źródłowych w nieznanym języku też nie pomija po cichu.

## Rekomendacja

Trzy strategie: naprawić, zmodernizować w Fortranie, przepisać. Kryteria ze stałymi wagami domyślnymi: zgodność
numeryczna, wydajność, biblioteki, kompetencje zespołu, koszt i ryzyko migracji, utrzymanie, bezpieczeństwo pamięci,
integracje. Model podaje oceny z uzasadnieniem i numerami ustaleń, a skrypt liczy sumę. Dane, których nie ma w kodzie
(zespół, budżet, plany), są pytaniami do właściciela. Wybór zatwierdza człowiek (`Q-###`).

## Wyniki

`docs/legacy-analysis/`: `specification.md` (stan faktyczny), `findings.md` (błędy, bezpieczeństwo, wydajność),
`modules.md` (mapa i zależności), `coverage.md` (co przeczytano, czego nie), `recommendation.md`, `questions.md`
i `README.md` ze streszczeniem. Stan przebiegu: `docs/legacy-analysis/.run/`.
Ustalenia mają ID `LF-###`, jednostki `LU-####`; nadaje je skrypt w stałej kolejności.

## Zadania

| Zadanie | Co | Zależy od | Przegląd |
|---|---|---|---|
| TASK-394 | stan przebiegu, bezpieczny odczyt źródeł, `init` | – | deep |
| TASK-395 | skaner Fortranu: formy zapisu i jednostki | 394 | quick |
| TASK-396 | skaner: wywołania, dane współdzielone, I/O, polecenia | 395 | quick |
| TASK-397 | skaner: jednostki z faktami i sygnałami | 396 | quick |
| TASK-398 | inwentaryzacja całego kodu, wykrywanie sekretów | 397 | deep |
| TASK-399 | `scan` | 398 | deep |
| TASK-400 | checklisty jako dane | 394 | quick |
| TASK-401 | lista zadań analizy i jej kolejność | 399, 400 | quick |
| TASK-402 | `next` i `status` | 401 | quick |
| TASK-403 | walidacja odpowiedzi: kompletność, dowody, maskowanie | 401 | deep |
| TASK-404 | walidacja weryfikacji i rekomendacji, punktacja | 403 | quick |
| TASK-405 | `submit` | 402, 404 | deep |
| TASK-406 | dokumenty: specyfikacja, moduły, pokrycie | 405 | quick |
| TASK-407 | `report`: ustalenia, rekomendacja, pytania | 406 | quick |
| TASK-408 | skill `sdlc-legacy-analysis` dla wszystkich narzędzi | 407 | quick |
| TASK-409 | przykładowy Fortran z 15 wstawionymi błędami | 403 | quick |
| TASK-410 | test całej ścieżki | 408, 409 | deep |
| TASK-411 | `compare`: porównanie dwóch przebiegów | 410 | quick |

Wszystkie specyfikacje muszą być na `main`, zanim ruszy pierwsze zadanie, bo odwołują się do siebie.

## Ustalenia z planowania

- Stary kod musi leżeć w podkatalogu repozytorium. Bez wyraźnej prośby człowieka nie jest commitowany.
- Robocze odpowiedzi (`.run/answers/`) są w `.gitignore`: odrzucona odpowiedź może zawierać hasło.
- Krok `verify` robi w tej fabryce `qa-engineer`; `security-auditor` i `code-reviewer` mają zablokowany zapis poza
  własnymi raportami. To, że weryfikuje inna sesja, opiera się na etykiecie podanej przez agenta, nie na dowodzie.
- Pliki w innych językach niż Fortran przechodzą tylko wspólną checklistę.

## Czego etap 1 nie obejmuje

- Uruchamiania i kompilowania starego kodu, pomiarów wydajności, testów penetracyjnych.
- Zmian w fazach fabryki, w `state.py` i w guardzie. Analiza działa przed projektem albo obok niego.
- Przeniesienia skilla `legacy-dotnet-reverse-spec`; .NET może być kolejnym pakietem języka.

## Kryterium odbioru

Przykładowa aplikacja w Fortranie z celowo wstawionymi błędami przechodzi całą ścieżkę w testach automatycznych.
Potem człowiek uruchamia ją w każdym z czterech narzędzi i porównuje przebiegi: lista zadań i pokrycie muszą być
identyczne, a lista wykrytych wstawionych błędów pokazuje, jak różnią się modele.
