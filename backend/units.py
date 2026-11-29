"""
Splits Python code into functions and methods ("units"), and swaps a single unit for a new
version. The model then rewrites one function at a time and only that function changes: it
cannot drop imports or touch the rest of the file.
"""
import ast
import textwrap

from .diffing import detect_newline


def python_units(code):
    """Functions and methods in the file, outermost first:
    [{"name", "qualname", "start", "end", "indent", "text"}] with 1-based inclusive lines
    (decorators included)."""
    try:
        tree = ast.parse(code)
    except (SyntaxError, ValueError):
        return []
    lines = code.splitlines(keepends=True)
    units = []

    def visit(node, prefix):
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                start = min([child.lineno] + [d.lineno for d in child.decorator_list])
                end = child.end_lineno
                text = "".join(lines[start - 1:end])
                indent = len(lines[child.lineno - 1]) - len(lines[child.lineno - 1].lstrip())
                units.append({"name": child.name, "qualname": prefix + child.name, "start": start, "end": end,
                              "indent": indent, "text": text})
            elif isinstance(child, ast.ClassDef):
                visit(child, prefix + child.name + ".")

    visit(tree, "")
    return units


def unit_at(units, line):
    """The innermost unit containing the 1-based line, or None."""
    inside = [u for u in units if u["start"] <= line <= u["end"]]
    return min(inside, key=lambda u: u["end"] - u["start"]) if inside else None


def module_context(code, max_lines=40):
    """Imports and module-level statements (not function bodies): what a function can use."""
    try:
        tree = ast.parse(code)
    except (SyntaxError, ValueError):
        return ""
    lines = code.splitlines()
    out = []
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        if isinstance(node, ast.ClassDef):
            out.append(lines[node.lineno - 1])  # just the class line
            continue
        out.extend(lines[node.lineno - 1:node.end_lineno])
    return "\n".join(out[:max_lines])


def replace_unit(code, unit, new_text):
    """The code with one unit replaced by new_text, re-indented to the unit's indentation.
    Returns None if new_text isn't a single function with the same name."""
    body = textwrap.dedent(new_text.replace("\r\n", "\n").strip("\n"))
    try:
        tree = ast.parse(body)
    except (SyntaxError, ValueError):
        return None
    defs = [n for n in tree.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
    if len(tree.body) != 1 or len(defs) != 1 or defs[0].name != unit["name"]:
        return None
    pad = " " * unit["indent"]
    block = "".join((pad + ln if ln.strip() else ln) for ln in body.splitlines(keepends=True))
    if not block.endswith("\n"):
        block += "\n"
    lines = code.splitlines(keepends=True)
    if unit["end"] == len(lines) and not lines[-1].endswith("\n"):
        block = block[:-1]  # keep "no newline at end of file" as it was
    if detect_newline(code) == "\r\n":
        block = block.replace("\n", "\r\n")  # the model answers with \n; keep the file's own line endings
    return "".join(lines[:unit["start"] - 1]) + block + "".join(lines[unit["end"]:])


def names_used(code, function_name=None):
    """Names and attribute names used in the code (or in one function of it): used to find which
    functions a test exercises."""
    try:
        tree = ast.parse(code)
    except (SyntaxError, ValueError):
        return set()
    if function_name:
        found = [n for n in ast.walk(tree)
                 if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name == function_name]
        if not found:
            return set()
        tree = found[0]
    out = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Name):
            out.add(node.id)
        elif isinstance(node, ast.Attribute):
            out.add(node.attr)
    return out


def function_source(code, function_name):
    """Source of a top-level or nested function by name (e.g. a test), or ""."""
    try:
        tree = ast.parse(code)
    except (SyntaxError, ValueError):
        return ""
    lines = code.splitlines(keepends=True)
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == function_name:
            start = min([node.lineno] + [d.lineno for d in node.decorator_list])
            return "".join(lines[start - 1:node.end_lineno])
    return ""
