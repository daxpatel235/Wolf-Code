"""
Writes LICENSE as RTF for the .msi license page (WiX only shows RTF there).
Usage: python scripts/license_rtf.py [out.rtf]   (default: build/License.rtf)
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def to_rtf(text):
    """Plain text -> RTF: paragraphs kept, lines inside a paragraph joined (so the dialog wraps them)."""
    def esc(s):
        s = s.replace("\\", "\\\\").replace("{", "\\{").replace("}", "\\}")
        return "".join(c if ord(c) < 128 else f"\\u{ord(c)}?" for c in s)

    paragraphs = [" ".join(line.strip() for line in p.splitlines()) for p in text.strip().split("\n\n")]
    body = "\\par\\par\n".join(esc(p) for p in paragraphs)
    return "{\\rtf1\\ansi\\deff0{\\fonttbl{\\f0\\fswiss Segoe UI;}}\\viewkind4\\uc1\\pard\\f0\\fs17\n" + body + "\\par\n}\n"


def main():
    out = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "build" / "License.rtf"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(to_rtf((ROOT / "LICENSE").read_text(encoding="utf-8")), encoding="ascii")
    print(f"wrote {out}")


if __name__ == "__main__":
    main()
