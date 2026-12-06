# Agent Toolkit Skill Runtime

This directory contains the active skill runtime used by `agent_toolkit`.

## Current model

The runtime has one execution model: selected packaged skills contribute
relevant `SKILL.md` guidance to the current agent prompt. Skills are not
callable tools and do not start nested agents.

Search and paper retrieval are no longer modeled as skills. They are direct
tools with editable tool profiles:

- `site_scoped_search---run`
- `paper_search---run`

The active flow is:

1. Load the frontend-selected skills and their `capability.json`
2. Select relevant instructions
3. Inject those instructions into the current agent prompt

## Runtime surface

Active runtime tools may include:

- `paper_search---run`
- `site_scoped_search---run`
Skills are never exposed as callable tools.

## Skill package expectations

Each skill directory is still package-shaped:

```text
skill-name/
|- SKILL.md
|- capability.json
|- skill_index.json
|- scripts/
|- references/
`- resources/
```

Common metadata fields in `capability.json`:

- `skill_id`
- `name`
- `description`
- `config_schema`
- `metadata.context` / `skill_context`

Notes:

- If the mode fields are omitted, execution mode is inferred from the capability spec.
- Execution-mode metadata from older packages is ignored by the toolkit runtime.

## Main modules

- `runtime_profile.py`: infer execution mode and build inline skill prompt text
- `loader.py`: load packaged skills
- `container.py`: execute packaged scripts safely
