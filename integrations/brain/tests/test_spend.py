import json
import socket
import subprocess
import threading
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import httpx2
import pytest
from openai import APIConnectionError, APIStatusError

from ecc_brain import cli
from ecc_brain.budget import BudgetSpentError
from ecc_brain.models import model_for
from ecc_brain.sandbox import GuardedSandbox
from ecc_brain.spend import SpendLedger
from fakes import FolderSandbox

FAKE = "Zx9" + "q7Lm2" * 5


@pytest.fixture
def paid(monkeypatch, tmp_path):
    """A pretend paid model on loopback. It answers what ``replies`` says and counts requests."""

    class Paid:
        replies: list = []
        requests: list = []
        keys: list = []

    paid = Paid()
    paid.replies, paid.requests, paid.keys = [], [], []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            paid.requests.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
            paid.keys.append(self.headers["Authorization"])
            status, tokens = paid.replies.pop(0) if paid.replies else (200, (1000, 100))
            body = {"error": {"message": "no"}}
            if status == 200:
                message = {"role": "assistant", "content": "hello"}
                body = {
                    "id": "x", "object": "chat.completion", "created": 1, "model": "m",
                    "choices": [{"index": 0, "message": message, "finish_reason": "stop"}],
                }  # fmt: skip
                if tokens:
                    total = sum(tokens)
                    body["usage"] = {
                        "prompt_tokens": tokens[0], "completion_tokens": tokens[1],
                        "total_tokens": total,
                    }  # fmt: skip
            data = json.dumps(body).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *_):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("BRAIN_GATEWAY_URL", f"http://127.0.0.1:{server.server_port}/v1")
    monkeypatch.setenv("BRAIN_GATEWAY_KEY", FAKE)
    monkeypatch.setenv("BRAIN_SPEND_LIMIT_USD", "1")
    monkeypatch.setenv("BRAIN_PRICE_IN", "2")
    monkeypatch.setenv("BRAIN_PRICE_OUT", "10")
    yield paid
    server.shutdown()
    server.server_close()


def test_a_call_is_charged_what_it_used(paid):
    assert model_for("fast").invoke("hi").text == "hello"
    assert SpendLedger.default().spent() == pytest.approx((1000 * 2 + 100 * 10) / 1e6)


def test_the_limit_holds_across_runs_and_is_never_passed(paid):
    paid.replies = [(200, (100_000, 10_000))] * 50  # 30 cents each
    calls = 0
    with pytest.raises(BudgetSpentError, match="spending limit"):
        while calls < 50:
            model_for("fast").invoke("hi")  # a new model each time, as a new run would have
            calls += 1
    assert calls == len(paid.requests) == 3
    assert SpendLedger.default().spent() <= 1


def test_nothing_is_sent_when_the_worst_case_does_not_fit(paid, monkeypatch):
    monkeypatch.setenv("BRAIN_SPEND_LIMIT_USD", "0.01")
    with pytest.raises(BudgetSpentError, match="spending limit"):
        model_for("fast").invoke("hi")
    assert paid.requests == []


def test_a_failed_call_is_charged_in_full_and_so_is_each_retry(paid):
    paid.replies = [(500, None)] * 3
    with pytest.raises(APIStatusError):
        model_for("fast").invoke("hi")
    assert len(paid.requests) == 3
    assert SpendLedger.default().spent() > 3 * 0.16


def test_a_refused_request_is_free(paid):
    paid.replies = [(400, None)]
    with pytest.raises(APIStatusError):
        model_for("fast").invoke("hi")
    assert SpendLedger.default().spent() == 0


def test_an_answer_without_a_bill_is_charged_in_full(paid):
    paid.replies = [(200, None)]
    model_for("fast").invoke("hi")
    assert SpendLedger.default().spent() > 0.16


def test_a_call_cut_off_by_a_crash_stays_charged(tmp_path):
    SpendLedger(tmp_path / "s.db").reserve(0.4, limit=1)  # never settled
    again = SpendLedger(tmp_path / "s.db")
    assert again.spent() == pytest.approx(0.4)
    with pytest.raises(BudgetSpentError):
        again.reserve(0.7, limit=1)


