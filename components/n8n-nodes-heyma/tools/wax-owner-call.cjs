#!/usr/bin/env node
'use strict';
const { readOwnerConfig, executeOwnerRequest, OWNER_REQUEST_BYTES } = require('../dist/nodes/HeyMa/waxOwner.js');

// The forced-command path supplies the config, never SSH_ORIGINAL_COMMAND.
// Do not add a listen loop, scheduler or arbitrary command option here.
async function main() {
  if (process.argv.length !== 3) throw new Error('config required');
  if (process.env.SSH_ORIGINAL_COMMAND !== undefined && process.env.SSH_ORIGINAL_COMMAND !== 'wax-n8n-v1') {
    throw new Error('invalid command');
  }
  const config = readOwnerConfig(process.argv[2]);
  let size = 0;
  const chunks = [];
  const timer = setTimeout(() => process.exit(2), 5000);
  for await (const chunk of process.stdin) {
    size += chunk.length;
    if (size > OWNER_REQUEST_BYTES) throw new Error('request limit');
    chunks.push(chunk);
  }
  clearTimeout(timer);
  const result = await executeOwnerRequest(JSON.parse(Buffer.concat(chunks).toString('utf8')), config);
  process.stdout.write(JSON.stringify(result));
}
main().catch(() => {
  // Never reflect event bodies, CLI stderr, paths or owner credentials.
  process.stderr.write('Wax owner-call refused or failed\n');
  process.exit(2);
});
