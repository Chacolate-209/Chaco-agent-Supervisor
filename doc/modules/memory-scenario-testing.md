# Memory system scenario testing

This suite tests the memory system through its component APIs rather than by
running a complete supervisor conversation. It is intended to answer two
questions separately:

1. Does each memory layer preserve and transform information correctly?
2. Does retrieval return useful memory without injecting unrelated material?

## Test boundary

Every run uses an isolated temporary directory and temporary databases. It does
not read or modify the user's real memory store, project-memory database, or
conversation memory file.

The deterministic mode stubs only the extraction model response. All parsing,
normalization, persistence, entity merge review, graph projection, fact edits,
KnowledgeAgent retrieval, experience-card generation, ranking, and prompt
rendering use the production implementation.

The optional live mode calls the configured extraction model repeatedly. It is
used to measure semantic quality and consistency, not as the default regression
gate.

## Scenario matrix

| Layer | Scenarios | Main assertions |
|---|---|---|
| Fact extraction | stable preference, conditional/negative rule, multiple facts, resource locator, alias, conversation-memory source, assistant-only claim, one-off task edit, local edit reason, explicit document standard | fact count, domain, source strength, evidence, entities, resource location, rejection of non-durable content |
| Entity and graph | relation and attribute projection, repeated projection, explicit alias, reviewed merge, same-name disambiguation, stable project identity, fact correction | idempotency, no automatic unsafe merge, provenance-aware replacement, no stale graph after an edit |
| KnowledgeAgent | paraphrased preference, constraint, resource, entity relation, corrected fact, unrelated query, multi-query block pipeline | required recall, ignored/old fact exclusion, graph context, negative-retrieval precision, subquestion coverage, reranking, and removal of raw rejected candidates from the transfer block |
| Experience capture | auto-active nodes, user correction/ignore, ReasoningBank-style cards | undeleted nodes become cards by default; user correction removes or updates them; card kinds and length limits |
| Experience retrieval | current task, same-project history, cross-project similarity, unfinished task, unrelated task, semantic path and lexical fallback | scope labels, ranking, exclusion rules, negative-transfer control |
| Experience application | task-package prompt rendering | bounded cards are injected with source labels and non-authoritative wording |

## Running the suite

From the repository root:

```powershell
python server/scripts/test_memory_scenarios.py --mode deterministic
```

To inspect model extraction consistency, with the project's model configuration
available:

```powershell
python server/scripts/test_memory_scenarios.py --mode live --repeat 3
```

To run both in one isolated environment:

```powershell
python server/scripts/test_memory_scenarios.py --mode all --repeat 3
```

The command writes:

- `deliverables/memory-scenario-report.md`: short human-readable baseline.
- `deliverables/memory-scenario-report.json`: per-case details for diagnosis and
  before/after comparison.

The process exits with code `1` if any expected behavior fails. A failing case is
therefore a product finding, not automatically a test-harness failure.

## Extraction acceptance boundary

Durability is decided from grounded source evidence, not from the model's
paraphrase. A model cannot turn “this time” into “from now on” by writing the
latter only in its summary.

- A task-local command, parameter change, page edit, or local reason is rejected.
- A preference is retained when the evidence explicitly states a reusable
  preference, standard, template rule, default, or cross-task scope.
- The stored fact describes the reusable rule, not the execution step that
  happened to reveal it.
- Lightweight repair only recovers explicit locators, aliases, named locations,
  and named rule sources from grounded text. It does not run a second semantic
  inference pass.
- A resource candidate without a real locator is rejected. A pure alias
  statement is folded into a peer fact from the same evidence rather than stored
  as an additional preference.

## Reading the results

The most important metrics are not a single aggregate score but the balance of:

- extraction coverage: durable facts and important conditions are preserved;
- merge safety: aliases merge while ambiguous same-name entities remain apart;
- correction consistency: edited facts cannot expose an old graph projection;
- retrieval recall: relevant facts and experience are found after paraphrasing;
- retrieval precision: unrelated queries return no memory or experience;
- application safety: recalled experience is labelled as reference material and
  cannot override the current task or the user's explicit instructions.

The deterministic cases are deliberately small and auditable. New regressions
should first be added as a minimal scenario here, then fixed in production code,
and finally kept as a permanent regression case.
