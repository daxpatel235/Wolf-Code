"""
The debug agent: finds bugs, fixes them, and checks every fix before the user sees it.

  1. Baseline  run the project's tests (in a sandbox copy) to see what fails now.
  2. Review    each file is reviewed and a fix proposed (AIService.analyze_code); several files
               at once when the model profile allows parallel requests.
  3. Check     changes that add static problems (syntax errors, undefined names) or make a passing
               test fail are dropped one change at a time, so the good parts of a fix survive.
  4. Repair    for each test that still fails, the model gets the failing test, its error and the
               function the test exercises, and rewrites just that function. The new version is
               kept only if it makes a failing test pass without breaking another. Up to max_rounds.

The user's files are never written here. The result is the proposed text of each file, which the
user reviews as a red/green diff and accepts (bridge.apply_fix writes it, with a backup).
"""
import os
import re
import time
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout

from . import units, verify
from .diffing import apply_hunks, clean_fix, compute_hunks, match_newlines

# "cart.py:16: in remove_item" lines in pytest's short tracebacks
TRACE_FRAME = re.compile(r"^(\S[^\n:]*?\.pyw?):(\d+): in (\S+)", re.M)


class Cancelled(Exception):
    pass


def _short_test(test_id):
    return test_id.split("::")[-1]


def _norm(path):
    return os.path.normcase(os.path.abspath(path))


RUN_BROKEN = "\0tests did not run"  # stands for "the whole suite stopped working" in a set of broken tests


def _broken(before, after):
    """Tests that passed before and don't pass now. A test that disappears counts too: an import
    error, a hang (timeout) or a crash makes pytest report nothing, not 'failed'."""
    broken = set(before["passed"]) - set(after["passed"])
    if not after["ran"]:
        broken.add(RUN_BROKEN)
    return broken


def _describe(broken, after):
    """'made test_a, test_b fail' / 'stopped the tests from running (...)', after 'it'."""
    parts = []
    names = [_short_test(t) for t in sorted(broken) if t != RUN_BROKEN]
    if RUN_BROKEN in broken:
        reason = (after.get("error") or "").strip().splitlines()
        parts.append("stopped the tests from running" + (f" ({reason[-1][:200]})" if reason else ""))
    elif names:
        parts.append("made " + ", ".join(names[:8]) + (" and more" if len(names) > 8 else "") + " fail")
    return " and ".join(parts) or "broke the tests"


