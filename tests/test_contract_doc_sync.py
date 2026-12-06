# -*- coding: utf-8 -*-
"""题目契约文档防脱节：``docs/QUESTION_CONTRACT.md`` 必须跟着代码常量走。

为什么要有这一条：契约 3.0 定稿时靠人工核对了 173 处 ``path:line``；只要
``app/core/contract.py`` 的常量或任一被引文件的行号一变，文档就会静默说错话。
本测把「文档写的值」与代码真实常量绑在一起，逐条验证文档里的 ``path:line``
仍在文件行界内，并把失败信息写成「文档写了 X，代码是 Y，改哪个文件」。

事实来源：
- ``CONTRACT_VERSION`` / ``DIFFICULTY_LEVELS`` / ``LEGACY_SCHEMA_VERSIONS`` /
  ``LEGACY_DIFFICULTY`` / ``SOURCE_KINDS``：``app/core/contract.py``；
- ``MAX_ERRORS``：``app/core/contract_fields.py``（契约字段原语所在叶子模块）。

运行：``.venv/Scripts/python.exe -m unittest tests.test_contract_doc_sync``
"""

from __future__ import annotations

import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.core.contract import (  # noqa: E402
    CONTRACT_VERSION,
    DIFFICULTY_LEVELS,
    LEGACY_DIFFICULTY,
    LEGACY_SCHEMA_VERSIONS,
    SOURCE_KINDS,
)
from app.core.contract_fields import MAX_ERRORS  # noqa: E402

DOC_PATH = ROOT / "docs" / "QUESTION_CONTRACT.md"

# 文档里的 ``app/core/foo.py:135-141`` / ``docs/AGENTS.md:37`` 这类引用。
_REF_RE = re.compile(
    r"((?:[A-Za-z0-9_.-]+/)+[A-Za-z0-9_.-]+\.(?:py|md|toml|js|css|html|json))"
    r":(\d+)(?:-(\d+))?"
)

# 文档正常应有 170+ 处引用；低于这个数说明写法变了或扫描坏了，测试本身失效。
_MIN_REFS = 100


class ContractDocSyncTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.text = DOC_PATH.read_text(encoding="utf-8")

    # ---- 1. 版本号 -------------------------------------------------
    def test_current_contract_version_is_documented(self) -> None:
        pattern = rf"结构版本[：:]\s*`{re.escape(CONTRACT_VERSION)}`"
        if not re.search(pattern, self.text):
            self.fail(
                f"docs/QUESTION_CONTRACT.md 的「结构版本」行没写当前版本 "
                f"`{CONTRACT_VERSION}`。代码事实来源：app/core/contract.py:15 "
                f"(CONTRACT_VERSION = {CONTRACT_VERSION!r})。"
                "改 docs/QUESTION_CONTRACT.md，不要改代码常量。"
            )

    def test_legacy_schema_versions_are_documented_as_accepted(self) -> None:
        for version in LEGACY_SCHEMA_VERSIONS:
            needle = f"`{version}`"
            if needle not in self.text:
                self.fail(
                    f"docs/QUESTION_CONTRACT.md 没写旧版本 {needle} 会被收下归一。"
                    f"代码事实来源：app/core/contract.py:16 "
                    f"(LEGACY_SCHEMA_VERSIONS = {LEGACY_SCHEMA_VERSIONS!r})。"
                    "改 docs/QUESTION_CONTRACT.md 的「结构版本」与「旧版兼容」两处。"
                )

    # ---- 2. 难度 ---------------------------------------------------
    def test_difficulty_levels_match_code(self) -> None:
        expected = "(" + ", ".join(f'"{code}"' for code in DIFFICULTY_LEVELS) + ")"
        if expected not in self.text:
            self.fail(
                f"docs/QUESTION_CONTRACT.md 的难度编码与代码不一致：文档应出现 {expected}。"
                f"代码事实来源：app/core/contract.py:24 "
                f"(DIFFICULTY_LEVELS = {DIFFICULTY_LEVELS!r})。"
                "改 docs/QUESTION_CONTRACT.md 的「难度」节，不要改代码常量。"
            )

    def test_legacy_difficulty_mapping_is_documented(self) -> None:
        for old, new in LEGACY_DIFFICULTY.items():
            needle = f"`{old}`→`{new}`"
            if needle not in self.text:
                self.fail(
                    f"docs/QUESTION_CONTRACT.md 没写旧难度值 {old!r} 归一为 {new!r}"
                    f"（文档应出现 {needle}）。"
                    f"代码事实来源：app/core/contract.py:18-23 "
                    f"(LEGACY_DIFFICULTY = {LEGACY_DIFFICULTY!r})。"
                    "改 docs/QUESTION_CONTRACT.md 的「难度」节。"
                )

    # ---- 3. 错误上限与题源 -----------------------------------------
    def test_max_errors_matches_code(self) -> None:
        needle = f"最多 {MAX_ERRORS} 条"
        if needle not in self.text:
            self.fail(
                f"docs/QUESTION_CONTRACT.md 写的单题错误上限不是 {MAX_ERRORS} 条"
                f"（文档应出现 {needle}）。"
                f"代码事实来源：app/core/contract_fields.py:8 (MAX_ERRORS = {MAX_ERRORS})。"
                "改 docs/QUESTION_CONTRACT.md「入口」节的错误条数。"
            )

    def test_source_kinds_match_code(self) -> None:
        for kind in SOURCE_KINDS:
            needle = f"`{kind}`"
            if needle not in self.text:
                self.fail(
                    f"docs/QUESTION_CONTRACT.md 没写题源种类 {needle}。"
                    f"代码事实来源：app/core/contract.py:26 "
                    f"(SOURCE_KINDS = {SOURCE_KINDS!r})。"
                    "改 docs/QUESTION_CONTRACT.md 的「题源（source）」表。"
                )

    # ---- 4. 废弃口径不许写成当前 -----------------------------------
    def test_no_deprecated_contract_version_claim(self) -> None:
        for pattern in (
            r"契约\s*2\.[01]",
            r"现为\s*`?2\.[01]`?",
            r"结构版本[^\n]{0,12}2\.[01]",
        ):
            self.assertNotRegex(
                self.text,
                pattern,
                f"docs/QUESTION_CONTRACT.md 仍把 2.x 当成当前契约（命中 /{pattern}/）。"
                f"代码事实来源：app/core/contract.py:15 "
                f"(CONTRACT_VERSION = {CONTRACT_VERSION!r})。"
                "改 docs/QUESTION_CONTRACT.md：2.x 只能出现在「旧版兼容」上下文。",
            )

    def test_no_deprecated_difficulty_range_claim(self) -> None:
        for pattern in (
            r"L1\s*[–—-]\s*L4",
            r"L4\s*(?:为|是)\s*(?:最|上限|最高)",
            r"最大难度[^\n]{0,8}L4",
        ):
            self.assertNotRegex(
                self.text,
                pattern,
                f"docs/QUESTION_CONTRACT.md 仍把 L4 写成最大难度（命中 /{pattern}/）。"
                f"代码事实来源：app/core/contract.py:24 "
                f"(DIFFICULTY_LEVELS = {DIFFICULTY_LEVELS!r})。"
                "改 docs/QUESTION_CONTRACT.md 的「难度」节：范围必须到 L5。",
            )

    # ---- 4b. 首页卡片（用户可见） ----------------------------------
    def test_homepage_card_shows_current_contract_version(self) -> None:
        homepage = (ROOT / "static" / "index.html").read_text(encoding="utf-8")
        expected = f"Question {CONTRACT_VERSION}"
        if expected not in homepage:
            self.fail(
                f"static/index.html 首页「题目契约」卡片没写当前版本 {expected}。"
                f"代码事实来源：app/core/contract.py:15 "
                f"(CONTRACT_VERSION = {CONTRACT_VERSION!r})。"
                "改 static/index.html 的卡片描述。"
            )
        if "Question 2.1" in homepage:
            self.fail(
                "static/index.html 仍写 Question 2.1；当前契约是 "
                f"{CONTRACT_VERSION}（app/core/contract.py:15）。"
            )

    # ---- 5. 所有 path:line 引用都在行界内 ---------------------------
    def test_path_line_references_are_within_bounds(self) -> None:
        refs = _REF_RE.findall(self.text)
        self.assertGreaterEqual(
            len(refs),
            _MIN_REFS,
            f"docs/QUESTION_CONTRACT.md 只扫到 {len(refs)} 处 path:line 引用"
            f"（预期 ≥{_MIN_REFS}）；引用写法可能变了，先修 _REF_RE，别放宽门禁。",
        )

        failures: list[str] = []
        checked: set[str] = set()
        line_counts: dict[str, int | None] = {}
        for rel, start_text, end_text in refs:
            ref = f"{rel}:{start_text}" + (f"-{end_text}" if end_text else "")
            if ref in checked:
                continue
            checked.add(ref)
            start = int(start_text)
            end = int(end_text) if end_text else start
            target = ROOT / rel
            if rel not in line_counts:
                line_counts[rel] = (
                    len(target.read_text(encoding="utf-8").splitlines())
                    if target.is_file() else None
                )
            total = line_counts[rel]
            if total is None:
                failures.append(f"  - `{ref}`：文件 {rel} 不存在（根目录：{ROOT}）")
            elif not (1 <= start <= end <= total):
                failures.append(
                    f"  - `{ref}`：行号越界，{rel} 只有 {total} 行"
                )

        if failures:
            detail = "\n".join(failures)
            self.fail(
                "docs/QUESTION_CONTRACT.md 的 path:line 引用失效：\n"
                f"{detail}\n"
                "改法二选一：① 文档里的行号跟着代码更新；② 若引用本身不该存在，"
                "删掉该引用。事实来源仍是 app/core/contract.py 与 app/core/question_contract*.py。"
            )


if __name__ == "__main__":
    unittest.main()
