"""Break official_configs circular imports by extracting shared models."""
from __future__ import annotations

import ast
import io
import re
import tokenize
from pathlib import Path

ROOT = Path("src/config")
ORIG = Path(".tmp_official_configs_orig.py")


def find_class_starts(text: str) -> list[tuple[int, str]]:
    tokens = list(tokenize.generate_tokens(io.StringIO(text).readline))
    starts: list[tuple[int, str]] = []
    i = 0
    while i < len(tokens):
        tok = tokens[i]
        if tok.type == tokenize.NAME and tok.string == "class" and tok.start[1] == 0:
            j = i + 1
            while j < len(tokens) and tokens[j].type in (
                tokenize.NL,
                tokenize.NEWLINE,
                tokenize.INDENT,
                tokenize.DEDENT,
            ):
                j += 1
            if j < len(tokens) and tokens[j].type == tokenize.NAME:
                starts.append((tok.start[0] - 1, tokens[j].string))
        i += 1
    return starts


def main() -> None:
    orig = ORIG.read_text(encoding="utf-8")
    lines = orig.splitlines(True)
    class_starts = find_class_starts(orig)
    by_name: dict[str, str] = {}
    for idx, (start, name) in enumerate(class_starts):
        end = class_starts[idx + 1][0] if idx + 1 < len(class_starts) else len(lines)
        by_name[name] = "".join(lines[start:end])

    shared_names = [
        "TalkRulesItem",
        "TargetItem",
        "ChatStreamGroup",
        "LearningItem",
        "KeywordRuleConfig",
        "ExtraPromptItem",
    ]
    shared_header = """from __future__ import annotations

from typing import Final, List, Literal, Optional

from .config_base import ConfigBase, Field
from .official_configs_common import *  # noqa: F403

"""
    shared_body = shared_header + "".join(by_name[n] for n in shared_names if n in by_name)
    (ROOT / "official_configs_shared.py").write_text(shared_body, encoding="utf-8")
    print("shared written", len(shared_names))

    strip_map = {
        "official_configs_chat.py": {"TalkRulesItem", "TargetItem", "ChatStreamGroup"},
        "official_configs_learning.py": {"LearningItem"},
        "official_configs_emoji.py": {"KeywordRuleConfig"},
        "official_configs_system.py": {"ExtraPromptItem"},
    }

    for fname, names in strip_map.items():
        path = ROOT / fname
        text = path.read_text(encoding="utf-8")
        text = re.sub(r"^if TYPE_CHECKING:\n(?:    .*\n)*", "", text, flags=re.M)
        text = re.sub(r"\n# --- cross-module runtime imports ---\n.*", "\n", text, flags=re.S)
        for name in names:
            text = re.sub(
                rf"^class {name}\(ConfigBase\):.*?(?=^class |\Z)",
                "",
                text,
                flags=re.M | re.S,
            )
        if "from .official_configs_shared import" not in text:
            text = text.replace(
                "from .official_configs_common import *  # noqa: F403\n",
                "from .official_configs_common import *  # noqa: F403\n"
                "from .official_configs_shared import *  # noqa: F403\n",
            )
        # collapse extra blank lines
        text = re.sub(r"\n{3,}", "\n\n", text)
        path.write_text(text, encoding="utf-8")
        print("stripped", fname)

    # a_memorix uses ChatStreamGroup
    am = ROOT / "official_configs_a_memorix.py"
    t = am.read_text(encoding="utf-8")
    t = re.sub(r"^if TYPE_CHECKING:\n(?:    .*\n)*", "", t, flags=re.M)
    t = re.sub(r"\n# --- cross-module runtime imports ---\n.*", "\n", t, flags=re.S)
    if "official_configs_shared" not in t:
        t = t.replace(
            "from .official_configs_common import *  # noqa: F403\n",
            "from .official_configs_common import *  # noqa: F403\n"
            "from .official_configs_shared import ChatStreamGroup\n",
        )
    am.write_text(t, encoding="utf-8")
    print("a_memorix updated")

    order_mods = [
        "official_configs_shared",
        "official_configs_bot",
        "official_configs_visual",
        "official_configs_chat",
        "official_configs_learning",
        "official_configs_a_memorix",
        "official_configs_emoji",
        "official_configs_response",
        "official_configs_system",
        "official_configs_mcp",
        "official_configs_plugin",
    ]
    shim = '''"""官方配置项定义（兼容入口）。

实现已按领域拆分到 official_configs_*.py；本文件仅做 re-export，
保持 `from src.config.official_configs import X` 兼容。
"""

from .official_configs_common import *  # noqa: F403
'''
    all_names: list[str] = []
    for mod in order_mods:
        path = ROOT / f"{mod}.py"
        names = re.findall(r"^class (\w+)", path.read_text(encoding="utf-8"), re.M)
        all_names.extend(names)
        if not names:
            continue
        shim += f"from .{mod} import (\n"
        for n in names:
            shim += f"    {n},\n"
        shim += ")\n"
    shim += "\n__all__ = [\n"
    for n in all_names:
        shim += f"    {n!r},\n"
    shim += "    'build_personality_emotion_suffix',\n]\n"
    (ROOT / "official_configs.py").write_text(shim, encoding="utf-8")
    print("shim classes", len(all_names))

    for path in ROOT.glob("official_configs*.py"):
        ast.parse(path.read_text(encoding="utf-8"))
    print("syntax OK")


if __name__ == "__main__":
    main()
