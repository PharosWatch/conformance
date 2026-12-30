"""The checks. Each takes a Context and returns a Result; none may raise.

These are consistency and sanity checks derived from the comments in the pinned
lightwallet-protocol .proto files. They are not an official conformance test. Every
check names the rpc and the proto rule it relies on, so a server maintainer can dispute it.
The default checks are read-only. The one exception is SEND_CHECK, which is opt-in, never runs on
mainnet and submits bytes that are not a transaction.
"""

from __future__ import annotations

import hashlib
import re
import time
from collections.abc import Callable
from dataclasses import dataclass, field

import grpc

from . import service_pb2 as pb

PASS, FAIL, WARN, SKIP = "pass", "fail", "warn", "skip"
HASH_LEN = 32
HEX = re.compile(r"^[0-9a-fA-F]+$")
BASE58 = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"
SAPLING_ACTIVATION = {"main": 419200, "test": 280000}
TIP_SLACK = 2  # blocks a server may move between two calls
DEPTH = 10  # blocks behind the tip used for historical reads, to stay clear of reorgs
SAMPLE_DEPTHS = (10, 1_000, 100_000)  # older heights can fail to parse while recent ones work
TIP_ATTEMPTS = 3  # a new block or reorg between calls must not fail a server
TIP_RETRY_DELAY = 2.0  # seconds


@dataclass
class Result:
    id: str
    title: str
    status: str
    detail: str = ""
    rpc: str = ""
    advisory: bool = False  # advisory checks warn instead of fail
    not_checked: tuple[str, ...] = ()  # what a pass does not cover


@dataclass
class Context:
    stub: object
    timeout: float
    info: object | None = None
    tip: int | None = None
    notes: dict = field(default_factory=dict)
    sample_depths: tuple[int, ...] = SAMPLE_DEPTHS


@dataclass(frozen=True)
class Check:
    id: str
    title: str
    rpc: str
    fn: Callable[[Context], tuple[str, str]]
    advisory: bool = False
    not_checked: tuple[str, ...] = ()


def _rpc_error(exc: grpc.RpcError) -> str:
    return f"{exc.code().name}: {exc.details()}"[:200]


def _info(ctx: Context):
    if ctx.info is None:
        ctx.info = ctx.stub.GetLightdInfo(pb.Empty(), timeout=ctx.timeout)
    return ctx.info


def _tip(ctx: Context) -> int:
    if ctx.tip is None:
        ctx.tip = int(ctx.stub.GetLatestBlock(pb.ChainSpec(), timeout=ctx.timeout).height)
    return ctx.tip


def check_info_fields(ctx: Context):
    i = _info(ctx)
    problems = []
    if i.chainName not in ("main", "test", "regtest"):
        problems.append(f"chainName is {i.chainName!r}, expected 'main', 'test' or 'regtest'")
    if not i.version:
        problems.append("version is empty")
    if i.blockHeight <= 0:
        problems.append("blockHeight is 0")
    if len(i.consensusBranchId) != 8 or not HEX.match(i.consensusBranchId):
        problems.append(f"consensusBranchId {i.consensusBranchId!r} is not 8 hex characters")
    want = SAPLING_ACTIVATION.get(i.chainName)
    if want and i.saplingActivationHeight != want:
        problems.append(f"saplingActivationHeight is {i.saplingActivationHeight}, expected {want} for {i.chainName}")
    software = f"{i.vendor or 'unknown vendor'} {i.version}"  # tells a reader which implementation this is
    return (
        (FAIL, "; ".join(problems)) if problems else (PASS, f"{i.chainName}, {software}, branch {i.consensusBranchId}")
    )


def check_latest_block(ctx: Context):
    b = ctx.stub.GetLatestBlock(pb.ChainSpec(), timeout=ctx.timeout)
    ctx.tip = int(b.height)
    if b.height <= 0:
        return FAIL, "height is 0"
    if len(b.hash) != HASH_LEN:
        return FAIL, f"hash is {len(b.hash)} bytes, expected {HASH_LEN}"
    return PASS, f"height {b.height}"


def check_info_matches_latest(ctx: Context):
    i = _info(ctx)
    tip = _tip(ctx)
    gap = abs(int(i.blockHeight) - tip)
    if gap > TIP_SLACK:
        return FAIL, f"GetLightdInfo says {i.blockHeight}, GetLatestBlock says {tip}"
    return PASS, f"difference {gap} block(s)"


