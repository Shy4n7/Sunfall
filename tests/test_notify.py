import json

import httpx
import pytest

from earthfall.monitor import Alarm
from earthfall.notify import GitHubError, Issues


class FakeGitHub:
    def __init__(self, *open_):
        self.open = list(open_)
        self.calls = []

    def __call__(self, request):
        if request.method == "GET":
            return httpx.Response(200, json=self.open)
        self.calls.append((request.method, request.url.path, json.loads(request.content)))
        return httpx.Response(200, json={})


def sync(fake, *alarms):
    http = httpx.Client(transport=httpx.MockTransport(fake))
    Issues("me/project", "very-secret", http).sync(list(alarms))
    return fake.calls


def test_a_new_problem_opens_one_issue_for_the_owner():
    calls = sync(FakeGitHub(), Alarm("feed down", "for 30 hours"))
    assert len(calls) == 1
    method, path, body = calls[0]
    assert (method, path) == ("POST", "/repos/me/project/issues")
    assert body["assignees"] == ["me"]


def test_a_lasting_problem_stays_silent():
    issue = {"number": 4, "title": "feed down", "body": "for 30 hours"}
    assert sync(FakeGitHub(issue), Alarm("feed down", "for 30 hours")) == []
    calls = sync(FakeGitHub(issue), Alarm("feed down", "for 36 hours"))
    assert [c[0] for c in calls] == ["PATCH"]


def test_a_problem_that_is_over_is_closed():
    calls = sync(FakeGitHub({"number": 4, "title": "feed down", "body": "x"}))
    assert calls[-1] == ("PATCH", "/repos/me/project/issues/4", {"state": "closed"})


def test_errors_never_show_the_token():
    http = httpx.Client(transport=httpx.MockTransport(lambda _: httpx.Response(401)))
    with pytest.raises(GitHubError) as error:
        Issues("me/project", "very-secret", http).sync([])
    assert "very-secret" not in str(error.value)
