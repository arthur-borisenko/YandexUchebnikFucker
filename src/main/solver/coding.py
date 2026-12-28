from main.solver.base import BaseProblemSolver
from main.util import REQUEST_TIMEOUT, Status


class CodingProblemSolver(BaseProblemSolver):
    SUPPORTED_PROBLEM_TYPES = ["coding"]

    def readable_solution(self, problem_idx) -> tuple[Status, str]:
        return self.coding_solution(problem_idx)

    def coding_solution(self, problem_idx) -> tuple[Status, str]:
        st, problem = self.get_problem(problem_idx)
        if st != Status.OK:
            return st, ""
        languages = (problem.get("markup") or {}).get("languages") or []
        sol = None
        if languages and isinstance(languages[0], dict):
            sol = languages[0].get("author_solution")
        if sol is None:
            return (
                Status.UNKNOWN_ERROR,
                "author_solution не найден в markup.languages[0]",
            )
        return Status.OK, sol

    def _send_coding_solution(self, problem_idx, solution):
        clr_id = self._clr_id()
        if clr_id is None:
            return Status.NOT_INITIALIZED, "Нет getLatestCLessonResult.id"
        data = {
            "attempt": {
                "answered": True,
                "completed": True,
                "markers": {"user_answer": {"code": solution, "language": "python"}},
            },
            "clr_id": clr_id,
            "lpl_id": self.get_problem_id(problem_idx),
            "sk": self._sk(),
        }
        try:
            resp = self.session.post(
                "https://education.yandex.ru/classroom/api/v2/post-attempts/",
                json=data,
                timeout=REQUEST_TIMEOUT,
            )
        except Exception as e:
            return Status.UNKNOWN_ERROR, f"Ошибка запроса: {e}"
        if resp.status_code // 100 != 2:
            # Раньше здесь возвращался голый Status вместо кортежа — вызов
            # `st, msg = solver.send_solution(...)` падал с TypeError.
            try:
                errors = (resp.json() or {}).get("errors") or []
                messages = [
                    str(e.get("message", "") if isinstance(e, dict) else e)
                    for e in errors
                ]
                if any("attempt limit" in m.lower() for m in messages):
                    return (
                        Status.SOLUTION_FAILURE_ALREADY_SOLVED_OR_NO_ATTEMPTS,
                        resp.text,
                    )
            except Exception:
                pass
            return (
                Status.UNKNOWN_ERROR,
                f"HTTP {resp.status_code}: {resp.text[:1000]}",
            )
        # Такой же формат ответа, что и у web-solver-а: если сервер прислал
        # verdict с ошибками, 2xx ещё не означает «зачтено».
        try:
            result_data = (
                resp.json().get("attempt", {}).get("markers", {}).get("result", {})
            )
        except Exception:
            result_data = {}
        if isinstance(result_data, dict) and result_data:
            was_mist = any(
                isinstance(item, dict)
                and (not item.get("answer_status", False) or item.get("mistake_count", 0) > 0)
                for item in result_data.values()
            )
            if was_mist:
                return (
                    Status.SOLUTION_FAILURE_WRONG_ANSWER,
                    f"{resp.text}\nMistakes found!",
                )
        return Status.OK, "Solved successfully!"

    def send_solution(self, problem_idx, fake_timedelta=0):
        st, sol = self.coding_solution(problem_idx)
        if st != Status.OK:
            # Не сжигаем попытку пустым решением, если задачу не получили.
            return st, "Не удалось получить авторское решение; отправка отменена"
        self.post_fake_timedelta(problem_idx, fake_timedelta)
        return self._send_coding_solution(problem_idx, sol)
