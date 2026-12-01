# Agent names

The roles are defined in [`agents/`](agents), one file per role. Those files
are the single source of truth; everything else is generated from them.

| Role | Name | Tier | File |
|---|---|---|---|
| leader | Börje | A | [`agents/leader.md`](agents/leader.md) |
| developer | Ulf | B | [`agents/developer.md`](agents/developer.md) |
| tester | Tore | B | [`agents/tester.md`](agents/tester.md) |
| reviewer | Gunvor | A, maximum reasoning effort | [`agents/reviewer.md`](agents/reviewer.md) |
| security | Sigvard | A | [`agents/security.md`](agents/security.md) |
| architect | Arne | B | [`agents/architect.md`](agents/architect.md) |
| integration | Ingvar | A | [`agents/integration.md`](agents/integration.md) |

## Model per tier

Change models here, in one place, when models or providers change. Then set
the same values in `TIER_MODEL` in `tools/gen_agents.py` and regenerate.

| Tier | Meaning | Concrete model |
|---|---|---|
| A | Strongest reasoning, run at the highest reasoning or thinking effort the system supports | Strongest model available in the agent CLI. Set in your local herdr/CLI config. |
| B | Balanced: strong general coding model, good speed and cost | Mid-tier coding model of the same provider. Set in your local herdr/CLI config. |
| C | Fast, small model for mechanical tasks. No role uses it by default; the leader may use it for trivial lookups. | Smallest fast model of the same provider. |

Until concrete models are filled in, the generated Claude Code subagents use
`model: inherit`, which means every role runs on the session's model. Use the
strongest available model for the session so tiers A and B are both covered.

## How the agents run under herdr

[herdr](https://herdr.dev) is a terminal multiplexer for coding agents. It
has no agent-definition format of its own: it runs existing agent CLIs in
panes, and each CLI reads its own project files. So:

- Claude Code reads `CLAUDE.md` (which points to `AGENTS.md`) and the
  subagents in `.claude/agents/`.
- Codex and most other CLIs read `AGENTS.md`.
- If no subagent support is available, the leader runs each role as a
  separate herdr pane (or a clearly separated step) with that role's
  `agents/<role>.md` as its instructions.

## Generated files

| File | Generated from | How |
|---|---|---|
| `.claude/agents/<role>.md` (7 files) | `agents/<role>.md` | `python3 tools/gen_agents.py`. Each file says it is generated. Only the header format differs; the instructions are identical. |
