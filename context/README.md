# Context inbox

Drop here everything the factory should know about the project, at any phase. Agents read it, turn it into documentation (brief, requirements, use cases, ADRs), and record what they used in `docs/00-discovery/sources.md`.

| Folder | What goes in | Examples |
|---|---|---|
| `client/` | Materials received from the client, unchanged | brief, specification, RFP, emails, existing system docs, designs, spreadsheets, sample data (anonymized) |
| `team/` | Work done by our people | meeting notes, workshop results, manual analysis, sketches, verbal agreements, estimates |
| `reference/` | External knowledge | integration API docs, regulations, standards, competitor screenshots, brand book |

## Rules

1. **Never edit a file after it was processed.** Add a new file instead (`2026-10-14-meeting-notes.md`); changed files are detected and re-processed, but a new file keeps history clear.
2. **Name files** `YYYY-MM-DD-<short-topic>.<ext>` when the date matters (notes, emails, feedback).
3. **Readable formats.** Agents read Markdown, text, PDF, images, CSV, JSON, HTML. For Word, Excel, PowerPoint, Visio, Figma, archives, or audio, add a text export next to the original with the same name (`spec.docx` + `spec.md` or `spec.pdf`).
4. **No secrets, no real personal data.** Remove passwords, API keys, and real customer records before adding; use anonymized samples. This folder is committed to git.
5. **Start a note with its purpose.** One line at the top of team notes: who, when, what was decided.

## How the factory uses it

- At intake and on every resume, the orchestrator runs `python sdlc/tools/context.py scan` and processes new or changed files.
- Before gate G1 new content updates the documents directly. After G1 any change in behavior becomes a change request (`CR-###`).
- Processed files are marked with `python sdlc/tools/context.py ack <file> --used-in "<documents or IDs>"`.
