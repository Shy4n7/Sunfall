"""Alarms become GitHub issues: one per problem, closed again when the problem is gone."""

from __future__ import annotations

import logging
from typing import Any

import httpx

from earthfall.monitor import Alarm

log = logging.getLogger("earthfall")
LABEL = "alarm"
API = "https://api.github.com"


class GitHubError(RuntimeError):
    pass


class Issues:
    def __init__(self, repository: str, token: str, http: httpx.Client | None = None) -> None:
        self._base = f"{API}/repos/{repository}/issues"
        self._owner = repository.split("/")[0]
        self._http = http or httpx.Client(timeout=30.0)
        self._headers = {
            "Authorization": f"Bearer {token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
        }

    def _ask(self, method: str, path: str = "", **more: Any) -> Any:
        answer = self._http.request(method, self._base + path, headers=self._headers, **more)
        if answer.is_error:
            raise GitHubError(f"{method} issues{path}: status {answer.status_code}")
        return answer.json()

    def sync(self, alarms: list[Alarm]) -> None:
        """Open what is new, update what changed, close what is over."""
        found = self._ask("GET", params={"labels": LABEL, "state": "open", "per_page": 100})
        open_ = {issue["title"]: issue for issue in found}
        for alarm in alarms:
            issue = open_.pop(alarm.name, None)
            if issue is None:
                # Being assigned is what makes GitHub send the owner an email.
                new = {"title": alarm.name, "body": alarm.text}
                self._ask("POST", json=new | {"labels": [LABEL], "assignees": [self._owner]})
                log.info("opened: %s", alarm.name)
            elif issue["body"] != alarm.text:
                self._ask("PATCH", f"/{issue['number']}", json={"body": alarm.text})
        for title, issue in open_.items():
            over = {"body": "This is over. The latest run no longer sees it."}
            self._ask("POST", f"/{issue['number']}/comments", json=over)
            self._ask("PATCH", f"/{issue['number']}", json={"state": "closed"})
            log.info("closed: %s", title)
