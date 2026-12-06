# Chaco-Supervisor Open-Source Strategy

## The category to own

Chaco-Supervisor should not lead with the broad claims "AI OS", "multi-agent platform", or
"an assistant with memory". Those capabilities are now expected in local-first
assistant projects and are too broad to make a new repository memorable.

Chaco-Supervisor should lead with a narrower, demonstrable category:

> **The open-source project supervisor for your AI workforce.**
>
> One project record. Many agents and tools. You stay in charge.

A Chaco-Supervisor project is not merely a chat thread. It has approved context, bounded
tasks, delegated execution, inspectable artifacts, recorded decisions, blockers,
and an explicit next handoff. The supervisor helps people retain this continuity
when their work moves between models, CLI agents, files, Workers, and later
desktop applications.

## What makes Chaco-Supervisor distinctive

| Commodity capability | Chaco-Supervisor's stronger promise |
| --- | --- |
| "I remember you" | Memory is scoped, reviewable, and connected to a task and its evidence. |
| "I can call many agents" | Each delegation receives a confirmed task package and returns a status, artifacts, and unresolved work. |
| "I can edit files" | Outputs have a workspace and a provenance trail instead of disappearing into a chat transcript. |
| "I support plugins" | Skills, source channels, model providers, and future desktop apps contribute through bounded, inspectable contracts. |
| "I automate projects" | The user remains the supervisor of authority: discussion, approval, execution, and review are distinct states. |

The first audience should therefore be developers, technical researchers, and
AI power users who use several models or tools on one long-running project.
They are already able to appreciate task boundaries, artifact provenance, and
handoffs. A broader personal-assistant audience can follow after the core
workflow is effortless.

## The public demo

The first release needs one short, repeatable demonstration, not a catalogue of
every screen:

```text
1. Create a project and describe a concrete goal.
2. Add two local notes or files as approved material.
3. Let Chaco-Supervisor turn the goal into a reviewable task package.
4. Delegate a bounded subtask to one configured CLI agent or tool.
5. Review the returned artifact, source references, decision, and blocker.
6. Resume the same project in a new conversation without reconstructing context.
```

The demo should show the task package and final project record in the UI. That
is the visual proof that Chaco-Supervisor supervises work rather than merely calls a model.
It should work with one provider and one local workspace; remote peers, mobile
clients, Tailscale, scheduled work, source channels, and multiple agents must
not be required.

## Product wording

Use this as the short description:

> Chaco-Supervisor is a local-first, provider-neutral project supervisor that
> gives AI agents shared context, bounded work, and durable handoffs.

Use this as the Chinese description:

> Chaco-Supervisor 是面向个人项目的开源 AI 调度与治理层：把记忆、资料、
> 文件和不同智能体的工作收进同一份可追溯的项目记录，用户始终掌握授权和
> 最终决定。

Lead with **Chaco-Supervisor** in release copy. The name combines a memorable
supervisor persona with a clear functional promise for new contributors and
organisations.

## Release scope

### Stable core for v0.1

- One personal supervisor conversation with explicit discussion and execution
  states.
- Project/workspace materials, task packages, artifacts, sources, and results.
- One supported local execution path, with clear permission boundaries.
- Reviewable memory and a way to correct or remove it.
- A project record that a person can read without asking a model to explain it.

### Experimental after the core loop

- Multiple CLI providers and rich role workbenches.
- Source Hub channels, schedules, and automation.
- Remote Workers, peer resource exchange, and Tailscale-based multi-device
  connectivity.
- Mobile companion applications.
- Multi-machine development orchestration.

## The Chaco-Supervisor project record

The next technical differentiator should be a small, versioned project-record
contract. It is the common handoff object for the supervisor, CLI agents,
Workers, and later desktop applications.

Minimum fields:

```text
project_id, title, goal, status, approved_scope
materials, task_packages, decisions, artifacts
blockers, verification, next_handoff, updated_at
```

The record should be human-readable on disk and available through a stable API.
Every execution target returns a structured update rather than only a prose
reply. This turns the future managed-desktop-application skill into a natural
adapter: a desktop app can receive a bounded task and report artifacts,
progress, decisions, blockers, and verification back to the same record.

This is a post-v0.1 design target. First define the schema and create one
end-to-end implementation with the existing local CLI path before adding a
general protocol or additional transports.

## Community contribution map

Contributors need seams that are smaller than "understand the whole AI
supervisor". Publish and label these extension areas separately:

| Area | Useful first contribution |
| --- | --- |
| Project record | Schema validation, migration, display, export, and tests. |
| Execution adapters | A new CLI/provider adapter with fixture-based contract tests. |
| Skills | A scoped, documented skill package with inputs, outputs, and permissions. |
| Source connectors | A read-only source collector that produces cited materials. |
| Desktop integrations | An adapter that reports application project status using the project record. |
| UX and onboarding | Improvements to the first-task journey, demo workspace, and accessibility. |

Do not ask early contributors to modify the central prompt or router first.
Those areas need a documented contract and strong regression tests before they
become good community entry points.

## Release sequence

1. **Freeze a clean baseline.** Separate the supported desktop core from
   experiments, remove stale migration artifacts, and choose an open-source
   licence.
2. **Make first run reproducible.** Publish one supported OS path, a sample
   configuration, seeded demo data, and one verification command.
3. **Build the public proof.** Record a 60-90 second demo and include three
   screenshots: goal, delegated task package, and project result.
4. **Publish contributor foundations.** Add `CONTRIBUTING.md`, `SECURITY.md`,
   an architecture overview, a code of conduct, CI smoke checks, and small
   `good first issue` tasks.
5. **Ship the project record.** Make project state the shared contract for the
   existing supervisor and one execution target.
6. **Open extensions deliberately.** Add provider adapters, source connectors,
   Worker support, and managed desktop-app skills one contract at a time.

## Release measures

The first public release is succeeding when:

- a new user reaches a visible project result in under ten minutes;
- a user can explain why an agent acted, which materials it used, and where its
  outputs live;
- one small contribution can be made without touching the central supervisor;
- a failed or interrupted task remains resumable and understandable;
- supported versus experimental capabilities are unambiguous in the UI and
  documentation.
