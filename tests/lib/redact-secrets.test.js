/**
 * Tests for scripts/lib/redact-secrets.js and its Python twin in observe.sh.
 *
 * Both are given the same commands, so the two cannot drift apart. Keys are
 * assembled at run time: no key-shaped text is committed.
 */

'use strict';

const assert = require('assert');
const fs = require('fs');
const os = require('os');
const path = require('path');
const { spawnSync } = require('child_process');

const { redactSecrets } = require('../../scripts/lib/redact-secrets');

const OBSERVE = path.join(__dirname, '..', '..', 'skills', 'continuous-learning-v2', 'hooks', 'observe.sh');
const K = 'q7w8e9r0t1y2u3i4o5p6a7s8';

const LEAKS = [
  ['environment variable', `export API_KEY=${K}`],
  ['quoted value with a space', `DB_PASSWORD="two ${K}" node app.js`],
  ['single-quoted value', `SIGNING_KEY='${K}' node app.js`],
  ['value in $\'...\' quotes', `DB_PASS=$'pa ${K}' node app.js`],
  ['value with escaped quotes', `DB_PASS=pa\\"${K}\\" node app.js`],
  ['value with an escaped space', `DB_PASS=pa\\ ${K} node app.js`],
  ['value joined to a quoted part', `DB_PASS=pa"${K}" node app.js`],
  ['value joined after a quoted part', `DB_PASS="pa"${K} node app.js`],
  ['punctuation inside a quoted argument', `tool "--password=pa;x&y|${K}"`],
  ['short password variable', `DB_PASS=${K} node app.js`],
  ['camel-case field', `node -e 'x({secretAccessKey: "${K}"})'`],
  ['API key header', `curl -H "X-Api-Key: ${K}" https://example.invalid`],
  ['bearer header', `curl -H "Authorization: Bearer ${K}" https://example.invalid`],
  ['bearer header with wide spacing', `curl -H "Authorization:          Bearer          ${K}" https://example.invalid`],
  ['flag with wide spacing', `tool --password            ${K}`],
  ['API key flag', `tool --api-key ${K}`],
  ['password flag', `tool --password=${K}`],
  ['JSON body', `curl -d '{"client_secret":"${K}"}' https://example.invalid`],
  ['database address', `psql postgres://user:${K}@db.invalid/app`],
  ['database address with a slash in the password', `psql postgres://user:pa/${K}@db.invalid/app`],
  ['token-only address', `git clone https://${K}@example.invalid/x.git`],
  ['curl sign-in', `curl -u user:${K} https://example.invalid`],
  ['mysql password', `mysql -uroot -p${K} app`],
  ['sshpass password', `sshpass -p ${K} ssh host`],
  ['redis password', `redis-cli -h db.invalid -a ${K} ping`],
  ['bare model key', `echo ${'sk'}-proj-${K}`],
  ['bare payment key', `echo ${'sk'}_live_${K}`],
  ['bare Slack key', `echo ${'xox'}b-${K}`],
  ['bare GitHub key', `echo ${'gh'}p_${K}`],
  ['bare GitLab key', `echo ${'gl'}pat-${K}`],
  ['bare Linear key', `echo ${'lin'}_api_${K}`],
  ['bare npm key', `echo ${'npm'}_${K}`],
  ['bare AWS key', `echo ${'AK'}IA${K.toUpperCase().slice(0, 16)}`],
  ['bare 1Password token', `echo ${'ops'}_eyJ${K}`],
  ['bare JWT', `echo eyJ${K}.${K}.${K}`],
  ['bare JWT after a dash', `echo x-eyJ${K}.${K}.${K}`],
  ['bare JWT with a long header', `echo eyJ${'a'.repeat(600)}.${K}.${K}`],
  ['key on a new line', `echo\n${'gh'}p_${K}`],
  ['private key block', `cat <<X\n-----BEGIN OPENSSH ${'PRIVATE'} KEY-----\n${K}\n${K}\n-----END OPENSSH ${'PRIVATE'} KEY-----\nX`],
  ['private key block cut short', `-----BEGIN ${'PRIVATE'} KEY-----\n${K}`]
];

const HARMLESS = [
  'git status --short',
  'git log --author=sam -p -- src/keyboard.js',
  'npm run test -- --max-tokens=4096',
  'node scripts/tokenizer.js --input a.txt',
  'echo task-something-long-and-harmless-here',
  'echo highs_and_lows',
  'curl https://example.invalid:8443/a/b?page=2',
  'curl https://example.invalid:8443/a/b?email=user@example.invalid',
  'curl https://example.invalid?email=user@example.invalid',
  'git clone git@example.invalid:org/repo.git',
  'mkdir -p build/output',
  'echo $npm_lifecycle_event $npm_package_version'
];

const holdsKey = text => text.toLowerCase().includes(K.slice(0, 12));

function test(name, fn) {
  try {
    fn();
    console.log(`  ✓ ${name}`);
    return true;
  } catch (error) {
    console.log(`  ✗ ${name}`);
    console.log(`    Error: ${error.message}`);
    return false;
  }
}

