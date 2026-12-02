/* eslint-disable @n8n/community-nodes/no-dangerous-functions -- Private self-hosted adapter: fixed argv, schema validation, no shell, bounded process group. */
import { spawn } from 'node:child_process';
import { closeSync, constants, fstatSync, openSync, readSync } from 'node:fs';
import { isAbsolute } from 'node:path';

import {
	buildWaxArgs, buildWaxSubcommandArgs, parseWaxOutput, waxSubcommandInput,
	type JsonObject, type WaxCommandResult, type WaxSubcommand,
} from './waxCli';

export const OWNER_REQUEST_BYTES = 272 * 1024;
export const OWNER_OUTPUT_BYTES = 1024 * 1024;
const MAX_TIMEOUT_MS = 120_000;

type RecordingCall = { kind: 'recordingStart'; label?: string; bitrate?: string }
	| { kind: 'recordingStop'; captureId?: string };
export interface OwnerRequest {
	version: 1;
	command: WaxSubcommand | RecordingCall;
	timeoutMs: number;
}

function object(value: unknown): Record<string, unknown> {
	if (!value || typeof value !== 'object' || Array.isArray(value)) throw new Error('Expected an object');
	return value as Record<string, unknown>;
}

function keys(value: Record<string, unknown>, allowed: string[]): void {
	if (Object.keys(value).some((key) => !allowed.includes(key))) throw new Error('Unknown owner-call field');
}

export function readOwnerConfig(path: string): Record<string, unknown> {
	if (!isAbsolute(path)) throw new Error('Owner config must be an absolute path');
	const fd = openSync(path, constants.O_RDONLY | constants.O_NONBLOCK);
	try {
		const stat = fstatSync(fd);
		if (!stat.isFile() || stat.size > 16 * 1024) throw new Error('Owner config must be a regular file <=16 KiB');
		const bytes = Buffer.alloc(16 * 1024 + 1);
		const size = readSync(fd, bytes, 0, bytes.length, 0);
		if (size > 16 * 1024) throw new Error('Owner config exceeds 16 KiB');
		return object(JSON.parse(bytes.subarray(0, size).toString('utf8')));
	} finally {
		closeSync(fd);
	}
}

function absolute(value: unknown): string {
	if (typeof value !== 'string' || !isAbsolute(value) || /[\0\r\n]/u.test(value)) {
		throw new Error('Owner path must be absolute');
	}
	return value;
}

/** Both ends rebuild argv with the existing node validators. No arbitrary argv,
 * file paths, pass execution, caller executable or caller environment cross SSH. */
export function validateOwnerRequest(value: unknown): { request: OwnerRequest; args: string[]; input?: string } {
	const raw = object(value);
	keys(raw, ['version', 'command', 'timeoutMs']);
	if (raw.version !== 1 || !Number.isInteger(raw.timeoutMs) || (raw.timeoutMs as number) < 1000
		|| (raw.timeoutMs as number) > MAX_TIMEOUT_MS) throw new Error('Invalid owner-call version/timeout');
	const command = object(raw.command);
	const fields: Record<string, string[]> = {
		recordingStart: ['label', 'bitrate'], recordingStop: ['captureId'], catalog: [],
		callsEvent: ['payload', 'fetch'], callsSync: ['since', 'fetch'], callsShow: ['ref'],
	};
	const kind = command.kind;
	if (typeof kind !== 'string' || !Object.prototype.hasOwnProperty.call(fields, kind)) throw new Error('Operation is not available over owner-call');
	keys(command, ['kind', ...fields[kind]]);
	for (const [key, val] of Object.entries(command)) {
		if (key === 'payload') continue;
		if (key === 'fetch' ? typeof val !== 'boolean' : typeof val !== 'string') throw new Error('Invalid owner-call field type');
	}
	const request = raw as unknown as OwnerRequest;
	const cmd = request.command;
	if (cmd.kind === 'recordingStart' || cmd.kind === 'recordingStop') {
		return { request, args: buildWaxArgs({ ...cmd, operation: cmd.kind === 'recordingStart' ? 'start' : 'stop',
			executable: '/owner/wax', waxRoot: '/owner/root', timeoutMs: request.timeoutMs }) };
	}
	return { request, args: buildWaxSubcommandArgs(cmd), input: waxSubcommandInput(cmd) };
}

/** Kill the process group, not just a cooperative direct child. Bound combined
 * stdout/stderr and use a hard deadline (a SIGTERM-ignoring child cannot hang). */
