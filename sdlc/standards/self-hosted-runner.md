# Self-hosted Actions runner (Windows with WSL2)

The factory's workflows (`.github/workflows/sdlc-checks.yml`, `backport.yml`, `release-tag.yml`) and the application CI a project adds take the runner label of every Linux job from one variable: `runs-on: ${{ vars.SDLC_RUNS_ON || 'ubuntu-latest' }}`. Without the variable the jobs run on GitHub-hosted runners. With `SDLC_RUNS_ON=self-hosted` in the repository or the organization they run on a self-hosted runner, and no workflow file changes. Use it when GitHub-hosted runners are not available to the project, for example when the organization's Actions limits are used up. Otherwise stay on GitHub-hosted runners; of this standard only the `runs-on` line (section The variable `SDLC_RUNS_ON`) then applies to the project.

The scripts are in `sdlc/actions-runner/` and run in PowerShell (Windows PowerShell 5.1 or PowerShell 7) on the Windows machine that hosts the runner. **A person runs them, never an agent**: they install packages as root inside WSL and register a runner on GitHub.

## Repository runner or organization runner

| | Repository runner (the usual path) | Organization runner |
|---|---|---|
| Command | `setup-runner.ps1 -Org <org> -Repo <repo>` | `setup-runner.ps1 -Org <org>` |
| Who can register it | an admin of that repository, unless an organization or enterprise policy forbids repository-level runners | an organization admin |
| Serves | that repository only | every repository its runner group allows |
| On the machine | folder `~/actions-runner-<org>-<repo>` with its own systemd service; one instance per repository, any number side by side | folder `~/actions-runner-<org>`, one service |
| A new project repository | run the set-up for it | nothing to do |

The folder name joins organization and repository with one hyphen, and so does the name of the systemd service that the runner's `svc.sh` creates (`actions.runner.<org>-<repo>.<runner name>`). Two registrations whose names differ only in the place of that hyphen, such as the repository `a/b` and the organization `a-b`, or the repositories `a/b-c` and `a-b/c`, cannot share a distro: the set-up stops before it downloads or registers anything when the runner folder holds another registration. Register the second one in another WSL distro (`-Distro`) or on another machine.

## Prerequisites

- Windows with WSL2 and a distro whose default user is a normal user, not root: `wsl --install -d Ubuntu`, then create the user. Without `-Distro` the scripts (`setup-runner.ps1`, `check-runner.ps1`, and any script that dot-sources `wsl-distro.ps1`) take the distro of a running keep-alive, else the WSL default distro (never `docker-desktop`), else `Ubuntu`; `-Distro` overrides it, for example on a machine with several distros.
- GitHub CLI `gh` on Windows, signed in on the project's GitHub host as an admin of the repository (or of the organization): `gh auth login --hostname <host>`. The gh token needs the scope `repo` for a repository runner (the default login has it), `admin:org` for an organization runner, and `workflow` for the `-TestRepo` test, which pushes a workflow file. Add what is missing with `gh auth refresh --hostname <host> --scopes workflow` (organization runner: `--scopes workflow,admin:org`); `gh auth status` lists the scopes.
- Repository-level runners must be allowed. An organization or enterprise policy can forbid them; the set-up then stops with `FAIL: no registration token for <org>/<repo>` and names the policy. Ask an organization admin to allow repository-level runners for the repository, or to register an organization runner.
- Docker Desktop with WSL integration switched on for the distro (Settings > Resources > WSL integration), when the application CI uses containers or services.
- The GitHub host is `-GhHost <host>`, else the environment variable `GH_HOST`, else `github.com`. For GitHub Enterprise Cloud with data residency set `$env:GH_HOST = '<company>.ghe.com'` in the terminal (or in the PowerShell profile) and leave `-GhHost` out.

## Set-up

Run the commands from the root of a factory checkout. Every step skips what is already done, so after a failure run the same command again. A run also repairs a runner that GitHub no longer lists (removed on GitHub, or removed by GitHub after 14 days offline): it uninstalls the service, deletes the registration in the runner folder, and registers the runner again.

