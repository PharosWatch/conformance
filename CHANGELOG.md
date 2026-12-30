# Changelog

## Unreleased
- Add: opt-in `send.invalid` check (`--send-test`), never run on mainnet.
- Add: `tip.agree` check (latest block, served blocks and tree state name the same tip).
- Add: `not_checked` on results; a `subtree.roots` pass says root values and Orchard and Ironwood roots are not checked.
- Change: regtest servers can be checked; `tx.get` asks for all pools, so quiet blocks no longer skip it.
- Change: `info.fields` names the server software; an empty completing block hash is reported as such.
- Add: `taddr.txids` check (`GetTaddressTxids` against an address paid in a recent block).
- Add: `docs/RULES.md`, the source and limits of every rule.
- Add: `subtree.roots` compares each completing block hash with the block served at that height.
- Add: the fake server runs on its own (`python -m tests.fake_lwd --fault NAME`).
- Add: `tx.get` check (`GetTransaction` against a transaction listed in a block).
- Add: several servers per run, `--samples`, subtree root ordering check.

## 0.1.0 (unreleased)
- Ten read-only checks, CLI with table and JSON output, exit codes.
- Fault-injecting fake server and 12 tests, including one test per detectable fault.
- First run against 12 public servers on 2026-12-18: 11 passed, 1 failed `block.get`/`block.range` (see grant-pack/FINDINGS.md).
