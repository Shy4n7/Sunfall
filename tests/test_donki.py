import httpx
import pytest

from earthfall.donki import DonkiClient, DonkiError, load_raw, save_raw


def client(*answers, key=""):
    queue = list(answers)
    asked = []

    def reply(request):
        asked.append(request)
        answer = queue.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer

    waits = []
    http = httpx.Client(transport=httpx.MockTransport(reply))
    return DonkiClient(http, api_key=key, sleep=waits.append), asked, waits


def test_retries_when_the_feed_is_busy():
    donki, asked, waits = client(
        httpx.Response(503), httpx.ConnectError("down"), httpx.Response(200, json=[{"a": 1}])
    )
    assert donki.fetch("CME", "2026-01-01", "2026-01-02") == [{"a": 1}]
    assert len(asked) == 3
    assert waits == [2.0, 4.0]


def test_gives_up_loudly_instead_of_returning_nothing():
    donki, _, _ = client(*[httpx.Response(429)] * 4)
    with pytest.raises(DonkiError, match="gave up after 4 tries"):
        donki.fetch("CME", "2026-01-01", "2026-01-02")


def test_errors_never_show_the_key():
    donki, _, _ = client(httpx.Response(403), key="very-secret")
    with pytest.raises(DonkiError) as error:
        donki.fetch("IPS", "2026-01-01", "2026-01-02")
    assert "very-secret" not in str(error.value)


@pytest.mark.parametrize("body", [{"error": "x"}, "text"])
def test_refuses_an_answer_of_the_wrong_shape(body):
    donki, _, _ = client(httpx.Response(200, json=body))
    with pytest.raises(DonkiError, match="expected a list"):
        donki.fetch("CME", "2026-01-01", "2026-01-02")


def test_empty_answer_means_no_events():
    donki, _, _ = client(httpx.Response(200, content=b""))
    assert donki.fetch("IPS", "2026-01-01", "2026-01-02") == []


def test_raw_files_are_kept_and_read_in_order(tmp_path):
    save_raw(tmp_path, "CME", "2026-01-01", "2026-01-02", [{"n": 1}])
    save_raw(tmp_path, "CME", "2026-01-01", "2026-01-02", [{"n": 2}])
    assert [r["n"] for r in load_raw([tmp_path], "CME")] == [1, 2]