export function boundedProcess(executable: string, args: string[], input: string, timeoutMs: number,
	env: NodeJS.ProcessEnv): Promise<{ stdout: string; stderr: string }> {
	return new Promise((resolve, reject) => {
		const child = spawn(executable, args, { env, detached: true, stdio: ['pipe', 'pipe', 'pipe'] });
		const stdout: Buffer[] = [], stderr: Buffer[] = [];
		let size = 0, finished = false;
		const kill = () => { if (child.pid) { try { process.kill(-child.pid, 'SIGKILL'); } catch { /* already exited */ } } };
		const finish = (error?: Error) => {
			if (finished) return;
			finished = true;
			clearTimeout(timer);
			kill();
			if (error) reject(error);
			else resolve({ stdout: Buffer.concat(stdout).toString('utf8'), stderr: Buffer.concat(stderr).toString('utf8') });
		};
		const timer = setTimeout(() => finish(new Error('Wax owner-call timed out')), timeoutMs);
		const collect = (chunks: Buffer[], chunk: Buffer) => {
			size += chunk.length;
			if (size > OWNER_OUTPUT_BYTES) finish(new Error('Wax owner-call output limit exceeded'));
			else chunks.push(chunk);
		};
		child.stdout.on('data', (chunk: Buffer) => collect(stdout, chunk));
		child.stderr.on('data', (chunk: Buffer) => collect(stderr, chunk));
		child.on('error', () => finish(new Error('Wax owner-call executable failed')));
		child.on('close', (code) => finish(code === 0 ? undefined : new Error('Wax owner-call process failed')));
		child.stdin.on('error', () => { /* an early rejection closes the pipe */ });
		child.stdin.end(input);
	});
}

export async function callWaxOwner(request: OwnerRequest, configPath: string): Promise<WaxCommandResult> {
	validateOwnerRequest(request);
	const input = JSON.stringify(request);
	if (Buffer.byteLength(input) > OWNER_REQUEST_BYTES) throw new Error('Owner request exceeds limit');
	const config = readOwnerConfig(configPath);
	keys(config, ['sshExecutable', 'sshConfig']);
	const executable = absolute(config.sshExecutable ?? '/usr/bin/ssh');
	const sshConfig = absolute(config.sshConfig);
	const result = await boundedProcess(executable, ['-F', sshConfig, '-T', '-oBatchMode=yes',
		'-oRequestTTY=no', '-oClearAllForwardings=yes', '-oPermitLocalCommand=no', '-oConnectTimeout=5',
		'-oConnectionAttempts=1', 'wax-owner', 'wax-n8n-v1'], input, request.timeoutMs + 6000,
		{ PATH: '/usr/bin:/bin', LANG: 'C.UTF-8' });
	const envelope = object(JSON.parse(result.stdout));
	keys(envelope, ['version', 'response']);
	if (envelope.version !== 1) throw new Error('Invalid owner response');
	return { response: parseWaxOutput(JSON.stringify(envelope.response)), stderr: '' };
}

/** Entry point for an existing sshd forced command. It invokes only the owner's
 * fixed CLI, with owner-selected root, capability list and environment. */
export async function executeOwnerRequest(value: unknown, configValue: unknown): Promise<JsonObject> {
	const { request, args, input } = validateOwnerRequest(value);
	const config = object(configValue);
	keys(config, ['executable', 'waxRoot', 'allowedKinds', 'timeoutMs', 'environment']);
	const executable = absolute(config.executable), waxRoot = absolute(config.waxRoot);
	if (!Array.isArray(config.allowedKinds) || !config.allowedKinds.includes(request.command.kind)) {
		throw new Error('Owner capability is disabled');
	}
	const maxTimeout = config.timeoutMs ?? 30_000;
	if (!Number.isInteger(maxTimeout) || (maxTimeout as number) < 1000 || (maxTimeout as number) > MAX_TIMEOUT_MS) {
		throw new Error('Invalid owner timeout');
	}
	const environment = object(config.environment ?? {});
	for (const [key, val] of Object.entries(environment)) {
		if (!/^(?:HOME|XDG_RUNTIME_DIR|DBUS_SESSION_BUS_ADDRESS|PULSE_SERVER|WAX_[A-Z0-9_]+)$/u.test(key)
			|| key === 'WAX_ROOT' || typeof val !== 'string' || val.includes('\0')) throw new Error('Invalid owner environment');
	}
	const result = await boundedProcess(executable, args, input ?? '', Math.min(request.timeoutMs, maxTimeout as number),
		{ PATH: '/usr/local/bin:/usr/bin:/bin', LANG: 'C.UTF-8', ...environment as Record<string, string>, WAX_ROOT: waxRoot });
	return { version: 1, response: parseWaxOutput(result.stdout) };
}
