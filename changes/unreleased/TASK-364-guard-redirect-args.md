---
type: Fixed
ids: TASK-364
---
- Guard: a force-with-lease push of an own work branch followed by a redirect (`2>&1`, `>log`, `2>/dev/null`) is no longer refused with "force-with-lease is allowed only on your own work branch". The guard read the redirect as a refspec; git's rules now read only the command without redirects, as bash passes it, so a push bash would make stays refused. The guard change is an owner patch (Q-012).
