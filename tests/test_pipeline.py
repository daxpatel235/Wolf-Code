"""Tests for the verification pipeline: function units, static checks, sandboxed test runs."""
import os
import textwrap

import pytest

from backend import units, verify

SAMPLE = textwrap.dedent('''\
    """Shop."""
    import sqlite3

    RATE = 3


    class Cart:
        def __init__(self, items=[]):
            self.items = items

        @property
        def size(self):
            return len(self.items)


    def median(values):
        n = len(values)
        return values[n // 2]
    ''')


def test_units_are_found_with_decorators_and_classes():
    found = {u["qualname"]: u for u in units.python_units(SAMPLE)}
    assert set(found) == {"Cart.__init__", "Cart.size", "median"}
    assert (found["Cart.size"]["start"], found["Cart.size"]["end"]) == (11, 13)  # includes @property
    assert found["Cart.__init__"]["indent"] == 4 and found["median"]["indent"] == 0
    assert units.unit_at(list(found.values()), 18)["name"] == "median"
    assert units.unit_at(list(found.values()), 3) is None


def test_replace_unit_reindents_and_touches_nothing_else():
    init = next(u for u in units.python_units(SAMPLE) if u["name"] == "__init__")
    # the model answered with the method dedented, as models often do
    new = "def __init__(self, items=None):\n    self.items = [] if items is None else items\n"
    out = units.replace_unit(SAMPLE, init, new)
    assert "    def __init__(self, items=None):\n        self.items = [] if items is None else items\n" in out
    assert out.replace("    def __init__(self, items=None):\n        self.items = [] if items is None else items\n",
                       "    def __init__(self, items=[]):\n        self.items = items\n") == SAMPLE


def test_replace_unit_keeps_windows_line_endings():
    crlf = SAMPLE.replace("\n", "\r\n")
    unit = next(u for u in units.python_units(crlf) if u["name"] == "median")
    out = units.replace_unit(crlf, unit, "def median(v):\n    v = sorted(v)\n    return v[len(v) // 2]\n")
    assert "    v = sorted(v)\r\n" in out
    assert "\n" not in out.replace("\r\n", "")  # no bare \n mixed into a CRLF file


def test_replace_unit_rejects_anything_but_the_same_function():
    unit = next(u for u in units.python_units(SAMPLE) if u["name"] == "median")
    assert units.replace_unit(SAMPLE, unit, "def average(v):\n    return 0\n") is None        # other name
    assert units.replace_unit(SAMPLE, unit, "import os\ndef median(v):\n    return 0\n") is None  # extra code
    assert units.replace_unit(SAMPLE, unit, "def median(v:\n") is None                       # broken


def test_module_context_and_names_used():
    ctx = units.module_context(SAMPLE)
    assert "import sqlite3" in ctx and "RATE = 3" in ctx and "class Cart:" in ctx and "return" not in ctx
    test_code = "import stats\n\ndef test_m():\n    assert stats.median([3, 1, 2]) == 2\n"
    assert {"stats", "median"} <= units.names_used(test_code, "test_m")
    assert units.function_source(test_code, "test_m").startswith("def test_m():")


def test_static_check_catches_what_fixes_break():
    original = "import sqlite3\n\ndef f():\n    return sqlite3.connect(':memory:')\n"
    assert verify.static_problems(original, original.replace("import sqlite3\n", ""), "a.py") == \
        ["undefined name 'sqlite3'"]
    assert verify.static_problems(original, "def f(:\n", "a.py")[0].startswith("Syntax error")
    assert verify.static_problems(original, original + "\nx = 1\n", "a.py") == []
    assert verify.static_problems("a b c", "still broken", "a.py") == []  # was already broken
    assert verify.static_problems("x", "y(", "a.js") == []              # only Python is checked


def test_parse_pytest_output():
    out = textwrap.dedent("""\
        ..F
        =================================== FAILURES ===================================
        _____________________________ test_median ______________________________
        test_s.py:4: in test_median
            assert s.median([3, 1, 2]) == 2
        E   assert 1 == 2
        =========================== short test summary info ============================
        PASSED test_s.py::test_ok
        PASSED test_s.py::test_ok2
        FAILED test_s.py::test_median - assert 1 == 2
        1 failed, 2 passed in 0.05s
        """)
    passed, failed, details = verify.parse_pytest(out)
    assert passed == {"test_s.py::test_ok", "test_s.py::test_ok2"}
    assert failed == {"test_s.py::test_median": "assert 1 == 2"}
    assert "E   assert 1 == 2" in details["test_s.py::test_median"]


