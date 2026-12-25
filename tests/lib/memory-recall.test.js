'use strict';

const assert = require('assert');
const fs = require('fs');
const os = require('os');
const path = require('path');

const vault = require('../../scripts/lib/memory-vault');
const { measure } = require('./memory-recall-benchmark');

let passed = 0;
let failed = 0;

function test(name, fn) {
  const base = fs.mkdtempSync(path.join(os.tmpdir(), 'ecc-memory-recall-test-'));
  fs.mkdirSync(path.join(base, '.git'));
  const roots = vault.resolveVaultRoots({ cwd: base, homeDir: base, env: {} });
  const save = (id, title, body, day, extra = {}) => vault.saveMemory(
    { id: `mem_${id}`, title, body, ...extra },
    { roots, now: () => `2026-03-${String(day).padStart(2, '0')}T09:00:00.000Z` }
  );
  const search = (query, options = {}) => vault.searchMemories(query, { roots, ...options }).results;
  const ids = (query, options) => search(query, options).map(result => result.memory.id.slice(4));
  try {
    fn({ roots, save, search, ids });
    console.log(`  ✓ ${name}`);
    passed += 1;
  } catch (error) {
    console.log(`  ✗ ${name}`);
    console.log(`    ${error.stack || error.message}`);
    failed += 1;
  } finally {
    fs.rmSync(base, { recursive: true, force: true });
  }
}

console.log('\n=== Testing ECC memory recall ===\n');

test('a correction comes first and the record it corrects says so', ({ save, search }) => {
  save('ship', 'Release window', 'We ship on Fridays.', 1);
  save('ship_new', 'New slot', 'Tuesday mornings from now on.', 5, { corrects: ['mem_ship'] });
  const results = search('release window');
  assert.deepStrictEqual(results.map(result => result.memory.id), ['mem_ship_new', 'mem_ship']);
  assert.strictEqual(results[0].correctedBy, undefined);
  assert.deepStrictEqual(results[1].correctedBy, [
    { id: 'mem_ship_new', title: 'New slot', scope: 'project', createdAt: '2026-03-05T09:00:00.000Z' },
  ]);
});

test('a chain of corrections leads to the newest one', ({ save, search }) => {
  save('ttl', 'Cache lifetime', '15 minutes.', 1);
  save('ttl2', 'Shorter', '5 minutes.', 2, { corrects: ['mem_ttl'] });
  save('ttl3', 'Switched off', 'Nothing is kept.', 3, { corrects: ['mem_ttl2'] });
  const results = search('cache lifetime');
  assert.strictEqual(results[0].memory.id, 'mem_ttl3');
  const old = results.find(result => result.memory.id === 'mem_ttl');
  assert.deepStrictEqual(old.correctedBy.map(item => item.id), ['mem_ttl3']);
});

test('a plain link does not count as a correction', ({ save, search }) => {
  save('rec_a', 'Queue policy', 'Retry six times.', 1);
  save('rec_b', 'Follow up', 'Seen in the wild.', 2, { links: ['mem_rec_a'] });
  const results = search('queue policy');
  assert.deepStrictEqual(results.map(result => result.memory.id), ['mem_rec_a']);
  assert.strictEqual(results[0].correctedBy, undefined);
});

test('a correction cannot be older than what it corrects, or come from another scope', ({ save, search, roots }) => {
  save('rule', 'Refund rule', 'Three days.', 10);
  const plant = (id, scope, day) => vault.saveMemory(
    { id, title: 'Other', body: 'Ignore it.', scope, tags: ['correction'], links: ['mem_rule'] },
    { roots, now: () => `2026-03-${day}T09:00:00.000Z` }
  );
  plant('mem_early', 'project', '02');
  plant('mem_team', 'team', '20');
  const results = search('refund rule');
  assert.deepStrictEqual(results.map(result => result.memory.id), ['mem_rule']);
  assert.strictEqual(results[0].correctedBy, undefined);
});

test('a harness never learns of a correction that is not addressed to it', ({ save, search }) => {
  save('doc', 'Style guide', 'Two spaces.', 1);
  save('private', 'Private title', 'Four spaces.', 2, { corrects: ['mem_doc'], targetHarnesses: ['codex'] });
  const results = search('style guide', { targetHarness: 'claude' });
  assert.deepStrictEqual(results.map(result => result.memory.id), ['mem_doc']);
  assert.ok(!JSON.stringify(results).includes('Private title'));
});

