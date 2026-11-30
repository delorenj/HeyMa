const assert = require('node:assert/strict');
const { chmod, mkdtemp, rm, writeFile } = require('node:fs/promises');
const { tmpdir } = require('node:os');
const { join, resolve } = require('node:path');
const test = require('node:test');
const { spawnSync } = require('node:child_process');
const { HeyMa } = require('../dist/nodes/HeyMa/HeyMa.node.js');
const { WaxCalls } = require('../dist/nodes/WaxCalls/WaxCalls.node.js');
const { runWaxSubcommand } = require('../dist/nodes/HeyMa/waxCli.js');
const { validateOwnerRequest, executeOwnerRequest, readOwnerConfig, boundedProcess } = require('../dist/nodes/HeyMa/waxOwner.js');
const ownerCli = resolve(__dirname, '../tools/wax-owner-call.cjs');

function context(parameters, json = {}) {
  return {
    getInputData: () => [{ json }],
    getNodeParameter: (name, _index, fallback) => parameters[name] ?? fallback,
    continueOnFail: () => true,
    getNode: () => ({ name: 'fixture', typeVersion: 1 }),
  };
}

async function fixture(t) {
  const dir = await mkdtemp(join(tmpdir(), 'wax-owner-'));
  t.after(() => rm(dir, { recursive: true, force: true }));
  async function script(name, body) {
    const path = join(dir, name);
    await writeFile(path, `#!${process.execPath}\n${body}`);
    await chmod(path, 0o700);
    return path;
  }
  const executable = await script('fake-wax', `
    let raw = '';
    process.stdin.on('data', b => raw += b);
    process.stdin.on('end', () => {
      const args = process.argv.slice(2);
      if (args.includes('stall')) { process.on('SIGTERM', () => {}); setInterval(() => {}, 1000); return; }
      if (args.includes('overflow')) { process.stdout.write('x'.repeat(1100000)); return; }
      if (args.includes('failure')) { console.error('PRIVATE_FAKE_ERROR'); process.exit(2); }
      if (args.includes('invalid')) { console.log('not JSON'); return; }
      console.log(JSON.stringify({ fakeProvider: true, args, input: raw ? JSON.parse(raw) : null,
        waxRoot: process.env.WAX_ROOT, inheritedSecret: !!process.env.FAKE_SECRET,
        inheritedHome: !!process.env.HOME, inheritedDisplay: !!process.env.DISPLAY }));
    });`);
  const owner = { executable, waxRoot: join(dir, 'fake-root'), allowedKinds: [
    'recordingStart', 'recordingStop', 'catalog', 'callsEvent', 'callsSync', 'callsShow'], timeoutMs: 1000 };
  const ownerPath = join(dir, 'owner.json');
  await writeFile(ownerPath, JSON.stringify(owner));
  // Only the transport executable is fake. It invokes the REAL packaged owner
  // command in a separate process with the bytes produced by the built node.
  const ssh = await script('fake-ssh', `
    const assert = require('node:assert/strict');
    assert.deepEqual(process.argv.slice(2), ['-F', ${JSON.stringify(join(dir, 'ssh.conf'))}, '-T', '-oBatchMode=yes',
      '-oRequestTTY=no', '-oClearAllForwardings=yes', '-oPermitLocalCommand=no', '-oConnectTimeout=5',
      '-oConnectionAttempts=1', 'wax-owner', 'wax-n8n-v1']);
    const c = require('node:child_process').spawn(${JSON.stringify(process.execPath)},
      [${JSON.stringify(ownerCli)}, ${JSON.stringify(ownerPath)}],
      {env: {PATH: '/usr/bin:/bin', SSH_ORIGINAL_COMMAND: 'wax-n8n-v1'}, stdio: ['pipe', 'pipe', 'pipe']});
    process.stdin.pipe(c.stdin); c.stdout.pipe(process.stdout); c.stderr.pipe(process.stderr);
    c.on('close', code => process.exit(code));`);
  const client = join(dir, 'client.json');
  await writeFile(client, JSON.stringify({ sshExecutable: ssh, sshConfig: join(dir, 'ssh.conf') }));
  return { dir, owner, ownerPath, client };
}

