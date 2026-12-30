import json
from pathlib import Path

import grpc
import pytest

from lwd_conformance import checks, service_pb2_grpc
from lwd_conformance.checks import CHECKS, _taddress, passed, run_checks
from lwd_conformance.cli import main
from tests import fake_lwd


@pytest.fixture(autouse=True)
def no_retry_delay(monkeypatch):
    monkeypatch.setattr(checks, "TIP_RETRY_DELAY", 0)


@pytest.fixture
def serve():
    started = []

    def make(**kw):
        server, addr = fake_lwd.start(**kw)
        started.append(server)
        return addr

    yield make
    for s in started:
        s.stop(0)


def run(addr):
    with grpc.insecure_channel(addr) as ch:
        return {r.id: r for r in run_checks(service_pb2_grpc.CompactTxStreamerStub(ch), timeout=3)}


def test_good_server_passes_everything(serve):
    results = run(serve())
    assert len(results) == len(CHECKS)
    assert all(r.status == "pass" for r in results.values()), {
        k: v.detail for k, v in results.items() if v.status != "pass"
    }
    assert passed(list(results.values()))


@pytest.mark.parametrize(
    ("fault", "check_id"),
    [
        ("bad_info", "info.fields"),
        ("stale_info", "info.tip"),
        ("bad_prevhash", "block.range"),
        ("hash_mismatch", "block.hash"),
        ("wrong_tree_height", "tree.get"),
        ("wrong_network", "tree.get"),
        ("ignore_max_entries", "subtree.roots"),
        ("truncated_range", "block.range"),
        ("tree_block_mismatch", "tree.block"),
        ("old_block_error", "block.sample"),
        ("unordered_subtrees", "subtree.roots"),
        ("subtree_block_mismatch", "subtree.roots"),
        ("missing_tx", "tx.get"),
        ("wrong_tx_height", "tx.get"),
        ("empty_subtree_hash", "subtree.roots"),
        ("missing_address_tx", "taddr.txids"),
        ("address_range_ignored", "taddr.txids"),
        ("tip_hash_mismatch", "tip.agree"),
    ],
)
def test_each_fault_is_caught_by_its_check(serve, fault, check_id):
    results = run(serve(faults=frozenset({fault})))
    assert results[check_id].status == "fail", results[check_id].detail
    others = [r for k, r in results.items() if k != check_id and r.status == "fail"]
    # a fault may legitimately trip dependent checks, but never most of them
    assert len(others) <= 2  # bad_prevhash breaks all three checks that follow parent links


def test_a_passing_reorg_is_retried_not_failed(serve):
    # the second GetLatestBlock call (the first one tip.agree makes) names a block that is then replaced
    results = run(serve(faults=frozenset({"tip_reorg_once"})))
    assert results["tip.agree"].status == "pass", results["tip.agree"].detail


def test_what_a_pass_does_not_cover_is_reported(serve, capsys):
    assert main(["check", serve(), "--plaintext", "--json", "--timeout", "3"]) == 0
    results = {r["id"]: r for r in json.loads(capsys.readouterr().out)["results"]}
    assert "root values" in results["subtree.roots"]["not_checked"]
    assert results["block.get"]["not_checked"] == []
    assert main(["check", serve(), "--plaintext", "--timeout", "3"]) == 0
    assert "not checked: root values" in capsys.readouterr().out
    assert run(serve(chain="regtest"))["subtree.roots"].not_checked == ()


def test_unknown_block_is_advisory_only(serve):
    results = run(serve(faults=frozenset({"no_error_unknown"})))
    assert results["block.unknown"].status == "warn"
    assert passed(list(results.values()))  # a warning does not fail the server


def test_testnet_uses_its_own_activation_height(serve):
    assert run(serve(chain="test"))["info.fields"].status == "pass"


def test_unreachable_server_fails_without_crashing():
    results = run("127.0.0.1:1")
    assert not any(r.status == "pass" for r in results.values())
    assert not passed(list(results.values()))


def test_cli_exit_codes_and_json(serve, capsys):
    assert main(["check", serve(), "--plaintext", "--json", "--timeout", "3"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["passed"] is True and len(data["results"]) == len(CHECKS)
    assert main(["check", serve(faults=frozenset({"bad_prevhash"})), "--plaintext", "--timeout", "3"]) == 1


def test_cli_checks_several_servers(serve, capsys):
    good, bad = serve(), serve(faults=frozenset({"bad_prevhash"}))
    assert main(["check", good, bad, "--plaintext", "--json", "--timeout", "3"]) == 1
    data = json.loads(capsys.readouterr().out)
    assert [d["passed"] for d in data] == [True, False]


def test_cli_sample_depths(serve, capsys):
    args = ["check", serve(faults=frozenset({"old_block_error"})), "--plaintext", "--timeout", "3"]
    assert main([*args, "--samples", "10,100"]) == 0
    assert main([*args, "--samples", "10,100000"]) == 1
    with pytest.raises(SystemExit):
        main([*args, "--samples", "0"])


def test_every_listed_fault_changes_a_result(serve):
    # accepts_invalid_tx only shows with the opt-in check; test_send_check covers it
    for fault in set(fake_lwd.FAULTS) - {"accepts_invalid_tx"}:
        results = run(serve(faults=frozenset({fault})))
        assert any(r.status != "pass" for r in results.values()), fault


def test_fake_server_arguments():
    args = fake_lwd.parse(["--fault", "bad_prevhash", "--fault", "missing_tx", "--port", "0"])
    assert args.fault == ["bad_prevhash", "missing_tx"] and args.port == 0
    with pytest.raises(SystemExit):
        fake_lwd.parse(["--fault", "nonsense"])


def test_transparent_address_encoding():
    h160 = bytes(range(20))
    p2pkh = b"\x76\xa9\x14" + h160 + b"\x88\xac"
    p2sh = b"\xa9\x14" + h160 + b"\x87"
    assert [_taddress(s, c)[:2] for s in (p2pkh, p2sh) for c in ("main", "test")] == ["t1", "tm", "t3", "t2"]
    assert _taddress(b"\x6a\x00", "main") is None


def test_every_check_is_documented():
    rules = (Path(__file__).parent.parent / "docs" / "RULES.md").read_text()
    for check in CHECKS:
        assert f"## {check.id}\n" in rules, check.id


def test_young_regtest_chain_is_not_failed(serve):
    results = run(serve(chain="regtest"))
    assert results["info.fields"].status == "pass"
    assert results["subtree.roots"].status == "skip"
    assert passed(list(results.values()))


@pytest.mark.parametrize(
    ("chain", "faults", "status"),
    [
        ("test", set(), "pass"),
        ("regtest", {"accepts_invalid_tx"}, "fail"),
        ("main", {"accepts_invalid_tx"}, "skip"),
    ],
)
def test_send_check(serve, chain, faults, status):
    addr = serve(chain=chain, faults=frozenset(faults))
    with grpc.insecure_channel(addr) as ch:
        stub = service_pb2_grpc.CompactTxStreamerStub(ch)
        (result,) = run_checks(stub, timeout=3, checks=[checks.SEND_CHECK])
    assert result.status == status, result.detail


def test_send_check_is_opt_in(serve, capsys):
    addr = serve(chain="test")
    main(["check", addr, "--plaintext", "--json"])
    assert "send.invalid" not in capsys.readouterr().out
    main(["check", addr, "--plaintext", "--json", "--send-test"])
    assert "send.invalid" in capsys.readouterr().out
