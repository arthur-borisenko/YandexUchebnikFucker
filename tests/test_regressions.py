"""Регрессионные тесты на исправленные баги. Сеть не нужна: сессии фейковые."""

import pytest

from main.solver.coding import CodingProblemSolver
from main.solver.marker import MarkerProblemSolver
from main.solver.theory import TheoryProblemSolver
from main.solver.util.turing import AnswerRemapper, TuringResolutionError
from main.solver.web import WebProblemSolver
from main.uchebnik import YandexUchebnik
from main.util import Status, extract_sk, extract_window_data
import tui


class FakeResp:
    def __init__(self, status_code=200, text="", json_data=None, json_raises=False):
        self.status_code = status_code
        self.text = text
        self._json = json_data
        self._raises = json_raises

    def json(self):
        if self._raises:
            raise ValueError("not json")
        return self._json


class FakeSession:
    def __init__(self, resp=None):
        self.resp = resp or FakeResp(200, "ok", {})
        self.post_calls = []
        self.get_calls = []
        self.cookies = []
        self.proxies = {}

    def post(self, url, json=None, headers=None, timeout=None):
        self.post_calls.append(url)
        return self.resp

    def get(self, url, headers=None, timeout=None, allow_redirects=True):
        self.get_calls.append(url)
        return self.resp


def make_data():
    return {
        "config": {"sk": "SK-123"},
        "data": {
            "getMe": {"public_name": "Test User"},
            "getCLessonRun": {
                "id": 111,
                "problems": [
                    {
                        "id": 10,
                        "problem": {
                            "type": "coding",
                            "markup": {"languages": [{"author_solution": "print(1)"}]},
                        },
                    },
                    {
                        "id": 20,
                        "problem": {
                            "type": "theory",
                            "markup": {
                                "layout": [
                                    {"kind": "text", "content": {"text": "theory text"}}
                                ]
                            },
                        },
                    },
                    {
                        "id": 30,
                        "problem": {
                            "type": "web",
                            "markup": {
                                "answer_panes": [{"name": "index.html", "content": "<h1>"}]
                            },
                        },
                    },
                ],
            },
            "getLatestCLessonResult": {"id": 999},
        },
    }


def make_uchebnik(data=None):
    solver = YandexUchebnik.__new__(YandexUchebnik)
    solver.cid = 1
    solver.aid = 2
    solver.data = data if data is not None else make_data()
    solver.cookies = {}
    solver.username = "u"
    solver.sch = "s"
    solver.solvers = {}
    solver.session = FakeSession()
    solver.new_msgs = []
    solver.last_msg = ""
    return solver


# ---------------------------------------------------------------- util


def test_extract_window_data_and_sk():
    html = '<script>window._data={"config":{"sk":"abc"},"data":{"getMe":1}};</script>'
    data = extract_window_data(html)
    assert data["data"]["getMe"] == 1
    assert extract_sk(html) == "abc"
    # запасная регулярка должна допускать пробелы вокруг ":"
    assert extract_sk('{"sk" : "xyz"}') == "xyz"
    assert extract_window_data("") is None


# ---------------------------------------------------------------- base


def test_base_problem_idx_zero_does_not_wrap_to_last():
    solver = CodingProblemSolver(1, 2, FakeSession(), make_data())
    st, _ = solver.get_problem(0)
    assert st == Status.PROBLEM_NOT_FOUND
    st, problem = solver.get_problem(1)
    assert st == Status.OK and problem["type"] == "coding"
    with pytest.raises(IndexError):
        solver.get_problem_id(0)
    assert solver.get_problem_id(1) == 10


def test_post_fake_timedelta_uninitialized_data():
    solver = CodingProblemSolver(1, 2, FakeSession(), None)
    assert solver.post_fake_timedelta(1, 10) == Status.NOT_INITIALIZED


# ---------------------------------------------------------------- coding


def test_coding_send_error_returns_tuple_not_bare_status():
    session = FakeSession(FakeResp(500, "boom", {"errors": [{"message": "x"}]}))
    solver = CodingProblemSolver(1, 2, session, make_data())
    result = solver._send_coding_solution(1, "print(1)")
    assert isinstance(result, tuple) and len(result) == 2
    st, msg = result  # именно эта распаковка падала в handle_problem_solution
    assert st == Status.UNKNOWN_ERROR
    assert "boom" in msg


def test_coding_send_attempt_limit():
    session = FakeSession(
        FakeResp(400, "limit", {"errors": [{"message": "Attempt limit exceeded"}]})
    )
    solver = CodingProblemSolver(1, 2, session, make_data())
    st, _msg = solver.send_solution(1, 10)
    assert st == Status.SOLUTION_FAILURE_ALREADY_SOLVED_OR_NO_ATTEMPTS


def test_coding_bad_idx_does_not_burn_attempt():
    session = FakeSession()
    solver = CodingProblemSolver(1, 2, session, make_data())
    st, _msg = solver.send_solution(99, 10)
    assert st == Status.PROBLEM_NOT_FOUND
    assert session.post_calls == []


# ---------------------------------------------------------------- web


def test_web_error_non_json_and_string_errors():
    # не-JSON ошибка: раньше возвращался traceback.format_exc() == "NoneType: None"
    session = FakeSession(FakeResp(500, "oops", json_raises=True))
    solver = WebProblemSolver(1, 2, session, make_data())
    st, msg = solver.send_solution(3, 10)
    assert st == Status.UNKNOWN_ERROR
    assert "oops" in msg and "NoneType" not in msg

    # errors списком строк, а не словарей
    session2 = FakeSession(FakeResp(400, "lim", {"errors": ["attempt limit reached"]}))
    solver2 = WebProblemSolver(1, 2, session2, make_data())
    st2, _ = solver2.send_solution(3, 10)
    assert st2 == Status.SOLUTION_FAILURE_ALREADY_SOLVED_OR_NO_ATTEMPTS