class DebugAgent:
    def __init__(self, ai, client, model, detect_language, temperature=0.2, checks=None, progress=None,
                 max_rounds=3, max_repairs_per_round=8, max_test_runs=80, cancel_event=None, test_choice="run"):
        self.ai, self.client, self.model = ai, client, model
        # "run": the user allowed running this folder's code (its tests, its .venv Python, the fixes);
        # "check": they chose not to; "": not asked yet. Anything but "run" runs nothing.
        self.test_choice = test_choice
        self.detect_language = detect_language
        self.temperature, self.checks = temperature, checks
        self.progress = progress
        self.max_rounds, self.max_repairs, self.max_test_runs = max_rounds, max_repairs_per_round, max_test_runs
        self.cancel_event = cancel_event
        self.steps = []
        self.test_runs = 0
        self.test_timeout = 180  # set from the baseline run, so a fix that hangs is caught quickly
        self.sandbox = self.runner = self.baseline = self.latest = None

    # ---------------------------------------------------------------- progress

    def _step(self, title, status="running", detail="", path=None):
        step = {"id": len(self.steps), "title": title, "status": status, "detail": detail, "path": path,
                "time": round(time.time(), 1)}
        self.steps.append(step)
        self._emit(step)
        return step

    def _update(self, step, status, title=None, detail=None):
        step["status"] = status
        if title is not None:
            step["title"] = title
        if detail is not None:
            step["detail"] = detail
        self._emit(step)

    def _emit(self, step):
        if self.progress:
            self.progress(step)
        if self.cancel_event is not None and self.cancel_event.is_set():
            raise Cancelled()

    # ---------------------------------------------------------------- run

    def run(self, root, paths, read):
        """Debugs paths (files under root). read(path) -> text. Returns the result dict."""
        self.root = os.path.abspath(root) if root else ""
        self.paths = list(paths)
        self.original = {p: read(p) for p in self.paths}
        self.current = dict(self.original)
        self.issues = {p: [] for p in self.paths}
        self.summaries = {p: [] for p in self.paths}
        self.notes = {p: [] for p in self.paths}
        self.failed_review = {}
        try:
            self._start_tests()
            workers = max(1, int(getattr(self.client, "parallel", 1) or 1))
            if workers > 1 and len(self.paths) > 1:
                self._review_parallel(workers)
            else:
                for path in self.paths:
                    self._review(path)
            if self.latest and self.latest["failed"]:
                self._repair_loop()
            return self._result()
        finally:
            if self.sandbox:
                self.sandbox.close()

    def _start_tests(self):
        if self.test_choice != "run":
            # Checked before find_test_runner(), which already starts the project's own Python.
            if verify.has_python_tests(self.root):
                why = ("you chose to check this folder without running its code" if self.test_choice == "check"
                       else "running this folder's code hasn't been allowed")
                self._step(f"Tests not run: {why}.", "info",
                           "Fixes are checked for syntax errors and undefined names only. "
                           "Change this in Settings → Analysis.")
            else:
                self._step("No tests found: fixes are checked for syntax errors and undefined names only.", "info")
            return
        runner = verify.find_test_runner(self.root) if self.root else None
        if not runner:
            self._step("No tests found: fixes are checked for syntax errors and undefined names only.", "info")
            return
        if runner.get("missing"):
            self._step("Tests found, but pytest isn't installed for this project, so they can't be run.", "info",
                       f"Install it with: {runner['python']} -m pip install pytest")
            return
        step = self._step("Running the tests to see what fails now")
        self.runner = runner
        try:
            self.sandbox = verify.Sandbox(self.root)
        except (verify.ProjectTooLarge, OSError) as e:
            self.runner = None
            self._update(step, "info", "Tests not run", str(e))
            return
        result = self._run_tests()
        if not result["ran"]:
            self._update(step, "error", "Couldn't run the tests", result["error"][-400:])
            self.sandbox.close()
            self.sandbox = self.runner = None
            return
        self.baseline = self.latest = result
        self.test_timeout = min(180, max(30, int(result["seconds"] * 4) + 15))
        self._update(step, "done", f"Tests before: {result['summary'] or 'no results'}",
                     "\n".join(f"✗ {_short_test(t)}: {m}" for t, m in sorted(result["failed"].items())[:12]))

    def _run_tests(self):
        self.test_runs += 1
        return verify.run_tests(self.runner, self.sandbox.copy, timeout=self.test_timeout)

    def _testable(self, path):
        if not self.sandbox:
            return False
        try:
            return os.path.commonpath([_norm(path), _norm(self.root)]) == _norm(self.root)
        except ValueError:  # different drives
            return False

    def _try(self, path, text):
        """Writes a candidate into the sandbox and runs the tests."""
        self.sandbox.write(path, text)
        return self._run_tests()

    # ---------------------------------------------------------------- 2+3. review and check

    def _ask_review(self, path):
        name = os.path.basename(path)
        return self.ai.analyze_code(self.client, self.model, self.current[path], name, self.detect_language(name),
                                    temperature=self.temperature, checks=self.checks)

    def _check_cancel(self):
        if self.cancel_event is not None and self.cancel_event.is_set():
            raise Cancelled()

    def _review_parallel(self, workers):
        """Asks the model about several files at once (cloud models, or a local server with GPU
        memory to spare), then checks and applies the answers one file at a time, in order, so
        the test runs see each file's change on its own."""
        steps = {p: self._step(f"Reviewing {os.path.basename(p)}", path=p) for p in self.paths}
        pool = ThreadPoolExecutor(max_workers=workers)
        try:
            futures = {p: pool.submit(self._ask_review, p) for p in self.paths}
            for path in self.paths:
                while True:
                    try:
                        result = futures[path].result(timeout=0.5)
                        break
                    except FutureTimeout:
                        self._check_cancel()
                    except Exception as e:  # noqa: BLE001 - a crash in one file's review is that file's error
                        result = {"success": False, "error": str(e)}
                        break
                self._review(path, result, steps[path])
        finally:
            pool.shutdown(wait=False, cancel_futures=True)

    def _review(self, path, result=None, step=None):
        name = os.path.basename(path)
        step = step or self._step(f"Reviewing {name}", path=path)
        code = self.current[path]
        if result is None:
            result = self._ask_review(path)
        if not result["success"]:
            self.failed_review[path] = result["error"]
            self._update(step, "error", f"Couldn't review {name}", result["error"])
            return
        self.issues[path] += result["errors"]
        if result.get("summary"):
            self.summaries[path].append(result["summary"])
        self.notes[path] += result.get("warnings", [])
        lines = [e["line"] for e in result["errors"] if e.get("line")]
        fixed = clean_fix(code, match_newlines(result.get("fixedCode") or code, code), lines)
        kept, dropped, fixed_tests = self._check_and_apply(path, fixed)
        self.notes[path] += dropped
        detail = []
        if fixed_tests:
            detail.append("Now passing: " + ", ".join(_short_test(t) for t in sorted(fixed_tests)))
        detail += dropped
        found = len(result["errors"])
        self._update(step, "done",
                     f"{name}: {found} issue{'s' * (found != 1)}, {kept} change{'s' * (kept != 1)} kept"
                     + (" (tests checked)" if self._testable(path) and kept else ""), "\n".join(detail))

    def _check_and_apply(self, path, fixed):
        """Keeps the changes of a fix that don't break anything. Returns (kept, dropped, fixed_tests)."""
        name = os.path.basename(path)
        cur = self.current[path]
        hunks = compute_hunks(cur, fixed)
        if not hunks:
            return 0, [], set()
        ids = [h["id"] for h in hunks]
        dropped = []

        def where(hunk_id):
            return f"change at line {hunks[hunk_id]['oldStart']}"

        # Static problems (syntax errors, undefined names): drop the changes that cause them.
        problems = verify.static_problems(cur, apply_hunks(cur, fixed, ids), name)
        if problems:
            for hunk_id in list(ids):
                trial = [i for i in ids if i != hunk_id]
                left = verify.static_problems(cur, apply_hunks(cur, fixed, trial), name)
                if len(left) < len(problems):
                    dropped.append(f"Dropped {where(hunk_id)}: {problems[0]}")
                    ids, problems = trial, left
                    if not problems:
                        break
            if problems:
                return 0, dropped + [f"Dropped the fix: {problems[0]}"], set()
        if not ids:
            return 0, dropped, set()

        fixed_tests = set()
        if self._testable(path):
            before = self.latest
            result = self._try(path, apply_hunks(cur, fixed, ids))
            broken = _broken(before, result)
            # Find the changes that broke passing tests, one at a time.
            for hunk_id in list(ids):
                if not broken or self.test_runs >= self.max_test_runs:
                    break
                trial = [i for i in ids if i != hunk_id]
                if not trial:
                    break
                second = self._try(path, apply_hunks(cur, fixed, trial))
                still = _broken(before, second)
                if len(still) < len(broken):
                    dropped.append(f"Dropped {where(hunk_id)}: it {_describe(broken - still, result)}")
                    ids, result, broken = trial, second, still
            if broken:
                self.sandbox.write(path, cur)
                return 0, dropped + [f"Dropped the fix: it {_describe(broken, result)}"], set()
            fixed_tests = set(before["failed"]) & result["passed"]
            self.latest = result
        text = apply_hunks(cur, fixed, ids)
        self.current[path] = text
        if self.sandbox and self._testable(path):
            self.sandbox.write(path, text)
        return len(ids), dropped, fixed_tests

    # ---------------------------------------------------------------- 4. repair failing tests

    MAX_ROUNDS_PER_TARGET = 2  # a later round retries a target once, with what went wrong last time

    def _repair_loop(self):
        attempts, last = {}, {}
        for round_no in range(1, self.max_rounds + 1):
            todo = [(t, self._targets(t)) for t in sorted(self.latest["failed"])]
            todo = [(t, found) for t, found in todo if found]
            if not todo:
                break
            self._step(f"Round {round_no}: {len(todo)} failing test{'s' * (len(todo) != 1)} to fix", "info",
                       "\n".join(_short_test(t) for t, _ in todo))
            progress = False
            for test_id, targets in todo[:self.max_repairs]:
                if test_id not in self.latest["failed"] or self.test_runs >= self.max_test_runs:
                    continue
                for path, unit in targets[:2]:
                    key = (test_id, path, unit["qualname"])
                    if attempts.get(key, 0) >= self.MAX_ROUNDS_PER_TARGET:
                        continue
                    attempts[key] = attempts.get(key, 0) + 1
                    fixed, last[key] = self._repair(test_id, path, unit, last.get(key))
                    if fixed:
                        progress = True
                        break
                    if attempts[key] < self.MAX_ROUNDS_PER_TARGET:
                        progress = True  # worth another round: the retry gets this round's feedback
            if not progress:
                break

    def _test_source(self, test_id):
        rel = test_id.split("::", 1)[0]
        try:
            with open(os.path.join(self.sandbox.copy, rel), encoding="utf-8") as f:
                code = f.read()
        except OSError:
            return ""
        name = test_id.split("::")[-1].split("[", 1)[0]
        return units.function_source(code, name)

    def _path_for(self, reported):
        """A debugged file for a path as pytest printed it (relative to the sandbox copy)."""
        real = _norm(os.path.join(self.root, reported))
        if _norm(reported).startswith(_norm(self.sandbox.copy)):
            real = _norm(os.path.join(self.root, os.path.relpath(reported, self.sandbox.copy)))
        return next((p for p in self.paths if _norm(p) == real), None)

    def _targets(self, test_id):
        """The functions a failing test most likely points at: [(path, unit)], best first."""
        test_name = test_id.split("::")[-1].split("[", 1)[0].lower()
        test_file = _norm(os.path.join(self.root, test_id.split("::", 1)[0]))
        details = self.latest["details"].get(test_id, "")
        used = units.names_used(self._test_source(test_id))
        scored = {}
        for path in self.paths:
            if not path.lower().endswith((".py", ".pyw")) or _norm(path) == test_file:
                continue
            for unit in units.python_units(self.current[path]):
                score = 0
                cls = unit["qualname"].rsplit(".", 1)[0] if "." in unit["qualname"] else ""
                if unit["name"] in used and not unit["name"].startswith("__"):
                    score += 1
                    if unit["name"].lower() in test_name:
                        score += 3
                if unit["name"] == "__init__" and cls and cls in used:
                    score += 1
                    if cls.lower() in test_name:
                        score += 2
                if score:
                    scored[(path, unit["qualname"])] = [score, path, unit]
        for match in TRACE_FRAME.finditer(details):
            path = self._path_for(match.group(1))
            if not path or _norm(path) == test_file:
                continue
            unit = units.unit_at(units.python_units(self.current[path]), int(match.group(2)))
            if unit:
                entry = scored.setdefault((path, unit["qualname"]), [0, path, unit])
                entry[0] += 4  # the error happened inside this function
        ranked = sorted(scored.values(), key=lambda e: -e[0])
        return [(path, unit) for _score, path, unit in ranked]

    TRIES_PER_REPAIR = 2

    def _repair(self, test_id, path, unit, previous=None):
        """Up to TRIES_PER_REPAIR attempts. Each retry shows the model its failed attempt and what
        went wrong (measured: qwen2.5-coder:7b fixed median 0/2 without this feedback, 3/3 with it).
        previous: the last failed attempt from an earlier round. Returns (fixed, last failed attempt)."""
        name = os.path.basename(path)
        cur = self.current[path]
        # The round's target list was made before earlier repairs in this round; one of them may
        # have changed this file's line numbers. Use the function as it is in the current code.
        unit = next((u for u in units.python_units(cur) if u["qualname"] == unit["qualname"]), None)
        if unit is None:
            return False, previous
        step = self._step(f"Fixing {unit['qualname']} in {name} so {_short_test(test_id)} passes", path=path)
        before = self.latest
        failure = {"test": self._test_source(test_id),
                   "details": before["details"].get(test_id) or before["failed"][test_id]}
        outcome = previous["outcome"] if previous else ""
        for attempt in range(self.TRIES_PER_REPAIR):
            if previous:
                self._update(step, "running", detail=f"Retrying: {outcome}")
            temperature = self.temperature if not previous else max(self.temperature, 0.6)
            result = self.ai.fix_function(self.client, self.model, unit, name, self.detect_language(name),
                                          units.module_context(cur), failure, temperature, previous)
            if not result["success"]:
                self._update(step, "error", detail=result["error"])
                return False, previous
            code = result["code"] or ""
            new = units.replace_unit(cur, unit, code) if code.strip() else None
            if new is None:
                outcome = f"your answer was not one complete function named {unit['name']}"
            elif new == cur:
                outcome = f"you returned the function unchanged, so the test still fails: {before['failed'][test_id]}"
            else:
                problems = verify.static_problems(cur, new, name)
                if problems:
                    outcome = f"your version has an error: {problems[0]}"
                else:
                    after = self._try(path, new)
                    broken = _broken(before, after)
                    now_passing = set(before["failed"]) & after["passed"]
                    if not broken and now_passing:
                        return self._keep_repair(step, test_id, path, unit, new, before, after, now_passing,
                                                 result), None
                    self.sandbox.write(path, cur)
                    outcome = f"it {_describe(broken, after)}" if broken \
                        else f"the test still fails: {after['failed'].get(test_id, 'error')}"
            previous = {"code": code if code.strip() else unit["text"], "outcome": outcome}
            if self.test_runs >= self.max_test_runs:
                break
        self._update(step, "error", detail=f"Not fixed: {outcome}")
        return False, previous

    def _keep_repair(self, step, test_id, path, unit, new, before, after, now_passing, result):
        self.current[path] = new
        self.latest = after
        issues = result["errors"] or [{"line": unit["start"], "type": "Failing test", "category": "bugs",
                                       "severity": "high", "description": f"{_short_test(test_id)} failed: "
                                       f"{before['failed'][test_id]}", "fix": result["summary"]}]
        self.issues[path] += issues
        self.notes[path].append(f"{unit['qualname']} rewritten: "
                                + ", ".join(_short_test(t) for t in sorted(now_passing)) + " now pass")
        self._update(step, "done", f"Fixed {unit['qualname']} in {os.path.basename(path)}",
                     "Now passing: " + ", ".join(_short_test(t) for t in sorted(now_passing)))
        return True

    # ---------------------------------------------------------------- result

    def _result(self):
        files = {}
        for path in self.paths:
            original, final = self.original[path], self.current[path]
            if path in self.failed_review and final == original:
                files[path] = {"success": False, "error": self.failed_review[path]}
                continue
            files[path] = {
                "success": True, "code": original, "fixed": final, "hunks": compute_hunks(original, final),
                "errors": sorted(self.issues[path], key=lambda e: e.get("line") or 0),
                "summary": " ".join(self.summaries[path]) or "Review complete",
                "warnings": self.notes[path], "chunks": 1, "cached": False,
                "language": self.detect_language(os.path.basename(path)),
            }
        tests = None
        if self.baseline:
            before, after = self.baseline, self.latest
            tests = {
                "before": {"summary": before["summary"], "passed": len(before["passed"]),
                           "failed": sorted(before["failed"])},
                "after": {"summary": after["summary"], "passed": len(after["passed"]),
                          "failed": sorted(after["failed"])},
                "fixed": sorted(set(before["failed"]) & after["passed"]),
                "broken": sorted(_broken(before, after) - {RUN_BROKEN}),
                "runs": self.test_runs,
            }
        return {"files": files, "tests": tests, "steps": self.steps}
