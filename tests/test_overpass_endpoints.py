"""Self-tests for the Overpass failover and the opt-in overpass.ch endpoint, offline.

`requests.post` is replaced by a stub that records every call, so nothing here reaches a
server and the key is a made-up one. What has to hold: without a key file the public mirrors
are asked exactly as before; with one, overpass.ch is asked first, the key travels only in
the header of that one request, and every way it can fail falls through to the mirrors.

Run with `pixi run -e default python tests/test_overpass_endpoints.py` (also collected by
pytest, which is not a declared dependency).
"""

from __future__ import annotations

import logging
import os
import subprocess
import sys
import tempfile
from datetime import UTC, datetime
from pathlib import Path

import requests

SRC = str(Path(__file__).resolve().parents[1] / "src")
sys.path.insert(0, SRC)

from earthpv import overpass

PUBLIC = ["https://overpass-api.de/api/interpreter",
          "https://overpass.kumi.systems/api/interpreter",
          "https://overpass.private.coffee/api/interpreter",
          "https://maps.mail.ru/osm/tools/overpass/api/interpreter",
          "https://overpass.openstreetmap.ru/api/interpreter"]
CH = "https://api.overpass.ch/v1/interpreter"
KEY = "synthetic-key-0123456789"


def _answer(status=200, **payload):
    resp = requests.Response()
    resp.status_code = status
    now = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    body = {"osm3s": {"timestamp_osm_base": now}, "elements": [], **payload}
    resp.json = lambda: body
    return resp


class _Log(logging.Handler):
    def __init__(self):
        super().__init__()
        self.lines = []

    def emit(self, record):
        self.lines.append(record.getMessage())


def _run(answers=None, key_text=None, mode=0o600, key_path=None):
    """(result or exception, [(url, headers)], log lines) of one query. `answers` maps a URL
    to its response or exception; every other URL answers normally."""
    calls, log = [], _Log()

    def post(url, data=None, headers=None, timeout=None, **kwargs):
        assert data == {"data": "QUERY"}
        calls.append((url, dict(headers)))
        # Not `.get(url) or ...`: a requests.Response with a 4xx or 5xx status is falsy.
        got = answers[url] if answers and url in answers else _answer(elements=[{"from": url}])
        if isinstance(got, Exception):
            raise got
        got.url = url
        return got

    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "overpass_ch_key"
        if key_text is not None:
            path.write_text(key_text)
            path.chmod(mode)
        keep = requests.post, getattr(overpass, "OVERPASS_CH_KEY_FILE", None)
        requests.post = post
        overpass.OVERPASS_CH_KEY_FILE = key_path or path
        overpass.log.addHandler(log)
        try:
            result = overpass._run_query("QUERY", 180)
        except Exception as exc:  # noqa: BLE001 - the caller looks at it
            result = exc
        finally:
            requests.post, overpass.OVERPASS_CH_KEY_FILE = keep
            overpass.log.removeHandler(log)
    return result, calls, log.lines


def test_without_a_key_the_public_mirrors_are_asked_as_before():
    result, calls, lines = _run()
    assert result["elements"] == [{"from": PUBLIC[0]}]
    assert calls == [(PUBLIC[0], overpass._HEADERS)] and lines == []
    assert overpass.OVERPASS_ENDPOINTS == PUBLIC


def test_without_a_key_failover_order_is_unchanged():
    down = {url: requests.ConnectionError("down") for url in PUBLIC}
    result, calls, _ = _run(down)
    assert isinstance(result, RuntimeError)
    assert [url for url, _ in calls] == PUBLIC


def test_with_a_key_overpass_ch_answers_first():
    result, calls, _ = _run(key_text=KEY + "\n")
    assert result["elements"] == [{"from": CH}]
    assert [url for url, _ in calls] == [CH]
    assert calls[0][1]["Authorization"] == f"Bearer {KEY}"
    assert calls[0][1]["User-Agent"] == overpass._HEADERS["User-Agent"]


