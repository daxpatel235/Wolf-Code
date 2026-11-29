"""
Static checks that the UI (frontend/src) and the Python bridge agree with each other.
These catch the mistakes that otherwise only show up as a broken or blank window.
"""
import ast
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "frontend" / "src"
BRIDGE_TS = (SRC / "lib" / "bridge.ts").read_text(encoding="utf-8")
MOCK_TS = (SRC / "lib" / "mock.ts").read_text(encoding="utf-8")


def bridge_methods():
    tree = ast.parse((ROOT / "backend" / "bridge.py").read_text(encoding="utf-8"))
    cls = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "ApiBridge")
    return {n.name for n in cls.body if isinstance(n, ast.FunctionDef) and not n.name.startswith("_")}


def ui_calls():
    # Every call looks like call<ReturnType>('method_name', ...args)
    return set(re.findall(r">\('(\w+)'", BRIDGE_TS))


def test_every_ui_call_exists_in_bridge():
    called = ui_calls()
    assert len(called) > 20, f"too few bridge calls found ({called}); regex out of date?"
    missing = called - bridge_methods()
    assert not missing, f"the UI calls bridge methods that don't exist: {sorted(missing)}"


def test_mock_bridge_covers_every_call():
    """The browser mock (dev, screenshots, smoke test) must implement everything the UI calls."""
    mocked = set(re.findall(r"^\s{4}(\w+): \(", MOCK_TS, re.M))
    missing = ui_calls() - mocked
    assert not missing, f"frontend/src/lib/mock.ts is missing: {sorted(missing)}"


def test_ui_is_only_called_through_bridge_ts():
    """Direct window.pywebview.api calls would bypass the contract checks above."""
    offenders = [p.relative_to(ROOT).as_posix() for p in SRC.rglob("*.ts*")
                 if p.name not in ("bridge.ts", "mock.ts") and "pywebview.api" in p.read_text(encoding="utf-8")]
    assert not offenders, f"call the bridge through lib/bridge.ts instead: {offenders}"


def test_python_calls_into_the_ui_exist():
    """main.py calls these globals through evaluate_js (drag & drop)."""
    main_py = (ROOT / "main.py").read_text(encoding="utf-8")
    store = (SRC / "store.ts").read_text(encoding="utf-8")
    for name in set(re.findall(r"evaluate_js\(f?[\"'](\w+)\(", main_py)):
        assert f"window.{name} =" in store, f"main.py calls {name}() but the UI doesn't define window.{name}"


def test_bridge_exposes_no_public_attributes():
    """Public instance attributes would be walked and exposed to JS by pywebview."""
    tree = ast.parse((ROOT / "backend" / "bridge.py").read_text(encoding="utf-8"))
    exposed = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if (isinstance(target, ast.Attribute) and isinstance(target.value, ast.Name)
                        and target.value.id == "self" and not target.attr.startswith("_")):
                    exposed.add(target.attr)
    assert not exposed, f"pywebview would expose these attributes to JS: {sorted(exposed)}"


def test_settings_never_send_keys_to_the_ui():
    config = (ROOT / "backend" / "config.py").read_text(encoding="utf-8")
    assert 'data.pop("keys", None)' in config
