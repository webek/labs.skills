# Self-hosted Actions runner (Windows with WSL2)

The factory's workflows (`.github/workflows/sdlc-checks.yml`, `backport.yml`, `release-tag.yml`) and the application CI a project adds use `runs-on: ubuntu-latest`. A self-hosted Linux runner that carries the label `ubuntu-latest` takes those jobs, so no workflow file changes. Use it when GitHub-hosted runners are not available to the project, for example when the organization's Actions limits are used up. Otherwise stay on GitHub-hosted runners and skip this standard.

The scripts are in `sdlc/actions-runner/` and run in PowerShell (Windows PowerShell 5.1 or PowerShell 7) on the Windows machine that hosts the runner. **A person runs them, never an agent**: they install packages as root inside WSL and register a runner on GitHub.

## Repository runner or organization runner

| | Repository runner (the usual path) | Organization runner |
|---|---|---|
| Command | `setup-runner.ps1 -Org <org> -Repo <repo>` | `setup-runner.ps1 -Org <org>` |
| Who can register it | an admin of that repository | an organization admin |
| Serves | that repository only | every repository its runner group allows |
| On the machine | folder `~/actions-runner-<repo>` with its own systemd service; one instance per repository, any number side by side | folder `~/actions-runner`, one service |
| A new project repository | run the set-up for it | nothing to do |

## Prerequisites

- Windows with WSL2 and a distro (name `Ubuntu`; `-Distro` for another) whose default user is a normal user, not root: `wsl --install -d Ubuntu`, then create the user.
- GitHub CLI `gh` on Windows, signed in on the project's GitHub host as an admin of the repository (or of the organization): `gh auth login --hostname <host>`.
- Docker Desktop with WSL integration switched on for the distro (Settings > Resources > WSL integration), when the application CI uses containers or services.
- The GitHub host is `-GhHost <host>`, else the environment variable `GH_HOST`, else `github.com`. For GitHub Enterprise Cloud with data residency set `$env:GH_HOST = '<company>.ghe.com'` in the terminal (or in the PowerShell profile) and leave `-GhHost` out.

## Set-up

Run the commands from the root of a factory checkout. Every step skips what is already done, so after a failure run the same command again.

```powershell
# 1. Once per machine: a test repository with its own runner proves the whole chain (on a company host: GH_HOST set, see Prerequisites).
gh repo create <org>/runner-check --private
.\sdlc\actions-runner\setup-runner.ps1 -Org <org> -Repo runner-check -TestRepo runner-check
# 2. Once per project repository. It must exist and may be empty: registration creates no branch and no commit.
.\sdlc\actions-runner\setup-runner.ps1 -Org <org> -Repo <repo>
```

One run installs packages and switches systemd on in the distro (restarting the distro once when systemd was off), downloads the current runner release into the runner folder, registers the runner as `<computer name>-wsl` (`-RunnerName`) with the label `ubuntu-latest` (`-Labels`), installs and starts its systemd service, starts the WSL keep-alive, and waits until GitHub shows the runner online. With `-TestRepo` it then pushes `.github/workflows/runner-check.yml` to that repository and fails unless the job succeeds on this runner.

`-TestRepo` names a repository of its own. For a repository runner it must equal `-Repo` (a job reaches only the runners of its own repository), and the test pushes a commit, so never point it at a project repository.

An organization admin registers one runner for all repositories instead: `.\sdlc\actions-runner\setup-runner.ps1 -Org <org> -TestRepo runner-check` (the script creates `runner-check` when it is missing). Add `-FixGroup` when the script warns that the Default runner group does not serve all repositories.

## Check the runner

```powershell
.\sdlc\actions-runner\check-runner.ps1 -Org <org> -Repo <repo>
```

Read-only. It prints `OK`, `WARN`, or `FAIL` per row and ends with `RUNNER READY` (exit 0) or `RUNNER NOT READY` (exit 1); a `FAIL` row names the command that repairs it. Rows: the runner is registered for the repository or its organization, is online, carries `ubuntu-latest`, is reachable through its runner group (organization runner), the WSL keep-alive runs, the runner service is active, Docker answers inside the distro (`WARN` when it does not), and a job of `runner-check.yml` in `-TestRepo` (default `runner-check`) succeeds on this runner. That job is the only thing the check starts; with `-SkipRunnerTest` it changes nothing at all, and in that form an agent may run it to find out why CI does not start. Run the check after the set-up, after a reboot, and before work that depends on CI for hours.

## Every new factory project

Create the project repository, then run step 2 for it before the first pull request. Keep `runs-on: ubuntu-latest` in every workflow the project adds; a job with another label never reaches this runner.

## GitHub-hosted runners can still take the jobs

The label `ubuntu-latest` also matches GitHub-hosted runners. While they are enabled, GitHub may hand a job to a hosted runner, where it waits or fails when the organization's limit is used up. Only an organization or enterprise admin can switch them off. So check where a job ran: the `-TestRepo` test compares the job's `runner_name` with this runner, and `gh api repos/<org>/<repo>/actions/runs/<run id>/jobs --jq '.jobs[].runner_name'` prints it for any run.

## After a reboot or sign-out

WSL stops an idle distro and the runner services with it. The set-up therefore starts a hidden `wsl.exe -d <distro> --exec sleep infinity`, which keeps the distro running until sign-out or reboot. After either, start it again; the runner services start with the distro:

```powershell
.\sdlc\actions-runner\setup-runner.ps1 -Org <org> -KeepAliveOnly
```

For work that depends on CI for hours without anyone at the machine, set sleep and hibernate on AC power to never (`powercfg /change standby-timeout-ac 0`, `powercfg /change hibernate-timeout-ac 0`) and pause Windows Update for that time (Settings > Windows Update > Pause updates). A sleeping machine or an update restart takes the runner offline, and its jobs wait in the queue.

## Removing a runner

1. On GitHub: the repository's Settings > Actions > Runners > the runner > Remove (an organization runner: the organization's settings). From a terminal: `gh api repos/<org>/<repo>/actions/runners --jq '.runners[] | [.id, .name, .status] | @tsv'`, then `gh api -X DELETE repos/<org>/<repo>/actions/runners/<id>`. Deleting the repository removes its runners too.
2. In the distro, as the normal user: `cd ~/actions-runner-<repo> && sudo ./svc.sh stop && sudo ./svc.sh uninstall`, then delete the folder.

## Security

- A self-hosted runner executes the workflow code of the repository on this machine, with the rights of the WSL user (a member of the `docker` group when Docker is present). Register it only for private repositories whose contributors you trust, never for a public repository or one that accepts pull requests from forks.
- The work folder (`_work`) and Docker images and volumes stay between jobs. Workflows must not leave secrets on disk.
- The script asks GitHub for a registration token, hands it to its helper inside WSL on standard input, and neither prints nor stores it; the token expires after one hour.
- Registering and removing a runner changes GitHub settings and this machine. These are human actions, like the others in `AGENTS.md` under "Never".
