---
type: Security
ids: TASK-415
---
- Guard: the subcommands that only people run are found behind options and under Windows program names: `terraform` and `tofu` `apply`/`destroy`, `pulumi up`/`destroy`, `kubectl delete`/`drain`, and `publish` of `npm`, `pnpm`, `yarn`, and `cargo` (`terraform -chdir=infra apply`, `kubectl -n app drain node1`, `npm --prefix web publish`, `pnpm -r publish`, `cargo +nightly publish`, `yarn npm publish`, `npm.cmd publish`). Before, only the form with the subcommand directly after the program name was refused. Builds, tests, plans, and reads stay allowed.
