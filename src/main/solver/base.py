from abc import ABC, abstractmethod

import requests

from main.util import REQUEST_TIMEOUT, Status


class BaseProblemSolver(ABC):
    SUPPORTED_PROBLEM_TYPES = []

    def __init__(
        self,
        cid: int | None,
        aid: int | None,
        session: requests.Session,
        data: dict | None,
    ):
        self.cid, self.aid, self.session, self.data = cid, aid, session, data

    @property
    def problems(self) -> list[dict]:
        if self.data is None:
            return []
        run = ((self.data.get("data") or {}).get("getCLessonRun") or {})
        problems = run.get("problems")
        return problems if isinstance(problems, list) else []

    def _clr_id(self):
        """ID результата урока или None, если данные ещё не загружены."""
        result = (self.data or {}).get("data", {}).get("getLatestCLessonResult") or {}
        return result.get("id") if isinstance(result, dict) else None

    def _sk(self) -> str:
        config = (self.data or {}).get("config") or {}
        return str(config.get("sk") or "") if isinstance(config, dict) else ""

    def get_problem_id(self, problem_idx):
        try:
            idx = int(problem_idx)
        except (TypeError, ValueError):
            raise IndexError(f"Некорректный номер задачи: {problem_idx!r}") from None
        # Раньше idx=0 давал problems[-1] (последнюю задачу) вместо ошибки.
        if idx < 1 or idx > len(self.problems):
            raise IndexError(f"Номер задачи вне диапазона: {problem_idx!r}")
        problem = self.problems[idx - 1]
        if not isinstance(problem, dict) or problem.get("id") is None:
            raise IndexError(f"У задачи {problem_idx!r} нет id")
        return problem["id"]

    def post_fake_timedelta(self, problem_idx, fake_timedelta) -> Status:
        if self.data is None:
            return Status.NOT_INITIALIZED
        clr_id = self._clr_id()
        if clr_id is None:
            return Status.NOT_INITIALIZED
        try:
            link_id = self.get_problem_id(problem_idx)
        except IndexError:
            return Status.PROBLEM_NOT_FOUND
        spent_time_json = {
            "link_id": link_id,
            "time_delta": fake_timedelta,
            "sk": self._sk(),
        }
        try:
            resp = self.session.post(
                f"https://education.yandex.ru/classroom/api/post-clesson-results-update-spent-time/{clr_id}/",
                json=spent_time_json,
                timeout=REQUEST_TIMEOUT,
            )
        except Exception:
            return Status.UNKNOWN_ERROR
        return Status.OK if resp.status_code // 100 == 2 else Status.UNKNOWN_ERROR

    def get_problem(self, problem_idx):
        if self.data is None:
            return Status.NOT_INITIALIZED, "Not initialized"
        try:
            idx = int(problem_idx) - 1
        except (TypeError, ValueError):
            return Status.PROBLEM_NOT_FOUND, None
        # idx=-1 (problem_idx=0) раньше оборачивался в последнюю задачу.
        if idx < 0 or idx >= len(self.problems):
            return Status.PROBLEM_NOT_FOUND, None
        entry = self.problems[idx]
        problem = entry.get("problem") if isinstance(entry, dict) else None
        if not isinstance(problem, dict):
            return Status.UNKNOWN_ERROR, None
        if problem.get("type") not in self.SUPPORTED_PROBLEM_TYPES:
            return Status.WRONG_PROBLEM_TYPE, None
        return Status.OK, problem

    @abstractmethod
    def send_solution(self, problem_idx, fake_timedelta=0) -> tuple[Status, str]:
        pass

    @abstractmethod
    def readable_solution(self, problem_idx) -> tuple[Status, str]:
        pass
