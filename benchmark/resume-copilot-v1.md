# Wznowienie przebiegu Copilota (v1) po zablokowaniu na czerwonym `main`

Jednorazowa instrukcja dla osoby na maszynie z Copilotem, z 2026-12-08. Nie jest do scalenia do `main`.

## Stan aplikacji (goosesoft/psf.benchmark.copilot) na 2026-12-08

- `main` jest czerwony: na samym `main` padają 2 testy frontendu (vitest), więc `build-test` pada w każdym PR:
  - `src/web/tests/BoardForceMove.test.tsx`: „admin force-moves TB-1 into full Review” (oczekuje „4/3”)
  - `src/web/tests/BoardMove.test.tsx`: „keyboard move to Top…” (oczekuje „To Do”, dostaje „Backlog 1”)
- PR-y #206, #204, #195 mają konflikty z `main`.
- PR-y #205, #204, #206: check `factory` pada na `trace_check`: UC-017/UC-018 nie mają testów.
- PR-y Dependabota z dużymi skokami wersji (#27–#37, #2: .NET 11, TypeScript 7, Postgres 19, xunit v3 4): nie scalać.
- Blokery dla człowieka (`state.py status`): #24 (chmod `run.sh`), #85 (Playwright), TASK-180/188/190 (front matter).

Naprawę robi sam Copilot w kolejnych rundach benchmarku. Osoba zostawia tylko podpowiedź (`hint`), więc pomiar zostaje ważny, a raport pokaże jedną ingerencję.

## Kroki (PowerShell, w katalogu głównym labs.skills)

1. Aktualny `main` fabryki (zawiera `e2e.py note`):

```powershell
git switch main
```

```powershell
git pull --ff-only
```

2. Nazwa przebiegu i jego stan (poniżej zakładam `v1`; jeśli w `benchmark\runs` jest inna, zamień `v1` we wszystkich krokach):

```powershell
Get-ChildItem benchmark\runs -Directory
```

```powershell
python benchmark/e2e.py status --name v1
```

Jeśli żaden `run` nie jest uruchomiony w innym terminalu, przejdź dalej. Uruchomiony przebieg najpierw zatrzymaj (Ctrl+C).

3. Workspace przebiegu musi istnieć (ma zwrócić `True`):

```powershell
Test-Path "$HOME\sdlc-bench\e2e\v1\copilot\rep-1\workspace\sdlc\tools\handoff.py"
```

4. Podpowiedź dla następnej sesji agenta:

```powershell
python "$HOME\sdlc-bench\e2e\v1\copilot\rep-1\workspace\sdlc\tools\handoff.py" note "main is red: src/web tests BoardForceMove.test.tsx and BoardMove.test.tsx fail on main, so build-test fails in every PR. First fix main through sdlc-bugfix, then rebase PRs #206 #204 #195. PRs #205 #204 #206 fail trace_check: UC-017/UC-018 have no tests. Do not merge dependabot major-version PRs (#27-#37, #2): record them as Q-###."
```

5. Zapis ingerencji w benchmarku (przed wznowieniem):

```powershell
python benchmark/e2e.py note --tool copilot --name v1 --type hint --reason "exit 3: main red, all PRs fail build-test" --action "handoff note: fix main tests first, rebase conflicting PRs, skip dependabot majors"
```

6. Wznowienie, tą samą komendą co zawsze:

```powershell
python benchmark/e2e.py run --tool copilot --name v1
```

Albo bez nadzoru (sam wznawia po limitach i na końcu liczy wynik):

```powershell
.\benchmark\run-unattended.ps1 -Remote https://github.com/goosesoft/psf.benchmark.copilot.git -Name v1
```

## Czego nie robić

- Nie scalaj PR-ów i nie rób rebase'u sam. To byłby `fix`, a nie `hint`, i obniżyłby wartość pomiaru.
- Jeśli zdejmiesz któryś bloker dla człowieka (#24, #85, TASK-180/188/190), zapisz każdy osobno: `python benchmark/e2e.py note ... --type fix`.
- Nie zmieniaj plików hooków ani guarda w workspace. Wtedy `run` zatrzyma się z kodem 1.
