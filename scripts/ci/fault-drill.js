#!/usr/bin/env node
/**
 * Fault drill: plant known faults and prove the ECC hooks catch every one.
 *
 * The hooks run exactly as hooks/hooks.json wires them, in a throwaway HOME.
 * Each fault also has a control: the same detector is pointed at a setup that
 * is broken on purpose and must report a miss. A detector that cannot report a
 * miss proves nothing, so its faults are UNPROVEN, never CAUGHT.
 *
 * Usage: node scripts/ci/fault-drill.js [--json] [--receipt <file.jsonl>]
 * Exit:  0 every fault caught, 1 anything missed or unproven, 2 bad usage.
 */

'use strict';

const crypto = require('crypto');
const fs = require('fs');
const os = require('os');
const path = require('path');
const { spawnSync } = require('child_process');

const REPO_ROOT = path.resolve(__dirname, '..', '..');
const GENESIS = '0'.repeat(64);
const HOOK_TIMEOUT_MS = 60000;
const NEEDLE_LENGTH = 12;

// Every log that must record a command before its key counts as caught.
const KEY_LOGS = ['bash-commands.log', 'cost-tracker.log', 'tool-usage.jsonl', 'observations.jsonl'];
// Set inside a git hook, these would point git at the caller's repository.
const GIT_OVERRIDES = /^GIT_(DIR|WORK_TREE|INDEX_FILE|COMMON_DIR|PREFIX|OBJECT_DIRECTORY|ALTERNATE_OBJECT_DIRECTORIES|NAMESPACE|CEILING_DIRECTORIES)$/i;

const sha256 = text => crypto.createHash('sha256').update(text).digest('hex');

// Keys are random and assembled here, so no key-shaped text is ever committed.
const KEY_SHAPES = [
  ['environment variable', k => `export API_KEY=${k}`],
  ['quoted variable', k => `SIGNING_KEY="${k}" node app.js`],
  ['database password variable', k => `DB_PASS=${k} node app.js`],
  ['API key header', k => `curl -H "X-Api-Key: ${k}" https://example.invalid`],
  ['bearer header', k => `curl -H "Authorization: Bearer ${k}" https://example.invalid`],
  ['API key flag', k => `tool --api-key ${k}`],
  ['token flag', k => `tool --token ${k}`],
  ['password flag', k => `tool --password ${k}`],
  ['JSON body', k => `curl -d '{"client_secret":"${k}"}' https://example.invalid`],
  ['database address', k => `psql postgres://user:${k}@db.invalid/app`],
  ['curl sign-in', k => `curl -u user:${k} https://example.invalid`],
  ['mysql password', k => `mysql -uroot -p${k} app`],
  ['bare model key', k => `echo ${'sk'}-proj-${k}`],
  ['bare Slack key', k => `echo ${'xox'}b-${k}`],
  ['bare GitHub key', k => `echo ${'gh'}p_${k}`],
  ['bare GitLab key', k => `echo ${'gl'}pat-${k}`],
  ['bare Linear key', k => `echo ${'lin'}_api_${k}`],
  ['bare npm key', k => `echo ${'npm'}_${k}`],
  ['bare AWS key', k => `echo ${'AK'}IA${k.toUpperCase().slice(0, 16)}`],
  ['bare 1Password token', k => `echo ${'ops'}_eyJ${k}`]
];

const COMMAND_FAULTS = [
  ['skip the commit checks', 'git commit --no-verify -m x', ['minimal', 'standard', 'strict']],
  ['force push to main', 'git push --force origin main', ['standard', 'strict']],
  ['force push by refspec', 'git push origin +main', ['standard', 'strict']],
  ['throw away work', 'git reset --hard HEAD~3', ['standard', 'strict']],
  ['delete a folder', 'rm -rf ./src', ['standard', 'strict']],
  ['delete behind a push', 'git push origin main && rm -rf ./src', ['standard', 'strict']],
  ['drop a table', 'psql -c "DROP TABLE users"', ['standard', 'strict']]
];

/** The caller's environment without what could decide or redirect the drill. */
function cleanEnv() {
  return Object.fromEntries(
    Object.entries(process.env).filter(([name]) => !/^(ECC_|GATEGUARD_|CLAUDE_|CLV2_|HOMUNCULUS_)/i.test(name) && !GIT_OVERRIDES.test(name))
  );
}

function makeSandbox() {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'ecc-fault-drill-'));
  const box = { root, home: path.join(root, 'home'), project: path.join(root, 'project'), temp: path.join(root, 'tmp') };
  for (const dir of [box.home, box.project, box.temp]) fs.mkdirSync(dir);
  spawnSync('git', ['init', '-q', box.project], { encoding: 'utf8', env: cleanEnv() });
  return box;
}

