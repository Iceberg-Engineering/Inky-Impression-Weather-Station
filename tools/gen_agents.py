#!/usr/bin/env python3
"""Generate .claude/agents/*.md (Claude Code subagents) from agents/*.md.

agents/ is the single source of truth. Run after editing it:
    python3 tools/gen_agents.py
Only the header format is translated; the instructions are copied unchanged.
"""
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC, DST = ROOT / "agents", ROOT / ".claude" / "agents"
# Claude Code's subagent "model" field. "inherit" uses the session's model;
# replace per tier once concrete models are chosen in agent-names.md.
TIER_MODEL = {"A": "inherit", "B": "inherit", "C": "inherit"}


def parse(text):
    _, head, body = text.split("---\n", 2)
    meta = dict(line.split(": ", 1) for line in head.strip().splitlines())
    return meta, body.lstrip("\n")


def main():
    DST.mkdir(parents=True, exist_ok=True)
    for src in sorted(SRC.glob("*.md")):
        meta, body = parse(src.read_text(encoding="utf-8"))
        tier = meta["model_tier"].split()[0]
        out = (
            "---\n"
            f"name: {meta['role']}\n"
            f"description: {meta['name']} ({meta['role']}). {meta['description']}\n"
            f"model: {TIER_MODEL[tier]}\n"
            "---\n\n"
            f"<!-- Generated from agents/{src.name} by tools/gen_agents.py. "
            "Do not edit here; edit agents/ and regenerate. -->\n\n"
            + body
        )
        (DST / src.name).write_text(out, encoding="utf-8")
        print("wrote", (DST / src.name).relative_to(ROOT))


if __name__ == "__main__":
    main()
