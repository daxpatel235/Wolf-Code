"""
Turns (original, fixed) into reviewable hunks and applies the accepted ones.
"""
import difflib

CONTEXT = 3


def _split(text):
    return text.splitlines(keepends=True)


def detect_newline(text):
    return "\r\n" if "\r\n" in text else "\n"


def match_newlines(fixed, original):
    """The model answers with \\n; keep the file's own line endings."""
    fixed = fixed.replace("\r\n", "\n")
    if detect_newline(original) == "\r\n":
        fixed = fixed.replace("\n", "\r\n")
    return fixed


_COMMENT_STARTS = ("#", "//", "/*", "*", "--", '"""', "'''")


def _is_noise(old, new):
    """True for a change that doesn't change the code: only blank lines or trailing spaces differ
    (indentation does count), or it only deletes comments/docstrings. Models, small ones
    especially, often reformat or drop these while fixing something else."""
    def content(lines):
        return [ln.rstrip() for ln in lines if ln.strip()]

    if content(old) == content(new):
        return True
    if not new and old:
        text = "".join(old).strip()
        if all(ln.strip().startswith(_COMMENT_STARTS) or not ln.strip() for ln in old):
            return True
        for quote in ('"""', "'''"):
            if text.startswith(quote) and text.endswith(quote) and len(text) >= 6:
                return True
    return False


def clean_fix(original, fixed, issue_lines=None):
    """
    The fixed text with these changes put back as they were in the original:
      * noise (see _is_noise)
      * unexplained deletions: when issue_lines is given, a change that only deletes lines and has
        no reported issue within 3 lines of them. Models sometimes drop code they weren't asked to
        touch (e.g. the imports at the top of the file); a real fix that removes code is reported.
    """
    a, b = _split(original), _split(fixed)
    near = None if issue_lines is None else {n for line in issue_lines for n in range(line - 3, line + 4)}
    out = []
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        old, new = a[i1:i2], b[j1:j2]
        deleted_code = {i + 1 for i in range(i1, i2) if a[i].strip()}  # blank lines don't count
        unexplained = tag == "delete" and near is not None and deleted_code and not near & deleted_code
        if tag == "equal" or unexplained or _is_noise(old, new):
            out += old
            continue
        # Comment lines just above the changed code are kept unless the fix rewrote them.
        lead = []
        for ln in old:
            if not ln.strip().startswith(_COMMENT_STARTS[:5]):
                break
            lead.append(ln)
        kept = {ln.strip() for ln in new}
        out += [ln for ln in lead if ln.strip() not in kept] + new
    return "".join(out)


def compute_hunks(original, fixed):
    """
    Returns a list of hunks. Each hunk is one contiguous change with a few lines
    of context, shaped for the side-by-side view in the UI.
    """
    a, b = _split(original), _split(fixed)
    matcher = difflib.SequenceMatcher(None, a, b, autojunk=False)
    hunks = []
    for opcode in matcher.get_opcodes():
        tag, i1, i2, j1, j2 = opcode
        if tag == "equal":
            continue
        ctx_start = max(0, i1 - CONTEXT)
        ctx_end = min(len(a), i2 + CONTEXT)
        hunks.append({
            "id": len(hunks),
            "op": [i1, i2, j1, j2],
            "oldStart": i1 + 1,
            "newStart": j1 + 1,
            "before": [l.rstrip("\r\n") for l in a[ctx_start:i1]],
            "beforeStart": ctx_start + 1,
            "removed": [l.rstrip("\r\n") for l in a[i1:i2]],
            "added": [l.rstrip("\r\n") for l in b[j1:j2]],
            "after": [l.rstrip("\r\n") for l in a[i2:ctx_end]],
        })
    return hunks


def apply_hunks(original, fixed, accepted_ids):
    """Builds the new file text: original, with only the accepted hunks replaced."""
    a, b = _split(original), _split(fixed)
    accepted = set(accepted_ids)
    out = []
    pos = 0
    for hunk in compute_hunks(original, fixed):
        i1, i2, j1, j2 = hunk["op"]
        out += a[pos:i1]
        out += b[j1:j2] if hunk["id"] in accepted else a[i1:i2]
        pos = i2
    out += a[pos:]
    return "".join(out)
