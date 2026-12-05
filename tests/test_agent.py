"""The debug agent with a scripted fake model: good changes are kept, harmful ones dropped,
failing tests are repaired function by function, and the user's files are never written."""
import textwrap

import pytest

from backend import verify
from backend.agent import DebugAgent

STATS = textwrap.dedent('''\
    """Stats."""
    import math


    def average(values):
        """Mean; 0.0 for an empty list."""
        return sum(values) / len(values)


    def median(values):
        """Middle of the sorted values."""
        return values[len(values) // 2]


    def root(x):
        return math.sqrt(x)


    def double(x):
        return x * 2
    ''')

TESTS = textwrap.dedent('''\
    import stats


    def test_average_empty():
        assert stats.average([]) == 0.0


    def test_median_sorts():
        assert stats.median([3, 1, 2]) == 2


    def test_root():
        assert stats.root(9) == 3


    def test_double():
        assert stats.double(4) == 8
    ''')


class FakeAI:
    """Review: fixes average (good), calls an undefined sqrt (static problem), breaks double (test).
    Repair: returns a correct median for the failing median test."""

    def __init__(self):
        self.repairs = []

    def analyze_code(self, client, model, code, filename, language, temperature=0.2, checks=None):
        fixed = (code.replace("return math.sqrt(x)", "return sqrt(x)")  # undefined name
                     .replace("    return sum(values) / len(values)",
                              "    if not values:\n        return 0.0\n    return sum(values) / len(values)")
                     .replace("return x * 2", "return x * 3"))
        return {"success": True, "fixedCode": fixed, "summary": "3 issues", "warnings": [],
                "errors": [{"line": 7, "type": "ZeroDivisionError", "category": "bugs", "severity": "high",
                            "description": "empty list", "fix": "return 0.0"},
                           {"line": 21, "type": "Bug", "category": "bugs", "severity": "low",
                            "description": "wrong factor", "fix": "use 3"}]}

    def fix_function(self, client, model, unit, filename, language, module_ctx, failure=None, temperature=0.2,
                     previous=None):
        self.repairs.append((unit["qualname"], failure, previous))
        if unit["name"] != "median" or previous is None:
            # like qwen2.5-coder:7b: first answer explains the bug but returns the code unchanged
            return {"success": True, "code": unit["text"], "errors": [], "summary": ""}
        return {"success": True, "summary": "sort first", "errors": [],
                "code": 'def median(values):\n    """Middle of the sorted values."""\n'
                        "    values = sorted(values)\n    return values[len(values) // 2]\n"}


@pytest.fixture
def project(tmp_path):
    (tmp_path / "stats.py").write_text(STATS)
    (tmp_path / "test_stats.py").write_text(TESTS)
    runner = verify.find_test_runner(str(tmp_path))
    if not runner or runner.get("missing"):
        pytest.skip("no Python with pytest found")
    return tmp_path


@pytest.mark.parametrize("choice, reason", [("check", "you chose to check this folder without running its code"),
                                            ("", "running this folder's code hasn't been allowed")])
def test_agent_runs_no_project_code_unless_allowed(tmp_path, monkeypatch, choice, reason):
    """Running the tests runs the project's code (and its .venv Python): only with the user's 'run'."""
    (tmp_path / "stats.py").write_text(STATS)
    (tmp_path / "test_stats.py").write_text(TESTS)

    def never(*args, **kwargs):
        raise AssertionError("the project's code must not run")
    for name in ("find_test_runner", "run_tests", "Sandbox"):
        monkeypatch.setattr(verify, name, never)
    agent = DebugAgent(FakeAI(), client=object(), model="m", detect_language=lambda n: "Python", test_choice=choice)
    path = str(tmp_path / "stats.py")
    result = agent.run(str(tmp_path), [path], read=lambda p: open(p, encoding="utf-8").read())
    assert result["files"][path]["success"]
    assert any(s["title"] == f"Tests not run: {reason}." and "Settings → Analysis" in s["detail"] for s in agent.steps)
    assert (tmp_path / "stats.py").read_text() == STATS


def test_agent_keeps_good_changes_drops_bad_ones_and_repairs_tests(project):
    ai = FakeAI()
    steps = []
    agent = DebugAgent(ai, client=object(), model="m", detect_language=lambda n: "Python", progress=steps.append)
    path = str(project / "stats.py")
    result = agent.run(str(project), [path], read=lambda p: open(p, encoding="utf-8").read())

    final = result["files"][path]["fixed"]
    assert "if not values:\n        return 0.0" in final          # good change kept
    assert "return math.sqrt(x)" in final                        # the undefined-name change was dropped
    assert "return x * 2" in final                               # the change that broke test_double dropped
    assert "values = sorted(values)" in final                    # repaired from the failing test
    assert ai.repairs[0][0] == "median" and "assert stats.median" in ai.repairs[0][1]["test"]
    # the retry showed the model its unchanged answer and why it failed
    assert ai.repairs[1][0] == "median" and "unchanged" in ai.repairs[1][2]["outcome"]

    tests = result["tests"]
    assert set(tests["before"]["failed"]) == {"test_stats.py::test_average_empty", "test_stats.py::test_median_sorts"}
    assert tests["after"]["failed"] == [] and tests["broken"] == []
    assert set(tests["fixed"]) == {"test_stats.py::test_average_empty", "test_stats.py::test_median_sorts"}
    warnings = " ".join(result["files"][path]["warnings"])
    assert "undefined name 'sqrt'" in warnings and "test_double" in warnings
    assert any(s["title"].startswith("Fixed median") for s in steps)

    # nothing was written to the user's project
    assert (project / "stats.py").read_text() == STATS


