# Rules, one per check

Source files are the pinned `proto/service.proto` and `proto/compact_formats.proto`.

Each rule is marked:

- **Protocol**: the `.proto` comments state the behaviour.
- **Inferred**: it follows from the message definitions, but no comment says so outright.
- **Ours**: a threshold or expectation we chose. Disagreement is reasonable.

"Tip" is the height from `GetLatestBlock`. Historical reads use tip - 10 to stay clear of reorgs.

## info.fields
**Inferred and Ours.** `chainName` is `main`, `test` or `regtest`, `version` is not empty, `blockHeight` is above 0, `consensusBranchId` is 8 hex characters and `saplingActivationHeight` is 419200 (main) or 280000 (test). Regtest activation heights are not checked.

## latest.block
**Protocol and Inferred.** `GetLatestBlock` returns "the BlockID of the block at the tip of the best chain". We require a height above 0 and a 32-byte hash.

## info.tip
**Ours.** `GetLightdInfo.blockHeight` and `GetLatestBlock.height` differ by at most 2, to allow for blocks arriving between the calls. A load balancer in front of unequal backends can fail this.

## block.get
**Protocol and Inferred.** `GetBlock` returns "the compact block corresponding to the given block identifier". The height must match and both hashes must be 32 bytes.

## block.range
**Protocol and Inferred.** The range is inclusive of `range.end` and, when start <= end, in increasing height order. Each `prevHash` must equal the previous block's hash. Descending ranges are not tested.

## block.hash
**Inferred.** `GetBlock` and `GetBlockRange` describe the same chain, so their hash for one height must agree.

## tx.get
**Protocol.** `GetTransaction` returns "the requested full (not compact) transaction". A transaction listed in a recent block must be returned with data, at that block's height. The bytes are not parsed. Skipped when the sampled blocks list no transactions.

## taddr.txids
**Protocol.** `GetTaddressTxids` returns transactions "that involve the given address and were mined in the specified block range" (`TransparentAddressBlockFilter`). We take an address paid in a recent block and ask for that block only. The transaction must be listed, byte for byte as `GetTransaction` returns it, and nothing from another height may appear.

Limits: one address and one block; spends from an address are not tested; the newer `GetTaddressTransactions` is not tested because older servers do not have it. Skipped when the server returns no transparent outputs for `poolTypes = TRANSPARENT`.

## tree.get
**Inferred.** `GetTreeState` returns the state "corresponding to the given block". Height and network must match and the Sapling tree must be hex. The tree contents are not recomputed.

## tree.block
**Inferred.** `TreeState.hash` and `TreeState.time` must be those of the block `GetBlock` serves at that height. The hash is compared as reversed hex.

## tip.agree
**Inferred.** The last three blocks up to `GetLatestBlock.height` link to each other, the newest has the hash `GetLatestBlock` gave (either byte order), and `GetTreeState` at that height names it. A new block or reorg between calls can cause a difference, so it is tried 3 times, 2 seconds apart, and skipped if the tip was still moving on the last try. It does not watch for reorgs over longer periods.

## block.sample
**Ours.** Blocks 10, 1,000 and 100,000 behind the tip are served and link to their parent. The protocol sets no retention depth; a wallet syncing from an old birthday needs these blocks.

## tree.latest
**Ours.** `GetLatestTreeState` is within 2 blocks of the tip.

## subtree.roots
**Protocol and Inferred.** At most `maxEntries` Sapling roots, 32 bytes each, in increasing height order, each naming the block served at its completing height. Either byte order of the block hash is accepted. The root value is not recomputed, and Orchard and Ironwood are not sampled. Skipped on a regtest chain with no completed subtree.

## send.invalid
**Protocol and Ours, opt-in.** `SendResponse` carries a non-zero error code on failure, so bytes that are not a transaction must give a non-zero code or a gRPC error. Unavailable, timed out and unimplemented fail, because nothing was tested. Run only with `--send-test`, and only when `chainName` is `test` or `regtest`. That name is what the server reports about itself.

## block.unknown
**Ours, advisory.** A height far above the tip should give an error. This never fails a server.
