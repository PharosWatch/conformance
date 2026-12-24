# Changelog

## Unreleased
- Add: `subtree.roots` compares each completing block hash with the block served at that height.
- Add: the fake server runs on its own (`python -m tests.fake_lwd --fault NAME`).
- Add: `tx.get` check (`GetTransaction` against a transaction listed in a block).
- Add: several servers per run, `--samples`, subtree root ordering check.

## 0.1.0 (unreleased)
- Ten read-only checks, CLI with table and JSON output, exit codes.
- Fault-injecting fake server and 12 tests, including one test per detectable fault.
- First run against 12 public servers on 2026-12-18: 11 passed, 1 failed `block.get`/`block.range` (see grant-pack/FINDINGS.md).
