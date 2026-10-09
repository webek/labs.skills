from . import backlog, context, decisions, docs, events, feedback, git, project

ROUTERS = [project.router, events.router, docs.router, context.router, backlog.router, decisions.router,
           feedback.router, git.router]
