import random

import requests

from main.solver import BaseProblemSolver, get_problem_solvers
from main.util import (
    FALLBACK_SK_URLS,
    PRIMARY_SK_URLS,
    REQUEST_TIMEOUT,
    Status,
    extract_window_data,
    fetch_sk_from_pages,
    login_with_creds,
)


class YandexUchebnik:
    MIN_RAND_TD = 20
    MAX_RAND_TD = 180

    API_BASE = "https://education.yandex.ru/classroom/api"

    def __init__(self, cid, aid, credentials=None):
        self.cid = cid
        self.aid = aid
        self.data = None
        self.cookies = {}
        # credentials=None допустим по сигнатуре: раньше здесь был KeyError/
        # TypeError, хотя _login потом всё равно падал неинформативно.
        credentials = credentials or {}
        self.username = credentials.get("login")
        self.sch = credentials.get("code")
        self.solvers = get_problem_solvers()
        self.session = requests.Session()
        self.new_msgs = []
        self.last_msg = ""

    def _login(self):
        if not self.username or not self.sch:
            return self._fail(
                Status.NOT_INITIALIZED,
                "Не заданы логин/код школы (credentials=None или неполные).",
            )
        status, msg = login_with_creds(self.username, self.sch, self.session)
        if status != Status.OK:
            self.last_msg = str(msg)
            self._add_msg(f"[{status.name}] Ошибка авторизации: {msg}")
        return status

    def _add_msg(self, msg: str):
        self.new_msgs.append(msg)
        print(msg)

    def _fail(self, status: Status, msg: str) -> Status:
        self.last_msg = str(msg)
        self._add_msg(f"[{status.name}] {msg}")
        return status

    def pop_messages(self) -> list[str]:
        msgs, self.new_msgs = self.new_msgs, []
        return msgs

    def _headers(self) -> dict:
        return {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/137.0.0.0 Safari/537.36",
            "Accept-Language": "ru-RU,ru;q=0.9",
            "Content-Type": "application/json",
            "X-Requested-With": "XMLHttpRequest",
            "Origin": "https://education.yandex.ru",
            "Referer": "https://education.yandex.ru/classroom/",
        }

    def get_sk(self) -> str:
        if self.data and (self.data.get("config") or {}).get("sk"):
            return str(self.data["config"]["sk"])
        sk, _diag, _geo = fetch_sk_from_pages(
            self.session, self._headers(), FALLBACK_SK_URLS
        )
        if not sk:
            sk, _diag, _geo = fetch_sk_from_pages(
                self.session, self._headers(), PRIMARY_SK_URLS
            )
        return sk or ""

    def _fetch_api_data(self) -> tuple[dict | None, str]:
        """Собирает данные в формате window._data напрямую из API."""
        hdrs = self._headers()
        payload: dict = {
            "basePath": "https://education.yandex.ru",
            "config": {"sk": self.get_sk()},
            "data": {},
        }

        # /get-me/ отвалился (HTTP 404). В config.staticUrls текущего фронта
        # указан преемник /get-me-v2/. Сначала пробуем его, затем SSR-страницы,
        # а если ни один источник не вернул профиль — подставляем "ERROR".
        get_me = None
        api_error = ""
        try:
            resp = self.session.get(
                f"{self.API_BASE}/get-me-v2/", headers=hdrs, timeout=REQUEST_TIMEOUT
            )
            if resp.status_code // 100 == 2:
                candidate = resp.json()
                if isinstance(candidate, dict) and candidate.get("public_name"):
                    get_me = candidate
                else:
                    api_error = "в ответе нет public_name"
            else:
                api_error = f"HTTP {resp.status_code}"
        except Exception as e:
            api_error = str(e)

        if get_me is None:
            self._add_msg(
                f"[WARNING] get-me-v2 недоступен ({api_error}); пробую SSR."
            )
            ssr_urls = [
                "https://education.yandex.ru/classroom/",
                "https://education.yandex.ru/classroom/courses/",
                "https://education.yandex.ru/classroom/not-found/",
            ]
            if self.cid:
                ssr_urls.insert(
                    2,
                    f"https://education.yandex.ru/classroom/progress/{self.cid}/",
                )
            for url in ssr_urls:
                try:
                    resp = self.session.get(
                        url, headers=hdrs, timeout=REQUEST_TIMEOUT
                    )
                    if resp.status_code // 100 != 2:
                        continue
                    page_data = extract_window_data(resp.text) or {}
                    data = page_data.get("data") or {}
                    # getMePassportPriority — дублирующий профиль в SSR.
                    # Выбираем первый вариант, в котором реально есть имя.
                    candidate = next(
                        (
                            item
                            for item in (
                                data.get("getMe"),
                                data.get("getMePassportPriority"),
                            )
                            if isinstance(item, dict) and item.get("public_name")
                        ),
                        None,
                    )
                    if candidate is not None:
                        get_me = candidate
                        # Подхватываем свежий sk из той же SSR-страницы.
                        sk = (page_data.get("config") or {}).get("sk")
                        if sk:
                            payload["config"]["sk"] = sk
                        break
                except Exception as e:
                    self._add_msg(f"[WARNING] SSR {url} не удался: {e}")

        if get_me is None:
            self._add_msg(
                "[WARNING] Профиль не получен ни из API, ни из SSR — "
                "используется имя 'ERROR'."
            )
            get_me = {"public_name": "ERROR"}
        payload["data"]["getMe"] = get_me

        if not self.aid:
            return payload, ""

        try:
            resp = self.session.get(
                f"{self.API_BASE}/get-clesson-run/{self.aid}/",
                headers=hdrs,
                timeout=REQUEST_TIMEOUT,
            )
        except Exception as e:
            return None, f"get-clesson-run/{self.aid} -> ошибка запроса: {e}"
        if resp.status_code // 100 != 2:
            return (
                None,
                f"get-clesson-run/{self.aid} -> HTTP {resp.status_code}: {resp.text}",
            )
        try:
            payload["data"]["getCLessonRun"] = resp.json()
        except Exception as e:
            return None, f"get-clesson-run -> некорректный JSON: {e}"

        result: dict = {}
        try:
            resp = self.session.get(
                f"{self.API_BASE}/get-latest-clesson-result/{self.aid}/",
                headers=hdrs,
                timeout=REQUEST_TIMEOUT,
            )
        except Exception as e:
            self._add_msg(
                f"[WARNING] get-latest-clesson-result не удался: {e}"
            )
            resp = None
        if resp is not None and resp.status_code // 100 == 2:
            try:
                result = resp.json() or {}
            except Exception:
                result = {}
        if isinstance(result, dict) and result.get("statusCode") == 404:
            result = {}
        payload["data"]["getLatestCLessonResult"] = result
        return payload, ""

    def _load_data(self, lives=2) -> Status:
        """Загрузка данных исключительно через API Маршруты."""
        if lives <= 0:
            return self._fail(Status.UNKNOWN_ERROR, "Max retries exceeded!")
        status = self._load_cookies_if_necessary()
        if status != Status.OK:
            return status

        try:
            api_data, api_err = self._fetch_api_data()
        except Exception as e:
            return self._fail(
                Status.UNKNOWN_ERROR, f"Ошибка загрузки данных через API: {e}"
            )
        if api_data is None:
            return self._fail(Status.UNKNOWN_ERROR, api_err)

        self.data = api_data

        try:
            if self.aid and (
                "getCLessonRun" not in self.data["data"]
                or "getLatestCLessonResult" not in self.data["data"]
                or "id" not in (self.data["data"]["getLatestCLessonResult"] or {})
            ):
                self._add_msg(
                    "CLessonRun или CLessonResult не найдены в данных, пробуем запустить урок."
                )
                st = self.start_clesson()
                if st != Status.OK:
                    return self._fail(st, "Не удалось начать урок (start_clesson).")
                try:
                    fresh, err = self._fetch_api_data()
                except Exception as e:
                    return self._fail(
                        Status.UNKNOWN_ERROR,
                        f"После старта урока данные не получены: {e}",
                    )
                if fresh is None:
                    return self._fail(
                        Status.UNKNOWN_ERROR,
                        f"После старта урока данные не получены: {err}",
                    )
                self.data = fresh
            return Status.OK
        except Exception as e:
            return self._fail(Status.UNKNOWN_ERROR, f"Error parsing JSON: {e}")

    def get_courses(self) -> tuple[Status, list[dict], str]:
        # Без cookie запрос молча уходил на сервер без авторизации и падал
        # на resp.json()/KeyError вместо понятного статуса.
        st = self._load_cookies_if_necessary()
        if st != Status.OK:
            return st, [], self.last_msg or "Сессия не авторизована"
        try:
            resp = self.session.get(
                f"{self.API_BASE}/get-assigned-courses/", timeout=REQUEST_TIMEOUT
            )
        except Exception as e:
            msg = f"Failed to get courses: ошибка запроса: {e}"
            self._fail(Status.UNKNOWN_ERROR, msg)
            return Status.UNKNOWN_ERROR, [], msg
        if resp.status_code // 100 != 2:
            msg = f"Failed to get courses: {resp.text}"
            self._fail(Status.UNKNOWN_ERROR, msg)
            return Status.UNKNOWN_ERROR, [], msg
        try:
            data = resp.json() or {}
        except Exception as e:
            msg = f"Failed to get courses: некорректный JSON: {e}"
            self._fail(Status.UNKNOWN_ERROR, msg)
            return Status.UNKNOWN_ERROR, [], msg
        courses_debloated = []
        for course in data.get("courses") or []:
            if not isinstance(course, dict) or course.get("id") is None:
                continue
            count_of_tasks = course.get("count_of_new_clessons") or 0
            courses_debloated.append(
                {
                    "id": course["id"],
                    "name": course.get("name") or "",
                    "cnt": count_of_tasks,
                    "ht": count_of_tasks > 0,
                }
            )
        return Status.OK, courses_debloated, "OK"

    def get_lessons(self, cid) -> tuple[Status, list[dict], str]:
        st = self._load_cookies_if_necessary()
        if st != Status.OK:
            return st, [], self.last_msg or "Сессия не авторизована"
        try:
            resp = self.session.get(
                f"{self.API_BASE}/get-course-student-lessons/{cid}/?list_type=active&page_size=100",
                timeout=REQUEST_TIMEOUT,
            )
        except Exception as e:
            msg = f"Failed to get lessons: ошибка запроса: {e}"
            self._fail(Status.UNKNOWN_ERROR, msg)
            return Status.UNKNOWN_ERROR, [], msg
        if resp.status_code // 100 != 2:
            msg = f"Failed to get lessons: {resp.text}"
            self._fail(Status.UNKNOWN_ERROR, msg)
            return Status.UNKNOWN_ERROR, [], msg
        try:
            data = resp.json() or {}
        except Exception as e:
            msg = f"Failed to get lessons: некорректный JSON: {e}"
            self._fail(Status.UNKNOWN_ERROR, msg)
            return Status.UNKNOWN_ERROR, [], msg
        lessons_debloated = []
        for lesson in data.get("clessons") or []:
            if not isinstance(lesson, dict) or lesson.get("id") is None:
                continue
            lessons_debloated.append(
                {
                    "id": lesson["id"],
                    "name": (lesson.get("lesson") or {}).get("name") or "",
                    "problems": lesson.get("assigned_problems") or 0,
                }
            )
        return Status.OK, lessons_debloated, "OK"

    def start_clesson_if_necessary(self):
        if self.data is None or "getCLessonRun" not in (
            self.data.get("data") or {}
        ):
            return self.start_clesson()
        return Status.OK

    def get_name(self):
        st = self.load_data_if_necessary()
        if st != Status.OK:
            if self.last_msg:
                self._add_msg(
                    f"[{st.name}] Не удалось загрузить данные урока/профиля (getName)."
                )
            else:
                self._fail(
                    st, f"Не удалось загрузить данные урока/профиля ({st.name})."
                )
            return st, "ERROR"
        try:
            name = self.data["data"]["getMe"].get("public_name") or "ERROR"
            if name == "ERROR":
                self._add_msg(
                    "[WARNING] Имя пользователя недоступно — "
                    "используется фоллбэк 'ERROR'."
                )
            return Status.OK, name
        except Exception as e:
            self._add_msg(
                f"[WARNING] Не удалось получить имя пользователя: {e} "
                "— фоллбэк 'ERROR'."
            )
            return Status.OK, "ERROR"

    def get_problems(self) -> tuple[Status, list[dict]]:
        st = self.load_data_if_necessary()
        if st != Status.OK:
            return st, []
        try:
            problems: list[dict] = (
                self.data["data"]["getCLessonRun"].get("problems") or []
            )
        except Exception as e:
            self._add_msg(f"[UNKNOWN_ERROR] Не удалось получить список задач: {e}")
            return Status.UNKNOWN_ERROR, []
        return st, problems

    def load_data_if_necessary(self) -> Status:
        data_section = (self.data or {}).get("data") or {}
        if not self.data or "getMe" not in data_section:
            return self._load_data()
        if self.aid and (
            "getCLessonRun" not in data_section
            or "getLatestCLessonResult" not in data_section
            or "id" not in (data_section.get("getLatestCLessonResult") or {})
        ):
            return self._load_data()
        return Status.OK

    def get_problem_type(self, problem_idx) -> tuple[Status, str]:
        st = self.load_data_if_necessary()
        if st != Status.OK:
            return st, "__UNKNOWN_PROBLEM_TYPE__"
        try:
            idx = int(problem_idx)
        except (TypeError, ValueError):
            return Status.PROBLEM_NOT_FOUND, "__UNKNOWN_PROBLEM_TYPE__"
        problems = (
            ((self.data or {}).get("data") or {})
            .get("getCLessonRun", {})
            .get("problems")
            or []
        )
        # idx=0 раньше молча давал problems[-1] — последнюю задачу.
        if idx < 1 or idx > len(problems):
            return Status.PROBLEM_NOT_FOUND, "__UNKNOWN_PROBLEM_TYPE__"
        problem_type = (
            (problems[idx - 1].get("problem") or {}).get("type")
            if isinstance(problems[idx - 1], dict)
            else None
        )
        if not problem_type:
            return Status.UNKNOWN_ERROR, "__UNKNOWN_PROBLEM_TYPE__"
        return Status.OK, problem_type

    def start_clesson(self):
        url = f"{self.API_BASE}/post-clesson-results/"
        try:
            resp = self.session.post(
                url,
                json={"clessonId": self.aid, "sk": self.get_sk()},
                headers=self._headers(),
                timeout=REQUEST_TIMEOUT,
            )
        except Exception as e:
            self._add_msg(f"[UNKNOWN_ERROR] Не удалось начать урок: {e}")
            return Status.UNKNOWN_ERROR
        if resp.status_code // 100 != 2:
            self._add_msg(
                f"[UNKNOWN_ERROR] Начало урока: HTTP {resp.status_code}: {resp.text[:300]}"
            )
            return Status.UNKNOWN_ERROR
        return Status.OK

    def _load_cookies_if_necessary(self) -> Status:
        return Status.OK if self.session.cookies else self._login()

    def get_problem_solver(
        self, problem_idx
    ) -> tuple[Status, BaseProblemSolver | None, str, str]:
        # Раньше результат загрузки игнорировался: при падении загрузки
        # start_clesson_if_necessary()/get_problem_type() падали KeyError-ом.
        st_load = self.load_data_if_necessary()
        if st_load != Status.OK:
            msg = self.last_msg or "Не удалось загрузить данные урока"
            return st_load, None, "__UNKNOWN_PROBLEM_TYPE__", msg
        self.start_clesson_if_necessary()
        st, problem_type = self.get_problem_type(problem_idx)
        if st != Status.OK:
            msg = "Error during reading problem type"
            self.last_msg = msg
            return (
                st,
                None,
                "__UNKNOWN_PROBLEM_TYPE__",
                msg,
            )
        if problem_type not in self.solvers:
            msg = (
                f"None of solvers({sorted(self.solvers)}) support "
                f"{problem_type} problems."
            )
            self.last_msg = msg
            return (
                Status.SOLUTION_FAILURE_UNKNOWN_PROBLEM_TYPE,
                None,
                problem_type,
                msg,
            )
        elif len(self.solvers[problem_type]) > 1:
            print(
                f'WARNING: multiple solvers support problem type "{problem_type}". Defaulting to first detected solver.'
            )
        _solver = self.solvers[problem_type][0](
            self.cid, self.aid, self.session, self.data
        )
        return Status.OK, _solver, problem_type, "OK"

    def handle_problem_display_solution(self, problem_idx) -> tuple[Status, str, str]:
        st, _solver, p_type, msg = self.get_problem_solver(problem_idx)
        if st != Status.OK:
            return st, p_type, msg
        if _solver is None:
            return (
                Status.UNKNOWN_ERROR,
                p_type,
                f"{msg}\n_solver is None, but solver find status is OK.",
            )
        st, msg1 = _solver.readable_solution(problem_idx)
        return st, p_type, msg + "\n" + (msg1 or "")

    def handle_problem_solution(
        self, problem_idx: int, fake_timedelta=-1
    ) -> tuple[Status, str, str]:
        # Любое отрицательное значение (а не только -1) означает «рандом»:
        # раньше -5 уходило прямо на сервер как fake timedelta.
        try:
            fake_timedelta = int(fake_timedelta)
        except (TypeError, ValueError):
            fake_timedelta = -1
        if fake_timedelta < 0:
            fake_timedelta = random.randint(self.MIN_RAND_TD, self.MAX_RAND_TD)
        st, _solver, p_type, msg = self.get_problem_solver(problem_idx)
        if st != Status.OK:
            return st, p_type, msg
        if _solver is None:
            return (
                Status.UNKNOWN_ERROR,
                p_type,
                f"{msg}\n_solver is None, but solver find status is OK.",
            )
        st, msg1 = _solver.send_solution(problem_idx, fake_timedelta)
        return st, p_type, msg + "\n" + (msg1 or "")