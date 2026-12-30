"""An in-process light-wallet server with switchable faults, for testing the checks."""

from __future__ import annotations

import argparse
import hashlib
from concurrent import futures

import grpc

from lwd_conformance import compact_formats_pb2 as cf
from lwd_conformance import service_pb2 as pb
from lwd_conformance import service_pb2_grpc as rpc


def block_hash(h: int) -> bytes:
    return hashlib.sha256(str(h).encode()).digest()


class Fake(rpc.CompactTxStreamerServicer):
    def __init__(self, tip: int = 3_000_000, chain: str = "main", faults: frozenset[str] = frozenset()):
        self.tip, self.chain, self.faults = tip, chain, faults
        self.mined: dict[bytes, int] = {}
        self.latest_calls = 0
        self.sent: list[bytes] = []

    def SendTransaction(self, request, context):
        self.sent.append(bytes(request.data))
        if "accepts_invalid_tx" in self.faults:
            return pb.SendResponse(errorCode=0, errorMessage="ok")
        return pb.SendResponse(errorCode=-22, errorMessage="TX decode failed")

    def GetTransaction(self, request, context):
        h = self.mined.get(bytes(request.hash))
        if h is None or "missing_tx" in self.faults:
            context.abort(grpc.StatusCode.NOT_FOUND, "no such transaction")
        return pb.RawTransaction(data=b"tx%d" % h, height=h + 1 if "wrong_tx_height" in self.faults else h)

    def GetTaddressTxids(self, request, context):
        h = int(request.range.start.height)
        if "missing_address_tx" in self.faults:
            return
        if "address_range_ignored" in self.faults:
            yield pb.RawTransaction(data=b"old", height=h - 100)
        yield pb.RawTransaction(data=b"tx%d" % h, height=h)

    def GetLightdInfo(self, request, context):
        activation = 419200 if self.chain == "main" else 280000
        return pb.LightdInfo(
            version="v0.test",
            chainName=self.chain,
            saplingActivationHeight=0 if "bad_info" in self.faults else activation,
            consensusBranchId="4dec4df0",
            blockHeight=self.tip - 50 if "stale_info" in self.faults else self.tip,
        )

    def GetLatestBlock(self, request, context):
        self.latest_calls += 1
        wrong = "tip_hash_mismatch" in self.faults or ("tip_reorg_once" in self.faults and self.latest_calls == 2)
        return pb.BlockID(height=self.tip, hash=block_hash(self.tip + 7 if wrong else self.tip))

    def _block(self, h: int) -> cf.CompactBlock:
        prev = block_hash(h - 1)
        if "bad_prevhash" in self.faults and h % 2 == 0:
            prev = b"\x00" * 32
        vtx = [cf.CompactTx(index=0, txid=block_hash(h + 3))]
        self.mined[block_hash(h + 3)] = h
        return cf.CompactBlock(height=h, hash=block_hash(h), prevHash=prev, time=1_700_000_000 + h, vtx=vtx)

    def GetBlock(self, request, context):
        if request.height > self.tip:
            if "no_error_unknown" in self.faults:
                return cf.CompactBlock(height=0)
            context.abort(grpc.StatusCode.NOT_FOUND, "block not found")
        if "old_block_error" in self.faults and request.height < self.tip - 500:
            context.abort(grpc.StatusCode.INVALID_ARGUMENT, "error parsing transaction")
        return self._block(int(request.height))

    def GetBlockRange(self, request, context):
        end = int(request.end.height) - (1 if "truncated_range" in self.faults else 0)
        for h in range(int(request.start.height), end + 1):
            block = self._block(h)
            if "hash_mismatch" in self.faults and h == self.tip - 10:
                block.hash = block_hash(h + 7)  # GetBlock and GetBlockRange now disagree
            if pb.TRANSPARENT in request.poolTypes:
                script = b"\x76\xa9\x14" + block_hash(h)[:20] + b"\x88\xac"
                block.vtx[0].vout.add(value=1, scriptPubKey=script)
            yield block

    def GetTreeState(self, request, context):
        h = int(request.height)
        return pb.TreeState(
            network="test" if "wrong_network" in self.faults else self.chain,
            height=h + 1 if "wrong_tree_height" in self.faults else h,
            hash=block_hash(h + 7 if "tree_block_mismatch" in self.faults else h)[::-1].hex(),
            time=1_700_000_000 + h,
            saplingTree="ab" * 16,
        )

    def GetLatestTreeState(self, request, context):
        return pb.TreeState(network=self.chain, height=self.tip, saplingTree="ab" * 16)

    def GetSubtreeRoots(self, request, context):
        if self.chain == "regtest":
            return
        count = 5 if "ignore_max_entries" in self.faults else min(int(request.maxEntries) or 5, 5)
        for i in range(count):
            height = 1000 - i if "unordered_subtrees" in self.faults else 1000 + i
            named = height + 7 if "subtree_block_mismatch" in self.faults else height
            yield pb.SubtreeRoot(
                rootHash=b"\x01" * 32,
                completingBlockHash=b"" if "empty_subtree_hash" in self.faults else block_hash(named)[::-1],
                completingBlockHeight=height,
            )


# Every fault the fake can inject. Also the list printed by --help.
FAULTS = (
    "bad_info",
    "stale_info",
    "bad_prevhash",
    "hash_mismatch",
    "truncated_range",
    "old_block_error",
    "missing_tx",
    "wrong_tx_height",
    "wrong_tree_height",
    "wrong_network",
    "tree_block_mismatch",
    "ignore_max_entries",
    "unordered_subtrees",
    "subtree_block_mismatch",
    "no_error_unknown",
    "empty_subtree_hash",
    "missing_address_tx",
    "address_range_ignored",
    "tip_hash_mismatch",
    "accepts_invalid_tx",
)


def start(port: int = 0, **kw):
    server = grpc.server(futures.ThreadPoolExecutor(max_workers=4))
    rpc.add_CompactTxStreamerServicer_to_server(Fake(**kw), server)
    port = server.add_insecure_port(f"127.0.0.1:{port}")
    server.start()
    return server, f"127.0.0.1:{port}"


def parse(argv: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Serve a fake light-wallet server with chosen faults, on 127.0.0.1.")
    p.add_argument("--fault", action="append", choices=FAULTS, default=[], help="repeat to combine faults")
    p.add_argument("--port", type=int, default=9067)
    p.add_argument("--chain", choices=("main", "test", "regtest"), default="main")
    return p.parse_args(argv)


if __name__ == "__main__":
    args = parse()
    server, address = start(port=args.port, chain=args.chain, faults=frozenset(args.fault))
    print(f"serving {address} with faults: {', '.join(args.fault) or 'none'}", flush=True)
    server.wait_for_termination()
