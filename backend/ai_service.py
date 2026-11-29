"""
Code analysis and follow-up questions, for any provider (see providers.py).
Large files are split into chunks; the fixed code always covers the whole file.
"""
import json
import random
import re
import time
from concurrent.futures import ThreadPoolExecutor

from .providers import parse_json_loose, strip_thinking

SYSTEM_ANALYZE = ("You are Wolf Code, an expert code reviewer. You find real bugs and fix them. "
                  "Follow the reply format exactly.")

CHECK_PROMPTS = {
    "bugs": ["Syntax errors", "Logic bugs", "Type errors", "Missing error handling"],
    "security": ["Security vulnerabilities"],
    "performance": ["Performance issues"],
    "style": ["Bad practices, readability and naming problems"],
}

SEVERITIES = {"high", "medium", "low"}

# Lines that usually start a new top-level block (def/class/function/etc.).
_CLOSERS = ("}", ")", "]", "@", "#", "//", "*", "else", "elif", "except", "finally", "catch")


def _is_boundary(line, prev_line):
    if not line.strip() or line[0] in " \t":
        return False
    if line.lstrip().startswith(_CLOSERS):
        return False
    # Don't split a decorator from the function under it.
    return not (prev_line or "").lstrip().startswith("@")


def split_into_chunks(code, max_chars):
    """
    Splits code into consecutive, non-overlapping chunks of at most ~max_chars,
    preferring to cut just before a top-level definition. Returns a list of
    (start_line, text) with 1-based start lines. Joining the texts gives back
    the original code exactly.
    """
    if len(code) <= max_chars:
        return [(1, code)]

    lines = code.splitlines(keepends=True)
    chunks = []
    start = 0          # index of first line in the current chunk
    size = 0
    last_boundary = None

    for i, line in enumerate(lines):
        if i > start and _is_boundary(line, lines[i - 1]):
            last_boundary = i
        if size + len(line) > max_chars and i > start:
            # Cut at the last boundary if it keeps the chunk reasonably full.
            if last_boundary and last_boundary > start and (
                sum(len(l) for l in lines[start:last_boundary]) >= max_chars * 0.3
            ):
                cut = last_boundary
            else:
                cut = i
            chunks.append((start + 1, "".join(lines[start:cut])))
            start = cut
            size = sum(len(l) for l in lines[start:i])
            last_boundary = None
        size += len(line)

    chunks.append((start + 1, "".join(lines[start:])))
    return chunks


def _is_retryable(exc):
    status = getattr(exc, "status_code", None)
    if status in (408, 409, 429) or (isinstance(status, int) and status >= 500):
        return True
    name = type(exc).__name__
    return name in ("RateLimitError", "APIConnectionError", "APITimeoutError", "InternalServerError",
                    "OverloadedError")


def _retry_after(exc):
    response = getattr(exc, "response", None)
    headers = getattr(response, "headers", None) or {}
    try:
        return float(headers.get("retry-after"))
    except (TypeError, ValueError):
        return None


def with_retry(fn, attempts=5, base_delay=1.5, max_delay=30.0, sleep=time.sleep):
    """Calls fn(), retrying rate-limit / transient errors with exponential backoff."""
    for attempt in range(attempts):
        try:
            return fn()
        except Exception as exc:
            if attempt == attempts - 1 or not _is_retryable(exc):
                raise
            delay = _retry_after(exc)
            if delay is None:
                delay = min(max_delay, base_delay * (2 ** attempt)) + random.uniform(0, 1)
            sleep(min(delay, max_delay))


def _normalise_issue(issue, line_offset):
    try:
        line = int(issue.get("line") or 0)
    except (TypeError, ValueError):
        line = 0
    severity = str(issue.get("severity", "medium")).lower()
    return {
        "line": line + line_offset if line > 0 else 0,
        "type": str(issue.get("type", "Issue")),
        "category": str(issue.get("category", "")).lower(),
        "severity": severity if severity in SEVERITIES else "medium",
        "description": str(issue.get("description", "")),
        "fix": str(issue.get("fix", "")),
    }


_LINE_PREFIX = re.compile(r"^\s*\d+ \|(?: |$)")


def _numbered(lines, first):
    """Code lines prefixed with their line numbers ("  12 | code"), as sent to the model."""
    width = max(4, len(str(first + len(lines))))
    return "\n".join(f"{first + i:>{width}} | {line}" for i, line in enumerate(lines))


def _strip_line_numbers(code):
    """Removes "  12 | " prefixes if the model copied them into fixedCode."""
    lines = code.split("\n")
    filled = [ln for ln in lines if ln.strip()]
    if not filled or sum(1 for ln in filled if _LINE_PREFIX.match(ln)) < len(filled) * 0.6:
        return code
    return "\n".join(_LINE_PREFIX.sub("", ln, count=1) for ln in lines)