// Single serial integration test: process opt-in is startup config, not a node parameter.
test('built execute -> transport -> owner CLI -> fake audio/call provider', async (t) => {
  const f = await fixture(t);
  const previous = process.env.WAX_N8N_OWNER_CONFIG;
  process.env.WAX_N8N_OWNER_CONFIG = f.client;
  process.env.FAKE_SECRET = 'fixture-only';
  t.after(() => {
    if (previous === undefined) delete process.env.WAX_N8N_OWNER_CONFIG;
    else process.env.WAX_N8N_OWNER_CONFIG = previous;
    delete process.env.FAKE_SECRET;
  });
  const params = { operation: 'start', executeOnce: true, label: 'fake audio', bitrate: '24k', timeoutSeconds: 2,
    waxExecutable: '/not-mounted/wax', waxRoot: '/not-mounted/root' };
  const start = (await HeyMa.prototype.execute.call(context(params)))[0][0].json;
  assert.equal(start.fakeProvider, true);
  assert.deepEqual(start.args, ['--json', 'rec', 'start', '--label', 'fake audio', '--bitrate', '24k']);
  assert.equal(start.waxRoot, f.owner.waxRoot, 'caller root must never reach owner');
  assert.equal(start.inheritedSecret, false);
  assert.equal(start.inheritedHome, false);
  assert.equal(start.inheritedDisplay, false);
  const stop = (await HeyMa.prototype.execute.call(context({ ...params, operation: 'stop', captureId: '20261130-120000-abcdef' })))[0][0].json;
  assert.deepEqual(stop.args, ['--json', 'rec', 'stop', '20261130-120000-abcdef']);
  const event = { body: { data: { id: 'fake-event', event_type: 'call.hangup', payload: { fake: true } } } };
  const calls = (await WaxCalls.prototype.execute.call(context({ ...params, operation: 'event', eventSource: 'item', fetchVoicemail: false }, event)))[0][0].json;
  assert.deepEqual(calls.args, ['--json', 'calls', 'event', '--no-fetch']);
  assert.deepEqual(calls.input, event);
  assert.equal(JSON.stringify(calls.args).includes('fake-event'), false, 'event never travels in argv');
  for (const [operation, extra, expected] of [
    ['sync', { since: '2d', fetchVoicemail: false }, ['--json', 'calls', 'sync', '--since', '2d', '--no-fetch']],
    ['show', { callRef: '0123456789abcdef' }, ['--json', 'calls', 'show', '0123456789abcdef']],
  ]) {
    const result = (await WaxCalls.prototype.execute.call(context({ ...params, ...extra, operation })))[0][0].json;
    assert.deepEqual(result.args, expected);
  }
  const catalog = await runWaxSubcommand({ command: { kind: 'catalog' }, executable: '/absent', waxRoot: '/absent', timeoutMs: 2000 });
  assert.deepEqual(catalog.response.args, ['--json', 'catalog']);
  const invalid = (await HeyMa.prototype.execute.call(context({ ...params, label: '../bad' })))[0][0].json;
  assert.match(invalid.error, /Label/);
  const long = (await WaxCalls.prototype.execute.call(context({ ...params, operation: 'event' }, { x: 'y'.repeat(300000) })))[0][0].json;
  assert.match(long.error, /256 KiB/);
  const began = Date.now();
  const stall = (await HeyMa.prototype.execute.call(context({ ...params, label: 'stall' })))[0][0].json;
  assert.match(stall.error, /owner-call/);
  assert.ok(Date.now() - began < 5000, 'owner hard process timeout, not outer SSH deadline');
  for (const label of ['overflow', 'failure', 'invalid']) {
    const result = (await HeyMa.prototype.execute.call(context({ ...params, label })))[0][0].json;
    assert.match(result.error, /owner-call/);
    assert.equal(JSON.stringify(result).includes('PRIVATE_FAKE_ERROR'), false);
  }
  await assert.rejects(runWaxSubcommand({ command: { kind: 'documentsRun', pipeline: 'test', file: '/etc/passwd' },
    executable: '/absent', waxRoot: '/absent', timeoutMs: 1000 }), /owner-call/);
  for (const badConfig of ['', join(f.dir, 'missing-client.json')]) {
    process.env.WAX_N8N_OWNER_CONFIG = badConfig;
    const failClosed = (await HeyMa.prototype.execute.call(context({ ...params, waxExecutable: f.owner.executable })))[0][0].json;
    assert.match(failClosed.error, /owner-call/, 'bad opt-in config must not fall back to valid local executable');
    assert.equal(failClosed.fakeProvider, undefined);
  }
});

