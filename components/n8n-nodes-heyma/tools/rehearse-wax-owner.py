#!/usr/bin/env python3
"""Run built Wax nodes against fake providers in a pinned, no-egress n8n image.
No image pull, package install, live state, credentials, bind mounts or ports.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import uuid

IMAGE = 'docker.n8n.io/n8nio/n8n@sha256:bd9665748be1ded236f2d5cf824b4abb3b462c03f56a88f79b7e96ddabcc5c38'
LABEL = 'io.delonet.infr184.wax'
MAX_BYTES = 8 * 1024 * 1024
ENV = {'PATH': '/usr/local/bin:/usr/bin:/bin', 'HOME': str(Path.home())}


def run(args, timeout=20, check=True):
    return subprocess.run(args, env=ENV, capture_output=True, text=True, timeout=timeout, check=check)


def inspect(cid):
    return json.loads(run(['docker', 'inspect', cid]).stdout)[0]


def guard(info, cid, image_id, nonce):
    h, c = info['HostConfig'], info['Config']
    assert info['Id'] == cid and info['Image'] == image_id and c['Labels'][LABEL] == nonce
    assert h['NetworkMode'] == 'none' and not info['Mounts'] and not h['PortBindings'] and not h['Privileged']
    assert h['RestartPolicy']['Name'] == 'no' and h['CapDrop'] == ['ALL']
    assert h['SecurityOpt'] == ['no-new-privileges=true'] and c['User'] == str(os.getuid()) and os.getuid() != 0
    assert h['Memory'] == h['MemorySwap'] == 1024 ** 3 and h['NanoCpus'] == 1000000000 and h['PidsLimit'] == 64
    assert c['Entrypoint'] == ['/usr/bin/env'] and c['Cmd'] == [
        '-i', 'PATH=/usr/local/bin:/usr/bin:/bin',
        'NODE_PATH=/usr/local/lib/node_modules/n8n/node_modules', 'TMPDIR=/home/node/probe/temp',
        'node', '--test', '/home/node/probe/tests/waxOwner.test.cjs']


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--evidence', type=Path, required=True, help='fresh private durable directory')
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    out = args.evidence.absolute()
    assert not out.exists() and out.parent.is_dir() and not (out.parent.stat().st_mode & 0o077)
    assert not out.is_relative_to(root)
    out.mkdir(mode=0o700)
    runtime = out / 'runtime'
    runtime.mkdir(mode=0o700)
    selected = [root / 'package.json', root / 'tools/wax-owner-call.cjs', root / 'tests/waxOwner.test.cjs',
                *sorted((root / 'dist').rglob('*'))]
    total, hashes = 0, {}
    for p in selected:
        assert not p.is_symlink()
        if not p.is_file():
            continue
        rel = p.relative_to(root)
        size = p.stat().st_size
        total += size
        assert total < MAX_BYTES
        data = p.read_bytes()
        assert len(data) == size
        target = runtime / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        target.chmod(0o600)
        hashes[str(rel)] = hashlib.sha256(data).hexdigest()
    (runtime / 'temp').mkdir(mode=0o700)
    for p in runtime.rglob('*'):
        if p.is_dir():
            p.chmod(0o700)
    cid, image_id, nonce = None, None, uuid.uuid4().hex
    receipt = {'status': 'BLOCKED', 'image': IMAGE, 'files': hashes, 'production_success': False,
               'scope': 'built HeyMa and WaxCalls execute -> SSH test double -> real owner CLI -> fake provider',
               'transport_limit': 'SSH wire/authentication not exercised; no sshd/key installation authorized',
               'rootfs': 'writable disposable layer required for test fixture executables; no mounts',
               'runtime_env': ['PATH', 'NODE_PATH', 'TMPDIR'], 'network': 'none'}
    try:
        image = json.loads(run(['docker', 'image', 'inspect', IMAGE]).stdout)[0]
        image_id = image['Id']
        assert IMAGE in image['RepoDigests'] and image['Architecture'] == 'amd64' and image['Os'] == 'linux'
        assert not image['Config'].get('Volumes')
        receipt['image_id'] = image_id
        cid = run(['docker', 'create', '--name', 'infr184-wax-' + nonce[:12], '--label', LABEL + '=' + nonce,
                   '--network', 'none', '--restart', 'no', '--cpus', '1', '--memory', '1g', '--memory-swap', '1g',
                   '--pids-limit', '64', '--cap-drop', 'ALL', '--security-opt', 'no-new-privileges=true',
                   '--user', str(os.getuid()), '--entrypoint', '/usr/bin/env', IMAGE,
                   '-i', 'PATH=/usr/local/bin:/usr/bin:/bin', 'NODE_PATH=/usr/local/lib/node_modules/n8n/node_modules',
                   'TMPDIR=/home/node/probe/temp', 'node', '--test', '/home/node/probe/tests/waxOwner.test.cjs']).stdout.strip()
        receipt['container_id'] = cid
        guard(inspect(cid), cid, image_id, nonce)
        run(['docker', 'cp', '--archive', str(runtime), cid + ':/home/node/probe'])
        info = inspect(cid)
        guard(info, cid, image_id, nonce)
        receipt['prestart'] = {key: info['HostConfig'][key] for key in (
            'NetworkMode', 'RestartPolicy', 'Memory', 'MemorySwap', 'NanoCpus', 'PidsLimit',
            'CapDrop', 'SecurityOpt', 'Privileged', 'PortBindings')}
        receipt['prestart'].update(mount_count=len(info['Mounts']), user=info['Config']['User'])
        result = run(['docker', 'start', '--attach', cid], timeout=45, check=False)
        info = inspect(cid)
        guard(info, cid, image_id, nonce)
        assert not info['State']['Running']
        # Fixture output contains only assertions/counts, never CLI bodies.
        (out / 'tests.txt').write_text(result.stdout + result.stderr)
        receipt['exit_code'] = info['State']['ExitCode']
        receipt['status'] = 'PASS' if info['State']['ExitCode'] == 0 and ('# pass 2' in result.stdout or 'ℹ pass 2' in result.stdout) else 'FAIL'
    except Exception as error:
        receipt['reason'] = type(error).__name__ + ': bounded rehearsal failed/refused'
    finally:
        if cid:
            info = inspect(cid)
            guard(info, cid, image_id, nonce)
            if info['State']['Running']:
                run(['docker', 'stop', '--time', '2', cid], timeout=10)
            run(['docker', 'rm', cid])
            receipt['cleanup'] = 'exact owned container removed'
        (out / 'receipt.json').write_text(json.dumps(receipt, indent=2) + '\n')
        for p in out.iterdir():
            if p.is_file():
                p.chmod(0o600)
    print(json.dumps({key: receipt.get(key) for key in ('status', 'exit_code', 'cleanup', 'reason')}))
    return 0 if receipt['status'] == 'PASS' else 2


if __name__ == '__main__':
    raise SystemExit(main())