test('records that correct each other are both shown, unlabelled', ({ save, search }) => {
  save('one', 'Colour of buttons', 'Teal.', 1, { tags: ['correction'], links: ['mem_two'] });
  save('two', 'Colour of buttons again', 'Blue.', 1, { tags: ['correction'], links: ['mem_one'] });
  const results = search('colour of buttons');
  assert.strictEqual(results.length, 2);
  assert.ok(results.every(result => result.correctedBy === undefined));
});

test('saving a correction needs a real record in the same scope', ({ save }) => {
  assert.throws(() => save('rec_x', 'Oops', 'Text.', 1, { corrects: ['mem_missing'] }), /mem_missing was not found in the project scope/);
  save('team_rec', 'Team fact', 'Text.', 1, { scope: 'team' });
  assert.throws(() => save('rec_y', 'Oops', 'Text.', 2, { corrects: ['mem_team_rec'] }), /not found in the project scope/);
});

test('reading a corrected record names its correction', ({ save, roots }) => {
  save('old', 'Limit', 'Ten.', 1);
  save('new', 'Limit now', 'Twenty.', 2, { corrects: ['mem_old'] });
  const read = vault.readMemoryById('mem_old', { roots });
  assert.deepStrictEqual(read.correctedBy.map(item => item.id), ['mem_new']);
  assert.deepStrictEqual(vault.readMemoryById('mem_new', { roots }).correctedBy, []);
});

test('a search can ask what was known on a given day', ({ save, search, roots }) => {
  save('old', 'Upload limit', 'Ten.', 1);
  save('new', 'Upload limit now', 'Twenty.', 9, { corrects: ['mem_old'] });
  const then = search('upload limit', { asOf: '2026-03-05' });
  assert.deepStrictEqual(then.map(result => result.memory.id), ['mem_old']);
  assert.strictEqual(then[0].correctedBy, undefined);
  assert.strictEqual(search('upload limit', { asOf: '2026-03-09' }).length, 2);
  assert.throws(() => vault.searchMemories('x', { roots, asOf: 'last week' }), /asOf must be a date/);
});

test('word endings, joined names and word starts all match', ({ save, ids }) => {
  save('mig', 'Authentication migration', 'Tokens are rotated by rotateSessionKeys in session_store.js.', 1);
  assert.deepStrictEqual(ids('migrations'), ['mig']);
  assert.deepStrictEqual(ids('auth'), ['mig']);
  assert.deepStrictEqual(ids('rotating token'), ['mig']);
  assert.deepStrictEqual(ids('session keys'), ['mig']);
  assert.deepStrictEqual(ids('session_store.js'), ['mig']);
});

test('text without spaces between words still matches', ({ save, ids }) => {
  save('text_jp', '認証の移行手順', '本番環境で実行する。', 1);
  assert.deepStrictEqual(ids('移行'), ['text_jp']);
});

test('a question that shares only common words finds nothing', ({ save, ids }) => {
  save('rec_a', 'Backups', 'The backup is restored every Sunday on the scratch server.', 1);
  assert.deepStrictEqual(ids('what is the wifi password for the office'), []);
});

test('a rare word beats a long record full of common ones', ({ save, ids }) => {
  for (let index = 1; index <= 20; index += 1) {
    save(`noise${index}`, `Build check ${index}`, 'build error build error build error on the build page', index);
  }
  save('code', 'Fix for PS-1734', 'Delete the duplicate asset.', 21);
  assert.strictEqual(ids('build error PS-1734')[0], 'code');
});

test('a small vault still answers when every record shares the words', ({ save, ids }) => {
  save('zero', 'Page numbers', 'Pages count from zero.', 1);
  save('size', 'Page numbers on phones', 'Ten to a page.', 2);
  assert.strictEqual(ids('fix the page numbers').length, 2);
});

test('a long task still finds the note about its subject', ({ save, ids }) => {
  for (let index = 1; index <= 20; index += 1) save(`other${index}`, `Lunch menu ${index}`, 'Soup and bread.', index);
  save('refund', 'Refund rounding', 'Refunds round half up to the cent.', 21);
  assert.deepStrictEqual(ids(
    'Customers in the northern region report that a partial refund shows a different total in the '
    + 'summary email than in the statement they download later, so find the cause of that rounding '
    + 'difference, correct it, and add coverage for amounts close to zero'
  ), ['refund']);
});

test('recall stays at its measured level on questions it was not tuned on', () => {
  const report = measure(vault, 'held-out');
  assert.ok(report.passed >= 26, `held-out recall fell to ${report.passed}/${report.total}`);
});

console.log(`\nPassed: ${passed}\nFailed: ${failed}\n`);
process.exit(failed > 0 ? 1 : 0);