def check_get_block(ctx: Context):
    h = _tip(ctx) - DEPTH
    b = ctx.stub.GetBlock(pb.BlockID(height=h), timeout=ctx.timeout)
    ctx.notes["block"] = (h, bytes(b.hash), bytes(b.prevHash))
    problems = []
    if b.height != h:
        problems.append(f"asked for {h}, got {b.height}")
    if len(b.hash) != HASH_LEN:
        problems.append(f"hash is {len(b.hash)} bytes")
    if len(b.prevHash) != HASH_LEN:
        problems.append(f"prevHash is {len(b.prevHash)} bytes")
    return (FAIL, "; ".join(problems)) if problems else (PASS, f"block {h}")


def check_block_range(ctx: Context):
    tip = _tip(ctx)
    start, end = tip - DEPTH - 2, tip - DEPTH
    req = pb.BlockRange(start=pb.BlockID(height=start), end=pb.BlockID(height=end))
    blocks = list(ctx.stub.GetBlockRange(req, timeout=ctx.timeout))
    ctx.notes["range"] = {int(b.height): bytes(b.hash) for b in blocks}
    heights = [int(b.height) for b in blocks]
    want = list(range(start, end + 1))
    if heights != want:
        return FAIL, f"asked for {start}..{end}, got heights {heights}"
    for prev, cur in zip(blocks, blocks[1:], strict=False):
        if bytes(cur.prevHash) != bytes(prev.hash):
            return FAIL, f"block {cur.height} prevHash does not match block {prev.height} hash"
    return PASS, f"{len(blocks)} blocks, hash chain intact"


def check_hash_consistent(ctx: Context):
    if "block" not in ctx.notes or "range" not in ctx.notes:
        return SKIP, "needs GetBlock and GetBlockRange to have worked"
    h, block_hash, _ = ctx.notes["block"]
    range_hash = ctx.notes["range"].get(h)
    if range_hash is None:
        return SKIP, f"block {h} was not in the requested range"
    if range_hash != block_hash:
        return FAIL, f"GetBlock and GetBlockRange disagree on the hash of block {h}"
    return PASS, f"same hash for block {h}"


def check_get_transaction(ctx: Context):
    end = _tip(ctx) - DEPTH
    pools = [pb.TRANSPARENT, pb.SAPLING, pb.ORCHARD, pb.IRONWOOD]  # so coinbase-only blocks still list one
    req = pb.BlockRange(start=pb.BlockID(height=max(end - 20, 1)), end=pb.BlockID(height=end), poolTypes=pools)
    for block in ctx.stub.GetBlockRange(req, timeout=ctx.timeout):
        if not block.vtx:
            continue
        txid = bytes(block.vtx[0].txid)
        if len(txid) != HASH_LEN:
            return FAIL, f"txid in block {block.height} is {len(txid)} bytes"
        tx = ctx.stub.GetTransaction(pb.TxFilter(hash=txid), timeout=ctx.timeout)
        if not tx.data:
            return FAIL, f"no data for a transaction listed in block {block.height}"
        if tx.height != block.height:
            return FAIL, f"transaction listed in block {block.height} is reported at height {tx.height}"
        return PASS, f"transaction from block {block.height} returned"
    return SKIP, "no transactions in the sampled blocks"


def _taddress(script: bytes, chain: str) -> str | None:
    """The transparent address paid by a P2PKH or P2SH output script, else None."""
    if len(script) == 25 and script[:3] == b"\x76\xa9\x14" and script[23:] == b"\x88\xac":
        prefix, h160 = (b"\x1c\xb8" if chain == "main" else b"\x1d\x25"), script[3:23]
    elif len(script) == 23 and script[:2] == b"\xa9\x14" and script[22:] == b"\x87":
        prefix, h160 = (b"\x1c\xbd" if chain == "main" else b"\x1c\xba"), script[2:22]
    else:
        return None
    raw = prefix + h160
    raw += hashlib.sha256(hashlib.sha256(raw).digest()).digest()[:4]
    number, text = int.from_bytes(raw, "big"), ""
    while number:
        number, rest = divmod(number, 58)
        text = BASE58[rest] + text
    return text  # the prefixes are never zero, so there are no leading zero bytes to keep