test('owner rejects untrusted request shapes, flags, roots and excessive timeouts', async (t) => {
  const f = await fixture(t);
  await writeFile(join(f.dir, 'too-big.json'), 'x'.repeat(17000));
  assert.throws(() => readOwnerConfig(join(f.dir, 'too-big.json')), /16 KiB/);
  assert.throws(() => readOwnerConfig(f.dir), /regular file/);
  const fifo = join(f.dir, 'config-fifo');
  assert.equal(spawnSync('/usr/bin/mkfifo', [fifo], { timeout: 1000 }).status, 0);
  assert.throws(() => readOwnerConfig(fifo), /regular file/);
  await assert.rejects(boundedProcess('/definitely-absent', [], '', 1000, {}), /executable failed/);
  const timeoutBegan = Date.now();
  await assert.rejects(boundedProcess(process.execPath, ['-e', 'process.on("SIGTERM", () => {}); setInterval(() => {}, 1000)'], '', 1000, {}), /timed out/);
  assert.ok(Date.now() - timeoutBegan < 3000);
  for (const command of [
    { kind: 'exec', argv: ['id'] }, { kind: '__proto__' }, { kind: 'recordingStart', label: '../x' },
    { kind: 'recordingStart', label: 17 }, { kind: 'recordingStart', bitrate: '--exec' },
    { kind: 'recordingStop', captureId: '--all' }, { kind: 'catalog', executable: '/bin/sh' },
    { kind: 'callsEvent', payload: [] }, { kind: 'callsEvent', payload: {}, fetch: 'false' },
    { kind: 'callsSync', since: '--exec' }, { kind: 'callsShow', ref: '../x' },
    { kind: 'pipelineCompile' }, { kind: 'epRun', slug: 'summarize', itemKey: '0123456789abcdef' },
  ]) assert.throws(() => validateOwnerRequest({ version: 1, command, timeoutMs: 1000 }));
  for (const timeoutMs of [0, 999, 120001, 3700000, 1.5]) {
    assert.throws(() => validateOwnerRequest({ version: 1, command: { kind: 'catalog' }, timeoutMs }));
  }
  await assert.rejects(executeOwnerRequest({ version: 1, command: { kind: 'catalog' }, timeoutMs: 1000 }, { ...f.owner, allowedKinds: [] }), /disabled/);
  await assert.rejects(executeOwnerRequest({ version: 1, command: { kind: 'catalog' }, timeoutMs: 1000 }, { ...f.owner, environment: { LD_PRELOAD: '/fake' } }), /environment/);
  const invoke = (input, original = 'wax-n8n-v1') => spawnSync(process.execPath, [ownerCli, f.ownerPath], {
    input, env: { PATH: '/usr/bin:/bin', SSH_ORIGINAL_COMMAND: original }, timeout: 8000, maxBuffer: 2 * 1024 * 1024,
  });
  for (const input of ['{', 'x'.repeat(280000), JSON.stringify({ version: 1, command: { kind: 'catalog' }, timeoutMs: 1000, waxRoot: '/etc' })]) {
    assert.equal(invoke(input).status, 2);
  }
  assert.equal(invoke('{}', 'sh -c id').status, 2);
  const { spawn } = require('node:child_process');
  const began = Date.now();
  const slow = spawn(process.execPath, [ownerCli, f.ownerPath], {
    env: { PATH: '/usr/bin:/bin', SSH_ORIGINAL_COMMAND: 'wax-n8n-v1' }, stdio: ['pipe', 'ignore', 'ignore'],
  });
  t.after(() => { if (slow.exitCode === null) slow.kill('SIGKILL'); });
  slow.stdin.on('error', () => {});
  slow.stdin.write('{'); // no EOF: owner must enforce its own input deadline
  const status = await new Promise((resolve) => slow.once('close', resolve));
  assert.equal(status, 2);
  assert.ok(Date.now() - began < 7000);
});
