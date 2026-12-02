# Bounded Wax owner-call (INFR-184)

Candidate source contract, **not a deployment or live Wax success claim**. This is
a GoF Adapter for container clients of the owner CLI, not a generic command broker.
It adds no daemon, watcher, scheduler, socket listener or pipeline owner. waxd
retains capture, state, archival, transcription, enrichment and retry ownership.
Clockin/Orwell is a separate owner's contract, not part of this package.

## Default and opt-in

With `WAX_N8N_OWNER_CONFIG` **unset**, every existing node takes its unchanged local
absolute-CLI path. Existing workflows, node type names and defaults are retained.
The only native validation change rejects unknown recording operation values.

With it set to an absolute client JSON config path, CLI-backed operations use the
owner-call adapter and **never fall back to local exec** on a refused/failed call.
The workflow's absolute executable/root fields remain validated for compatibility,
but are not sent to or honored by the owner. Configuration is operator-owned,
not expression-controlled node input. The client host/container must supply SSH
and only its dedicated config, key and known-hosts files, not HOME or HeyMa mounts.
This change does not provision any files, keys, permissions, services or routes.

Client config (nonsecret paths only):

```json
{"sshExecutable":"/usr/bin/ssh","sshConfig":"/run/wax-owner/ssh.conf"}
```

`sshExecutable` is optional (default `/usr/bin/ssh`); it is an absolute,
operator-trusted executable, not workflow input. The fake rehearsal substitutes
this executable only, and still invokes the real packaged owner command.

SSH config must define **only** the `wax-owner` alias, using an existing owner SSH
service, a dedicated forced-command identity, pinned known hosts and no agent or
password fallback. Example configuration template (no key material):

```sshconfig
Host wax-owner
    HostName OWNER_HOSTNAME
    User OWNER_USER
    IdentityFile /run/wax-owner/key
    IdentitiesOnly yes
    IdentityAgent none
    UserKnownHostsFile /run/wax-owner/known_hosts
    StrictHostKeyChecking yes
    PasswordAuthentication no
    KbdInteractiveAuthentication no
```

The adapter fixes `-T`, BatchMode, RequestTTY=no, ClearAllForwardings,
PermitLocalCommand=no, ConnectTimeout=5, ConnectionAttempts=1, alias `wax-owner`
and remote command `wax-n8n-v1`. It does not accept destination/argv overrides.
No shell is used by the adapter. Its environment is only PATH and LANG.

## Owner boundary

A dedicated key on the **existing** SSH service must have a fixed authorized-key
command equivalent to the following (paths must match the reviewed installation):

```text
restrict,command="/ABSOLUTE/node /ABSOLUTE/n8n-nodes-heyma/tools/wax-owner-call.cjs /ABSOLUTE/wax-owner.json" PUBLIC_KEY
```

Do not install this example during source review. The owner command checks
`SSH_ORIGINAL_COMMAND` exactly when present; it never evaluates it. SSH owner
policy must not accept client-controlled environment (`AcceptEnv`/user environment)
that can alter Node startup. No unrestricted account key, forwarding, PTY, shell,
agent forwarding, Docker socket, display, whole checkout or HOME mount is needed.

Owner config chooses the absolute CLI, absolute runtime root, capabilities and
maximum execution time. Start from no capabilities and explicitly allow only the
needed ones. Example **inert** config:

```json
{
  "executable": "/ABSOLUTE/HeyMa/bin/wax",
  "waxRoot": "/ABSOLUTE/HeyMa",
  "allowedKinds": [],
  "timeoutMs": 30000,
  "environment": {}
}
```

This is trusted owner config, not a request field. The CLI receives a fresh
PATH/LANG/WAX_ROOT environment, never the SSH or n8n inherited environment.
Only owner-explicit HOME, XDG_RUNTIME_DIR, DBUS_SESSION_BUS_ADDRESS, PULSE_SERVER
and WAX_* values may be added in `environment`; WAX_ROOT cannot be overridden.
Prefer nonsecret values and existing owner credential references, never values in
source/config/logs. Owner capability enablement and runtime environment integration
need a separate deployment decision, not inferred from this fake-provider proof.

### Version 1 operations and limits

