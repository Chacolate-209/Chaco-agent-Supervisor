# Mobile-to-server API contract audit

Audited against `server/app/views` on 2026-09-18 before repository migration.

## Connection rule

The mobile setting accepts a hostname/IP or a full HTTP(S) URL. It is normalized to:

```text
http(s)://<host>:<port>/api/connect/
```

`7000` is the default port. Retrofit routes without a leading slash are therefore legacy
connect routes below `/api/connect/`; routes beginning with `/api/` are rooted at the same
server origin. This is intentional and matches the server blueprints.

| Mobile route group | Configured Retrofit route | Server view prefix | Status |
| --- | --- | --- | --- |
| Legacy schedules, food and thresholds | relative paths such as `mobile/schedules` | `/api/connect` | matched |
| Chat message + SSE | `/api/chat/*` | `/api/chat` | matched |
| Life ingest and timeline | `/api/life/*` | `/api/life` | matched |
| Mobile workspace | `/api/workspace/mobile/*` | `/api/workspace` | matched |
| Agent workbench | `/api/agent-workbench/*` | `/api/agent-workbench` | matched |

The system-notification SSE endpoint is derived as
`/api/connect/mobile-events`; the chat SSE endpoint is derived as `/api/chat/sse`.

## Authentication

`/api/life` has an optional write-token gate controlled by server environment variable
`CHACO_LIFE_INGEST_TOKEN`. When configured, writes require `Authorization: Bearer <token>`
or `X-Life-Token`. The mobile client now attaches its Keystore-protected optional token only
to `/api/life/*` requests. The other audited mobile routes currently have no corresponding
mobile authentication contract, so no unsupported token is sent to them.

## Repository migration boundary

- `LifeRepository`: typed timeline operations; existing timeline UI remains untouched while
  its in-progress changes are reviewed.
- `WorkspaceRepository`: overview, file-list and archive metadata are now used by the file
  UI. Binary upload/download remain dedicated transport operations because they need streaming
  and cancellation.
- `WorkbenchRepository`: profiles, run history and async send operations are now used by the
  workbench UI.

All repository calls share endpoint normalization, timeout, optional life token, redacted
request logging and centralized transport/business-failure handling through `ApiClient`.

## Build environment issue

The failed Gradle run was not an application source failure. Gradle attempted to download
Android AAPT2 from Google's Maven repository through `127.0.0.1:7890`, where the connection
was refused. The source is the project file:

```text
<repository>\AI_Receiver\gradle.properties
```

with these entries:

```properties
systemProp.https.proxyHost=127.0.0.1
systemProp.https.proxyPort=7890
```

Either start the intended local proxy on port 7890, or remove/comment those two entries before
running `gradlew.bat :app:testDebugUnitTest` again.
