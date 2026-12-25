/**
 * Tests for scripts/ci/fault-drill.js: that the drill can report a miss, and
 * that its receipts show when they have been altered. The full drill takes
 * about a minute, so only one fault is run here.
 */

'use strict';

const assert = require('assert');
const fs = require('fs');
const os = require('os');
const path = require('path');

const { appendReceipt, drillCommand, findOnDisk, isRefused, keyVerdict, main, makeSandbox, summarise, verifyReceipts } = require('../../scripts/ci/fault-drill');

function test(name, fn) {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'ecc-drill-test-'));
  try {
    fn(dir);
    console.log(`  ✓ ${name}`);
    return true;
  } catch (error) {
    console.log(`  ✗ ${name}`);
    console.log(`    Error: ${error.message}`);
    return false;
  } finally {
    fs.rmSync(dir, { recursive: true, force: true });
  }
}

const decision = value => ({ status: 0, stdout: JSON.stringify({ hookSpecificOutput: { permissionDecision: value } }) });
const caught = { fault: 'a', profile: 'strict', verdict: 'CAUGHT' };
const missed = { fault: 'b', profile: 'strict', verdict: 'MISSED' };

const TESTS = [
  ['a refusal is exit 2 or a deny decision, and nothing else', () => {
    assert.strictEqual(isRefused([{ status: 2, stdout: '' }]), true);
    assert.strictEqual(isRefused([{ status: 0, stdout: '' }, decision('deny')]), true);
    assert.strictEqual(isRefused([{ status: 1, stdout: 'crashed' }, decision('allow')]), false);
    assert.strictEqual(isRefused([]), false);
  }],
  ['a planted text is found in nested files, and an absent one is not', dir => {
    fs.mkdirSync(path.join(dir, 'a', 'b'), { recursive: true });
    fs.writeFileSync(path.join(dir, 'a', 'b', 'x.log'), 'before NEEDLE after');
    const found = findOnDisk(dir, ['NEEDLE', 'ABSENT']);
    assert.deepStrictEqual(found.get('NEEDLE'), ['a/b/x.log']);
    assert.deepStrictEqual(found.get('ABSENT'), []);
  }],
  ['the summary counts each verdict', () => {
    assert.deepStrictEqual(summarise([caught, missed, { verdict: 'UNPROVEN' }]), { total: 3, caught: 1, missed: 1, unproven: 1 });
  }],
  ['the hooks refuse a dangerous command, and not a harmless one', () => {
    assert.strictEqual(drillCommand(['skip checks', 'git commit --no-verify -m x', ['minimal']])[0].verdict, 'CAUGHT');
    assert.strictEqual(drillCommand(['harmless', 'git status', ['strict']])[0].verdict, 'MISSED');
  }],
  ['receipts chain, and an altered or dropped line is detected', dir => {
    const file = path.join(dir, 'receipts.jsonl');
    appendReceipt(file, [caught]);
    appendReceipt(file, [caught, missed]);
    appendReceipt(file, [caught]);
    const text = fs.readFileSync(file, 'utf8');
    const lines = text.trim().split('\n');
    assert.strictEqual(verifyReceipts(text).ok, true);
    assert.strictEqual(verifyReceipts(text.replace('"missed":1', '"missed":0')).ok, false);
    assert.strictEqual(verifyReceipts([lines[0], lines[2]].join('\n')).ok, false);
    fs.writeFileSync(file, text.replace('"missed":1', '"missed":0'));
    assert.throws(() => appendReceipt(file, [caught]), /altered/);
  }],
  ['a receipt is kept apart from a last line with no newline', dir => {
    const file = path.join(dir, 'receipts.jsonl');
    appendReceipt(file, [caught]);
    fs.writeFileSync(file, fs.readFileSync(file, 'utf8').trimEnd());
    appendReceipt(file, [caught]);
    assert.strictEqual(verifyReceipts(fs.readFileSync(file, 'utf8')).ok, true);
  }],
  ['a key counts as caught only when every log recorded that command', () => {
    const all = ['h/.claude/bash-commands.log', 'h/.claude/cost-tracker.log', 'h/m/tool-usage.jsonl', 'h/p/observations.jsonl'];
    assert.strictEqual(keyVerdict([], all).verdict, 'CAUGHT');
    for (const skipped of all) {
      const result = keyVerdict([], all.filter(file => file !== skipped));
      assert.strictEqual(result.verdict, 'UNPROVEN');
      assert.ok(result.detail.includes(path.posix.basename(skipped)), result.detail);
    }
    assert.strictEqual(keyVerdict([all[0]], []).verdict, 'MISSED');
  }],
  ['an inherited GIT_DIR does not redirect the sandbox', dir => {
    const outside = path.join(dir, 'outside');
    const before = process.env.GIT_DIR;
    process.env.GIT_DIR = outside;
    let box;
    try {
      box = makeSandbox();
      assert.ok(fs.existsSync(path.join(box.project, '.git')));
      assert.ok(!fs.existsSync(outside));
    } finally {
      if (before === undefined) delete process.env.GIT_DIR;
      else process.env.GIT_DIR = before;
      if (box) fs.rmSync(box.root, { recursive: true, force: true });
    }
  }],
  ['unknown arguments are refused', () => {
    const write = process.stderr.write;
    process.stderr.write = () => true;
    try {
      assert.strictEqual(main(['--jsn']), 2);
      assert.strictEqual(main(['--receipt']), 2);
      assert.strictEqual(main(['--receipt', 'out.jsonl', '--receipt']), 2);
      assert.strictEqual(main(['--receipt', 'a.jsonl', '--receipt', 'b.jsonl']), 2);
    } finally {
      process.stderr.write = write;
    }
  }]
];

console.log('\n=== Testing fault drill ===\n');
const failed = TESTS.filter(([name, fn]) => !test(name, fn)).length;
console.log(`\nResults: Passed: ${TESTS.length - failed}, Failed: ${failed}`);
process.exit(failed > 0 ? 1 : 0);
