from types import SimpleNamespace

import pytest
import requests

from tests import menu_server_support as support


class FakeServer:
    def __init__(self, *, started=True):
        self.started = started
        self.should_exit = False
        self.force_exit = False


class FakeThread:
    def __init__(self, *, alive=True, exit_on_join=True):
        self.alive = alive
        self.exit_on_join = exit_on_join
        self.joins = []

    def is_alive(self):
        return self.alive

    def join(self, timeout=None):
        self.joins.append(timeout)
        if self.exit_on_join:
            self.alive = False


def test_readiness_retries_read_timeout_and_unready_health(monkeypatch):
    server = FakeServer()
    thread = FakeThread()
    statuses = iter([requests.ReadTimeout("synthetic timeout"), 503, 200])
    request_timeouts = []
    closed = []

    def fake_get(url, *, timeout):
        request_timeouts.append(timeout)
        result = next(statuses)
        if isinstance(result, Exception):
            raise result
        return SimpleNamespace(status_code=result, close=lambda: closed.append(result))

    monkeypatch.setattr(support.requests, "get", fake_get)
    monkeypatch.setattr(support.time, "sleep", lambda _: None)

    support.wait_for_menu_backend(server, thread, "http://127.0.0.1:9999", [])

    assert request_timeouts == [(0.5, 2.0)] * 3
    assert closed == [503, 200]


def test_readiness_diagnostic_reports_timeout_class_without_exception_text(monkeypatch):
    monkeypatch.setattr(support.requests, "get", lambda *args, **kwargs: (_ for _ in ()).throw(
        requests.ReadTimeout("sensitive diagnostic text")
    ))
    monkeypatch.setattr(support.time, "sleep", lambda _: None)

    with pytest.raises(support.MenuBackendReadinessError) as error:
        support.wait_for_menu_backend(
            FakeServer(), FakeThread(), "http://127.0.0.1:9999", [], timeout=0.001
        )

    assert "last_request_error=ReadTimeout" in str(error.value)
    assert "sensitive diagnostic text" not in str(error.value)


def test_readiness_failure_reports_early_server_exit_safely(monkeypatch):
    monkeypatch.setattr(support.requests, "get", lambda *args, **kwargs: pytest.fail("unexpected request"))

    with pytest.raises(support.MenuBackendReadinessError) as error:
        support.wait_for_menu_backend(
            FakeServer(started=False),
            FakeThread(alive=False),
            "http://127.0.0.1:9999",
            ["OSError"],
        )

    assert "thread_error=OSError" in str(error.value)
    assert "thread_alive=False" in str(error.value)


def test_shutdown_requests_graceful_exit_and_forces_only_if_needed():
    server = FakeServer()
    thread = FakeThread(exit_on_join=False)

    assert support.stop_menu_backend(server, thread, join_timeout=0.1, force_join_timeout=0.2) is False
    assert server.should_exit is True
    assert server.force_exit is True
    assert thread.joins == [0.1, 0.2]


def test_shutdown_reports_clean_thread_exit():
    server = FakeServer()
    thread = FakeThread()

    assert support.stop_menu_backend(server, thread) is True
    assert server.should_exit is True
    assert thread.joins == [5.0]