def test_every_failure_falls_through_to_the_mirrors_without_the_key():
    """Bad key, spent quota, busy, plan time limit reached (a `remark`), stale data, no
    connection."""
    failures = {"401": _answer(401), "403": _answer(403), "429": _answer(429),
                "503": _answer(503), "down": requests.ConnectionError("down"),
                "partial": _answer(remark="runtime error: Query timed out"),
                "stale": _answer(osm3s={"timestamp_osm_base": "2020-01-01T00:00:00Z"})}
    for name, failure in failures.items():
        result, calls, lines = _run({CH: failure}, key_text=KEY)
        assert result["elements"] == [{"from": PUBLIC[0]}], name
        assert [url for url, _ in calls] == [CH, PUBLIC[0]], name
        assert calls[1][1] == overpass._HEADERS, name
        assert lines and KEY not in " ".join(lines), name


def test_the_key_is_in_no_url_log_or_error():
    down = {url: requests.ConnectionError("down") for url in PUBLIC}
    down[CH] = requests.ConnectionError(f"failed with Bearer {KEY}")
    result, calls, lines = _run(down, key_text=KEY)
    assert isinstance(result, RuntimeError) and len(calls) == 6
    assert KEY not in " ".join([str(result), *lines, *(url for url, _ in calls)])
    assert "Authorization" not in overpass._HEADERS


def test_an_unusable_key_file_is_named_and_not_used():
    cases = {"empty": ("", 0o600), "two words": ("Bearer x", 0o600)}
    if os.name == "posix":
        cases["readable by others"] = (KEY, 0o644)
    for name, (text, mode) in cases.items():
        _, calls, lines = _run(key_text=text, mode=mode)
        assert [url for url, _ in calls] == [PUBLIC[0]], name
        assert any("overpass_ch_key" in line for line in lines), name
        assert KEY not in " ".join(lines), name


def test_a_key_file_that_cannot_be_read_does_not_stop_the_mirrors():
    """No permission on the file or its folder, no home directory, or not text at all."""
    def refuse(error):
        def method(self, *args, **kwargs):
            raise error
        return method

    broken = {"is_file": PermissionError(13, "denied"), "stat": PermissionError(13, "denied"),
              "read_text": UnicodeDecodeError("utf-8", b"\xff", 0, 1, "invalid start byte"),
              "expanduser": RuntimeError("Could not determine home directory.")}
    for name, error in broken.items():
        methods = {"is_file": lambda self: True, "expanduser": lambda self: self,
                   "stat": lambda self, **k: os.stat_result((0o100600, *[0] * 9)),
                   "read_text": lambda self: KEY, name: refuse(error)}
        path = type("Broken", (type(Path()),), methods)("/other/overpass_ch_key")
        result, calls, lines = _run(key_path=path)
        assert [url for url, _ in calls] == [PUBLIC[0]], (name, result)
        assert any("overpass_ch_key" in line for line in lines), (name, lines)


def test_a_key_put_in_the_variable_instead_of_a_file_is_not_printed():
    for key in (KEY, KEY * 20):  # a name no file has, and one too long for any file
        run = subprocess.run(
            [sys.executable, "-c", "from earthpv import overpass; print(overpass._endpoints())"],
            env={**os.environ, "EARTHPV_OVERPASS_CH_KEY_FILE": key, "PYTHONPATH": SRC},
            capture_output=True, text=True, check=True)
        assert KEY not in run.stdout + run.stderr, run.stderr
        assert "EARTHPV_OVERPASS_CH_KEY_FILE" in run.stderr, run.stderr
        assert "overpass.ch" not in run.stdout


def test_a_reply_without_elements_is_not_an_empty_answer():
    """A gateway's own error can come as HTTP 200 and valid JSON."""
    odd = _answer()
    odd.json = lambda: {"error": "quota_exceeded"}
    result, _, _ = _run({CH: odd, PUBLIC[0]: _answer(elements=None)}, key_text=KEY)
    assert result["elements"] == [{"from": PUBLIC[1]}], result


def main() -> None:
    failed = 0
    for name, test in [(n, f) for n, f in globals().items() if n.startswith("test_")]:
        try:
            test()
            print(f"ok    {name}")
        except AssertionError as exc:
            failed += 1
            print(f"FAIL  {name}: {exc or 'assertion'}")
    if failed:
        raise SystemExit(f"{failed} failed")


if __name__ == "__main__":
    main()