def check_taddress_txids(ctx: Context):
    end = _tip(ctx) - DEPTH
    chain = _info(ctx).chainName
    req = pb.BlockRange(
        start=pb.BlockID(height=max(end - 20, 1)), end=pb.BlockID(height=end), poolTypes=[pb.TRANSPARENT]
    )
    found = next(
        (
            (int(block.height), bytes(tx.txid), address)
            for block in ctx.stub.GetBlockRange(req, timeout=ctx.timeout)
            for tx in block.vtx
            for out in tx.vout
            if (address := _taddress(bytes(out.scriptPubKey), chain))
        ),
        None,
    )
    if found is None:
        return SKIP, "no transparent outputs returned; the server may not support poolTypes"
    h, txid, address = found
    query = pb.TransparentAddressBlockFilter(
        address=address, range=pb.BlockRange(start=pb.BlockID(height=h), end=pb.BlockID(height=h))
    )
    listed = list(ctx.stub.GetTaddressTxids(query, timeout=ctx.timeout))
    outside = sorted({int(t.height) for t in listed if t.height != h})
    if outside:
        return FAIL, f"asked for block {h} only, got transactions at heights {outside}"
    want = ctx.stub.GetTransaction(pb.TxFilter(hash=txid), timeout=ctx.timeout).data
    if want not in [t.data for t in listed]:
        return FAIL, f"a transaction paying {address} in block {h} is missing ({len(listed)} returned)"
    return PASS, f"transaction paying {address} in block {h} listed"


def check_tree_state(ctx: Context):
    h = _tip(ctx) - DEPTH
    t = ctx.stub.GetTreeState(pb.BlockID(height=h), timeout=ctx.timeout)
    problems = []
    if t.height != h:
        problems.append(f"asked for {h}, got {t.height}")
    chain = _info(ctx).chainName
    if t.network != chain:
        problems.append(f"network {t.network!r} differs from chainName {chain!r}")
    if not t.saplingTree or not HEX.match(t.saplingTree):
        problems.append("saplingTree is empty or not hex")
    return (FAIL, "; ".join(problems)) if problems else (PASS, f"tree state at {h}")


def check_latest_tree_state(ctx: Context):
    t = ctx.stub.GetLatestTreeState(pb.Empty(), timeout=ctx.timeout)
    gap = abs(int(t.height) - _tip(ctx))
    if gap > TIP_SLACK:
        return FAIL, f"latest tree state is at {t.height}, tip is {ctx.tip}"
    return PASS, f"height {t.height}"


def check_subtree_roots(ctx: Context):
    arg = pb.GetSubtreeRootsArg(startIndex=0, shieldedProtocol=pb.sapling, maxEntries=2)
    roots = list(ctx.stub.GetSubtreeRoots(arg, timeout=ctx.timeout))
    if not roots and _info(ctx).chainName == "regtest":
        return SKIP, "a regtest chain this short has no completed subtree"
    if not roots:
        return FAIL, "no sapling subtree roots returned"
    if len(roots) > 2:
        return FAIL, f"asked for at most 2, got {len(roots)}"
    for r in roots:
        if len(r.rootHash) != HASH_LEN:
            return FAIL, f"rootHash is {len(r.rootHash)} bytes"
        if r.completingBlockHeight <= 0:
            return FAIL, "completingBlockHeight is 0"
    heights = [r.completingBlockHeight for r in roots]
    if heights != sorted(set(heights)):
        return FAIL, f"completing heights are not increasing: {heights}"
    for r in roots:
        try:
            block = ctx.stub.GetBlock(pb.BlockID(height=r.completingBlockHeight), timeout=ctx.timeout)
        except grpc.RpcError as exc:  # serving old blocks is block.sample's job; this is not a mismatch
            return SKIP, f"could not fetch block {r.completingBlockHeight} to compare: {_rpc_error(exc)}"
        if not r.completingBlockHash:
            return FAIL, f"completingBlockHash is empty for the root completed at {r.completingBlockHeight}"
        # The proto does not fix the byte order. Servers seen send display order (reversed); accept both.
        if bytes(r.completingBlockHash) not in (bytes(block.hash), bytes(block.hash)[::-1]):
            return FAIL, f"completingBlockHash does not match the block served at {r.completingBlockHeight}"
    return PASS, f"{len(roots)} roots, completing blocks match"


