import json
import time

import requests

from station.providers import base


class Resp:
    def __init__(self, status, headers=None, data=None):
        self.status_code, self.headers, self._data = status, headers or {}, data

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(str(self.status_code))

    def json(self):
        return self._data


class Session:
    def __init__(self, *responses):
        self.responses = list(responses)

    def get(self, url, headers=None, timeout=0):
        r = self.responses.pop(0)
        if isinstance(r, Exception):
            raise r
        return r


def test_fetched_time_is_kept_in_the_cache_and_survives_a_304(tmp_path, monkeypatch):
    monkeypatch.setattr(base, "STATE_DIR", str(tmp_path))
    url = "http://example.invalid/x"
    data, stale, fetched = base.fetch_json(url, session=Session(
        Resp(200, {"Last-Modified": "Mon, 19 Oct 2026 08:00:00 GMT"}, {"a": 1})))
    assert data == {"a": 1} and not stale and abs(fetched.timestamp() - time.time()) < 5
    # expire the entry, then the server says "not modified"
    path = base._cache_path(url)
    entry = json.load(open(path))
    entry["expires"], entry["fetched"] = 0, entry["fetched"] - 3600
    json.dump(entry, open(path, "w"))
    data, stale, fetched2 = base.fetch_json(url, session=Session(Resp(304)))
    assert data == {"a": 1} and not stale and fetched2 > fetched.replace(microsecond=0)
    assert json.load(open(path))["last_modified"] == "Mon, 19 Oct 2026 08:00:00 GMT"


def test_a_failed_fetch_reports_the_age_of_the_cached_data(tmp_path, monkeypatch):
    monkeypatch.setattr(base, "STATE_DIR", str(tmp_path))
    url = "http://example.invalid/y"
    base.fetch_json(url, session=Session(Resp(200, {}, {"a": 1})))
    path = base._cache_path(url)
    entry = json.load(open(path))
    entry["expires"], entry["fetched"] = 0, time.time() - 7200
    json.dump(entry, open(path, "w"))
    data, stale, fetched = base.fetch_json(url, session=Session(requests.ConnectionError("x")))
    assert stale and abs(fetched.timestamp() - (time.time() - 7200)) < 5


def test_old_cache_entries_use_the_file_time(tmp_path, monkeypatch):
    import os
    monkeypatch.setattr(base, "STATE_DIR", str(tmp_path))
    url = "http://example.invalid/z"
    base.fetch_json(url, session=Session(Resp(200, {}, {"a": 1})))
    path = base._cache_path(url)
    entry = json.load(open(path))
    entry.pop("fetched")
    entry["expires"] = 0
    json.dump(entry, open(path, "w"))
    os.utime(path, (time.time() - 5400, time.time() - 5400))
    _, stale, fetched = base.fetch_json(url, session=Session(requests.ConnectionError("x")))
    assert stale and abs(fetched.timestamp() - (time.time() - 5400)) < 5


def test_a_dead_host_fails_fast(tmp_path, monkeypatch):
    monkeypatch.setattr(base, "STATE_DIR", str(tmp_path))
    seen = {}

    class Spy(Session):
        def get(self, url, headers=None, timeout=0):
            seen["timeout"] = timeout
            return super().get(url, headers, timeout)
    base.fetch_json("http://example.invalid/z", session=Spy(Resp(200, {}, {"a": 1})))
    assert seen["timeout"] == (5, 20)