def _fence(language):
    """Code fence tag for a language name, e.g. "C++" -> "cpp"."""
    tag = (language or "").lower().replace("c++", "cpp").replace("c#", "csharp")
    return re.sub(r"[^a-z0-9_+-]", "", tag) or "text"


_CODE_BLOCK = re.compile(r"```[^\n`]*\n(.*?)```", re.S)


def parse_reply_with_code(text):
    """Parses a reply made of a JSON object (errors, summary) followed by a fenced code block with
    the fixed code. The block becomes data["fixedCode"]; without one, there is no fix."""
    text = strip_thinking(text)
    blocks = list(_CODE_BLOCK.finditer(text))
    code = next((b for b in reversed(blocks) if not b.group(1).lstrip().startswith(("{", "["))), None)
    data = parse_json_loose(text[:code.start()] if code else text)
    if not isinstance(data, dict):
        raise ValueError("The model did not return a JSON object.")
    if code:
        data["fixedCode"] = code.group(1)
    return data


def _error_text(exc):
    """A short, readable message for an SDK error."""
    message = getattr(exc, "message", None) or str(exc)
    status = getattr(exc, "status_code", None)
    if status == 401:
        return "The API key was rejected (401). Check it in Settings."
    if status == 404:
        return f"Model or endpoint not found (404): {message}"
    if type(exc).__name__ == "APIConnectionError":
        return "Could not reach the provider. Check your connection, or that the local server is running."
    return message


