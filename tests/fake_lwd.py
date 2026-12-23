"""An in-process light-wallet server with switchable faults, for testing the checks."""

from __future__ import annotations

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

    def GetTransaction(self, request, context):
        h = self.mined.get(bytes(request.hash))
        if h is None or "missing_tx" in self.faults:
            context.abort(grpc.StatusCode.NOT_FOUND, "no such transaction")
        return pb.RawTransaction(data=b"tx", height=h + 1 if "wrong_tx_height" in self.faults else h)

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
        return pb.BlockID(height=self.tip, hash=block_hash(self.tip))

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
        count = 5 if "ignore_max_entries" in self.faults else min(int(request.maxEntries) or 5, 5)
        for i in range(count):
            yield pb.SubtreeRoot(
                rootHash=b"\x01" * 32,
                completingBlockHeight=1000 - i if "unordered_subtrees" in self.faults else 1000 + i,
            )


def start(**kw):
    server = grpc.server(futures.ThreadPoolExecutor(max_workers=4))
    rpc.add_CompactTxStreamerServicer_to_server(Fake(**kw), server)
    port = server.add_insecure_port("127.0.0.1:0")
    server.start()
    return server, f"127.0.0.1:{port}"
