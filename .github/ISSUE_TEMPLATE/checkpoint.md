---
name: Checkpoint review
about: A slice of the application is ready for human review (non-blocking)
title: "CP-###: <slice> ready for review"
labels: ["type:checkpoint"]
---

## Covers
UC-###, UC-###

## How to run
Tag `cp/CP-###` on `main`: `git fetch --tags && git checkout cp/CP-### && ./run.sh setup && ./run.sh dev` (Windows: `.\run.ps1 setup; .\run.ps1 dev`)
URL: <url> · Demo account: <role / login>

## What to check
1. <step> → expected: <result>

## Your feedback
Comment below with one of:
- `accepted`
- `rejected: <what is wrong>` (becomes BUG-###)
- `change: <what should be different>` (becomes CR-###)

Work continues while you review.