// readdirSync({ recursive }) needs Node 18.17, and package.json allows 18.0.
function walkFiles(dir) {
  return fs.readdirSync(dir, { withFileTypes: true }).flatMap(entry => {
    const full = path.join(dir, entry.name);
    return entry.isDirectory() ? walkFiles(full) : [full];
  });
}

/** Run observe.sh once on `command` and return everything it recorded. */
function observe(command, raw) {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'ecc-redact-'));
  try {
    const env = { ...process.env };
    for (const name of Object.keys(env)) if (/^(ECC_|CLAUDE_|CLV2_|HOMUNCULUS_)/i.test(name)) delete env[name];
    const event = { session_id: 's', tool_name: 'Bash', tool_input: { command }, cwd: root };
    spawnSync('bash', [OBSERVE, 'pre'], {
      cwd: root,
      env: { ...env, HOME: root, XDG_DATA_HOME: path.join(root, 'data'), CLAUDE_CODE_ENTRYPOINT: 'cli' },
      input: raw || JSON.stringify(event),
      encoding: 'utf8',
      timeout: 30000
    });
    return walkFiles(root).filter(file => file.endsWith('observations.jsonl')).map(file => fs.readFileSync(file, 'utf8')).join('');
  } finally {
    fs.rmSync(root, { recursive: true, force: true, maxRetries: 5, retryDelay: 200 });
  }
}

function runTests() {
  console.log('\n=== Testing redact-secrets ===\n');
  let passed = 0;
  let failed = 0;
  const check = (name, fn) => (test(name, fn) ? passed++ : failed++);

  for (const [name, command] of LEAKS) {
    check(`removes ${name}`, () => {
      assert.ok(holdsKey(command), 'the test command must hold the key to begin with');
      const result = redactSecrets(command);
      assert.ok(!holdsKey(result), result);
      assert.ok(result.includes('<REDACTED>'), result);
    });
  }

  for (const command of HARMLESS) {
    check(`leaves alone: ${command}`, () => assert.strictEqual(redactSecrets(command), command));
  }

  check('keeps the rest of the command readable', () => {
    assert.strictEqual(redactSecrets(`tool --token ${K} --verbose && ls`), 'tool --token=<REDACTED> --verbose && ls');
  });

  check('accepts empty and non-string values', () => {
    assert.strictEqual(redactSecrets(undefined), '');
    assert.strictEqual(redactSecrets(42), '42');
  });

  check('stays fast on hostile input', () => {
    for (const piece of ['a', 'password', 'password="', '://a:', ' -u a', '-----BEGIN ', 'mysql ', 'eyJaaaaaaaa.', 'eyJ-', 'authorization:a ', ' ', '\\"', 'secret ']) {
      const text = piece.repeat(Math.ceil(300000 / piece.length));
      const started = Date.now();
      redactSecrets(text);
      const took = Date.now() - started;
      assert.ok(took < 3000, `${JSON.stringify(piece)} took ${took} ms`);
    }
  });

  if (process.platform === 'win32') {
    console.log('  - observe.sh checks skipped on Windows');
  } else {
    for (const [name, command] of LEAKS) {
      check(`observe.sh removes ${name}`, () => {
        const recorded = observe(command);
        assert.ok(recorded.includes('"tool_start"'), 'nothing was recorded, so this proves nothing');
        assert.ok(!holdsKey(recorded), recorded);
      });
    }

    check('observe.sh leaves a harmless command alone', () => {
      assert.ok(observe(HARMLESS[1]).includes(HARMLESS[1]));
    });

    // The key straddles the cut, so its closing @ is only seen before cutting.
    const straddling = (cut, before) => `${'a '.repeat((cut - before) / 2)}://user:${K}${'z'.repeat(40)}@db.invalid`;

    check('observe.sh redacts a long command before cutting it', () => {
      const recorded = observe(straddling(5000, 60));
      assert.ok(recorded.includes('"tool_start"'), 'nothing was recorded, so this proves nothing');
      assert.ok(recorded.length < 5600, `recorded ${recorded.length} characters`);
      assert.ok(!holdsKey(recorded), recorded.slice(-300));
    });

    check('observe.sh redacts a long unparsed event before cutting it', () => {
      const recorded = observe('', `{"broken": ${straddling(2000, 60)}`);
      assert.ok(recorded.includes('parse_error'), 'nothing was recorded, so this proves nothing');
      assert.ok(recorded.length < 2300, `recorded ${recorded.length} characters`);
      assert.ok(!holdsKey(recorded), recorded.slice(-300));
    });

    check('observe.sh records a very large command', () => {
      assert.ok(observe('some words, x = 1; '.repeat(50000)).includes('"tool_start"'));
    });

    check('observe.sh redacts events that it cannot parse', () => {
      const recorded = observe('', `{"broken": "DB_PASS=${K} ${'xox'}b-${K}`);
      assert.ok(recorded.includes('parse_error'), 'nothing was recorded, so this proves nothing');
      assert.ok(!holdsKey(recorded), recorded);
    });
  }

  console.log(`\nResults: Passed: ${passed}, Failed: ${failed}`);
  process.exit(failed > 0 ? 1 : 0);
}

runTests();
