# Topic News Profile Generation

## Scope

AI profile generation is a draft helper for `/topic-news` profile creation. It does not save data automatically. The generated profile is written only when the user confirms the form and calls the normal profile save API.

## Flow

```text
1. UI sends topic/name/description/current keywords/source packs to POST /api/topic-news/profiles/generate.
2. Backend tries the configured LLM with a strict TopicProfile JSON schema.
3. If the LLM is unavailable, empty, or returns invalid JSON, backend returns deterministic fallback output.
4. UI fills the editable profile form with the draft.
5. User reviews and saves through POST /api/topic-news/profiles or PUT /api/topic-news/profiles/<profile_id>.
```

## Generation Rules

```text
keywords | Used for collection queries. They can be broader topic phrases.
entities | Used for indexing and retrieval. They should be concrete organizations, products, models, policies, people, technologies, or events.
alias_map | Alias -> canonical entity name. Example: DeepMind -> Google DeepMind.
entity_type_hints | Canonical entity name -> organization/product/model/person/policy/technology/event/location/topic/unknown.
excluded_terms | Generic terms and page noise that should not enter the entity index.
source_policy | Select source packs conservatively; custom source packs must come from user input.
kb scope | Each profile maps to an isolated topic_news_<profile_id> KB scope.
report language | Daily report body must be Chinese; original titles, sources, and proper nouns may stay in original language.
```

## Entity Quality Guidance

- Prefer stable canonical names: `Google DeepMind` instead of sometimes using both `DeepMind` and `Google DeepMind`.
- Add common spelling and language aliases when useful: product versions, Chinese names, old names, and short names.
- Do not add generic entities such as `AI`, `news`, `article`, `source`, `market`, `report`, `posts`, `image`, or `UTC`.
- When unsure whether a term is a topic or entity, keep it as a keyword first and let later collected evidence promote it.

## Code Paths

```text
server/app/extend_util/topic_news/profile_generator.py | generation service and guidance constant
server/app/views/topic_news.py | POST /api/topic-news/profiles/generate
chat/src/views/TopicNewsView.vue | UI draft generation and editable form fill
chat/src/api/topicNews.js | frontend API wrapper
tests/unit/test_topic_news_profile_generator.py | fallback and normalization tests
```