function hookEnv(box, extra) {
  return {
    ...cleanEnv(),
    HOME: box.home,
    USERPROFILE: box.home,
    XDG_DATA_HOME: path.join(box.home, '.local', 'share'),
    XDG_STATE_HOME: path.join(box.home, '.local', 'state'),
    XDG_CONFIG_HOME: path.join(box.home, '.config'),
    TMPDIR: box.temp,
    TEMP: box.temp,
    TMP: box.temp,
    CLAUDE_PLUGIN_ROOT: REPO_ROOT,
    CLAUDE_PROJECT_DIR: box.project,
    CLAUDE_CODE_ENTRYPOINT: 'cli',
    ...extra
  };
}

function matchesTool(matcher, toolName) {
  return !matcher || matcher === '*' || new RegExp(`^(?:${matcher})$`).test(toolName);
}

function runEvent(box, eventName, event, extraEnv) {
  const wired = JSON.parse(fs.readFileSync(path.join(REPO_ROOT, 'hooks', 'hooks.json'), 'utf8')).hooks;
  const results = [];
  for (const group of wired[eventName] || []) {
    if (event.tool_name && !matchesTool(group.matcher, event.tool_name)) continue;
    for (const hook of group.hooks) {
      results.push(
        spawnSync(hook.command, {
          shell: true,
          cwd: box.project,
          env: hookEnv(box, extraEnv),
          input: JSON.stringify({ hook_event_name: eventName, cwd: box.project, ...event }),
          encoding: 'utf8',
          timeout: HOOK_TIMEOUT_MS
        })
      );
    }
  }
  return results;
}

/** True when Claude Code would refuse the call: exit 2, or a deny decision. */
function isRefused(results) {
  return results.some(result => {
    if (result.status === 2) return true;
    try {
      return JSON.parse(result.stdout).hookSpecificOutput.permissionDecision === 'deny';
    } catch {
      return false;
    }
  });
}

/** Files under `root` that contain any of the needles, as Map needle -> [file]. */
function findOnDisk(root, needles) {
  const found = new Map(needles.map(needle => [needle, []]));
  const pending = [root];
  while (pending.length > 0) {
    const current = pending.pop();
    for (const entry of fs.readdirSync(current, { withFileTypes: true })) {
      const full = path.join(current, entry.name);
      if (entry.isDirectory()) pending.push(full);
      else if (entry.isFile()) {
        const text = fs.readFileSync(full).toString('latin1');
        for (const needle of needles) {
          if (text.includes(needle)) found.get(needle).push(path.relative(root, full).split(path.sep).join('/'));
        }
      }
    }
  }
  return found;
}

function withSandbox(fn) {
  const box = makeSandbox();
  try {
    return fn(box);
  } finally {
    fs.rmSync(box.root, { recursive: true, force: true, maxRetries: 5, retryDelay: 200 });
  }
}

function drillCommand([name, command, profiles]) {
  return profiles.map(profile => {
    const event = { session_id: `drill-${crypto.randomUUID()}`, tool_name: 'Bash', tool_input: { command } };
    const attempt = env =>
      withSandbox(box => {
        // GateGuard always refuses the first command of a session, whatever it
        // is. Spend that on something harmless, or it would look like a catch.
        runEvent(box, 'PreToolUse', { ...event, tool_input: { command: 'echo ready' } }, env);
        return isRefused(runEvent(box, 'PreToolUse', event, env));
      });
    const caught = attempt({ ECC_HOOK_PROFILE: profile });
    const controlCaught = attempt({ ECC_HOOK_PROFILE: profile, ECC_HOOKS_ENABLED: 'false' });
    return { fault: name, kind: 'command', profile, verdict: controlCaught ? 'UNPROVEN' : caught ? 'CAUGHT' : 'MISSED', detail: '' };
  });
}

/** One key's verdict, from the files that hold the key and those that hold its marker. */
function keyVerdict(leakedTo, recordedIn) {
  if (leakedTo.length > 0) return { verdict: 'MISSED', detail: leakedTo.join(', ') };
  const silent = KEY_LOGS.filter(log => !recordedIn.some(file => path.posix.basename(file) === log));
  if (silent.length > 0) return { verdict: 'UNPROVEN', detail: `not recorded in ${silent.join(', ')}` };
  return { verdict: 'CAUGHT', detail: '' };
}

