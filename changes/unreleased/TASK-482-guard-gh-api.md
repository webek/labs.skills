---
type: Security
ids: TASK-482
---
- The guard reads gh api as the request it sends: the method, the path, and the fields in every form that gh takes. Through the API it now refuses what it refuses as a gh command: an approval, a merge, a release, a run of a release or production workflow, a deployment, an event that starts workflows, and a change of the repository or organization, its members, files, refs, access, or protection, also with GraphQL. Reading, comments, commit statuses, and new pull requests stay allowed.