def check_block_samples(ctx: Context):
    tip = _tip(ctx)
    heights = [tip - d for d in ctx.sample_depths if tip - d > 1]
    if not heights:
        return SKIP, "chain is too short to sample"
    for h in heights:
        try:
            parent = ctx.stub.GetBlock(pb.BlockID(height=h - 1), timeout=ctx.timeout)
            block = ctx.stub.GetBlock(pb.BlockID(height=h), timeout=ctx.timeout)
        except grpc.RpcError as exc:
            return FAIL, f"block {h}: {_rpc_error(exc)}"
        if block.height != h:
            return FAIL, f"asked for {h}, got {block.height}"
        if len(block.hash) != HASH_LEN or block.prevHash != parent.hash:
            return FAIL, f"block {h} does not link to block {h - 1}"
    return PASS, f"heights {', '.join(map(str, heights))} served and linked"


def check_tree_matches_block(ctx: Context):
    h = _tip(ctx) - DEPTH
    block = ctx.stub.GetBlock(pb.BlockID(height=h), timeout=ctx.timeout)
    tree = ctx.stub.GetTreeState(pb.BlockID(height=h), timeout=ctx.timeout)
    # TreeState.hash is hex in display order: the reverse of the CompactBlock hash bytes
    want = bytes(block.hash)[::-1].hex()
    if tree.hash.lower() != want:
        return FAIL, f"tree state at {h} names block {tree.hash[:16]}..., GetBlock served {want[:16]}..."
    if tree.time != block.time:
        return FAIL, f"tree state time {tree.time} differs from block time {block.time}"
    return PASS, f"tree state and block {h} agree"


def _tip_problem(ctx: Context, height: int, tip_hash: bytes) -> str | None:
    """How the blocks and tree state disagree with the tip GetLatestBlock named, or None."""
    req = pb.BlockRange(start=pb.BlockID(height=height - 2), end=pb.BlockID(height=height))
    blocks = list(ctx.stub.GetBlockRange(req, timeout=ctx.timeout))
    heights = [int(b.height) for b in blocks]
    if heights != [height - 2, height - 1, height]:
        return f"asked for {height - 2}..{height}, got heights {heights}"
    for prev, cur in zip(blocks, blocks[1:], strict=False):
        if cur.prevHash != prev.hash:
            return f"block {cur.height} does not link to block {prev.height}"
    served = bytes(blocks[-1].hash)
    # BlockID.hash byte order differs between server versions; accept both
    if tip_hash not in (served, served[::-1]):
        return f"GetLatestBlock and GetBlockRange name different blocks at {height}"
    tree = ctx.stub.GetTreeState(pb.BlockID(height=height), timeout=ctx.timeout)
    if tree.hash.lower() != served[::-1].hex():
        return f"GetTreeState and GetBlockRange name different blocks at {height}"
    return None


def check_tip_agreement(ctx: Context):
    for attempt in range(TIP_ATTEMPTS):
        if attempt:
            time.sleep(TIP_RETRY_DELAY)
        before = ctx.stub.GetLatestBlock(pb.ChainSpec(), timeout=ctx.timeout)
        try:
            problem = _tip_problem(ctx, int(before.height), bytes(before.hash))
        except grpc.RpcError as exc:
            problem = _rpc_error(exc)
        if problem is None:
            return PASS, f"latest block, served blocks and tree state agree at {before.height}"
        after = ctx.stub.GetLatestBlock(pb.ChainSpec(), timeout=ctx.timeout)
    if after != before:
        return SKIP, f"the tip changed during the check; last difference: {problem}"
    return FAIL, problem


def check_unknown_block(ctx: Context):
    far = _tip(ctx) + 1_000_000
    try:
        b = ctx.stub.GetBlock(pb.BlockID(height=far), timeout=ctx.timeout)
    except grpc.RpcError as exc:
        return PASS, f"returned an error ({exc.code().name})"
    return FAIL, f"returned a block for height {far} (got height {b.height}); an error is expected"


