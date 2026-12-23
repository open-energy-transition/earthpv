"""Self-tests for the OSMCha half of `scripts/calibration_area_activity.py`, offline.

A synthetic OSMCha stands in for the service: it pages like the real one (at most 500 per
page, newest first, `count` for the whole search, `next` until the last page) and never sees a
real key.
The right answers are known in advance, in particular for an area with more small changesets
than fit on one page.

Run with `pixi run -e default python tests/test_calibration_activity.py` (also collected by
pytest, which is not a declared dependency).
"""

from __future__ import annotations

import argparse
import datetime as dt
import importlib.util
import random
import urllib.error
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location(
    "calibration_area_activity", ROOT / "scripts" / "calibration_area_activity.py")
act = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(act)

AREA = {"id": "x_calib_1km", "kind": "candidate", "since": None, "since_basis": "",
        "bbox": (70.0, 30.0, 70.01, 30.01),
        "rings": [[[70.0, 30.0], [70.01, 30.0], [70.01, 30.01], [70.0, 30.01], [70.0, 30.0]]]}
ARGS = argparse.Namespace(osmcha_since="2025-01-01", overpass_url="unused", pause=0,
                          check_all_removals=False)
CALIBRATION_ID = 900_001


class FakeOsmcha:
    """Serves `changesets` ([(id, date)]) in the order given, one page at a time."""

    def __init__(self, changesets, fail_on_page=None):
        self.changesets, self.fail_on_page = changesets, fail_on_page
        self.pages, self.sleeps = [], []

    def get(self, params, token):
        page, size = params["page"], min(params["page_size"], 500)
        self.pages.append(page)
        if page == self.fail_on_page:
            raise act.ServiceFailure("OSMCha: HTTP 503 after 5 attempts")
        window = self.changesets[(page - 1) * size:page * size]
        assert window or page == 1, "asked for a page past the end"  # the service gives a 404
        more = page * size < len(self.changesets)
        return {"count": len(self.changesets), "next": "https://osmcha.org/next" if more else None,
                "features": [{"id": cid, "properties": {"date": date}} for cid, date in window]}


def _row(fake, token="synthetic", campaign=None, elements=()):
    """One area through check_country with both services replaced."""
    keep = act.osmcha_get, act.overpass, act.time.sleep
    act.osmcha_get = fake.get
    act.overpass = lambda *a, **k: ("2026-12-01T00:00:00Z", list(elements))
    act.time.sleep = fake.sleeps.append
    try:
        return act.check_country("testland", [AREA], ARGS, token, campaign)[0]
    finally:
        act.osmcha_get, act.overpass, act.time.sleep = keep


def _plain(n):
    """n changesets, newest first as OSMCha lists them."""
    newest = dt.datetime(2026, 12, 20)
    return [(i + 1, f"{newest - dt.timedelta(hours=i):%Y-%m-%dT%H:%M:%SZ}") for i in range(n)]


CAMPAIGN = {CALIBRATION_ID: "calibration", 5: "earthpv"}


def test_calibration_upload_on_the_second_page_is_found():
    """An upload that 500 newer changesets have pushed off the first page."""
    fake = FakeOsmcha(_plain(500) + [(CALIBRATION_ID, "2026-07-20T08:00:00Z")])
    row = _row(fake, campaign=CAMPAIGN)
    assert row["local_changesets"] == 501
    assert row["local_calibration_changesets"] == 1
    assert row["newest_local_changeset_date"] == "2026-12-20"
    assert row["activity"] == "calibration upload nearby", row["activity"]
    assert fake.pages == [1, 2]


def test_the_order_of_the_pages_does_not_matter():
    everything = _plain(1200) + [(CALIBRATION_ID, "2026-07-20T08:00:00Z")]
    for seed in range(5):
        random.Random(seed).shuffle(everything)
        fake = FakeOsmcha(everything)
        row = _row(fake, campaign=CAMPAIGN)
        assert (row["local_changesets"], row["local_calibration_changesets"],
                row["newest_local_changeset_date"]) == (1201, 1, "2026-12-20")
        assert fake.pages == [1, 2, 3]


def test_a_changeset_that_slid_onto_the_next_page_counts_once():
    """An upload made between two requests pushes the last changeset of a page onto the next."""
    slid = [(CALIBRATION_ID, "2026-07-20T08:00:00Z")]
    row = _row(FakeOsmcha(_plain(499) + slid + slid), campaign=CAMPAIGN)
    assert row["local_calibration_changesets"] == 1


def test_one_page_is_one_request():
    for n in (1, 499, 500):
        fake = FakeOsmcha(_plain(n))
        row = _row(fake, campaign=CAMPAIGN)
        assert fake.pages == [1], (n, fake.pages)
        assert row["local_changesets"] == n and row["local_calibration_changesets"] == 0
        assert row["activity"] == "local edits, no solar elements"


def test_an_area_nobody_edited():
    row = _row(FakeOsmcha([]), campaign=CAMPAIGN)
    assert row["local_changesets"] == 0 and row["newest_local_changeset_date"] == ""
    assert row["activity"] == "no activity seen"


def test_without_a_key_nothing_is_asked_and_cells_stay_blank():
    fake = FakeOsmcha(_plain(501))
    row = _row(fake, token=None)
    assert fake.pages == []
    assert row["local_changesets"] == row["local_calibration_changesets"] == ""
    assert row["activity"] == "no solar elements seen"


def test_every_request_is_followed_by_the_pause():
    fake = FakeOsmcha(_plain(501))
    _row(fake, campaign=CAMPAIGN)
    assert fake.sleeps.count(act.OSMCHA_PAUSE_S) >= len(fake.pages)


def test_a_failure_on_a_later_page_is_not_swallowed():
    try:
        _row(FakeOsmcha(_plain(501), fail_on_page=2), campaign=CAMPAIGN)
    except act.ServiceFailure:
        return
    raise AssertionError("a half-read area was reported as complete")


def test_the_retry_contract_is_unchanged():
    """429 waits and retries; 404 stops at once."""
    keep, waits = act.time.sleep, []
    act.time.sleep = waits.append
    try:
        answers = iter([urllib.error.HTTPError("u", 429, "", {}, None), "ok"])

        def attempt():
            answer = next(answers)
            if isinstance(answer, Exception):
                raise answer
            return answer

        assert act.with_retries("OSMCha", attempt) == "ok" and waits == [15]

        def missing():
            raise urllib.error.HTTPError("u", 404, "", {}, None)

        try:
            act.with_retries("OSMCha", missing)
        except act.ServiceFailure:
            assert waits == [15]
        else:
            raise AssertionError("404 was retried")
    finally:
        act.time.sleep = keep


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
