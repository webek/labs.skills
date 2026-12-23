# Software Factory (labs.skills)

Szablon repozytorium, w którym agenci AI prowadzą projekt klienta od pomysłu albo istniejącej dokumentacji do przetestowanej, udokumentowanej i wdrożonej aplikacji. Działa z Claude Code, GitHub Copilot i OpenAI Codex. Cały czas trzyma się jednego procesu SDLC i jednego standardu pracy z gitem.

## Co jest w środku

- **Proces w 11 fazach**: intake, discovery, requirements, use cases, architecture, UX, implementation, verification, documentation, acceptance, deployment. Ma trzy bramki dla człowieka (G1 projekt, G2 UAT, G3 produkcja) i nieblokujące checkpointy. Szczegóły: [sdlc/process.md](sdlc/process.md).
- **Role-subagenci**: analityk, architekt, UX, programista (każdy we własnym worktree), reviewer, QA, audytor bezpieczeństwa, technical writer i DevOps. Definicje: [.claude/agents/](.claude/agents/), skille faz: [.claude/skills/](.claude/skills/).
- **Śledzalność**: wymagania, przypadki użycia, testy, decyzje i ryzyka mają ID, a `trace_check.py` generuje dla klienta macierz `docs/traceability.md`.
- **Git i GitHub według jednego standardu**:
  - `main` jako gałąź główna, wydania na `release/X.Y`;
  - zawsze squash, backporty automatem, tagi `v*` tylko z workflow, zgoda na produkcję w środowisku GitHuba;
  - dwa tryby: **team** (inna osoba zatwierdza) i **solo** (zatwierdzasz sam);
  - rulesety ustawia `github_setup.py`.
  Szczegóły: [sdlc/standards/git.md](sdlc/standards/git.md).
- **Zabezpieczenia na trzech platformach**: hook-guard blokuje zakazane komendy (push do `main`, force-push, tagi wydań, zatwierdzanie PR, `terraform apply`…); hook `Stop` pilnuje autonomii; hook wiadomości zapisuje decyzje człowieka; do tego hooki gita i rulesety GitHuba.
- **Panel w przeglądarce**: fazy, decyzje, backlog, specyfikacja z grafem powiązań, makiety z uwagami, praca agentów.

## Szybki start

Wymagania: Git (na Windows Git for Windows), Python 3.11+ (panel 3.12+), Node.js 22+, `npm i -g backlog.md@1.50.1`, zalogowany GitHub CLI (`gh auth login`), Docker oraz jedna z platform agentowych.

```bash
gh repo create <org>/<klient>-<aplikacja> --private --template <org>/software-factory --clone
cd <klient>-<aplikacja>
git config core.hooksPath sdlc/hooks
python sdlc/tools/dashboard.py doctor
```

Wrzuć materiały do `context/client/`, uruchom agenta (`claude`, `copilot` albo `codex`) i napisz:

```text
/sdlc-factory Start. Projekt: <nazwa>, klient: <nazwa>, język dokumentacji: pl, tryb: solo. Materiały w context/.
```

(W Codex: `$sdlc-factory Start. …`; w Copilot: `Użyj skilla sdlc-factory. Start. …`.) Potem, jako admin repozytorium, raz ustaw GitHuba pod wybrany tryb:

```bash
python sdlc/tools/github_setup.py plan      # podgląd
python sdlc/tools/github_setup.py apply     # rulesety, środowiska, ustawienia scalania
python sdlc/tools/github_setup.py check     # weryfikacja
```

Tryb **team** wymaga dodatkowo zespołów w organizacji i `python sdlc/tools/flow.py set --org <org>` przed `apply` (podręcznik, rozdział 7.3). Dalej agent pracuje sam i zatrzymuje się na wywiadzie, bramkach i decyzjach. Wznowienie: `/sdlc-factory continue`. Stan projektu: `python sdlc/tools/state.py status` albo panel `python sdlc/tools/dashboard.py up`.

## Dokumentacja

| Dla kogo | Plik |
|---|---|
| Ludzie: jak używać, krok po kroku, weryfikacja, problemy, FAQ | [sdlc/GUIDE.md](sdlc/GUIDE.md) |
| Pełna referencja: komendy z opcjami, guard, hooki, workflowy, pliki, zmienne | [sdlc/REFERENCE.md](sdlc/REFERENCE.md) |
| Proces, fazy, bramki, Definition of Done | [sdlc/process.md](sdlc/process.md) |
| Standardy: [git](sdlc/standards/git.md), [śledzalność](sdlc/standards/traceability.md), [backlog](sdlc/standards/backlog.md), [decyzje](sdlc/standards/decisions.md), [dokumentacja](sdlc/standards/documentation.md), [jakość](sdlc/standards/quality.md), [bezpieczeństwo](sdlc/standards/security-compliance.md), [skrypt run](sdlc/standards/run-script.md), [własny runner Actions](sdlc/standards/self-hosted-runner.md) | `sdlc/standards/` |
| Materiały od klienta i zespołu | [context/README.md](context/README.md) |
| Agenci (zasady zawsze ładowane) | [AGENTS.md](AGENTS.md), [CLAUDE.md](CLAUDE.md) |
| Projekt panelu | [sdlc/dashboard/DESIGN.md](sdlc/dashboard/DESIGN.md) |
| Ewaluacja fabryki (projekt referencyjny) | [sdlc/eval/README.md](sdlc/eval/README.md) |

## Rozwój fabryki

```bash
python -m unittest discover -s sdlc/tools/tests -v     # testy narzędzi
python sdlc/tools/sync_adapters.py                     # po zmianie skilli, agentów lub hooków
python sdlc/tools/sync_adapters.py --check             # czy pliki dla Copilota i Codeksa są aktualne
```

Edytujesz tylko `.claude/` i `sdlc/`, bo `.agents/skills/`, `.codex/`, `.github/agents/` i `.github/hooks/` są generowane. Zasady: [sdlc/GUIDE.md, rozdział 19](sdlc/GUIDE.md#19-rozwój-samej-fabryki).
