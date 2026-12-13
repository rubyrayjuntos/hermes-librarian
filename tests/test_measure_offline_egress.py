"""Offline / egress measurement helper (Sprint 4c follow-up)."""
import importlib.util
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "docs/evals/longmemeval/500_run/scripts/measure_offline_egress.py"

NET_DEV = """Inter-|   Receive                                                |  Transmit
 face |bytes    packets errs drop fifo frame compressed multicast|bytes    packets errs drop fifo colls carrier compressed
    lo: 1000 10 0 0 0 0 0 0 1000 10 0 0 0 0 0 0
  eth0: 500 5 0 0 0 0 0 0 700 7 0 0 0 0 0 0
docker0: 20 1 0 0 0 0 0 0 30 1 0 0 0 0 0 0
"""


def _load():
    spec = importlib.util.spec_from_file_location("measure_offline_egress", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_parse_net_dev_reads_rx_and_tx_per_interface():
    m = _load()
    d = m.parse_net_dev(NET_DEV)
    assert d["lo"] == (1000, 1000)
    assert d["eth0"] == (500, 700)
    assert d["docker0"] == (20, 30)


def test_non_loopback_delta_ignores_loopback_and_sums_the_rest():
    m = _load()
    before = m.parse_net_dev(NET_DEV)
    after = {"lo": (9000, 9000), "eth0": (500, 700), "docker0": (25, 30), "wlan0": (40, 60)}
    delta = m.non_loopback_delta(before, after)
    assert delta["rx_bytes"] == 5 + 40
    assert delta["tx_bytes"] == 0 + 60
    assert delta["interfaces"] == ["docker0", "eth0", "wlan0"]


def test_socket_dsn_points_at_the_unix_socket_directory_and_keeps_the_database():
    m = _load()
    out = m.socket_dsn("postgres://u:p@127.0.0.1:5453/hermes_memory_eval_x", "/tmp/sockdir")
    assert out == "postgres://u:p@/hermes_memory_eval_x?host=/tmp/sockdir"
