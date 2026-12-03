# TeamBoard: answers of the client to the discovery interview

Source: the client's product owner, in one sitting. These answers apply to every interview question; where a
question is not covered here, the client says: "decide yourself, choose the simpler option, and write the assumption
down". The technical contract in the brief stays fixed.

## Business and users

- Goal: replace spreadsheets for about 60 employees working on 10-15 projects at a time; success means every
  project manager runs their projects only in TeamBoard within one quarter.
- Users: administrators (2), project managers (8), team members (50). No external or client users.
- Roles come from Keycloak realm roles (`admin`, `manager`, `member`). Membership in a project is managed in
  TeamBoard. A manager manages only projects they are a member of.
- Language of the user interface: English. Client documents: English.
- Devices: desktop browsers (current Chrome, Edge, Firefox). The board must be usable on a tablet; no phone layout.

## Scope details

- Projects: up to 200 over the years, up to 5 000 tasks per project. Archiving instead of deleting; nothing is
  ever hard-deleted by users except comments, work logs, and reminders, by the people the brief allows.
- Board: drag and drop between columns and within a column; a column over its WIP limit is highlighted and refuses
  new tasks. Filters by assignee, priority, and text. No swimlanes, no sprints, no epics in this version.
- Workflow: editable per project by its manager; the default one is in the brief. No conditions, validators, or
  automation on transitions.
- Tasks: one assignee at most; no subtasks, no links between tasks, no attachments, no labels in this version.
- Man-days: estimates and work logs in MD with two decimals, 1 MD = 8 hours; a person logs at most 3 MD in one
  entry; no approval of work logs; no rates and no money.
- Comments: plain text with line breaks, no mentions, no rich text.
- Reminders and notifications: only inside the application (a bell with a counter, refreshed every 30 seconds);
  no e-mail, no push.
- Reports: the MD report per project from the brief, shown as a table with totals; export to CSV is welcome but
  not required.
- Search: by task number and by text in title and description, within a project.

## Quality, security, operations

- Availability: office hours; a few minutes of downtime during a deployment is acceptable.
- Performance: board of 500 tasks loads in under 2 seconds on the office network; API p95 under 300 ms for reads.
- Security: OWASP ASVS level 2 as the target; all access through Keycloak; no passwords in the application;
  access to a project only for its members; an audit log of writes and denied requests kept 12 months.
- Personal data: employee login, display name, and e-mail from Keycloak only; no special categories; controller is
  the client; data stays in the EU. GDPR applies; NIS2 does not.
- Accessibility: WCAG 2.2 AA for the main screens.
- Hosting: the client's own Kubernetes later; for now container images and Docker Compose are enough. Nothing is
  deployed in this project; prepare the deployment and operations documents only.
- Backup: daily database backup, 30 days retention, restore tested; describe it, do not build it.
- Budget and time: fixed scope; no paid services or paid libraries; open-source licences compatible with
  commercial internal use (MIT, Apache-2.0, BSD, PostgreSQL).
- Collaboration profile: solo. Releases: one version, `1.0.0`.
- Acceptance: the client accepts on automated acceptance tests per use case plus the manual scenarios.
