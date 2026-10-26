# UC-001 — <user goal as verb phrase>

- Covers: REQ-001, NFR-003
- Status: draft
- Primary actor: <role> · Stakeholders: <roles and their interest>
- Priority: must · Module: <bounded context, filled after architecture>

## Trigger

## Preconditions

## Postconditions
- Success:
- Failure:

## Main flow
1. <Actor> …
2. The system …

## Alternative flows
- 2a. <condition>: …

## Error flows
- E1. <condition>: the system shows … and …

## Business rules
- BR-001-1: <exact rule with values, e.g. "Password has 12–128 characters">

## Data
| Entity / data category | Read / write | Notes |
|---|---|---|

## UI / API notes
Screens, fields, messages (for the UX phase) or endpoints for system actors.

## Acceptance criteria

```gherkin
@UC-001
Feature: <user goal>

  Scenario: <main flow succeeds>
    Given …
    When …
    Then …

  Scenario: <BR-001-1 boundary>
    Given …
    When …
    Then …
```
