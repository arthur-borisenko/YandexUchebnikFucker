from main.solver.base import BaseProblemSolver
from main.util import REQUEST_TIMEOUT, Status


def _error_messages(payload) -> list[str]:
    """errors может быть списком строк или словарей — нормализуем в строки."""
    if not isinstance(payload, dict):
        return []
    errors = payload.get("errors") or []
    if not isinstance(errors, list):
        return []
    messages = []
    for e in errors:
        if isinstance(e, dict):
            messages.append(str(e.get("message", "") or ""))
        else:
            messages.append(str(e))
    return messages


class WebProblemSolver(BaseProblemSolver):
    SUPPORTED_PROBLEM_TYPES = ["web"]

    def readable_solution(self, problem_idx) -> tuple[Status, str]:
        status, problem = self.get_problem(problem_idx)
        if status != Status.OK:
            return status, "failed to get problem"

        answer_panes = problem.get("markup", {}).get("answer_panes", [])
        if not answer_panes:
            return Status.SOLUTION_FAILURE_UNKNOWN_PROBLEM_TYPE, "answer_panes not found in problem data."

        readable_text = [
            f"--- {pane.get('name', 'file')} ---\n{pane.get('content', '')}"
            if isinstance(pane, dict)
            else f"--- file ---\n{pane}"
            for pane in answer_panes
        ]
        return Status.OK, "\n\n".join(readable_text)

    def send_solution(self, problem_idx, fake_timedelta=0) -> tuple[Status, str]:
        status, problem = self.get_problem(problem_idx)
        if status != Status.OK:
            return status, f"Failed to get problem: {status}"

        answer_panes = problem.get("markup", {}).get("answer_panes")
        if not answer_panes:
            return Status.SOLUTION_FAILURE_UNKNOWN_PROBLEM_TYPE, "Missing answer_panes"

        clr_id = self._clr_id()
        if clr_id is None:
            return Status.NOT_INITIALIZED, "Нет getLatestCLessonResult.id"

        payload = {
            "lpl_id": self.get_problem_id(problem_idx),
            "clr_id": clr_id,
            "attempt": {
                "answered": True,
                "completed": True,
                "markers": {
                    "user_answer": {
                        "panes": answer_panes,
                        "verdict": {"status": True, "errors": []},
                    }
                },
            },
            "sk": self._sk(),
        }

        self.post_fake_timedelta(problem_idx, fake_timedelta)

        try:
            resp = self.session.post(
                "https://education.yandex.ru/classroom/api/v2/post-attempts/",
                json=payload,
                timeout=REQUEST_TIMEOUT,
            )
        except Exception as e:
            return Status.UNKNOWN_ERROR, f"Ошибка запроса: {e}"

        if resp.status_code // 100 != 2:
            try:
                response_data = resp.json()
            except Exception:
                response_data = None
            if response_data is not None:
                messages = _error_messages(response_data)
                if any("attempt limit" in m.lower() for m in messages):
                    return (
                        Status.SOLUTION_FAILURE_ALREADY_SOLVED_OR_NO_ATTEMPTS,
                        resp.text,
                    )
                print(resp.text)
            # Раньше здесь возвращался traceback.format_exc() вне except-блока
            # (то есть "NoneType: None") вместо текста ответа сервера.
            return (
                Status.UNKNOWN_ERROR,
                f"Server responded with status code: {resp.status_code} - {resp.text[:1000]}",
            )

        try:
            resp_json = resp.json() or {}
        except Exception:
            # 2xx без JSON: попытка принята, verdict проверить нечем.
            return Status.OK, resp.text or "Solved successfully!"
        result_data = (
            resp_json.get("attempt", {}).get("markers", {}).get("result", {})
            if isinstance(resp_json, dict)
            else {}
        )
        if not isinstance(result_data, dict):
            result_data = {}

        was_mist = any(
            isinstance(item, dict)
            and (not item.get("answer_status", False) or item.get("mistake_count", 0) > 0)
            for item in result_data.values()
        )

        st = Status.OK if not was_mist else Status.SOLUTION_FAILURE_WRONG_ANSWER
        return st, resp.text
