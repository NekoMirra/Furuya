from pathlib import Path
import re

TARGETS = [
    "src/manager/async_task_manager.py",
    "src/person_info/person_info.py",
    "src/emoji_system/emoji_manager.py",
    "src/maisaka/runtime.py",
    "src/maisaka/reasoning_engine.py",
    "src/chat/image_system/image_manager.py",
    "src/learners/jargon_miner.py",
]

LINE_RE = re.compile(
    r"""^(?P<indent>[ \t]*)logger\.(?P<level>info|debug|warning|error)\("""
    r"""f(?P<q>["'])(?P<body>(?:\\.|(?!(?P=q)).)*)(?P=q)"""
    r"""(?P<tail>(?:,\s*[^)]*)?)\)\s*$"""
)

EXPR_RE = re.compile(r"\{([^{}]+)\}")


def convert_line(line: str) -> str | None:
    raw = line.rstrip("\n")
    m = LINE_RE.match(raw)
    if not m:
        return None
    body = m.group("body")
    # skip escaped braces heavy / nested
    if "{{" in body or "}}" in body:
        return None
    exprs = EXPR_RE.findall(body)
    if not exprs:
        return None
    kwargs: list[tuple[str, str]] = []
    used: set[str] = set()

    def repl(match: re.Match[str]) -> str:
        expr = match.group(1).strip()
        # strip !r / !s / :fmt if simple name
        base = expr
        if "!" in base:
            base = base.split("!", 1)[0].strip()
        if ":" in base and re.match(r"^[A-Za-z_][\w\.]*$", base.split(":", 1)[0]):
            base = base.split(":", 1)[0].strip()
        if not re.match(r"^[A-Za-z_][\w\.]*$", base):
            raise ValueError("complex expr")
        key = base.replace(".", "_")
        orig = key
        i = 1
        while key in used:
            i += 1
            key = f"{orig}_{i}"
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
    new = f"{m.group('indent')}logger.{m.group('level')}({q}{msg}{q}, {', '.join(parts)})"
    if line.endswith("\n"):
        new += "\n"
    return new


def main() -> None:
    files = 0
    lines = 0
    skipped = 0
    for target in TARGETS:
        path = Path(target)
        if not path.exists():
            print("missing", target)
            continue
        original = path.read_text(encoding="utf-8")
        out: list[str] = []
        changed = False
        for line in original.splitlines(True):
            if "logger." in line and '(f"' in line or "(f'" in line:
                if line.count("logger.") == 1 and ("(f\"" in line or "(f'" in line):
                    converted = convert_line(line)
                    if converted is not None:
                        out.append(converted)
                        changed = True
                        lines += 1
                        continue
                    skipped += 1
            out.append(line)
        if changed:
            path.write_text("".join(out), encoding="utf-8")
            files += 1
            print("updated", target)
    print(f"files={files} lines={lines} skipped={skipped}")


if __name__ == "__main__":
    main()
