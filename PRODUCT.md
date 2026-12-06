# Chaco-Supervisor Product Charter

## Name

- Public name: **Chaco-Supervisor**
- English name: **Chaco-Supervisor**
- Supervisor persona: **Chaco**

The product promise is supervision with visible scope, user approval, and
traceable outcomes. Existing `Chaco` names in source paths, runtime data, and
configuration are part of the project identity and remain stable.

## Product statement

**Chaco-Supervisor is a persistent AI work steward for individuals.**

It remembers the context that matters to a person, brings together their
materials and files, selects the right AI or tool for a task, and keeps the
result in an owned, searchable workspace.

Chaco-Supervisor is not another single-purpose autonomous agent and does not
try to replace the specialised agents a user already prefers. It is the
supervising layer that gives those agents durable context, a shared task
record, bounded access to materials, and a place for their outputs to live.

## Who it is for

The first users are people who already work with more than one AI tool and
need continuity across conversations, files, research, and devices:

- independent developers and AI power users;
- researchers and knowledge workers with long-running projects;
- people who want useful personal context without treating chat history as a
  file system or project manager.

The product should not position itself as a general consumer chatbot, a
replacement for an IDE agent, or an enterprise workflow suite.

## The v0.1 promise

> Give Chaco-Supervisor a goal. It uses your retained context and approved
> materials, gathers what is missing, delegates work when useful, and returns
> an inspectable result that remains in your workspace.

The first successful user journey is deliberately small:

```text
State a goal
  -> Chaco-Supervisor recalls relevant context and finds approved materials
  -> it gathers or cites missing information when asked
  -> it delegates an explicit task to an available AI/tool when appropriate
  -> it presents the result, files, sources, and remaining decisions
  -> the user can revisit the result as part of the same personal workspace
```

Success is not measured by how many agents or integrations are visible.
Success means a user can complete this loop reliably, understand what happened,
and continue the work later without reconstructing context.

## v0.1 core surface

The default product experience should centre on four concepts:

| Surface | User outcome |
| --- | --- |
| Conversation and task feed | State a goal, review progress, approve consequential work, and continue a task later. |
| Personal context | Inspect and correct durable memories, preferences, prior decisions, and knowledge boundaries. |
| Materials and workspace | Bring in files and collected sources, find them later, and retain produced artifacts. |
| Delegation | Send a bounded, inspectable task to a configured model, CLI agent, or tool and receive a recorded result. |

The initial navigation should make these surfaces easy to find. Settings,
model configuration, agent profiles, schedules, and specialised collections
belong behind progressive disclosure rather than competing with the first task.

## Capability boundaries

### Core in v0.1

- Persistent personal memory, conversation history, and knowledge retrieval.
- File/material ingestion, search, reference extraction, and workspace
  artifacts.
- Explicit task delegation to configured AI providers and local tools.
- Traceable task status, outputs, sources, and user decisions.
- A local-first desktop experience with clear configuration ownership.

### Advanced, not the default story

- Topic/news collection and specialised source channels.
- Agent profile management, external CLI providers, MCP and skills.
- Scheduled work and automation.
- Remote peers, Worker nodes, and cross-device file/resource exchange.
- Multi-machine development coordination.
- Mobile companion features.

These capabilities may ship behind an `Advanced` or `Experimental` label while
they mature. They must not be prerequisites for the core loop.

### Explicit non-goals for v0.1

- Replacing specialised coding agents, research agents, or an IDE.
- Fully autonomous execution without visible scope, permission, and results.
- Requiring a cloud account or an always-on remote machine for ordinary local
  use.
- Presenting every integration as equally mature or equally necessary.

## Product principles

1. **Continuity over novelty.** Each task should begin with useful context and
   leave behind useful, inspectable context.
2. **Ownership over hidden automation.** Files, sources, memory, credentials,
   and generated outputs must have clear homes and user-visible provenance.
3. **Delegation, not replacement.** Chaco-Supervisor coordinates capable
   models and tools instead of pretending one model is best at everything.
4. **Explicit authority.** Gathering, reading, writing, executing, and
   sharing are separate permissions; consequential actions need clear intent.
5. **A calm default.** The interface earns complexity only after the first
   useful task is complete.

## Open-source release definition

A public `v0.1.0` is ready when a new contributor can:

1. understand the product promise from `README.md` in under two minutes;
2. install and run one supported local configuration from documented steps;
3. complete the first successful task journey with demo or sample data;
4. identify stable, experimental, and unsupported capabilities;
5. find the architecture, contributor workflow, licence, security policy, and
   a reproducible verification command.

Before that release, the project should establish a clean release baseline,
choose an open-source licence, add contributor and security documents, provide
CI smoke coverage, and separate stable core packages from optional clients and
experiments.

## Later: managed desktop applications skill

Chaco-Supervisor may later provide a skill for non-CLI desktop applications.
The skill would let an application participate as a managed project tool:

- receive bounded work and project context from Chaco-Supervisor;
- report its current project, working state, completed work, artifacts, and
  blockers in a structured form;
- keep project progress current after it completes a user-approved action;
- allow Chaco-Supervisor to combine reports from desktop applications, CLI
  agents, Workers, and other AI providers into one project view.

This is a future integration protocol, not a v0.1 dependency. Its eventual
design must preserve application autonomy, user approval, and least-privilege
access.
