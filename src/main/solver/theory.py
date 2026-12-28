import re

from main.solver.base import BaseProblemSolver
from main.util import REQUEST_TIMEOUT, Status


class TheoryProblemSolver(BaseProblemSolver):
    SUPPORTED_PROBLEM_TYPES = ["theory"]

    def readable_solution(self, problem_idx):
        res = []
        st, problem = self.get_problem(problem_idx)
        if st != Status.OK:
            return st, "error"
        layout = (problem.get("markup") or {}).get("layout")
        if not isinstance(layout, list):
            return Status.UNKNOWN_ERROR, "markup.layout не найден"
        for el in layout:
            if isinstance(el, dict) and el.get("kind") == "text":
                res.append((el.get("content") or {}).get("text") or "")
        return Status.OK, re.sub(
            r"\\?\{sizedText:.*?}|\\?\{\\\\sizedText}", "", "\n".join(str(r) for r in res)
        )

    def send_solution(self, problem_idx, fake_timedelta=10) -> tuple[Status, str]:
        st, _problem = self.get_problem(problem_idx)
        if st != Status.OK:
            return st, f"Не удалось получить задачу: {st}"
        clr_id = self._clr_id()
        if clr_id is None:
            return Status.NOT_INITIALIZED, "Нет getLatestCLessonResult.id"
        # Fake time для theory раньше игнорировался полностью (параметр
        # принимался, но никуда не отправлялся), хотя Readme заявляет его.
        self.post_fake_timedelta(problem_idx, fake_timedelta)
        data = {
            "clessonId": self.cid,
            "problemLinkId": self.get_problem_id(problem_idx),
            "resultId": clr_id,
            "answered": True,
            "completed": True,
            "answer": "{}",
            "sk": self._sk(),
        }
        try:
            resp = self.session.post(
                "https://education.yandex.ru/classroom/api/patch-clesson-results/",
                json=data,
                timeout=REQUEST_TIMEOUT,
            )
        except Exception as e:
            return Status.UNKNOWN_ERROR, f"Ошибка запроса: {e}"
        if resp.status_code // 100 != 2:
            print(f"status code: {resp.status_code}, data: {resp.text}")
            try:
                errors = (resp.json() or {}).get("errors") or []
                messages = [
                    str(e.get("message", "") if isinstance(e, dict) else e)
                    for e in errors
                ]
                if any("attempt limit" in m.lower() for m in messages):
                    return (
                        Status.SOLUTION_FAILURE_ALREADY_SOLVED_OR_NO_ATTEMPTS,
                        "Превышен лимит попыток",
                    )
            except Exception:
                pass
            return (
                Status.UNKNOWN_ERROR,
                f"Server responded with non-200 status code: {resp.status_code} - response: {resp.text[:1000]}",
            )
        return Status.OK, "OK"