class ImportBreakingAI(FakeAI):
    """A 'fix' that makes the module fail to import. pytest then reports a collection error and NO
    per-test results, so no passing test shows up as 'failed'. It must still be dropped."""

    def analyze_code(self, client, model, code, filename, language, temperature=0.2, checks=None):
        fixed = code.replace("import math", "import math\nimport module_that_does_not_exist_xyz")
        return {"success": True, "fixedCode": fixed, "summary": "", "warnings": [], "errors": []}


def test_agent_drops_a_fix_that_stops_the_tests_from_running(project):
    agent = DebugAgent(ImportBreakingAI(), client=object(), model="m", detect_language=lambda n: "Python",
                       max_rounds=0)
    path = str(project / "stats.py")
    result = agent.run(str(project), [path], read=lambda p: open(p, encoding="utf-8").read())
    assert "module_that_does_not_exist_xyz" not in result["files"][path]["fixed"]
    assert any("test_double" in w or "stopped the tests" in w for w in result["files"][path]["warnings"])
    assert result["tests"]["after"]["passed"] == 2  # the baseline state was kept, not an empty run


TWO = textwrap.dedent('''\
    def first(x):
        return x


    def second(x):
        return x


    def third(x):
        return x
    ''')

TWO_TESTS = textwrap.dedent('''\
    import two


    def test_first():
        assert two.first(1) == 10


    def test_second():
        assert two.second(1) == 20


    def test_third():
        assert two.third(1) == 1
    ''')


class RepairOnlyAI:
    """No review changes. Repairs: first() grows by two lines; second() is answered correctly only
    on its 3rd try, i.e. in the second round, after seeing what went wrong."""

    def __init__(self):
        self.calls = []

    def analyze_code(self, client, model, code, filename, language, temperature=0.2, checks=None):
        return {"success": True, "fixedCode": code, "summary": "", "warnings": [], "errors": []}

    def fix_function(self, client, model, unit, filename, language, module_ctx, failure=None, temperature=0.2,
                     previous=None):
        self.calls.append((unit["name"], unit["start"], previous))
        if unit["name"] == "first":
            code = "def first(x):\n    # scale\n    y = x * 10\n    return y\n"
        elif sum(1 for c in self.calls if c[0] == "second") >= 3:
            code = "def second(x):\n    return x * 20\n"
        else:
            code = unit["text"]  # unchanged
        return {"success": True, "code": code, "errors": [], "summary": ""}


def test_repairs_use_current_line_numbers_and_later_rounds_retry_with_feedback(tmp_path):
    (tmp_path / "two.py").write_text(TWO)
    (tmp_path / "test_two.py").write_text(TWO_TESTS)
    runner = verify.find_test_runner(str(tmp_path))
    if not runner or runner.get("missing"):
        pytest.skip("no Python with pytest found")
    ai = RepairOnlyAI()
    agent = DebugAgent(ai, client=object(), model="m", detect_language=lambda n: "Python")
    path = str(tmp_path / "two.py")
    result = agent.run(str(tmp_path), [path], read=lambda p: open(p, encoding="utf-8").read())

    final = result["files"][path]["fixed"]
    # second() was found at its NEW line (first() grew by 2 lines), so nothing else was overwritten
    assert [c[1] for c in ai.calls if c[0] == "second"][0] == 7
    assert "def third(x):\n    return x\n" in final and final.count("def ") == 3
    assert "return x * 20" in final and "y = x * 10" in final
    # round 2 retried second() and showed it the outcome of its round-1 attempt
    assert len([c for c in ai.calls if c[0] == "second"]) == 3
    assert "unchanged" in ai.calls[-1][2]["outcome"]
    assert result["tests"]["after"]["failed"] == []


def test_broken_counts_vanished_tests_and_runs_that_did_not_finish():
    from backend.agent import RUN_BROKEN, _broken, _describe
    before = {"passed": {"t::a", "t::b"}, "failed": {}, "ran": True}
    hang = {"passed": set(), "failed": {}, "ran": False, "error": "The tests took longer than 30s"}
    assert _broken(before, hang) == {"t::a", "t::b", RUN_BROKEN}
    assert "took longer than 30s" in _describe(_broken(before, hang), hang)
    gone = {"passed": {"t::a"}, "failed": {}, "ran": True}  # b disappeared (e.g. collection error)
    assert _broken(before, gone) == {"t::b"}
    # even with nothing passing before, a run that never finished is not "no harm"
    assert _broken({"passed": set(), "failed": {"t::a": "x"}, "ran": True}, hang) == {RUN_BROKEN}
