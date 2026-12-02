# n8n-nodes-heyma

**Released control surface:** [Wax operator guide](../wax/docs/CONTROL-SURFACE.md)
contains the live Holocene/n8n links, active folder binding, graph publishing
boundary and verified deployment procedure. The `wax-*-workflow.json` exports
below are disabled starter templates; `*-release.json` captures the active
Wax-owned graphs.

A private n8n community-node package (version **0.3.0**, **18 node types**) for controlling HeyMa's Wax audio pipeline.

Wax remains the single owner of recording, archiving, transcription, and enrichment. Every node here is a thin control client: each invokes the canonical `wax` CLI, which keeps capture serialization, sentinels, state transitions, retries, and receipts inside Wax. Nodes never execute pass scripts, never read `passes.d/` or the SQLite ledger, and never schedule anything.

## Nodes

### HeyMa (`Recording`)

- **Start Recording** — starts a Wax capture with an optional label and Opus bitrate.
- **Stop Recording** — stops the active capture, or a specific capture ID, and returns the finalized inbox path and audio metadata.

### Wax Enrichment Pass (`WaxEp`)

One node for every enrichment pass, with TWO OPERATIONS:

- **Author (Graph Only)** — the DEFAULT. Pure authoring: no execution, no CLI call, zero side effects. The node's job is to exist in the graph with its pass, its conditions and its two ports; exporting the workflow and compiling it with `wax pipeline import` freezes the node into a Wax pipeline. Executing an author node just echoes one summary item per input (with the export→compile note) on `continue`. Because the operation is the default and the item/attempt fields are hidden while authoring, a valid authoring graph shows NO missing-field warnings in the editor.
- **Run (Preview One Item)** — the explicit CLI-backed preview: runs `wax ep run` for the `Item Or Document ID` below. A response body with `state: "failed"` (Wax exits zero for operation-level failures) becomes a workflow-visible error item with the pass's `reason_code`. Deliberately not a scheduler: automatic execution belongs to the Wax worker, which owns the plan, the attempt budget, and the dead-letter receipts.

The pass list is **not static**: the `Pass` parameter loads options live from `wax catalog --json`, so a new `passes.d/*.yaml` appears in the editor without a package change — disabled and placeholder passes included, so availability is visible at authoring time.

**Graph authoring outputs.** The node exposes TWO STOCK MAIN output ports — `continue` (index 0, ordering only) and `requires` (index 1, gated — the target pass `requires` this one). Both are real `main` connections, so the editor wires and renders them like any other node; the *kind* of edge travels as the source output index, and `wax pipeline import` maps index 0 → `after` edges and index 1 → `requires` edges. Manual execution emits results on `continue` only, so clicking Execute cannot double-run downstream work wired to `requires`. The `When` / `Skip When` parameters (visible while authoring) carry JSON conditions (`When` is a list of clauses; `Skip When` is exactly `{field, equals}`). `wax pipeline import` compiles all of it into the pipeline definition; the parameters are ignored at execution time.

### Wax Pass nodes (`wax-pass-*`)

One n8n node per registered pass — **Wax Pass · Title Slug**, **Wax Pass · Classification**, … — generated from the shared `WaxPassNodeBase` (itself the generic Wax Enrichment Pass shell with the pass fixed, including the same Author/Run operation contract: author by default, no warnings on authoring graphs, explicit CLI-backed run). A graph authored with per-pass nodes reads as itself in the editor. Regenerate deliberately after the pass registry changes:

```bash
cd /home/delorenj/HeyMa/components/n8n-nodes-heyma
npm run nodes:passes   # reads `wax catalog --json`, emits nodes/wax-pass-<slug>/, updates the manifest
```

Generated files carry an AUTO-GENERATED banner and are committed: the node manifest must stay reviewable and travel-safe. Each generated node lives at `nodes/WaxPass<Class>/WaxPass<Class>.node.ts` — the basename MUST be the PascalCase class name, because n8n's native `PackageDirectoryLoader` derives the class to instantiate from the manifest basename (`new (require(path).<basename>)()` inside a `vm.Script`); a kebab-case basename is not a valid identifier and kills the entire package load, legacy nodes included. `description.name` keeps the kebab slug (`wax-pass-title-slug`), which is the identity stored in existing workflow exports. Node icons reference the shared `file:../HeyMa/heyma.svg` (n8n resolves `file:` icons relative to each node's own directory). `tests/nativeLoader.test.cjs` loads the whole built package with the REAL installed n8n-core loader — no mocks — and asserts every manifest entry loads and every icon resolves to a file on disk.

### Wax Calls (`WaxCalls`)

Call-log operations against `wax calls`:

- **Ingest Telnyx Event** (default) — feeds one Telnyx webhook event to `wax calls event`. The event JSON travels on **stdin, never argv** (it contains phone numbers and recording URLs). `Event Source` is `item` (the whole webhook item; Wax finds the envelope inside) or `field` (a dot path into the item, default `body`). `Fetch Voicemail` (default on) lets Wax pull a newly completed voicemail's WAV into the inbox; off passes `--no-fetch`. `Execute Once` defaults **off** here — one webhook delivery is one event, so every item must be ingested.
- **Sync** — `wax calls sync` with a `Since` window (default `2d`); pulls CDRs, recordings and webhook deliveries from the Telnyx API.
- **Show Call** — `wax calls show` for a session id, leg id, item id or file name.

