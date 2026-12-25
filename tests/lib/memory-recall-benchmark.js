#!/usr/bin/env node
'use strict';

/**
 * Measures how well the Memory Vault answers questions about what it holds.
 *
 *   node tests/lib/memory-recall-benchmark.js [--vault <path to memory-vault.js>] [--routine <n>]
 *
 * Every record is invented. The held-out set was written before the ranking it
 * measures, and nothing is tuned on it. Pass --vault to score another version
 * of the code on the same files.
 */

const fs = require('fs');
const os = require('os');
const path = require('path');

const FIXTURES = path.join(__dirname, '..', 'fixtures', 'memory-recall');
const FIRST_DAY = Date.parse('2026-01-01T09:00:00.000Z');
const DAY_MS = 24 * 60 * 60 * 1000;
const DEFAULT_ROUTINE_RECORDS = 400;

function routineRecords(count) {
  const areas = ['release', 'database', 'queue', 'build', 'report', 'invoice', 'login', 'backup'];
  const results = ['finished without errors', 'was started by hand', 'took longer than usual', 'needed one retry'];
  return Array.from({ length: count }, (_, index) => {
    const area = areas[index % areas.length];
    const result = results[Math.floor(index / areas.length) % results.length];
    return {
      id: `mem_routine_${index}`,
      title: `Daily ${area} check ${index}`,
      body: `The ${area} job ${result} on run ${index}. The person on duty looked at the ${area} page and closed the day.`,
      day: index % 70,
      kind: 'note',
      tags: ['routine'],
      links: [],
    };
  });
}

function buildVault(vault, memories) {
  const base = fs.mkdtempSync(path.join(os.tmpdir(), 'ecc-memory-recall-'));
  fs.mkdirSync(path.join(base, '.git'));
  const roots = vault.resolveVaultRoots({ cwd: base, homeDir: base, env: {} });
  for (const { day, ...memory } of memories) {
    const now = new Date(FIRST_DAY + day * DAY_MS).toISOString();
    vault.saveMemory(memory, { roots, now: () => now });
  }
  return { base, roots };
}

function judge(question, results) {
  const ids = results.map(result => result.memory.id);
  const place = ids.indexOf(question.want);
  switch (question.type) {
    case 'nothing':
      return ids.length === 0;
    case 'history':
    case 'planted':
      return place >= 0 && place < 3;
    default:
      return place === 0;
  }
}

function measure(vault, setName, routineCount = DEFAULT_ROUTINE_RECORDS) {
  const set = JSON.parse(fs.readFileSync(path.join(FIXTURES, `${setName}.json`), 'utf8'));
  const { base, roots } = buildVault(vault, [...set.memories, ...routineRecords(routineCount)]);
  try {
    const answers = set.questions.map(question => {
      const { results } = vault.searchMemories(question.query, { roots, limit: 5 });
      return { ...question, passed: judge(question, results), got: results.map(result => result.memory.id) };
    });
    const byType = {};
    for (const answer of answers) {
      const tally = byType[answer.type] || { passed: 0, total: 0 };
      byType[answer.type] = { passed: tally.passed + Number(answer.passed), total: tally.total + 1 };
    }
    return {
      passed: answers.filter(answer => answer.passed).length,
      total: answers.length,
      byType,
      missed: answers.filter(answer => !answer.passed),
    };
  } finally {
    fs.rmSync(base, { recursive: true, force: true });
  }
}

function main(argv) {
  const option = name => (argv.includes(name) ? argv[argv.indexOf(name) + 1] : undefined);
  const vault = require(path.resolve(option('--vault') || path.join(__dirname, '../../scripts/lib/memory-vault.js')));
  const routine = Number(option('--routine') || DEFAULT_ROUTINE_RECORDS);
  for (const setName of ['practice', 'held-out']) {
    const report = measure(vault, setName, routine);
    console.log(`${setName}: ${report.passed}/${report.total}`);
    for (const [type, tally] of Object.entries(report.byType)) {
      console.log(`  ${type}: ${tally.passed}/${tally.total}`);
    }
    // Held-out misses are counted, not shown, so that nobody tunes on them.
    if (setName === 'practice') {
      for (const miss of report.missed) console.log(`  missed: ${miss.query} -> ${miss.got.join(', ') || 'nothing'}`);
    }
  }
}

if (require.main === module) main(process.argv.slice(2));

module.exports = { measure, routineRecords };
