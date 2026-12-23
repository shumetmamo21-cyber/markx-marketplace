# MarkX Marketplace

A multi-vendor marketplace that starts in Ethiopia: one page per product, many
verified sellers' offers under it, each with a price that shows when it was
last confirmed.

> **Status (23 December 2026): built, and live for testing since 2 December
> 2026, with no real customers yet.** Everything of Release 1 is built and
> tested: the buyer's, the shop's and the staff's pages in English and Amharic,
> orders from the cart to the handover, sign-in with email or Telegram, the
> seller bot, MarkX's fee and bills, and an open marketplace with digital
> products. It runs on one server at a temporary address, with test data. MarkX
> does not hold or move customers' money.
> See [docs/DEVELOPMENT_STATUS.md](docs/DEVELOPMENT_STATUS.md) for exactly what
> exists.

## Start here

| Read | For |
| --- | --- |
| [MARKX_MASTER_BLUEPRINT.md](MARKX_MASTER_BLUEPRINT.md) | The product: strategy, requirements, architecture, roadmap. The single source of truth; edition 3.0 |
| [docs/DEVELOPMENT_STATUS.md](docs/DEVELOPMENT_STATUS.md) | What is built, what is tested, what is not, and known problems. Next task: waiting for the founder's choice |
| [docs/DECISIONS.md](docs/DECISIONS.md) | Engineering decisions and every departure from the blueprint |
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | How the code is organised |
| [docs/SETUP.md](docs/SETUP.md) | How to run and test it |
| [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md) | The production stack, how it is put on the server, and every setting; procedures in [docs/runbooks/](docs/runbooks/) |
| [AGENTS.md](AGENTS.md) | Rules for AI coding agents working here |
| [docs/HANDOFF.md](docs/HANDOFF.md) | The last session's report, the decisions waiting on the founder, and the brief for the next engineering session |

## Stack

Python with FastAPI, SQLAlchemy and Alembic on PostgreSQL. The web app is
Next.js with TypeScript and Tailwind CSS (`apps/web`). The founder confirmed this stack in
the blueprint (section N).

## Rules that never bend

- MarkX never holds customers' money.
- No secrets in the repository.
- The founder's existing AWS servers and payment bot are never touched.
- Nothing is claimed to work unless it was run.
