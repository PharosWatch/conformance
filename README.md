# conformance

`lwd-conformance` runs read-only checks against a Zcash light-wallet server and says which ones fail and why.

```sh
make install
.venv/bin/lwd-conformance check zec.rocks:443
.venv/bin/lwd-conformance check 127.0.0.1:9067 --plaintext --json
```
Exit code is 0 when no required check failed, 1 otherwise.

## Checks (v0)
| id | Rule |
|---|---|
| info.fields | `GetLightdInfo` has chain `main`/`test`, a version, a height, an 8-hex consensus branch, the known Sapling activation height |
| latest.block | `GetLatestBlock` has height above 0 and a 32-byte hash |
| info.tip | `GetLightdInfo` height is within 2 blocks of `GetLatestBlock` |
| block.get | `GetBlock(tip-10)` returns that height with 32-byte hash and prevHash |
| block.range | `GetBlockRange` returns the asked heights in order, each prevHash equals the previous hash |
| block.hash | `GetBlock` and `GetBlockRange` agree on a block's hash |
| tree.get | `GetTreeState` returns the asked height, the right network and a hex Sapling tree |
| tree.latest | `GetLatestTreeState` is within 2 blocks of the tip |
| subtree.roots | `GetSubtreeRoots` returns at most `maxEntries` roots, 32 bytes each |
| block.unknown | *(advisory)* `GetBlock` far above the tip returns an error |

These are consistency and sanity checks derived from the comments in the pinned `.proto` files, **not an official conformance suite**. v0 samples one block height. Nothing is sent to the network except read calls. Disputed checks: open an issue with the protocol text.

First results from public servers are in the grant pack findings (not claims about uptime).
