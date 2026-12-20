# Project context

Read PLAN.md for the current task, incident notes and backlog when resuming work. Check Git for the latest status.

# Язык проекта

Сообщения коммитов, заголовки и описания PR, документацию и рабочие заметки пиши по-русски. Имена веток и идентификаторы в коде оставляй на английском.

# Git workflow

- Before making changes for a new task, check the working tree and run `git fetch origin main`. Preserve unrelated work.
- Create a separate branch from the updated `origin/main` before editing. Use `git switch --no-track -c <branch> origin/main` with a short descriptive name such as `feature/svet-changes`, `fix/visible-svet-replies` or `refactor/reminder-service`.
- Continue an existing task on its own branch. Do not commit directly to main.
- Run the relevant tests and review the staged diff. Push the task branch when requested. Merge only on explicit request.