def test_runs_at_the_same_time_share_one_limit(tmp_path):
    allowed = []

    def one():
        try:
            allowed.append(SpendLedger(tmp_path / "s.db").reserve(0.1, limit=1))
        except BudgetSpentError:
            pass

    threads = [threading.Thread(target=one) for _ in range(30)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert len(allowed) == 10


def test_a_paid_reply_has_a_length_limit(paid):
    model_for("fast").invoke("hi")
    assert paid.requests[0]["max_completion_tokens"] == 16_384


def test_the_key_goes_to_the_model_and_nowhere_else(paid, tmp_path):
    model_for("fast").invoke("hi")
    assert paid.keys == [f"Bearer {FAKE}"]
    written = [p.read_bytes() for p in tmp_path.rglob("*") if p.is_file()]
    assert written and not any(FAKE.encode() in data for data in written)


@pytest.mark.parametrize("missing", ["BRAIN_PRICE_IN", "BRAIN_PRICE_OUT"])
def test_a_limit_without_a_price_is_refused(paid, monkeypatch, missing):
    monkeypatch.delenv(missing)
    with pytest.raises(RuntimeError, match=missing):
        model_for("fast")


@pytest.mark.parametrize("bad", ["0", "-1", "nan", "inf", "ten"])
def test_a_limit_that_is_not_a_real_amount_is_refused(paid, monkeypatch, bad):
    monkeypatch.setenv("BRAIN_SPEND_LIMIT_USD", bad)
    with pytest.raises(RuntimeError, match="BRAIN_SPEND_LIMIT_USD"):
        model_for("fast")


def test_whole_runs_stop_at_the_limit_and_leave_no_key_behind(paid, tmp_path, monkeypatch, capfd):
    """The real command and the real worker, twice, with only the sandbox replaced."""
    inside = tmp_path / "inside"
    inside.mkdir()
    paid.replies = [(500, None), (200, (100_000, 10_000)), (200, None)] * 20

    @contextmanager
    def sandbox(**_):
        yield GuardedSandbox(FolderSandbox(inside))

    monkeypatch.setattr(cli, "open_openshell", sandbox)
    monkeypatch.setattr(cli, "INSIDE", str(inside))
    commands = []
    real = subprocess.Popen.__init__

    def spy(self, args, *rest, **kwargs):
        commands.append(str(args))
        real(self, args, *rest, **kwargs)

    monkeypatch.setattr(subprocess.Popen, "__init__", spy)
    suite = Path(__file__).resolve().parents[1] / "suites" / "core"
    billed = []
    for run in ("one", "two"):  # another state folder is not another limit
        code = cli.main(["--state", str(tmp_path / run), "eval", str(suite)])
        assert code == 1
        billed.append(len(paid.requests))
    assert billed[0] == billed[1] > 1
    assert 0.7 < SpendLedger.default().spent() <= 1

    shown = capfd.readouterr()
    assert "spending limit reached" in shown.err
    files = [p.read_bytes() for p in tmp_path.rglob("*") if p.is_file()]
    assert any(b'"model"' in data for data in files)
    assert not any(FAKE.encode() in data for data in files)
    assert FAKE not in shown.out + shown.err + "".join(commands)


def test_a_connection_that_never_opened_is_free(paid, monkeypatch):
    with socket.socket() as unused:
        unused.bind(("127.0.0.1", 0))  # not listening, so it refuses
        monkeypatch.setenv("BRAIN_GATEWAY_URL", f"http://127.0.0.1:{unused.getsockname()[1]}/v1")
        with pytest.raises(APIConnectionError):
            model_for("fast").invoke("hi")
    assert SpendLedger.default().spent() == 0


def test_a_request_that_timed_out_after_it_was_sent_stays_charged(paid, monkeypatch):
    def lost(*_, **__):
        raise httpx2.ReadTimeout("no answer")

    monkeypatch.setattr(httpx2.Client, "send", lost)
    with pytest.raises(APIConnectionError):
        model_for("fast").invoke("hi")
    assert SpendLedger.default().spent() > 3 * 0.16