def test_tests_run_in_a_sandbox_copy(tmp_path):
    (tmp_path / "s.py").write_text("def median(v):\n    return v[len(v) // 2]\n")
    (tmp_path / "test_s.py").write_text(
        "import s\n\ndef test_ok():\n    assert s.median([1, 2, 3]) == 2\n\n"
        "def test_sorts():\n    assert s.median([3, 1, 2]) == 2\n")
    runner = verify.find_test_runner(str(tmp_path))
    if not runner or runner.get("missing"):
        pytest.skip("no Python with pytest found")
    with verify.Sandbox(str(tmp_path)) as box:
        before = verify.run_tests(runner, box.copy)
        assert before["passed"] == {"test_s.py::test_ok"} and set(before["failed"]) == {"test_s.py::test_sorts"}
        box.write(str(tmp_path / "s.py"), "def median(v):\n    v = sorted(v)\n    return v[len(v) // 2]\n")
        after = verify.run_tests(runner, box.copy)
        assert after["passed"] == {"test_s.py::test_ok", "test_s.py::test_sorts"} and not after["failed"]
        sandbox_dir = box.dir
    # the user's file is unchanged and the sandbox is gone
    assert "sorted" not in (tmp_path / "s.py").read_text()
    assert not os.path.exists(sandbox_dir)


def test_sandbox_code_wins_over_an_installed_copy(tmp_path, monkeypatch):
    """A src-layout project installed with `pip install -e .` puts the ORIGINAL src on sys.path.
    The tests must still import the sandbox copy, or every fix is tested against unchanged code."""
    project = tmp_path / "proj"
    (project / "src" / "pkg").mkdir(parents=True)
    (project / "src" / "pkg" / "__init__.py").write_text("")
    (project / "src" / "pkg" / "mod.py").write_text("def value():\n    return 1\n")
    (project / "tests").mkdir()
    (project / "tests" / "test_mod.py").write_text("from pkg import mod\n\ndef test_value():\n    assert mod.value() == 2\n")
    (project / ".env").write_text("SECRET_FOR_TESTS=1\n")
    runner = verify.find_test_runner(str(project))
    if not runner or runner.get("missing"):
        pytest.skip("no Python with pytest found")
    monkeypatch.setenv("PYTHONPATH", str(project / "src"))  # stands in for the editable install
    with verify.Sandbox(str(project)) as box:
        assert os.path.isfile(os.path.join(box.copy, ".env"))  # a .env FILE is copied (only folders are skipped)
        box.write(str(project / "src" / "pkg" / "mod.py"), "def value():\n    return 2\n")
        result = verify.run_tests(runner, box.copy)
    assert result["passed"] == {"tests/test_mod.py::test_value"}, result


def _symlink(target, link, is_dir=False):
    try:
        os.symlink(target, link, target_is_directory=is_dir)
    except (OSError, NotImplementedError):
        pytest.skip("creating symlinks is not permitted here")


def test_sandbox_never_writes_through_symlinks(tmp_path):
    """A project file or folder that links elsewhere must not let a candidate fix change the real
    file: the user's files are only written when they accept a fix."""
    outside = tmp_path / "outside"
    (outside / "lib").mkdir(parents=True)
    (outside / "shared.py").write_text("x = 1\n")
    (outside / "lib" / "util.py").write_text("y = 1\n")
    project = tmp_path / "proj"
    project.mkdir()
    (project / "app.py").write_text("z = 1\n")
    _symlink(str(outside / "shared.py"), str(project / "shared.py"))
    _symlink(str(outside / "lib"), str(project / "lib"), is_dir=True)

    with verify.Sandbox(str(project)) as box:
        box.write(str(project / "shared.py"), "x = 2\n")
        box.write(str(project / "lib" / "util.py"), "y = 2\n")
        box.write(str(project / "app.py"), "z = 2\n")
        assert box.read(str(project / "shared.py")) == "x = 2\n"
        assert box.read(str(project / "lib" / "util.py")) == "y = 2\n"
        with pytest.raises(ValueError):
            box.write(str(tmp_path / "elsewhere.py"), "nope\n")
    assert (outside / "shared.py").read_text() == "x = 1\n"
    assert (outside / "lib" / "util.py").read_text() == "y = 1\n"
    assert (project / "app.py").read_text() == "z = 1\n"
    assert not (tmp_path / "elsewhere.py").exists()


def test_no_tests_no_runner(tmp_path):
    (tmp_path / "app.py").write_text("x = 1\n")
    assert verify.find_test_runner(str(tmp_path)) is None