def test_web_success_non_json_body():
    session = FakeSession(FakeResp(200, "ok-body", json_raises=True))
    solver = WebProblemSolver(1, 2, session, make_data())
    st, _msg = solver.send_solution(3, 10)
    assert st == Status.OK


# ---------------------------------------------------------------- theory


def test_theory_validates_type_and_posts_fake_time():
    session = FakeSession(FakeResp(200, "ok", {"id": 1}))
    solver = TheoryProblemSolver(1, 2, session, make_data())
    st, _ = solver.send_solution(1, 10)  # задача coding, а не theory
    assert st == Status.WRONG_PROBLEM_TYPE
    assert session.post_calls == []

    st, _ = solver.send_solution(2, 10)
    assert st == Status.OK
    assert any("update-spent-time" in url for url in session.post_calls)
    assert any("patch-clesson-results" in url for url in session.post_calls)


# ---------------------------------------------------------------- uchebnik


def test_get_problem_type_bounds():
    solver = make_uchebnik()
    assert solver.get_problem_type(0)[0] == Status.PROBLEM_NOT_FOUND
    assert solver.get_problem_type("abc")[0] == Status.PROBLEM_NOT_FOUND
    assert solver.get_problem_type(99)[0] == Status.PROBLEM_NOT_FOUND
    assert solver.get_problem_type(1) == (Status.OK, "coding")


def test_credentials_none_is_not_initialized_not_crash():
    solver = YandexUchebnik(None, None, None)
    assert solver.username is None
    assert solver._login() == Status.NOT_INITIALIZED


class CapturingSolver:
    captured = None

    def __init__(self, *args):
        pass

    def send_solution(self, problem_idx, fake_timedelta=0):
        CapturingSolver.captured = fake_timedelta
        return Status.OK, "ok"

    def readable_solution(self, problem_idx):
        return Status.OK, "text"


def test_negative_timedelta_means_random():
    solver = make_uchebnik()
    solver.solvers = {"coding": [CapturingSolver]}
    st, _type, _msg = solver.handle_problem_solution(1, fake_timedelta=-5)
    assert st == Status.OK
    assert solver.MIN_RAND_TD <= CapturingSolver.captured <= solver.MAX_RAND_TD


# ---------------------------------------------------------------- tui


def test_inputint_unbounded_returns_value(monkeypatch):
    monkeypatch.setattr("builtins.input", lambda prompt="": " 42 ")
    assert tui.inputint("Assignment id") == 42


def test_inputint_bounded_retries_on_garbage(monkeypatch):
    answers = iter(["abc", "99", "7"])
    monkeypatch.setattr("builtins.input", lambda prompt="": next(answers))
    assert tui.inputint("N", 1, 10) == 7


def test_print_table_ragged_rows(capsys):
    tui.print_table("| a | b |\n| 1 |\n| 1 | 2 | 3 |")
    out = capsys.readouterr().out
    assert "3" in out


def test_print_problem_coding_actually_shows_code(monkeypatch, capsys):
    class FakeYandex:
        def __init__(self):
            self.sent = False

        def handle_problem_display_solution(self, idx):
            return Status.OK, "coding", "print('hello')"

        def handle_problem_solution(self, idx, fake_timedelta=-1):
            self.sent = True
            return Status.OK, "coding", "sent"

    fake = FakeYandex()
    monkeypatch.setattr(tui, "inputyesno", lambda prompt: False)
    tui.print_problem(fake, 1, send_by_default=False)
    out = capsys.readouterr().out
    assert "print('hello')" in out
    assert "---\nFalse" not in out

    # send_by_default=True должен реально отправить, а не спрашивать
    tui.print_problem(fake, 1, send_by_default=True)
    assert fake.sent is True


def test_load_ids_fallback_bad_link_then_good(monkeypatch):
    answers = iter(
        [
            "https://education.yandex.ru/classroom/",  # нет courses/assignments
            "https://education.yandex.ru/courses/12/assignments/34/run/1/",
        ]
    )
    monkeypatch.setattr("builtins.input", lambda prompt="": next(answers))
    st, cid, aid = tui.load_ids_fallback(None)
    assert (st, cid, aid) == (Status.OK, "12", "34")


# ---------------------------------------------------------------- marker / turing


def test_marker_prepare_malformed_layout_does_not_crash():
    solver = MarkerProblemSolver(1, 2, FakeSession(), make_data())
    problem = {"markup": {"layout": [{"kind": "marker"}, {"kind": "text"}]}}
    st, prepared = solver._prepare_solution({"1": [0]}, problem)
    assert st == Status.UNKNOWN_ERROR
    assert prepared is False


def test_turing_dragimage_malformed_choices_raise_resolution_error():
    remapper = AnswerRemapper()
    with pytest.raises(TuringResolutionError):
        remapper._dragimage(
            {"1": 5},
            {"fields": [{"id": 1}], "choices": ["not-a-dict"]},
            {"fields": [{"id": 1}], "choices": [{"id": 5, "resource_id": 1}]},
        )


# ---------------------------------------------------------------- bundle


def test_bundle_is_in_sync_with_src(tmp_path):
    import build

    out = tmp_path / "bundle.py"
    build.generate_bundle(
        src_dir=str(build.__file__).rsplit("/", 1)[0] + "/src",
        entry_script=str(build.__file__).rsplit("/", 1)[0] + "/src/tui.py",
        output_file=str(out),
    )
    import pathlib

    repo_bundle = pathlib.Path(build.__file__).parent / "bundle.py"
    assert out.read_text(encoding="utf-8") == repo_bundle.read_text(encoding="utf-8")