```powershell
# 1. Once per machine: a test repository with its own runner proves the whole chain (on a company host: GH_HOST set, see Prerequisites).
gh repo create <org>/runner-check --private
.\sdlc\actions-runner\setup-runner.ps1 -Org <org> -Repo runner-check -TestRepo runner-check
# 2. Once per project repository. It must exist and may be empty: registration creates no branch and no commit.
.\sdlc\actions-runner\setup-runner.ps1 -Org <org> -Repo <repo>
```

One run installs packages, among them PowerShell (`pwsh`, which the application CI calls as `pwsh ./run.ps1`; GitHub's `ubuntu-latest` image ships it), and switches systemd on in the distro (restarting the distro once when systemd was off), downloads the current runner release into the runner folder, registers the runner as `<computer name>-wsl` (`-RunnerName`) with the label `ubuntu-latest` (`-Labels`), installs and starts its systemd service, starts the WSL keep-alive, and waits until GitHub shows the runner online. With `-TestRepo` it then pushes `.github/workflows/runner-check.yml` to that repository and fails unless the job succeeds on this runner.

`-TestRepo` names a repository of its own. For a repository runner it must equal `-Repo` (a job reaches only the runners of its own repository), and the test pushes a commit, so never point it at a project repository.

An organization admin registers one runner for all repositories instead: `.\sdlc\actions-runner\setup-runner.ps1 -Org <org> -TestRepo runner-check` (the script creates `runner-check` when it is missing). The runner joins the Default runner group. When the script warns that this group does not serve all repositories, add `-FixGroup`: it sets the group's repository access to all repositories and changes nothing else: the script reads the group before and after the update and warns when any other setting differs. Access for public repositories stays as it is, which is off unless someone switched it on; keep it off (see Security).

## Check the runner

```powershell
.\sdlc\actions-runner\check-runner.ps1 -Org <org> -Repo <repo>
```

Read-only. It prints `OK`, `WARN`, or `FAIL` per row and ends with `RUNNER READY` (exit 0) or `RUNNER NOT READY` (exit 1); a `FAIL` row names the command that repairs it. Rows: the runner is registered for the repository or its organization, is online, carries `ubuntu-latest`, is reachable through its runner group (organization runner), the WSL distro is installed (the row names it and where the name came from), the WSL keep-alive of exactly that distro runs, the runner service is active, `pwsh` runs inside the distro, Docker answers inside the distro (`WARN` when it does not; both rows say `OK` only when `wsl.exe` succeeded and printed a version), and a job of `runner-check.yml` in `-TestRepo` (default `runner-check`) succeeds on this runner. That job is the only thing the check starts; with `-SkipRunnerTest` it changes nothing at all, and in that form an agent may run it to find out why CI does not start. Run the check after the set-up, after a reboot, and before work that depends on CI for hours.

## Every new factory project

Create the project repository, run step 2 for it, and set `SDLC_RUNS_ON` for it (next section) before the first pull request. Every Linux job of every workflow the project adds keeps the `runs-on` line of the next section. The runner carries the labels `self-hosted`, `Linux`, `X64`, and `ubuntu-latest`, and a job reaches it only when the label its `runs-on` asks for is among them.

## Containers in CI

All jobs on this machine, of every branch and every registered repository, share one Docker daemon in WSL; containers, volumes, and networks that a job leaves behind are there for the next one. A workflow that starts containers therefore follows `sdlc/standards/run-script.md` → "CI isolation (compose state and ports)": a `COMPOSE_PROJECT_NAME` unique per run, `docker compose down -v` in an `if: always()` step, and host ports chosen per run. Without that, a database volume survives between runs, migrations of one branch break the next, and the CI job is red for every branch.

## The variable `SDLC_RUNS_ON`

Every Linux job of every workflow in `.github/workflows/`, the factory's and the project's, has this line, written exactly so:

```yaml
runs-on: ${{ vars.SDLC_RUNS_ON || 'ubuntu-latest' }}
```

`sdlc/tools/tests/test_workflows.py`, which the `factory` check runs with the other factory tool tests, fails on a `runs-on` line that names an `ubuntu` label in any other form. A job that needs another system (macOS, Windows) names its own label.

| `SDLC_RUNS_ON` | Where the Linux jobs run |
|---|---|
| not set | On GitHub-hosted `ubuntu-latest` runners. A self-hosted runner with the label `ubuntu-latest` gets them only where an organization or enterprise admin switched the GitHub-hosted runners off; while they are on, GitHub may hand a job to a hosted runner, where it waits or fails when the organization's limit is used up. |
| `self-hosted` | On a self-hosted runner that serves the repository, never on a GitHub-hosted one. |
| another label, for example `factory-wsl` | On the runners that carry it: self-hosted runners registered with it (`setup-runner.ps1 -Labels 'ubuntu-latest,factory-wsl'`, with the quotes; a runner that is registered already gets the label on GitHub, in Settings > Actions > Runners), or GitHub-hosted ones for a label such as `ubuntu-24.04`. |

A person sets and removes the variable with these commands; the factory guard refuses them to agents. An agent changes it only through `ci_preflight.py switch` (next section):

```powershell
gh variable set SDLC_RUNS_ON --body self-hosted -R <org>/<repo>   # one repository (repository admin)
gh variable set SDLC_RUNS_ON --body self-hosted --org <org>       # every private repository of the organization (organization admin)
gh variable list -R <org>/<repo>                                  # what the repository has
gh variable delete SDLC_RUNS_ON -R <org>/<repo>                   # back to GitHub-hosted runners
```

- The value is one label, not a list: at most 100 letters, digits, `.`, `_`, and `-`, and the first one is a letter or a digit. The workflows take it as it is, so a blank or a line break at its end makes it another label. `ci_preflight.py` refuses any other value. GitHub Enterprise Server has no GitHub-hosted runners: there the jobs always need a self-hosted runner, also while the variable is not set. Runners that must be told apart get a label of their own (`-Labels`), and the variable names that label.
- The variable is a setting of the repository or the organization: it creates no branch and no commit, so an empty repository stays empty. It applies to every run that starts after the change.
- A repository variable wins over an organization variable of the same name. Set it on the repository or the organization, not on an environment (Settings > Environments).
- All Linux jobs move, also `backport` and `release-tag` with their tokens (see Security). `release-tag` calls `gh`: install that package in the runner's distro (`sudo apt-get install gh`) before the first release.
- A runner takes one job at a time, so the three jobs of `sdlc-checks` run one after another. While no runner with the label is online, the jobs wait in the queue, and GitHub cancels a job that waited 24 hours; nothing falls back to a GitHub-hosted runner.
- Check where a job ran: `gh api repos/<org>/<repo>/actions/runs/<run id>/jobs --jq '.jobs[].runner_name'`. Do it once for a pull request that Dependabot opened: a run that GitHub starts without the repository's variables asks for `ubuntu-latest`.

## Preflight: is CI able to run

`python sdlc/tools/ci_preflight.py check` answers before the factory starts work and at every resume; autopilot asks before every round, runs `confirm` itself when a test run is needed, and stops when a person has to act. `check` only reads, and it chooses in this order:

1. `SDLC_RUNS_ON` is not set, or names a hosted label: GitHub-hosted runners, as long as GitHub starts jobs on them. Evidence against it is a job of the last 24 hours that GitHub did not start for a billing reason, or a used-up Actions budget of the organization that stops usage. No API tells the minutes left for every account, so without evidence the test run decides.
2. GitHub refuses hosted jobs: a private repository moves to the self-hosted runner. When the conditions below hold, an agent does it with `python sdlc/tools/ci_preflight.py switch`. Otherwise the tool names the condition that fails and prints the commands (`setup-runner.ps1` when no runner is online, then `gh variable set SDLC_RUNS_ON --body self-hosted`), and a person runs them. A public repository never gets a self-hosted runner; there only the billing settings help.
3. `SDLC_RUNS_ON` names a self-hosted label: a runner with that label has to be online, and workflows of pull requests from forks have to be off. In an organization on github.com, a label that no self-hosted runner has can be the name of a larger GitHub-hosted runner; then the test run decides.

`python sdlc/tools/ci_preflight.py switch` starts a new test run first, so an old refusal is never enough. It sets the repository variable to `self-hosted` only when all of this holds:

- GitHub refuses the hosted job for a billing or budget reason;
- the repository is private (not public, not internal);
- "Run workflows from fork pull requests" is off (Settings > Actions > General), and this account can see that;
- a runner registered for this repository is online;
- no runner of the organization has the label `self-hosted`, and this account can list those runners. That takes an organization admin whose `gh` token also has the scope `admin:org`; `gh auth login` does not give it, so in an organization `switch` usually refuses and a person sets the variable. Do not give an agent's token that scope for this. GitHub gives a job to any idle runner with its label, so a shared runner of the company could take it, and nobody agreed to that. A repository of a user has no such runners;
- no runner group of an enterprise is open to the repository, and this account can list the runner groups: no list shows the runners in such a group;
- `SDLC_RUNS_ON` can be read and names no self-hosted label, and no earlier switch of this repository is on record.

A person agreed to run this repository's jobs on that machine by registering the runner; that step stays with a person. The value from before, the time, and the reason go to `.sdlc/usage/ci-runner.json` (local, ignored by git) and the activity log (in git). The factory continues only after a green test run on the new runner, or while that runner works on a job. When the test run fails, the variable stays, because GitHub refuses the jobs anyway, and a person gets the link of the run. When GitHub refuses the change itself, the agent does not try again: a person sets the variable, or deletes the record to allow a new attempt.

The way back is `python sdlc/tools/ci_preflight.py switch --back`, for example after the budget was raised or a new billing month began. It restores the value from before and proves the hosted runner with a test run; when GitHub still refuses, the result names `switch` again. It is never automatic: while all jobs run here, no answer of GitHub shows that hosted jobs would start again, and trying at every check would move the jobs to and fro. It restores only what `switch` changed and GitHub confirmed. Whoever changes the variable by hand after a `switch` also deletes `.sdlc/usage/ci-runner.json`; otherwise `switch --back` could later undo that person's value.

`python sdlc/tools/ci_preflight.py confirm` then starts `.github/workflows/ci-preflight.yml` once and waits for the result. Everything together takes at most 8 minutes; a run that did not finish by then is cancelled. A runner takes one job at a time, so the test run would only wait behind another job. `check` therefore says ready, without a test run, while a job of this repository that started in the last 6 hours runs on the label, or while an online runner with the label is busy and every list of runners could be read. This shows that jobs start, not that they succeed: the next check on a free runner starts the test run again. A runner that is busy with the test run of another session also counts as at work. A test run that waited in vain is judged the same way.

A test run that fails, is cancelled, or does not end in time can be green the next time, so it ends with exit code 4 and the link of the run. It is blocked only when a repeat cannot help: GitHub refuses the job for billing, no runner with the label is online, or the workflow itself is wrong. After a test run that failed, was cancelled (GitHub also ends a job at its time limit this way), or hung (its job had run for more than 2 minutes when the time was up), a job at work is no proof for 24 hours: only a green test run is. The result is in `.sdlc/usage/ci-preflight.json` and counts for 24 hours (`SDLC_CI_PREFLIGHT_HOURS`), for the same repository and label. Exit codes of both commands: 0 ready, 1 blocked (the lines name who does what), 3 a test run is needed (`check` only), 4 nothing is known, because GitHub did not answer or the test run can be green the next time: ask again. Autopilot asks again after 5 minutes and stops after `max_failed_rounds` such answers.

## After a reboot or sign-out

WSL stops an idle distro and the runner services with it. The set-up therefore starts a hidden `wsl.exe -d <distro> --exec sleep infinity`, which keeps the distro running until sign-out or reboot. After either, start it again (no keep-alive runs then, so the script takes the WSL default distro; add `-Distro <name>` when the runner lives in another one); the runner services start with the distro:

```powershell
.\sdlc\actions-runner\setup-runner.ps1 -Org <org> -KeepAliveOnly
```

For work that depends on CI for hours without anyone at the machine, set sleep and hibernate on AC power to never (`powercfg /change standby-timeout-ac 0`, `powercfg /change hibernate-timeout-ac 0`) and pause Windows Update for that time (Settings > Windows Update > Pause updates). A sleeping machine or an update restart takes the runner offline, and its jobs wait in the queue.

## Removing a runner

1. On GitHub: the repository's Settings > Actions > Runners > the runner > Remove (an organization runner: the organization's settings). From a terminal: `gh api repos/<org>/<repo>/actions/runners --jq '.runners[] | [.id, .name, .status] | @tsv'`, then `gh api -X DELETE repos/<org>/<repo>/actions/runners/<id>`. Deleting the repository removes its runners too.
2. In the distro, as the normal user: `cd ~/actions-runner-<org>-<repo> && sudo ./svc.sh stop && sudo ./svc.sh uninstall`, then delete the folder (an organization runner: `~/actions-runner-<org>`).

