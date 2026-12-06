# Chaco Worker

Chaco Worker is the lightweight companion-node application.  Its source is
kept separate from local data and generated build output so it can be bundled
or deployed without the full Chaco desktop project.

## Layout

- `chaco_worker/` — Python HTTP service, task execution, local CLI discovery,
  controlled workspace transfer and panel media APIs.
- `chaco_worker/local_cli.py` — the task executors: the host's own
  `dsh` / `codex` / `claude` CLI, started headless in the job sandbox.
- `apps/floatmd/` — Worker-owned Markdown reader/editor, started on demand by
  the Worker service.  Notes live in `data/worker/workspace/storage/notes`,
  never inside this source directory.
- `desktop/` — Tauri + Vue floating panel, built in two fixed forms:
  `host` (bundled with the main system; file repository only) and `worker`
  (standalone install; transfer/Agent/settings).  `src-tauri/target/`,
  `dist-host/`, `dist-worker/` and `node_modules/` are generated build output.
- `scripts/make_bundle.sh` — produces a portable helper bundle containing the
  Python service and FloatMD.

## Task execution

The Worker does not embed an agent runtime.  A task is run by a coding CLI that
already exists on the device, so the CLI keeps its own model credentials and
permission model:

| Executor id | Command | Notes |
| --- | --- | --- |
| `deepseek_harness` (alias `dsh`) | `dsh --profile headless --json -` | `DSH_PERMISSION_MODE=workspace-write` |
| `codex` | `codex exec --json --sandbox workspace-write --skip-git-repo-check -` | |
| `claude` | `claude -p --output-format stream-json --verbose --permission-mode acceptEdits` | |

A master-signed `worker-file/v2` job is **pulled by the Worker**: after
pairing, the Worker keeps an outbound heartbeat and claims jobs from the master
(`/api/agent/children/<child_id>/jobs/claim`).  It downloads the manifest and
input hashes over that outbound link, runs the job, then uploads the signed
result and declared artifacts back.  No inbound port or public IP is required.

The old push endpoint `POST /v2/jobs` remains for LAN/legacy use.  The CLI is
started with its working directory at the job root (`input/`, `work/`, `out/`),
and only files under `out/` are published as artifacts.

Execution is enabled in two places:

1. **Panel → Agent → 在本机跑** — the device owner picks a CLI and a goal; the
   Worker runs it immediately without a master signature.
2. **Master-signed work** — off by default.  Enable "允许主系统签发的任务调用
   本机 CLI" in the same panel section (`data/worker/panel-config.json`), or set
   `CHACO_WORKER_ALLOW_CLI=1` as the deployment default.

## Data root

Worker identity (`node-identity.json`), run history and the panel config all
live in the data root, so it must be stable across restarts.  Resolution order:

1. `CHACO_WORKER_DATA` (explicit path)
2. `CHACO_DATA_PATH/worker` (deployment parity with the main system)
3. a real checkout → `<repo>/data/worker`
4. standalone node → `%LOCALAPPDATA%\ChacoWorker` on Windows,
   `$XDG_DATA_HOME/chaco-worker` elsewhere

It is never derived from the current directory: a shortcut started from another
folder would otherwise produce a new identity that the main system sees as a
new device.  The floating panel has a Worker-address field (default
`http://127.0.0.1:7100`) so a node can run the service on another port, and the
panel starts/supervises the local service when nothing is listening (a manually
started service is detected and left alone).

## Two panel forms

The panel is no longer one binary that detects its role at runtime.  The mode is
fixed when the frontend is built (`PANEL_MODE=host|worker`) and each form has its
own Tauri product/identifier:

| Form | Build | UI |
| --- | --- | --- |
| Host (main-system companion) | `npm run bundle:host` | schedule / file repository / shortcuts / tools |
| Standalone Worker | `npm run bundle:worker` | schedule / transfer / shortcuts / Agent / tools / settings |

`bundle:host` copies the executable to `chaco-panel-host.exe`; the main system
launcher looks for that name and passes only `CHACO_DESKTOP_PANEL_URL` /
`CHACO_DESKTOP_PANEL_TOKEN`.  `bundle:worker` copies the worker executable to
`chaco-worker-standalone.exe`; the integrated Electron build reuses the same
worker frontend and copies it to `chaco-worker-integrated.exe`.

There is no `CHACO_DESKTOP_MODE` switch inside the panel anymore.  The host
build never starts the local Worker service and has no transfer/Agent/settings
tabs; the standalone build never shows the main-system file repository.

## Development

```powershell
$env:PYTHONPATH = "$PWD\chaco_worker;$PWD"
python -m chaco_worker --host 127.0.0.1 --port 7100

cd chaco_worker/desktop
npm install
npm run tauri dev
```

For an installed Worker, start FloatMD from the panel.  The service resolves
it from `apps/floatmd`, supplies the current Worker notes directory, and only
passes the main-system model profile for that process session.

## Bundle boundary

`make_bundle.sh` copies source only; runtime files such as `data/worker`,
Rust `target/`, Node dependencies and test caches are intentionally excluded.
The resulting bundle exposes `run_worker.sh` and `run_floatmd.sh` and needs no
copy of the main system's source tree.