class AIService:
    CHUNK_CHARS = 12000
    CONTEXT_LINES = 25

    def _build_prompt(self, code, filename, language, checks, start_line, total_lines, context, code_block=False):
        """code_block=True asks for the fixed code in a fenced block after the JSON instead of inside it.
        Small local models can't reliably escape a whole file into a JSON string (they loop or break
        the JSON); with a plain code block they do far better. Cloud models use JSON mode."""
        wanted = [item for cat, on in checks.items() if on for item in CHECK_PROMPTS.get(cat, [])]
        if not wanted:
            wanted = CHECK_PROMPTS["bugs"]
        categories = ", ".join(cat for cat, on in checks.items() if on) or "bugs"

        parts = [
            f"Review the {language} file {filename} and fix its real problems.",
            "Look ONLY for these kinds of problems:",
            *[f"- {item}" for item in wanted],
            "",
            'Each code line starts with its line number and " | ". The numbers are only for reference.',
        ]
        if total_lines:
            end_line = start_line + max(0, code.count("\n") - (1 if code.endswith("\n") else 0))
            parts += [
                f"This is only PART of the file (lines {start_line}-{end_line} of {total_lines}). Names used here "
                "may be defined in other parts; do not report them as undefined.",
            ]
        if context:
            ctx_lines = context.split("\n")
            if context.endswith("\n"):
                ctx_lines.pop()
            parts += ["", "EARLIER LINES (context only: do not review them, do not include them in fixedCode):",
                      _numbered(ctx_lines, start_line - len(ctx_lines))]
        code_lines = code.split("\n")
        if code.endswith("\n"):
            code_lines.pop()
        fields = ('Each has "line" (the line number shown), "type", "category" (one of: '
                  f'{categories}), "severity" ("high", "medium" or "low"), "description" (what is wrong) and '
                  '"fix" (how to fix it).')
        fence = _fence(language)
        example_code = _numbered(["def ratio(a, b):", "    return a / b"], 1)
        example_issue = ('{"line": 2, "type": "ZeroDivisionError", "category": "bugs", "severity": "high", '
                         '"description": "Crashes when b is 0.", "fix": "Raise a clear error when b is 0."}')
        example_fixed = 'def ratio(a, b):\n    if b == 0:\n        raise ValueError("b must not be 0")\n    return a / b\n'
        parts += ["", "CODE:", _numbered(code_lines, start_line), ""]
        if code_block:
            parts += [
                "Reply in exactly two parts:",
                '1. A JSON object with "errors" (a list of problems) and "summary" (one short sentence). ' + fields,
                f"2. The COMPLETE fixed code in one ```{fence} block, WITHOUT the line-number prefixes. "
                "Keep every other line exactly as it is.",
                'If there are no problems, return "errors": [] and the code unchanged.',
                "", "Example, for a different file:", example_code, "",
                '{"errors": [' + example_issue + '], "summary": "1 bug: division by zero."}',
                "", "```python", example_fixed + "```",
            ]
        else:
            parts += [
                "Reply with one JSON object:",
                '- "errors": a list of problems. ' + fields,
                '- "fixedCode": the COMPLETE code with every problem fixed, WITHOUT the line-number prefixes. '
                "Keep every other line exactly as it is.",
                '- "summary": one short sentence.',
                'If there are no problems, return "errors": [] and fixedCode identical to the code.',
                "", "Example, for a different file:", example_code,
                '{"errors": [' + example_issue + '], "fixedCode": ' + json.dumps(example_fixed)
                + ', "summary": "1 bug: division by zero."}',
            ]
        return "\n".join(parts)

    def _analyze_chunk(self, client, model, temperature, prompt, code_block=False):
        text = with_retry(lambda: client.complete(
            model, SYSTEM_ANALYZE, [{"role": "user", "content": prompt}],
            max_tokens=16000, temperature=temperature, json_mode=not code_block,
        ))
        return parse_reply_with_code(text) if code_block else parse_json_loose(text)

    def analyze_code(self, client, model, code, filename, language, temperature=0.2, checks=None):
        """
        Analyzes a whole file, chunk by chunk. The returned fixedCode always covers
        the entire file: chunks without a usable fix keep their original text.
        """
        if client is None:
            return {"success": False, "error": "No AI provider is set up. Add an API key in Settings."}

        checks = checks or {"bugs": True, "security": True, "performance": True, "style": False}
        # Part size comes from the model's profile (model_profile.py): small local models get
        # small focused parts, large models with long context windows get whole files.
        chunks =split_into_chunks(code, getattr(client, "chunk_chars", None) or self.CHUNK_CHARS)
        multi = len(chunks) > 1
        total_lines = code.count("\n") + 1

        errors, summaries, warnings, fixed_parts = [], [], [], []
        failed_chunks = 0
        all_lines = code.splitlines(keepends=True)

        code_block = bool(getattr(client, "local", False))
        prompts = []
        for start_line, text in chunks:
            context = ""
            if multi and start_line > 1:
                context = "".join(all_lines[max(0, start_line - 1 - self.CONTEXT_LINES):start_line - 1])
            prompts.append(self._build_prompt(text, filename, language, checks,
                                              start_line, total_lines if multi else 0, context, code_block))

        def ask(prompt):
            try:
                return self._analyze_chunk(client, model, temperature, prompt, code_block)
            except Exception as e:  # noqa: BLE001 - reported per part below
                return e

        workers = min(len(prompts), max(1, int(getattr(client, "parallel", 1) or 1)))
        if workers > 1:
            # Parts of a big file at once, when the model profile allows parallel requests.
            with ThreadPoolExecutor(max_workers=workers) as pool:
                replies = list(pool.map(ask, prompts))
        else:
            replies = [ask(p) for p in prompts]

        for (start_line, text), data in zip(chunks, replies):
            end_line = start_line + max(0, text.count("\n") - (1 if text.endswith("\n") else 0))
            if isinstance(data, Exception):
                e = data
                failed_chunks += 1
                fixed_parts.append(text)
                label = f" (lines {start_line}-{end_line})" if multi else ""
                warnings.append(f"Analysis failed{label}: {_error_text(e)}")
                continue

            # Line numbers in the prompt are the file's own, so no offset is needed.
            errors += [_normalise_issue(i, 0) for i in data.get("errors", []) or [] if isinstance(i, dict)]
            if data.get("summary"):
                summaries.append(str(data["summary"]))

            fixed = data.get("fixedCode")
            if not isinstance(fixed, str) or not fixed.strip():
                fixed_parts.append(text)
                continue
            fixed = _strip_line_numbers(fixed)
            # A fix that is much shorter than the original almost always means the
            # model dropped code. Never offer it.
            if len(text) > 200 and len(fixed) < len(text) * 0.5:
                warnings.append(
                    f"The suggested fix for lines {start_line}-{end_line} was incomplete and was discarded."
                )
                fixed_parts.append(text)
                continue
            if text.endswith("\n") and not fixed.endswith("\n"):
                fixed += "\n"
            fixed_parts.append(fixed)

        if failed_chunks == len(chunks):
            return {"success": False, "error": warnings[0] if warnings else "Analysis failed"}

        if multi:
            summary = f"Analyzed in {len(chunks)} parts. " + " ".join(summaries)
        else:
            summary = summaries[0] if summaries else "Analysis complete"

        return {
            "success": True,
            "errors": sorted(errors, key=lambda e: e["line"]),
            "fixedCode": "".join(fixed_parts),
            "summary": summary.strip(),
            "warnings": warnings,
            "chunks": len(chunks),
        }

    def fix_function(self, client, model, unit, filename, language, module_ctx, failure=None, temperature=0.2,
                     previous=None):
        """
        Asks for a fixed version of ONE function. failure, if given, is the failing test:
        {"test": test source, "details": pytest's failure output}. previous, on a retry, is the
        last attempt and why it didn't work: {"code", "outcome"}. Returns
        {"success", "code" (the whole new function, or "" for no change), "errors", "summary"}.
        """
        fence = _fence(language)
        lines = unit["text"].split("\n")
        if unit["text"].endswith("\n"):
            lines.pop()
        parts = [f"Fix the function `{unit['qualname']}` in the {language} file {filename}."]
        if failure:
            parts += ["A test fails because of a bug in it. Make the test pass, keeping the behavior that the "
                      "function's name and docstring describe. Do not change the test."]
        else:
            parts += ["Check it against its name and docstring: does it do exactly what they say, for every input? "
                      "Fix real bugs only."]
        if module_ctx:
            parts += ["", "What the file defines and imports (for reference):", f"```{fence}", module_ctx, "```"]
        if failure:
            parts += ["", "THE FAILING TEST:", f"```{fence}", failure["test"].rstrip() or "(not available)", "```",
                      "", "HOW IT FAILS:", "```", failure["details"].rstrip()[-1800:], "```"]
        parts += ["", 'THE FUNCTION (each line starts with its line number and " | "):', _numbered(lines, unit["start"])]
        if previous:
            # Small models often explain a bug correctly but return the code unchanged, or repeat a
            # wrong fix. Showing the failed attempt and its outcome breaks that loop.
            parts += ["", f"YOUR PREVIOUS ATTEMPT DID NOT WORK: {previous['outcome']}",
                      f"```{fence}", previous["code"].rstrip(), "```",
                      "Write a DIFFERENT fix that actually changes the code so the test passes."]
        parts += [
            "",
            "Reply in exactly two parts:",
            '1. A JSON object with "errors" (the problems you found: each has "line", "type", "category", '
            '"severity", "description" and "fix") and "summary" (one short sentence).',
            f"2. The complete fixed function in one ```{fence} block, without line-number prefixes. "
            "Same name and parameters unless a parameter itself is the bug.",
        ]
        try:
            text = with_retry(lambda: client.complete(
                model, SYSTEM_ANALYZE, [{"role": "user", "content": "\n".join(parts)}],
                max_tokens=4000, temperature=temperature, json_mode=False))
            data = parse_reply_with_code(text)
        except Exception as e:
            return {"success": False, "error": _error_text(e)}
        new = _strip_line_numbers(data.get("fixedCode") or "")
        return {"success": True, "code": new,
                "errors": [_normalise_issue(i, 0) for i in data.get("errors", []) or [] if isinstance(i, dict)],
                "summary": str(data.get("summary") or "")}

    def ask(self, client, model, question, filename, language, code, analysis, history=None, temperature=0.3):
        """Answers a follow-up question about a file and its analysis."""
        if client is None:
            return {"success": False, "error": "No AI provider is set up. Add an API key in Settings."}

        if len(code) > self.CHUNK_CHARS:
            # Too big to send whole: send the regions around each reported issue.
            lines = code.splitlines()
            keep = set()
            for issue in analysis.get("errors", []):
                ln = issue.get("line") or 0
                keep.update(range(max(1, ln - 15), min(len(lines), ln + 15) + 1))
            excerpt, prev = [], None
            for ln in sorted(keep):
                if prev is not None and ln != prev + 1:
                    excerpt.append("...")
                excerpt.append(f"{ln}: {lines[ln - 1]}")
                prev = ln
            code_block = "\n".join(excerpt)[: self.CHUNK_CHARS] or code[: self.CHUNK_CHARS]
            code_note = "Excerpts of the file around the reported issues (line numbers prefixed):"
        else:
            code_block = "\n".join(f"{i}: {l}" for i, l in enumerate(code.splitlines(), 1))
            code_note = "The full file (line numbers prefixed):"

        issues = json.dumps(analysis.get("errors", []), indent=1)[:6000]
        system = (
            "You are Wolf Code, a friendly expert code reviewer. You previously analyzed a file. "
            "Answer the user's follow-up questions about it clearly and concisely. "
            "Use Markdown code blocks for code."
        )
        context = (
            f"FILE: {filename} ({language})\n\n{code_note}\n```\n{code_block}\n```\n\n"
            f"Your analysis summary: {analysis.get('summary', '')}\n\nIssues you reported:\n{issues}"
        )
        messages = [{"role": "user", "content": context},
                    {"role": "assistant", "content": "Got it. What would you like to know about this file?"}]
        for turn in (history or [])[-10:]:
            if turn.get("role") in ("user", "assistant") and turn.get("content"):
                messages.append({"role": turn["role"], "content": str(turn["content"])})
        messages.append({"role": "user", "content": question})

        try:
            answer = with_retry(lambda: client.complete(model, system, messages, max_tokens=4000,
                                                        temperature=temperature))
            return {"success": True, "answer": answer.strip()}
        except Exception as e:
            return {"success": False, "error": _error_text(e)}