This node is the push half of the call log: workflow `9BkQCtKxdEtPWLAn` ("On Telnyx DeLoSIP Event", released by `components/n8n-workflows/telnyx_calls.py`) wires the Telnyx webhook to it and turns a returned `ended: true` into `bloodbank.telephony.call.ended` plus one ntfy line. The pull half is Candybar's `wax-calls-sync` job; n8n never schedules it.

### Wax Pipeline (`WaxPipeline`)

Encapsulates a whole graph — passes, trigger, folder bindings — behind pipeline-level CLI operations plus a pure authoring posture:

- **Configure (Authoring)** — the wrapper posture for importable workflows: sets `trigger`, `folders` (the editor's Folders collection), `failurePolicy`, `enabled`, `description` and `version` on this node. Executing it is a pure preview (no CLI call): it echoes the normalized configuration — including flattening the Folders collection to the plain path list `wax pipeline import` compiles. The pipeline *name* is not authored here; import derives it from the workflow name (or `--name`).
- **Compile** — explicitly validate and adopt authored graphs (`wax pipeline compile`); `definition_id` exposes drift until then.
- **Import Workflow** — compile an exported n8n workflow JSON into a versioned pipeline (`wax pipeline import`). This is the graph-authoring path: the export is mapped (wrapper → trigger/folders/policy/enabled/description/version, Wax Pass nodes → graph nodes with conditions, stock `main` connections → edges by SOURCE OUTPUT INDEX: output 0 `continue` → `after` edges, output 1 `requires` → `requires` edges) and validated — unsupported node types, dynamic expressions, cycles, duplicate passes, dangling requirements, malformed connection shapes and non-zero source/target output indexes are rejected loudly. A workflow with NO connections compiles to a graph with NO edges (the registry's edges are never inherited). Imported versions are system-managed: an identical re-import is a no-op, a changed export increments (never downgrades). n8n never executes the imported graph.
- **Show** — one pipeline snapshot: trigger, nodes, edges, bindings, drift (`wax pipeline show`).
- **Scan Documents** — seed new bindings and process new arrivals only, never backfills (`wax documents scan`). Naming a pipeline makes the scan an explicit operator action: it runs the compiled graph even while authored `enabled: false` (the toggle gates automatic worker pickup, not a human invoking the pipeline).
- **Run Document** — manually run a compiled pipeline over one Markdown file (`wax documents run`) — equally explicit: works while disabled.

n8n is the authoring surface, the Wax CLI is the compiler, and Wax is the executor. The node never edits YAML and never activates anything: enabling a pipeline stays a Wax-side act.

### Example workflows

`examples/wax-documents-workflow.json` and `examples/wax-transcription-workflow.json` are real n8n exports showing gated (source output 1, `requires`) vs continue (source output 0, `continue`) edges, wrapper configuration via the Configure (Authoring) operation, and annotation sticky notes. Both ship with the wrapper's `enabled` toggle off — importing them compiles but activates nothing:

```bash
wax pipeline import components/n8n-nodes-heyma/examples/wax-documents-workflow.json
wax pipeline import components/n8n-nodes-heyma/examples/wax-transcription-workflow.json
```

## Contract shared by all nodes

- Every operation is one validated CLI invocation — slugs, pipeline names, IDs, and absolute paths are regex-checked before any process starts.
- Absolute paths only for both the Wax executable and `WAX_ROOT`; PATH lookup is never used.
- Large or sensitive payloads (a Telnyx call event) go to the CLI on **stdin**, never argv; stdin is always closed after the write.
- Wax's JSON response object is parsed into the n8n item output (arrays are rejected); `stderr` is preserved when Wax writes one.
- CLI failures (non-zero exit) and exit-zero operation failures both surface as error items under `continueOnFail`, with exit code, stderr, and stdout attached.

## Requirements

- Self-hosted n8n running on the same Linux host and user session as Wax.
- Node.js 22 or newer.
- An active `waxd.service` and an absolute Wax shim path (normally `/home/delorenj/HeyMa/bin/wax`).
- Access to the host's PulseAudio/PipeWire and systemd user session (Recording only; the Wax nodes need just the CLI).

This package intentionally isn't eligible for n8n Cloud. Native mode requires local process execution and the owner's audio/user-systemd integration. Container clients can opt into the [bounded owner-call adapter](docs/wax-owner-call.md) without mounting HeyMa, HOME, audio, display or a Docker socket. That contract is source/rehearsal-only until separately reviewed and deployed; it does not enable any host capability by itself.

## Build and test

```bash
cd /home/delorenj/HeyMa/components/n8n-nodes-heyma
npm install
npm test
npm run lint
npm run pack:check
```

The tests use temporary fake Wax executables. They never touch the real microphone, inbox, ledger, or daemon. The generator-parity test runs `tools/generate-pass-nodes.mjs` against a throwaway package copy via `WAX_NODES_ROOT`, so regenerating in tests never rewrites the committed nodes or manifest.

## Install in self-hosted n8n

Build the package, then install it into n8n's community-node directory:

```bash
cd /home/delorenj/HeyMa/components/n8n-nodes-heyma
npm run build

mkdir -p ~/.n8n/nodes
cd ~/.n8n/nodes
npm install /home/delorenj/HeyMa/components/n8n-nodes-heyma
```

Restart n8n after installation. On this host n8n's community-node `package.json` depends on this directory with a `file:` link, so `node_modules/n8n-nodes-heyma` is a **symlink to the working tree**: after any source change, `npm run build` here and `pm2 restart n8n` is the whole deploy. (The tarballs under `~/.local/share/wax/packages/` are archived rollback artifacts, not what is loaded.) In the editor, add **HeyMa** (Recording), **Wax Enrichment Pass**, a **Wax Pass** node, **Wax Pipeline**, or **Wax Calls**, then choose the operation.

## Configuration

All nodes default to the production paths on this host:

- **Wax Executable:** `/home/delorenj/HeyMa/bin/wax`
- **Wax Root:** `/home/delorenj/HeyMa`
- **Timeout:** 30 seconds for start; 3700 seconds for stop/finalize; 120 seconds for the Wax nodes
- **Execute Once:** enabled

`Execute Once` prevents a multi-item input from accidentally issuing the same lifecycle action more than once. Disable it only when intentionally stopping several explicit capture IDs (Recording) or running a pass across several items (Wax nodes).

## Output

Start Recording returns Wax fields such as `started`, `target`, `source`, and `pid`. Stop Recording returns fields such as `rid`, `path`, `duration_s`, `bytes`, and segment counts. The Wax nodes return the CLI's JSON response object verbatim (`wax ep run` state and reason, compile receipts, pipeline snapshots, document-run results). Every output also includes `operation` where applicable and preserves n8n item pairing.

## Compatibility

Developed and validated against n8n 2.18.4 and the `@n8n/node-cli` 0.44.4 toolchain.

## Deploying the document scenario (exact commands)

Everything below is prepared and verified; the activation steps are yours.
Nothing is activated by building, committing, or importing as written —
`doc-standard` and both example workflows ship disabled.

**1. The folder.** A dedicated inbox, distinct from the transcript vault
(`~/d/Transcripts` is Wax output; binding it would double-enrich):

```bash
mkdir -p ~/d/Inbox/Wax
```

**2. Deploy the new Wax code and restart the daemon** (worker-owned scanning,
frozen pipelines, heartbeat — the running waxd predates all of it):

```bash
cd ~/HeyMa && git pull
systemctl --user restart waxd.service
wax pipeline status        # the drain loop must be enabled for scanning
```

**3. Compile the documents pipeline** (creates the binding, unseeded — an
empty folder seeds as "0 documents" and still never processes history):

```bash
wax pipeline compile doc-standard
wax pipeline show doc-standard
```

**4. Enable and let the worker own it** (or keep it disabled and drive it by
hand — both are supported states, and the difference is honest):

```bash
# flip enabled: true in components/wax/config/pipelines.d/doc-standard.yaml, then:
wax pipeline compile doc-standard
wax documents scan doc-standard   # seeds; afterwards the worker scans every 120s
```

While disabled, NAMING the pipeline is an explicit operator action:
`wax documents scan doc-standard` and `wax documents run doc-standard <file>`
run the compiled graph despite `enabled: false` (the toggle gates automatic
worker pickup, not a human invoking it). Only the worker's unnamed scan
respects the disabled state. An arrival that exhausts its attempt budget is
dead-lettered until you re-arm it — no ledger surgery:

```bash
wax documents retry doc-standard   # re-arms exhausted receipts; the next scan retries
```

**5. Install this adapter into n8n** (per Install above):

```bash
cd ~/HeyMa/components/n8n-nodes-heyma && npm run build
mkdir -p ~/.n8n/nodes && (cd ~/.n8n/nodes && npm install ~/HeyMa/components/n8n-nodes-heyma)
# restart n8n, then the Wax Pass / Wax Pipeline / HeyMa nodes appear in the editor
```

**6. Author or import graphs in n8n** (optional — YAML authoring is equally
first-class):

```bash
wax pipeline import ~/HeyMa/components/n8n-nodes-heyma/examples/wax-documents-workflow.json
```

Then watch it in Holocene's Wax tab (worker heartbeat, graph, recent runs) or:

```bash
wax documents list --state processed
wax catalog --json | jq '."pipelines"'
```

Only enabled, document-capable passes run on documents. As of 2026-11-05 the
document-capable set is `classification`, `title-slug`, `project-extraction`,
`dictionary-correction` and `summarize` (`ticketable` is document-capable but
disabled). The compiled `doc-standard` v10 pipeline runs `classification`,
`title-slug` and `project-extraction`.
