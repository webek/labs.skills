from . import backlog, context, decisions, docs, events, feedback, git, live, project, questions, usage

ROUTERS = [project.router, events.router, docs.router, context.router, backlog.router, decisions.router,
           feedback.router, git.router, questions.router, usage.router, live.router]
