"""Convert simple single-line logger f-string calls to structlog-style kwargs.

Only converts:
  [qualifier.]logger / *logger.(info|debug|...)(f"...{name}...", ...)

Skips multi-line, nested braces, complex expressions (calls, ops, comprehensions).
"""

from __future__ import annotations

from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]

# Default targets for residual simple f-string logger conversion
TARGETS: list[str] = [
    "src/plugin_runtime",
    "src/webui",
    "src/learners",
    "src/chat",
    "src/common",
    "src/services",
    "src/config",
]

LINE_RE = re.compile(
    r"""^(?P<indent>[ 	]*)(?P<logger>(?:[A-Za-z_][\w\.]*\.)?logger|[A-Za-z_]\w*logger)\."""
    r"""(?P<level>info|debug|warning|error|exception|critical)\("""
    r"""f(?P<q>["'])(?P<body>(?:\.|(?!(?P=q)).)*)(?P=q)"""
    r"""(?P<tail>(?:,\s*[^)]*)?)\)\s*$"""
)

EXPR_RE = re.compile(r"\{([^{}]+)\}")
SIMPLE_NAME_RE = re.compile(r"^[A-Za-z_][\w\.]*$")


def _base_expr(expr: str) -> str | None:
    """Return base attribute path if expression is simple enough."""
    base = expr.strip()
    if not base:
        return None
    # strip conversion flags: !r / !s / !a
    if "!" in base:
        name, flag = base.rsplit("!", 1)
        if flag.strip() in {"r", "s", "a"} and SIMPLE_NAME_RE.match(name.strip()):
            base = name.strip()
        else:
            return None
    # strip format specs only when left side is a simple name/attr path
    if ":" in base:
        name, _fmt = base.split(":", 1)
        name = name.strip()
        if SIMPLE_NAME_RE.match(name):
            base = name
        else:
            return None
    if not SIMPLE_NAME_RE.match(base):
        return None
    return base


def _make_key(base: str, used: set[str]) -> str:
    """Build a readable kwargs key from an attribute path."""
    parts = base.split(".")
    cleaned: list[str] = []
    for part in parts:
        if part == "self":
            continue
        cleaned.append(part.lstrip("_") or part)
    key = "_".join(cleaned) if cleaned else "value"
    if not re.match(r"^[A-Za-z_]\w*$", key):
        key = re.sub(r"\W+", "_", key)
    orig = key
    i = 1
    while key in used:
        i += 1
        key = f"{orig}_{i}"
    return key


def convert_line(line: str) -> str | None:
    raw = line.rstrip("\n")
    m = LINE_RE.match(raw)
    if not m:
        return None
    body = m.group("body")
    # skip escaped braces / nested braces
    if "{{" in body or "}}" in body:
        return None
    exprs = EXPR_RE.findall(body)
    if not exprs:
        # plain f-string without placeholders -> drop f prefix only
        q = m.group("q")
        tail = m.group("tail") or ""
        new = f"{m.group('indent')}{m.group('logger')}.{m.group('level')}({q}{body}{q}{tail})"
        if line.endswith("\n"):
            new += "\n"
        return new

    kwargs: list[tuple[str, str]] = []
    used: set[str] = set()

    def repl(match: re.Match[str]) -> str:
        expr = match.group(1)
        base = _base_expr(expr)
        if base is None:
            raise ValueError("complex expr")
        key = _make_key(base, used)
        used.add(key)
        kwargs.append((key, base))
        return "{" + key + "}"

    try:
        msg = EXPR_RE.sub(repl, body)
    except ValueError:
        return None

    tail = (m.group("tail") or "").strip()
    if tail.startswith(","):
        tail = tail[1:].strip()
    parts = [f"{k}={v}" for k, v in kwargs]
    if tail:
        parts.append(tail)
    q = m.group("q")
    new = f"{m.group('indent')}{m.group('logger')}.{m.group('level')}({q}{msg}{q}, {', '.join(parts)})"
    if line.endswith("\n"):
        new += "\n"
    return new


def looks_like_fstring_logger(line: str) -> bool:
    if "logger." not in line:
        return False
    return '(f"' in line or "(f'" in line


def convert_file(path: Path) -> tuple[int, int, list[str]]:
    """Return (converted_count, skipped_count, skipped_lines)."""
    raw = path.read_bytes()
    bom = b"\xef\xbb\xbf"
    has_bom = raw.startswith(bom)
    if has_bom:
        raw = raw[len(bom) :]
    original = raw.decode("utf-8")

    out: list[str] = []
    converted = 0
    skipped = 0
    skipped_lines: list[str] = []
    for lineno, line in enumerate(original.splitlines(True), start=1):
        if looks_like_fstring_logger(line) and line.count("logger.") == 1:
            if LINE_RE.match(line.rstrip("\n")):
                result = convert_line(line)
                if result is not None and result != line:
                    out.append(result)
                    converted += 1
                    continue
                if result is None:
                    skipped += 1
                    skipped_lines.append(f"{path}:{lineno}:{line.rstrip()}")
            else:
                # multi-line or unmatched single-line form
                skipped += 1
                skipped_lines.append(f"{path}:{lineno}:{line.rstrip()}")
        out.append(line)

    if converted:
        # Always write without BOM
        text_out = "".join(out).encode("utf-8")
        path.write_bytes(text_out)
    return converted, skipped, skipped_lines


def iter_targets(entries: list[str]) -> list[Path]:
    paths: list[Path] = []
    for entry in entries:
        path = ROOT / entry
        if path.is_dir():
            paths.extend(sorted(path.rglob("*.py")))
        elif path.is_file():
            paths.append(path)
        else:
            print(f"missing {entry}", file=sys.stderr)
    return paths


def main(argv: list[str] | None = None) -> int:
    args = list(argv if argv is not None else sys.argv[1:])
    targets = args if args else TARGETS
    files_updated = 0
    total_converted = 0
    total_skipped = 0
    all_skipped: list[str] = []
    for path in iter_targets(targets):
        converted, skipped, skipped_lines = convert_file(path)
        total_converted += converted
        total_skipped += skipped
        all_skipped.extend(skipped_lines)
        if converted:
            files_updated += 1
        if converted or skipped:
            print(
                f"{'updated' if converted else 'scanned'} "
                f"{path.relative_to(ROOT)} conversions={converted} skipped={skipped}"
            )
    print(f"files={files_updated} lines={total_converted} skipped={total_skipped}")
    if all_skipped:
        print("--- skipped hard cases ---")
        for item in all_skipped:
            try:
                print(item)
            except UnicodeEncodeError:
                print(item.encode("utf-8", errors="replace").decode("utf-8", errors="replace"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