Request is `{version:1, command:{kind:...}, timeoutMs:...}` on stdin. Both client
and owner reject unknown fields/types/kinds and rebuild fixed argv through the
existing Wax node validators. No request executable, environment, root, arbitrary
argv or file path is accepted.

| Kind | Fixed CLI prefix and bounded inputs |
|---|---|
| `recordingStart` | `--json rec start`; label <=120 chars, no path separators/newlines/NUL; bitrate 16k/24k/32k/48k/64k |
| `recordingStop` | `--json rec stop`; optional validated capture ID |
| `catalog` | `--json catalog` |
| `callsEvent` | `--json calls event [--no-fetch]`; JSON object <=256 KiB on CLI stdin, never argv |
| `callsSync` | `--json calls sync [--since WINDOW] [--no-fetch]`; existing window validator |
| `callsShow` | `--json calls show REF`; UUID or 16-hex item ID |

File/pipeline/document/pass execution is deliberately **not** in the callable
contract. Pure graph authoring still has zero CLI/transport side effects. Calls
that fetch require deliberate owner capability configuration; this proof enables
nothing on the host. These are existing Wax actions, not new customer call actions.

- Config read <=16 KiB; wire request <=272 KiB; event <=256 KiB.
- Request timeout 1..120 seconds; owner cap 1..120 seconds (default 30 seconds).
  Effective process deadline is the smaller. Remote stop must explicitly use a
  timeout <=120 seconds; native stop retains its 3700-second default. Longer
  finalization is unsupported remotely, not silently clamped or polled.
- Owner stdin read deadline 5 seconds. Client deadline adds 6 seconds for SSH
  connection/setup. Output combines stdout+stderr <=1 MiB at each process boundary.
- Both ends use hard SIGKILL of the child process group on deadline/overflow, so a
  SIGTERM-ignoring direct child cannot hang the request. No retries or timers that
  schedule work; the only timers are bounded request deadlines.
- Owner response `{version:1,response:OBJECT}` only; CLI stderr/errors are not
  reflected across the interface. Node errors are generic and fail closed under
  `continueOnFail`. Native errors retain existing stderr/stdout semantics.
- Timeout may occur after the owner accepted an action. It is **not** cancellation
  or exactly-once proof; never blindly retry a recording action. Wax retains its
  own serialization and receipts. A capability is not an application workflow.

## Executable rehearsal

Build in an isolated worktree, **never the deployed working checkout** (the live
n8n package is a symlink to its `dist/`). Reuse installed tooling without installs:

```sh
npm run build && npm test && npm run lint && npm run pack:check
python3 tools/rehearse-wax-owner.py --evidence /PRIVATE/FRESH/DURABLE/DIRECTORY
```

The evidence parent must exist with mode 0700. The runner uses only the already
present pinned n8n image digest in its source, with no pull/install. It copies only
this built package's dist/manifest, the actual owner entry point and integration
test. It validates image and exact uniquely labelled container ID before start,
after copy, after exit and before cleanup. Docker isolation: network none, zero
mounts/ports, matching nonroot UID, dropped ALL caps, no-new-privileges, 1 CPU,
1 GiB memory+swap, 64 PIDs, no restart. `env -i` supplies PATH/NODE_PATH/TMPDIR only.
The disposable rootfs is writable because fake executable fixtures need an
executable filesystem; a tmpfs would itself be a mount. No host files are exposed.

Tests execute the **actual built HeyMa and WaxCalls node `execute` methods**, the
actual client request/SSH argv path, the actual owner CLI in a separate process,
and fake recording/call executables. Accepted operations, stdin fidelity, caller
root/environment exclusion, rejected inputs, disabled capabilities, malformed and
oversized requests, hard timeout, output overflow, invalid JSON and private error
redaction are exercised. Existing tests retain native/default compatibility.

**Limit:** SSH is a test double; wire encryption/authentication/known-host/key
policy and live audio/systemd/credentials are not exercised. No sshd/key setup or
production action was authorized. This is no-egress interface behavior proof, not
container cutover acceptance. Orwell, real clock/browser providers and INFR-182
consolidation are the parent/neighbor lane. Independent review must precede landing.
