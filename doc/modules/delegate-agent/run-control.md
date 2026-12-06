# Supervisor CLI run control

This control plane applies to CLI work launched by the supervisor. Workbench
role execution remains a separate subsystem.

## Lifecycle

Each run owns `data/cli_runs/<run_id>/state.json` and an append-only
`events.jsonl`. Durable states are `queued`, `running`, `recovering`,
`continuing`, `cancelling`, `completed`, `failed`, and `cancelled`. On a server
restart an active ledger is closed as `server_restarted`; the stable task
package remains the source for recovery, so the old OS process is never
mistaken for a controllable run.

Provider output is exposed as dialogue text plus provider-neutral lifecycle
events: `status`, `tool_start`, `tool_end`, `approval_required`,
`question_required`, `artifact`, `final`, and `error`.

## Non-interactive policy

The scheduler does not write answers into a provider's confirmation prompt.
Providers are launched with their own unattended permission configuration.
Explicit policy denial fails closed. If a fully confirmed task is returned as
a conversational question, the scheduler may continue once in the same task
thread using the smallest reversible assumption; a repeated question is
returned to the supervisor as `needs_user_input`.

Stop terminates only the process tree registered for that run. A steer or
continue instruction is applied at the next provider turn boundary, normally
through the same native session. This avoids reintroducing interactive-stdin
deadlocks.

## Result boundary

The stable task package and terminal transcript retain full execution evidence.
The supervisor loop receives a bounded result capsule containing status,
summary, artifacts, verification, blockers, retryability, and run/session IDs.

## Consultation

Advice and capability bids always use a fresh read-only temporary thread and a
fresh provider session. The compact answer is returned, then the Chaco thread
and provider session are removed. Unrelated consultations therefore share no
history and do not inflate a CLI's persistent context.