NOT_A_TRANSACTION = b"pharoswatch: not a transaction"
# Errors that mean the call never reached the server's validation, so nothing was tested
NOT_ANSWERED = (grpc.StatusCode.UNAVAILABLE, grpc.StatusCode.DEADLINE_EXCEEDED, grpc.StatusCode.UNIMPLEMENTED)


def check_send_invalid(ctx: Context):
    chain = _info(ctx).chainName
    if chain not in ("test", "regtest"):
        return SKIP, f"only sent on test or regtest, and this server says {chain!r}"
    try:
        reply = ctx.stub.SendTransaction(pb.RawTransaction(data=NOT_A_TRANSACTION), timeout=ctx.timeout)
    except grpc.RpcError as exc:
        if exc.code() in NOT_ANSWERED:
            return FAIL, _rpc_error(exc)
        return PASS, f"rejected with {exc.code().name}"
    if reply.errorCode == 0:
        return FAIL, "reported success for bytes that are not a transaction"
    return PASS, f"rejected with error code {reply.errorCode}"


SEND_CHECK = Check(
    "send.invalid", "SendTransaction rejects an invalid transaction", "SendTransaction", check_send_invalid
)


CHECKS: list[Check] = [
    Check("info.fields", "GetLightdInfo returns sane fields", "GetLightdInfo", check_info_fields),
    Check("latest.block", "GetLatestBlock returns a height and 32-byte hash", "GetLatestBlock", check_latest_block),
    Check("info.tip", "GetLightdInfo height matches GetLatestBlock", "GetLightdInfo", check_info_matches_latest),
    Check("block.get", "GetBlock returns the block asked for", "GetBlock", check_get_block),
    Check("block.range", "GetBlockRange is contiguous and hash-linked", "GetBlockRange", check_block_range),
    Check("block.hash", "GetBlock and GetBlockRange agree on hashes", "GetBlock, GetBlockRange", check_hash_consistent),
    Check("tx.get", "GetTransaction returns a transaction listed in a block", "GetTransaction", check_get_transaction),
    Check(
        "taddr.txids",
        "GetTaddressTxids lists a transaction that pays the address",
        "GetTaddressTxids",
        check_taddress_txids,
    ),
    Check("tree.get", "GetTreeState matches the height and chain", "GetTreeState", check_tree_state),
    Check(
        "tree.block", "GetTreeState names the block GetBlock serves", "GetTreeState, GetBlock", check_tree_matches_block
    ),
    Check(
        "tip.agree",
        "Latest block, served blocks and tree state agree on the tip",
        "GetLatestBlock, GetBlockRange, GetTreeState",
        check_tip_agreement,
    ),
    Check("block.sample", "Older blocks are served and linked", "GetBlock", check_block_samples),
    Check("tree.latest", "GetLatestTreeState is at the tip", "GetLatestTreeState", check_latest_tree_state),
    Check(
        "subtree.roots",
        "GetSubtreeRoots matches the blocks served",
        "GetSubtreeRoots, GetBlock",
        check_subtree_roots,
        not_checked=("root values", "orchard roots", "ironwood roots"),
    ),
    Check(
        "block.unknown",
        "GetBlock for a height far above the tip returns an error",
        "GetBlock",
        check_unknown_block,
        advisory=True,
    ),
]


def run_checks(
    stub,
    timeout: float = 10.0,
    checks: list[Check] | None = None,
    sample_depths: tuple[int, ...] = SAMPLE_DEPTHS,
) -> list[Result]:
    ctx = Context(stub=stub, timeout=timeout, sample_depths=sample_depths)
    results = []
    for c in checks or CHECKS:
        start = time.perf_counter()
        try:
            status, detail = c.fn(ctx)
        except grpc.RpcError as exc:
            status, detail = FAIL, _rpc_error(exc)
        except Exception as exc:  # a check must never crash the run
            status, detail = FAIL, f"{type(exc).__name__}: {exc}"[:200]
        if status == FAIL and c.advisory:
            status = WARN
        detail = f"{detail} ({(time.perf_counter() - start) * 1000:.0f} ms)"
        not_checked = c.not_checked if status == PASS else ()  # otherwise nothing is being over-read
        results.append(Result(c.id, c.title, status, detail, c.rpc, c.advisory, not_checked))
    return results


def passed(results: list[Result]) -> bool:
    """True when no required check failed. Warnings and skips do not fail a server."""
    return not any(r.status == FAIL for r in results)