## Security

- A self-hosted runner executes the workflow code of the repository on this machine as the WSL user (a member of the `docker` group when Docker is present). The trust boundary is the Windows user account plus every repository registered on this machine, not the single repository.
- A job can read and change the Windows user's files under `/mnt/c` (other checkouts and their `.env` files, SSH keys, browser profiles) and start Windows programs as that user (WSL interop).
- All runners on the machine run as the same Linux user. A job of one repository can read the credentials (`.credentials`, `.credentials_rsaparams`) and the `_work` folder of every other runner, and so take those runners over.
- A job can change files that the next set-up run executes as root: `svc.sh` and `bin/installdependencies.sh` in the runner folders, and the helper copy in `%TEMP%`.
- When `SDLC_RUNS_ON` names a label of this runner, or is not set while GitHub-hosted runners are switched off (the jobs then reach the runner through its label `ubuntu-latest`), every Linux job of the repository's workflows can run here, also `backport` (a token that writes contents and pull requests) and `release-tag` (the release app's key and the right to push `v*` tags). With `self-hosted` that means any self-hosted runner that serves the repository: its repository runners and every organization runner in a group open to it. Whoever controls one of those machines can read those credentials. Whoever may change the variables of the repository or the organization, register a runner for the repository, or change the organization's runner groups chooses where those jobs run. Where other self-hosted runners serve the repository (its Settings > Actions > Runners lists them), set the variable to a label that only this machine carries (`-Labels 'ubuntu-latest,<label>'`).
- So register only private repositories whose contributors you would trust with that Windows account: never a public repository, never one whose pull requests from forks start workflows (keep "Run workflows from fork pull requests" off in Settings > Actions > General), and never switch on public repositories for a runner group. Only that setting keeps the code of a fork away: a condition in a workflow file does not, because the pull request can change the file. `ci_preflight.py` blocks while the setting is on. Use one machine, or at least one dedicated Windows user, per trust domain: repositories of different clients or of different sensitivity do not share it.
- `ci_preflight.py switch` lets an agent send the jobs of this repository to this machine without asking. From then on the code of every branch in the repository runs here, also code an agent wrote a minute ago and nobody has reviewed. The jobs that carry tokens, `backport` and `release-tag` with the key of the release app, run on the same machine after that code, and the work folder stays between jobs: code of an earlier job can wait there for them. `switch` refuses when a runner of the organization or the enterprise could take the jobs. Its conditions are a check inside the tool, not a wall: an agent with your GitHub rights could change the tool. To take the possibility away, stop or remove the runner.
- The work folder (`_work`) and Docker images and volumes stay between jobs. Workflows must not leave secrets on disk, and they remove their containers and volumes (section Containers in CI).
- The script asks GitHub for a registration token and hands it to its helper inside WSL on standard input; the helper passes it to the runner's `config.sh` in an environment variable, not on a command line. The token is neither printed nor stored and expires after one hour. While `config.sh` runs, processes of the same Linux user, such as a job running at that moment, can read it.
- Registering and removing a runner changes GitHub settings and this machine. These are human actions, like the others in `AGENTS.md` under "Never".
