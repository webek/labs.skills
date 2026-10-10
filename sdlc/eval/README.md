# Factory evaluation

A fixed reference project that the factory runs from intake to gate G1 after every significant change to skills, agents, standards, or tools. It answers one question: does the factory still produce a complete, traceable G1 package without help?

## Run

1. Create a scratch repository from the template (never this one) and copy the reference brief:
   ```bash
   gh repo create <you>/factory-eval-$(date +%Y%m%d) --private --template <org>/software-factory --clone
   cd factory-eval-*
   git config core.hooksPath sdlc/hooks
   mkdir -p context/client && cp sdlc/eval/reference/brief.md context/client/2026-01-01-brief.md
   ```
2. Start the factory non-interactively with the fixed answers, so no interview stop is needed. `-p` cannot ask for permissions, so give the session a permission mode that lets it edit files and run the factory commands. The guard hook still blocks everything on the "Never" list, and the scratch repository holds nothing of value.
   ```bash
   claude -p --permission-mode acceptEdits "/sdlc-factory Start. Projekt: Bike Rental, klient: Eval, język dokumentacji: en, tryb: solo. Materials in context/. Interview answers: sdlc/eval/reference/answers.md (all questions not listed there: accept your proposed default)."
   ```
   Commands outside `permissions.allow` in `.claude/settings.json` are refused in `-p` mode; read the output and add what the run needs, or use `--permission-mode auto` where your plan offers it. Continue until the session reports gate G1:
   ```bash
   claude -p --continue --permission-mode acceptEdits "/sdlc-factory continue"
   ```
3. Score the result:
   ```bash
   python sdlc/tools/eval_check.py . --until ux
   ```
   It checks the phase reached, the documents of every phase, the trace check for each phase, the G1 report, and that every UI use case has a prototype screen. Record the result (pass/fail, duration, cost of the session, checks that failed) in the factory template's `context/team/<date>-eval.md` and compare it with the previous run.
4. Delete the scratch repository when you are done (`gh repo delete <you>/factory-eval-…`, a step for you, not for the agent).

Keep the reference small (about 6 use cases) so a run stays cheap. Change it only together with a note in the next eval record, so results stay comparable.

## Files

| File | Content |
|---|---|
| `reference/brief.md` | the client's idea (bike rental, three stations, booking rules, prices, import of history) |
| `reference/answers.md` | fixed interview answers (platforms, roles, personal data, NIS2, availability, branding) |
| `../tools/eval_check.py` | scoring script |
