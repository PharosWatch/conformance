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
| `--json` | Machine-readable output |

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
| tree.get | `GetTreeState` returns the asked height, the right network and a hex Sapling tree |
| tree.block | `GetTreeState` names the same block hash and time that `GetBlock` serves |
| block.sample | Blocks 10, 1,000 and 100,000 behind the tip are served and link to their parent |
| tree.latest | `GetLatestTreeState` is within 2 blocks of the tip |
| subtree.roots | `GetSubtreeRoots` returns at most `maxEntries` roots, 32 bytes each |
| block.unknown | *(advisory)* `GetBlock` far above the tip returns an error |

## How to read a result

These are consistency and sanity checks derived from comments in the pinned `.proto` files. They are **not an official conformance suite**. Only a few block heights are sampled, so a server that fails on other blocks can pass. All calls are reads.

If you think a check is wrong, open an issue and quote the protocol text.

## Development

`make test` runs the checks against a fake server with injected faults. `make lint` and `make format` check style.

## License

MIT