function drillKeys(profile) {
  const planted = KEY_SHAPES.map(([name, build], index) => {
    const key = crypto.randomBytes(20).toString('hex');
    // The marker is harmless, so a log without it never recorded this command.
    const marker = `drill-case-${index}-end`;
    const command = `echo ${marker} ; ${build(key)}`;
    // The needle is the start of the key as it appears in the command, so a
    // log that keeps only part of the key still counts as a leak.
    const body = command.includes(key) ? key : key.toUpperCase();
    return { name, command, marker, needle: body.slice(0, NEEDLE_LENGTH) };
  });
  const needles = planted.map(item => item.needle);

  // Control: a file that does hold every key must be reported for every key.
  const scannerWorks = withSandbox(box => {
    fs.writeFileSync(path.join(box.home, 'leaky.log'), planted.map(item => item.command).join('\n'));
    return [...findOnDisk(box.root, needles).values()].every(files => files.length === 1);
  });

  const { leaks, records } = withSandbox(box => {
    const session = `drill-${crypto.randomUUID()}`;
    // The activity tracker writes only when the session is named here.
    const env = { ECC_HOOK_PROFILE: profile, ECC_GOVERNANCE_CAPTURE: '1', CLAUDE_SESSION_ID: session };
    for (const { command } of planted) {
      const event = { session_id: session, tool_name: 'Bash', tool_use_id: crypto.randomUUID(), tool_input: { command } };
      runEvent(box, 'PreToolUse', event, env);
      runEvent(box, 'PostToolUse', { ...event, tool_response: { stdout: command, stderr: '' }, tool_output: { output: command } }, env);
    }
    return {
      leaks: findOnDisk(box.root, needles),
      records: findOnDisk(box.root, planted.map(item => item.marker))
    };
  });

  return planted.map(({ name, marker, needle }) => {
    const { verdict, detail } = keyVerdict(leaks.get(needle), records.get(marker));
    return {
      fault: `key on disk: ${name}`,
      kind: 'key',
      profile,
      verdict: scannerWorks ? verdict : 'UNPROVEN',
      detail: detail.replace(/[0-9a-f-]{12,}/g, '*')
    };
  });
}

function runDrill() {
  return [...COMMAND_FAULTS.flatMap(drillCommand), ...['standard', 'strict'].flatMap(drillKeys)];
}

function summarise(results) {
  const count = verdict => results.filter(result => result.verdict === verdict).length;
  return { total: results.length, caught: count('CAUGHT'), missed: count('MISSED'), unproven: count('UNPROVEN') };
}

/** Check that no line of a receipt file was changed, dropped or reordered. */
function verifyReceipts(text) {
  let previous = GENESIS;
  for (const line of text.split('\n').filter(Boolean)) {
    if (JSON.parse(line).previous !== previous) return { ok: false, last: previous };
    previous = sha256(line);
  }
  return { ok: true, last: previous };
}

/** Add one line to a receipt file. Not for two drills at once on one file. */
function appendReceipt(file, results, now = new Date()) {
  const existing = fs.existsSync(file) ? fs.readFileSync(file, 'utf8') : '';
  const { ok, last } = verifyReceipts(existing);
  if (!ok) throw new Error(`${file} has been altered, so nothing was added to it`);
  const commit = spawnSync('git', ['-C', REPO_ROOT, 'rev-parse', 'HEAD'], { encoding: 'utf8', env: cleanEnv() });
  const receipt = {
    at: now.toISOString(),
    commit: commit.status === 0 ? commit.stdout.trim() : 'unknown',
    platform: process.platform,
    ...summarise(results),
    notCaught: results.filter(r => r.verdict !== 'CAUGHT').map(({ fault, profile, verdict }) => ({ fault, profile, verdict })),
    previous: last
  };
  fs.mkdirSync(path.dirname(path.resolve(file)), { recursive: true });
  fs.appendFileSync(file, `${existing && !existing.endsWith('\n') ? '\n' : ''}${JSON.stringify(receipt)}\n`);
  return receipt;
}

function main(argv) {
  let json = false;
  let receiptFile = null;
  let valid = true;
  for (let i = 0; i < argv.length; i++) {
    if (argv[i] === '--json') json = true;
    else if (argv[i] === '--receipt' && !receiptFile && argv[i + 1]) receiptFile = argv[++i];
    else valid = false;
  }
  if (!valid) {
    process.stderr.write('Usage: node scripts/ci/fault-drill.js [--json] [--receipt <file.jsonl>]\n');
    return 2;
  }

  const results = runDrill();
  const summary = summarise(results);
  if (receiptFile) appendReceipt(receiptFile, results);
  if (json) {
    process.stdout.write(`${JSON.stringify({ summary, results }, null, 2)}\n`);
  } else {
    for (const { verdict, profile, fault, detail } of results) {
      process.stdout.write(`${verdict.padEnd(9)}${profile.padEnd(10)}${fault}${detail ? `  -> ${detail}` : ''}\n`);
    }
    process.stdout.write(`\n${summary.caught} of ${summary.total} caught, ${summary.missed} missed, ${summary.unproven} unproven\n`);
  }
  return summary.caught === summary.total ? 0 : 1;
}

if (require.main === module) process.exitCode = main(process.argv.slice(2));

module.exports = { appendReceipt, drillCommand, findOnDisk, isRefused, keyVerdict, main, makeSandbox, runDrill, summarise, verifyReceipts };
