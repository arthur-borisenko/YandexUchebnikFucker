import re
import sys

from main.uchebnik import YandexUchebnik
from main.util import Status


def inputyesno(prompt):
    yes = {"y", "yes", "д", "да"}
    no = {"n", "no", "н", "нет"}
    a = input(f"{prompt} [Y/N]: ").strip().lower()
    while a not in yes and a not in no:
        a = input(f"{prompt} [Y/N]: ").strip().lower()
    return a in yes


def _parse_int(a):
    try:
        return int(str(a).strip())
    except (TypeError, ValueError):
        return None


def inputint(prompt, mi=None, ma=None):
    if mi is None or ma is None:
        # Раньше ветка без границ не делала return и возвращала None
        # (из-за этого load_ids_fallback всегда получал aid=None).
        a = _parse_int(input(f"{prompt} (number): "))
        while a is None:
            a = _parse_int(input(f"{prompt} (number): "))
        return a
    if mi > ma:
        raise ValueError("maximal value must be larger than minimal value")
    a = _parse_int(input(f"{prompt} ({mi}-{ma}): "))
    while a is None or not (mi <= a <= ma):
        a = _parse_int(input(f"{prompt} ({mi}-{ma}): "))
    return int(a)


def print_table(s):
    if "|" not in s:
        print(s)
        return
    rows = []
    for line in s.strip().split("\n"):
        if "|" in line:
            parts = [p.strip(" `") for p in line.split("|") if p.strip()]
            if parts:
                rows.append(parts)
    if not rows:
        print(s)
        return

    # Строки разной длины: раньше widths строился по первой строке, и
    # короткая/длинная строка падала с IndexError.
    ncols = max(len(row) for row in rows)
    widths = [
        max(len(row[i]) if i < len(row) else 0 for row in rows) for i in range(ncols)
    ]
    sep = "┼".join("─" * (w + 2) for w in widths)
    print("┌" + "┬".join("─" * (w + 2) for w in widths) + "┐")
    for i, row in enumerate(rows):
        padded = row + [""] * (ncols - len(row))
        print(
            "│ " + " │ ".join(val.ljust(widths[j]) for j, val in enumerate(padded)) + " │"
        )
        if i < len(rows) - 1:
            print("├" + sep + "┤")
    print("└" + "┴".join("─" * (w + 2) for w in widths) + "┘")


def print_marker_solution(
    s: YandexUchebnik, problem_idx: int, text: str, send_by_default=False
):
    if not text:
        print(f"No solution text for problem {problem_idx}")
        return
    SEP = "\t\n\r"
    tx = text.split(SEP)
    print(tx[0])
    an = tx[1:]
    for aa in an:
        print_table(aa)
    if send_by_default or inputyesno(f"Send solution for {problem_idx}"):
        fake_timedelta = (
            -1 if send_by_default else inputint("Fake timedelta", 0, 100000)
        )
        a = s.handle_problem_solution(problem_idx, fake_timedelta)
        st, p_type, msg = a
        print(
            f"Solution status: {st}, Response: {msg}",
            file=sys.stdout if st == Status.OK else sys.stderr,
        )
        if st == Status.SOLUTION_FAILURE_ALREADY_SOLVED_OR_NO_ATTEMPTS:
            print(
                "Failed to send solution. Problem may be already solved or all attempts exhausted.",
                file=sys.stderr,
            )


def print_coding_solution(
    s: YandexUchebnik, problem_idx: int, disp, send_by_default=False
):
    print(f"\n--- AUTHOR SOLUTION ---\n{disp}\n--- END ---")
    if send_by_default or inputyesno(f"Send solution for {problem_idx}"):
        fake_timedelta = (
            -1 if send_by_default else inputint("Fake timedelta", 0, 100000)
        )
        st, p_type, msg = s.handle_problem_solution(problem_idx, fake_timedelta)
        print(
            f"Solution status: {st}, Response: {msg}",
            file=sys.stdout if st == Status.OK else sys.stderr,
        )
        if st == Status.SOLUTION_FAILURE_ALREADY_SOLVED_OR_NO_ATTEMPTS:
            print(
                "Failed to send solution. Problem may be already solved or all attempts exhausted.",
                file=sys.stderr,
            )


