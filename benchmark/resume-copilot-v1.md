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

CI tej aplikacji nie działa na maszynie z Copilotem. Joby przejmuje self-hosted runner `devlabs-wsl` na maszynie DEVLABS (WSL `Ubuntu-24.04`, usługa systemd, keep-alive `wsl.exe -d Ubuntu-24.04 --exec sleep infinity`; 2026-12-08: `RUNNER READY`). DEVLABS musi być włączona, zalogowana i nie może iść w uśpienie. Po restarcie albo wylogowaniu trzeba tam znowu uruchomić keep-alive (`setup-runner.ps1 ... -KeepAliveOnly`) i sprawdzić runnera:

```powershell
.\sdlc\actions-runner\check-runner.ps1 -Org goosesoft -Repo psf.benchmark.copilot -SkipRunnerTest -Distro Ubuntu-24.04
```

6. Najpierw `run` pod nadzorem, żeby zobaczyć, czy agent podjął podpowiedź:

```powershell
python benchmark/e2e.py run --tool copilot --name v1
```

W drugim terminalu sprawdzaj postęp: `python benchmark/e2e.py status --name v1`. Szukaj zielonego `ci` na `main` w psf.benchmark.copilot.

7. Gdy `main` jest zielony i PR-y znów się scalają, a `run` skończył się kodem 2 albo 4, dalej jedź bez nadzoru. Wrapper sam czeka na reset limitów, a na końcu liczy wynik i pakuje paczkę. `-NoKeepAlive`, bo runner nie stoi w WSL tej maszyny:

```powershell
.\benchmark\run-unattended.ps1 -Remote https://github.com/goosesoft/psf.benchmark.copilot.git -Name v1 -NoKeepAlive
```

Jeśli `run` skończy się kodem 3 (brak postępu) mimo podpowiedzi, nie przechodź do wrappera. Przeczytaj ostatni `benchmark\runs\v1\copilot\rep-1\sessions\NNN.stdout.txt` i zdecyduj o następnej ingerencji.

Nie używaj teraz `-UnblockFirst` ani `-UnblockOnStall`. `e2e.py unblock` scala `main` do PR-ów i scala te z recenzją; przy czerwonym `main` nic nie przejdzie checków, a każde uruchomienie zapisuje się jako ingerencja typu `fix`.

## Czego nie robić

- Nie scalaj PR-ów i nie rób rebase'u sam. To byłby `fix`, a nie `hint`, i obniżyłby wartość pomiaru.
- Jeśli zdejmiesz któryś bloker dla człowieka (#24, #85, TASK-180/188/190), zapisz każdy osobno: `python benchmark/e2e.py note ... --type fix`.
- Nie zmieniaj plików hooków ani guarda w workspace. Wtedy `run` zatrzyma się z kodem 1.
