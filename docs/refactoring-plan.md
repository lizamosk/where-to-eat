# Refactoring plan

29 December 2026. `AGENTS.md` has the rules and `ARCHITECTURE.md` the result; this file is only what is left to do and
why we chose what we chose. Delete it at the end.

## Steps

1. [x] Remove Google, saved searches and AI cost tracking.
2. [x] New backend: domain, migrations, locks, API, jobs, with tests on the running application.
   - [x] The decisions of the menu check are in the core, `domain/menu_check.py`.
3. [x] Website on the new API, with types generated from it. Then delete `server/`, the old `tests/`, `requirements.txt`, `.flaskenv` and the root
   `pyproject.toml`; rewrite `README.md` and the Postman collection.
4. [x] CI on GitHub Actions: the checks, and a build of both images that starts them. Renovate, like Homelab: no
   automerge, a minimum release age, actions and images pinned.
5. [ ] Import of the existing database, prepared on a laptop: restore the dump, mark migration 0001 as applied
   (`uv run yoyo mark --batch --no-config-file --database postgresql+psycopg://… -r 0001.initial migrations`), start the
   application so it migrates, load every restaurant once through the domain, and dump the result as SQL. On the server,
   Postgres loads this file from `/docker-entrypoint-initdb.d` at its first start, so nobody works in the database by hand. Tried on a copy on 29 December: 3,058 of 3,109 restaurants stay
   and all of them load. The other 51 came from Google and have only a name. Then `download-overture` and `import-overture`
   before `read-menus`: the old data does not say what kind of place a restaurant is.
6. [ ] Release: a version tag publishes `ghcr.io/lizamosk/where-to-eat-api` and `-web`.
7. [ ] Homelab merge request: API, website, Postgres 18 that only the API and the jobs can reach, timers for the jobs. Private, behind
   Tailscale and Authentik.

`/simplify` runs at the end of every step.

**For lizamosk**, the repository's owner:

- [ ] Make the CI checks `backend`, `web`, `images` and `workflows` required on `main`.
- [ ] Turn on push protection, Dependabot alerts and the default setup of CodeQL.
- [ ] Install the Renovate app.
- [ ] After the first release, make the two packages public, or give Homelab a read token.

## Choices

| Question | Choice | Why |
|---|---|---|
| Language | Python, with mypy `strict` and no `Any` | The menu rules were tuned on real websites, and the libraries for messy pages and PDFs are here. mypy reports a state that a `match` forgets |
| Server | FastAPI on uvicorn | uvicorn is the production server. More load: more pods, so gunicorn would only add a second process manager |
| Design | Functional core, imperative shell | Mostly a pipeline with a few real rules. Full domain-driven design is for bigger, more complex systems |
| Database | psycopg and plain SQL | The search depends on Postgres. No ORM to learn |
| Migrations | yoyo, when the application starts | Plain SQL files. Like Immich: a deploy is only a new image |
| Work that must not run twice | Postgres advisory locks | Works across pods, and a dead pod frees its lock. No queue or Redis |
| `robots.txt` | Protego | Scrapy's parser instead of our own |

## Skills

`/simplify` and `/code-review` come with Claude Code. The rules of this project are in `AGENTS.md`.

| Skill | Decision |
|---|---|
| `ponytail` (DietrichGebert/ponytail, MIT, commit `c0184881`) | Installed, one file. Not the plugin: it adds hooks and a task board |
| `ub-mode` (unclebob) | No. Good, but nearly the same as `ponytail` and `AGENTS.md` |
| `design-postgres-tables` (timescale/pg-aiguide) | No. It recommends `CHECK (status IN (...))`, the opposite of our rule |
| `postgres-database-migration` (the same) | Later, when a table is so big that a lock hurts |
| `property-based-testing` (trailofbits/skills) | Optional. The domain tests already use Hypothesis |
| `modern-python` (trailofbits/skills) | No. It replaces mypy and Renovate |
| Generic domain design skills | No. They bring layers that we don't need |
| Our own | Only when an instruction is too long for `AGENTS.md` |