def print_problem(s: YandexUchebnik, problem_idx: int, send_by_default=False):
    st, p_type, disp = s.handle_problem_display_solution(problem_idx)
    print(f"\n{'=' * 20} Problem {problem_idx} ({p_type}) {'=' * 20}")
    if st != Status.OK:
        print(f"Error: {st.name}")
    elif p_type == "theory":
        print(disp)
        print("Marking as complete....")
        s.handle_problem_solution(problem_idx)
    elif p_type == "practice":
        print_marker_solution(s, problem_idx, disp, send_by_default)
    elif p_type == "coding":
        # Раньше сюда передавался только send_by_default: он попадал в
        # параметр disp (печаталось True/False вместо кода), а флаг
        # отправки всегда оставался False.
        print_coding_solution(s, problem_idx, disp, send_by_default)
    else:
        print(disp)
        if send_by_default or inputyesno(f"Send solution for {problem_idx}"):
            fake_timedelta = (
                -1 if send_by_default else inputint("Fake timedelta", 0, 100000)
            )
            st, pt, msg = s.handle_problem_solution(problem_idx, fake_timedelta)
            print(st, msg, file=sys.stdout if st == Status.OK else sys.stderr)


def load_ids_fallback(cid):
    # Ссылка без courses/<id>/assignments/<id> раньше роняла .group(1) на None.
    while True:
        what = "course" if cid is None else "assignment"
        a = input(f"Enter {what} ID or task link: ").strip()
        if "education.yandex.ru" in a:
            c_m = re.search(r"courses/(\d+)", a)
            a_m = re.search(r"assignments/(\d+)", a)
            if c_m and a_m:
                return Status.OK, c_m.group(1), a_m.group(1)
            print("Link must contain courses/<id> and assignments/<id>")
            continue
        if a.isdigit():
            break
        print("Must be yandex uchebnik link or integer")
    if cid is None:
        cid = a
        aid = inputint("Assignment id:")
    else:
        aid = a
    return Status.OK, cid, aid


def ask_course_and_assignment(solver: YandexUchebnik):
    st, courses, msg = solver.get_courses()
    print(msg)
    if st != Status.OK:
        return st, None, None
    if not courses:
        print("No courses available.")
        return Status.UNKNOWN_ERROR, None, None
    print("Select course:")
    for i, c in enumerate(courses):
        print(f"{i + 1}:", "; ".join(map(lambda x: "=".join(map(str, x)), c.items())))
    n = inputint("Enter course number", 1, len(courses))
    cid = courses[n - 1]["id"]
    st, assignments, msg = solver.get_lessons(cid)
    print(msg)
    if st != Status.OK:
        return st, cid, None
    if not assignments:
        print("No assignments available.")
        return Status.UNKNOWN_ERROR, cid, None
    print("Select assignment:")
    for i, a in enumerate(assignments):
        print(f"{i + 1}:", "; ".join(map(lambda x: "=".join(map(str, x)), a.items())))
    n = inputint("Enter assignment number", 1, len(assignments))
    return st, cid, assignments[n - 1]["id"]


def main():
    creds = {"login": input("Login: "), "code": input("School Code: ")}
    solver = YandexUchebnik(None, None, creds)
    st, name = solver.get_name()
    if st != Status.OK:
        print("Auth failed.")
        return
    print(f"User: {name}")
    st, cid, aid = ask_course_and_assignment(solver)
    if st != Status.OK:
        print(f"Error: {st.name}")
        print("Falling back to manual selection.")
        st, cid, aid = load_ids_fallback(cid)
    solver.cid = cid
    solver.aid = aid
    cmd = input("Problem number or '*' for all: ").strip()
    if cmd == "*":
        st, problems = solver.get_problems()
        if st != Status.OK:
            print(f"Failed to load problems: {st.name}", file=sys.stderr)
            return
        send_by_default = input(
            "Send problems by default? (y/n): "
        ).lower().strip() in {"y", "yes", "д", "да"}
        for i in range(1, len(problems) + 1):
            print_problem(solver, i, send_by_default)
    else:
        idx = _parse_int(cmd)
        if idx is None:
            print(f"Invalid problem number: {cmd!r}", file=sys.stderr)
            return
        print_problem(solver, idx)
    print("Done.")


if __name__ == "__main__":
    try:
        main()
    except (EOFError, KeyboardInterrupt):
        print("\nInput finished.")
