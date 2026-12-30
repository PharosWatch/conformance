# conformance

[![ci](https://github.com/PharosWatch/conformance/actions/workflows/ci.yml/badge.svg)](https://github.com/PharosWatch/conformance/actions/workflows/ci.yml)

`lwd-conformance` checks whether a Zcash light-wallet server answers the wallet protocol consistently, and says which checks fail and why. Part of [PharosWatch](https://github.com/PharosWatch).

A server can look healthy by height alone and still fail to serve blocks to wallets. These checks look for that.

## Quick start

Needs Python 3.11 or newer.

```sh
make install
.venv/bin/lwd-conformance check zec.rocks:443
```

| Option | Meaning |
|---|---|
| `--plaintext` | Unencrypted connection, for local servers |
| `--timeout N` | Seconds per call (default 10) |
| `--samples 10,1000` | Block depths behind the tip to sample |
| `--send-test` | Also run `send.invalid`; see below |
| `--json` | Machine-readable output; `not_checked` on a result lists what a pass does not cover |

The exit code is 0 when no required check fails and 1 otherwise, so it works in CI.

Pass several addresses to check them in one run; the exit code is 1 if any of them fails.

## Checks (v0)
| id | Rule |
|---|---|
| info.fields | `GetLightdInfo` has chain `main`/`test`, a version, a height, an 8-hex consensus branch, the known Sapling activation height |
| latest.block | `GetLatestBlock` has height above 0 and a 32-byte hash |
| info.tip | `GetLightdInfo` height is within 2 blocks of `GetLatestBlock` |
| block.get | `GetBlock(tip-10)` returns that height with 32-byte hash and prevHash |
| block.range | `GetBlockRange` returns the asked heights in order, each prevHash equals the previous hash |
| block.hash | `GetBlock` and `GetBlockRange` agree on a block's hash |
| tx.get | A transaction listed in a recent block is returned by `GetTransaction` at that height |
| taddr.txids | `GetTaddressTxids` for an address paid in a recent block returns that transaction, and nothing outside the asked block |
| tree.get | `GetTreeState` returns the asked height, the right network and a hex Sapling tree |
| tree.block | `GetTreeState` names the same block hash and time that `GetBlock` serves |
| tip.agree | The tip named by `GetLatestBlock` is the block `GetBlockRange` serves and `GetTreeState` names, and links to the two before it. Retried if they differ |
| block.sample | Blocks 10, 1,000 and 100,000 behind the tip are served and link to their parent |
| tree.latest | `GetLatestTreeState` is within 2 blocks of the tip |
| subtree.roots | `GetSubtreeRoots` returns at most `maxEntries` 32-byte roots, in height order, each naming the block `GetBlock` serves at that height. The root value and the Orchard and Ironwood roots are reported as not checked |
| block.unknown | *(advisory)* `GetBlock` far above the tip returns an error |

One more check is off unless you pass `--send-test`, because it is the only one that is not a read:

| id | Rule |
|---|---|
| send.invalid | `SendTransaction` with bytes that are not a transaction returns an error. Runs only on a server that says it is `test` or `regtest`; skipped otherwise |

[docs/RULES.md](docs/RULES.md) gives the source of each rule and says which are protocol text and which are our own thresholds.

## How to read a result

These are consistency and sanity checks derived from comments in the pinned `.proto` files. They are **not an official conformance suite**. Only a few block heights are sampled, so a server that fails on other blocks can pass. All calls are reads unless you pass `--send-test`.

If you think a check is wrong, open an issue and quote the protocol text.

## Try it against known faults

The fake server used by the tests also runs on its own, so you can see how a check, or your own wallet or health probe, reacts to a bad server. It listens on 127.0.0.1 only.

```sh
.venv/bin/python -m tests.fake_lwd --fault bad_prevhash   # port 9067
.venv/bin/lwd-conformance check 127.0.0.1:9067 --plaintext
```

| Fault | What the server does wrong |
|---|---|
| `bad_info` | Reports the wrong Sapling activation height |
| `stale_info` | `GetLightdInfo` is 50 blocks behind `GetLatestBlock` |
| `bad_prevhash` | Some blocks do not link to their parent |
| `hash_mismatch` | `GetBlock` and `GetBlockRange` disagree on a hash |
| `truncated_range` | Returns one block fewer than asked |
| `old_block_error` | Cannot serve older blocks |
| `missing_tx` | Cannot return a transaction listed in a block |
| `wrong_tx_height` | Reports a transaction at the wrong height |
| `wrong_tree_height` | Tree state is for another height |
| `wrong_network` | Tree state names the other network |
| `tree_block_mismatch` | Tree state names a different block |
| `ignore_max_entries` | Returns more subtree roots than asked |
| `unordered_subtrees` | Subtree heights go backwards |
| `subtree_block_mismatch` | Subtree root names a different completing block |
| `empty_subtree_hash` | Leaves the completing block hash of a subtree root empty |
| `missing_address_tx` | Lists no transactions for an address that was paid |
| `address_range_ignored` | Returns address history from outside the asked range |
| `tip_hash_mismatch` | `GetLatestBlock` names a block the server does not serve |
| `no_error_unknown` | Answers for a block that does not exist |
| `accepts_invalid_tx` | Reports success for bytes that are not a transaction (needs `--chain regtest --send-test`) |

## Development

`make test` runs the checks against a fake server with injected faults. `make lint` and `make format` check style.

## License

MIT
