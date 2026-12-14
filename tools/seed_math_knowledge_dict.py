# -*- coding: utf-8 -*-
"""一次性种子：把 ``knowledge_dict_math_v2`` 的高中数学知识点三级树写进题库。

知识点按「大模块 → 小模块 → 知识点」三层落 ``dim_knowledge_points``（subject_id=2），
叶子再按 ``chapter_ids`` 写 ``chapter_knowledge_map`` 映射到人教A版教材节。

安全边界（任何一条不过就中止，不写、不删、不覆盖）：
- 三张表必须存在；``PRAGMA user_version`` 必须在 25/26，给了 ``--expected-version`` 则须相等；
- ``dim_knowledge_points`` 与 ``chapter_knowledge_map`` 必须都是 0 行；
- 名称全局唯一、章节 id 必须是人教A版（9101–9105）的节、75 节全覆盖、映射不得重复。

写库前先用 sqlite3 backup API 落备份，再 ``BEGIN IMMEDIATE`` 参数化 INSERT；
事务内自检不过直接回滚，成功后 commit 并重新开只读连接复核、出 Markdown 报告。

拼音两列（``initials`` / ``pinyin``）直接复用插件仓
``org.jiuzhang.bank-engine/backend/bank_engine/pinyin.py`` 的 ``pinyin_pair``，
与题库检索同源；插件源码不在时落空串并告警，不拦写库。

用法：
    python tools/seed_math_knowledge_dict.py                    # 只校验（dry-run）
    python tools/seed_math_knowledge_dict.py --confirm          # 校验 + 备份 + 写库
    python tools/seed_math_knowledge_dict.py --db X.db --confirm --expected-version 26
"""

from __future__ import annotations

import argparse
import importlib.util
import sqlite3
import sys
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from types import ModuleType

TOOLS_DIR = Path(__file__).resolve().parent
ROOT = TOOLS_DIR.parent
for _entry in (TOOLS_DIR, ROOT):
    if str(_entry) not in sys.path:
        sys.path.insert(0, str(_entry))

from knowledge_dict_math_v2 import MATH_MODULES, Module  # noqa: E402
from app.core.config import plugin_source_root  # noqa: E402

DEFAULT_DB = ROOT / "data/banks/org.jiuzhang.bank-engine.v2.db"
DEFAULT_BACKUP_DIR = ROOT / "data/backups"
DEFAULT_REPORT = ROOT / ".system_generated/knowledge_dict_math_v2/report.md"
SUBJECT_ID = 2
TEXTBOOK_IDS = (9101, 9102, 9103, 9104, 9105)
SUPPORTED_VERSIONS = (25, 26)
EXPECTED_MODULES = 15
EXPECTED_SUBS = 65
EXPECTED_LEAVES = 267
EXPECTED_TOTAL = EXPECTED_MODULES + EXPECTED_SUBS + EXPECTED_LEAVES
# 拼音口径的唯一来源：插件仓题库引擎的 pinyin.py（pinyin_pair）。
PINYIN_REFERENCE_PATH = Path("org.jiuzhang.bank-engine/backend/bank_engine/pinyin.py")


class SeedError(RuntimeError):
    """校验不过或写后自检不符：带完整原因中止，绝不半写。"""


@dataclass(frozen=True)
class PointRow:
    """一行待插入的知识点：parent_code 为 None 即顶层模块。"""

    code: str
    name: str
    parent_code: str | None
    sort_order: int
    level: str


@dataclass(frozen=True)
class Plan:
    """整棵树展开后的插入计划：rows 按父在子前的顺序；links 为章节映射。"""

    rows: tuple[PointRow, ...]
    links: tuple[tuple[int, str, int], ...]


def load_pinyin_reference() -> ModuleType | None:
    """按文件路径装载插件仓 ``bank_engine/pinyin.py``（拼音口径唯一来源）。

    不 ``import bank_engine``：那个包的 ``__init__`` 会连带 builder / service 与
    题库 DAO 一大串重依赖，种子工具只用到 ``pinyin_pair`` 这一个纯函数。插件源码
    不在或装载失败一律返回 ``None``，两列落空串，不因此拦住写库。
    """
    source = plugin_source_root()
    path = (source / PINYIN_REFERENCE_PATH) if source is not None else None
    if path is None or not path.is_file():
        return None
    try:
        spec = importlib.util.spec_from_file_location("jzo_bank_engine_pinyin", path)
        if spec is None or spec.loader is None:
            return None
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
    except Exception:  # noqa: BLE001 - 装载失败按「没有拼音能力」处理
        return None
    return module if callable(getattr(module, "pinyin_pair", None)) else None


PINYIN_REFERENCE = load_pinyin_reference()


def pinyin_ready() -> bool:
    """拼音两列会不会落空串：参考模块在，且它自己拿到了 pypinyin。"""
    return PINYIN_REFERENCE is not None and getattr(PINYIN_REFERENCE, "lazy_pinyin", None) is not None


def pinyin_pair(name: str) -> tuple[str, str]:
    """名称 →（首字母串, 全拼串）：透传插件仓的 ``pinyin_pair``，不另立第二套规则。

    参考实现 ``bank_engine/pinyin.py`` 的 ``_plain``（55-61 行）与 ``pinyin_pair``
    （72-106 行）口径是：整串一次交给 ``lazy_pinyin``（绝不逐字），``FIRST_LETTER``
    拼首字母、默认风格拼全拼，两串同源、统一小写、不带声调与分隔符；非中文字符、
    空格、括号原样保留——「函数 y=Asin(ωx+φ) 的图象」得到
    ``("hs y=asin(ωx+φ) dtx", "hanshu y=asin(ωx+φ) detuxiang")``；词级覆盖表兜底
    「重庆 / 长沙」这类多音片段（35-52 行）。这里只做透传，避免检索口径漂移。
    """
    if PINYIN_REFERENCE is None:
        return "", ""
    initials, full = PINYIN_REFERENCE.pinyin_pair(name)
    return str(initials), str(full)


def module_codes(index: int) -> str:
    return "math.M%02d" % (index + 1)


def sub_code(module_index: int, sub_index: int) -> str:
    return "%s.S%02d" % (module_codes(module_index), sub_index + 1)


def leaf_code(module_index: int, sub_index: int, leaf_index: int) -> str:
    return "%s.K%02d" % (sub_code(module_index, sub_index), leaf_index + 1)


def validate_dataset(modules: tuple[Module, ...]) -> None:
    """数据层校验：数量、名称全局唯一、叶子映射自洽。"""
    if len(modules) != EXPECTED_MODULES:
        raise SeedError("大模块数量 %d，期望 %d" % (len(modules), EXPECTED_MODULES))
    seen: dict[str, str] = {}
    subs = 0
    leaves = 0
    pairs: set[tuple[int, str]] = set()
    for module in modules:
        for kind, name in (("大模块", module.name),) + tuple(
            ("小模块", sub.name) for sub in module.subs
        ) + tuple(("知识点", leaf.name) for sub in module.subs for leaf in sub.leaves):
            if name in seen:
                raise SeedError(
                    "名称全局重复：「%s」同时出现在 %s 与 %s" % (name, seen[name], kind)
                )
            seen[name] = kind
        for sub in module.subs:
            subs += 1
            for leaf in sub.leaves:
                leaves += 1
                if not leaf.chapter_ids:
                    raise SeedError("知识点「%s」没有任何章节映射" % leaf.name)
                if len(set(leaf.chapter_ids)) != len(leaf.chapter_ids):
                    raise SeedError("知识点「%s」的 chapter_ids 自身有重复" % leaf.name)
                for chapter_id in leaf.chapter_ids:
                    key = (chapter_id, leaf.name)
                    if key in pairs:
                        raise SeedError(
                            "重复映射：章节 %d ← 知识点「%s」" % (chapter_id, leaf.name)
                        )
                    pairs.add(key)
    if subs != EXPECTED_SUBS:
        raise SeedError("小模块数量 %d，期望 %d" % (subs, EXPECTED_SUBS))
    if leaves != EXPECTED_LEAVES:
        raise SeedError("知识点数量 %d，期望 %d" % (leaves, EXPECTED_LEAVES))


def build_plan(modules: tuple[Module, ...]) -> Plan:
    """把三级树摊平成插入序列；章节内 sort_order 按叶子出现顺序从 0 递增。"""
    validate_dataset(modules)
    rows: list[PointRow] = []
    links: list[tuple[int, str, int]] = []
    chapter_order: dict[int, int] = {}
    for module_index, module in enumerate(modules):
        rows.append(PointRow(module_codes(module_index), module.name, None, module_index, "大模块"))
        for sub_index, sub in enumerate(module.subs):
            sub_id = sub_code(module_index, sub_index)
            rows.append(PointRow(sub_id, sub.name, module_codes(module_index), sub_index, "小模块"))
            for leaf_index, leaf in enumerate(sub.leaves):
                code = leaf_code(module_index, sub_index, leaf_index)
                rows.append(PointRow(code, leaf.name, sub_id, leaf_index, "知识点"))
                for chapter_id in leaf.chapter_ids:
                    order = chapter_order.get(chapter_id, 0)
                    chapter_order[chapter_id] = order + 1
                    links.append((chapter_id, code, order))
    return Plan(tuple(rows), tuple(links))


def connect_readonly(db: Path) -> sqlite3.Connection:
    return sqlite3.connect("file:%s?mode=ro" % db.as_posix(), uri=True)


def table_names(conn: sqlite3.Connection) -> set[str]:
    return {
        str(row[0])
        for row in conn.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"
        )
    }


def check_database(conn: sqlite3.Connection, expected_version: int | None) -> int:
    """表 / 版本 / 空表三道闸；返回实际 user_version。"""
    names = table_names(conn)
    required = ("dim_knowledge_points", "chapter_knowledge_map", "dim_textbook_chapters")
    missing = [table for table in required if table not in names]
    if missing:
        raise SeedError("缺表，拒绝写库：%s" % "、".join(missing))
    version = int(conn.execute("PRAGMA user_version").fetchone()[0])
    if version not in SUPPORTED_VERSIONS:
        raise SeedError("user_version=%d，不在支持范围 %s" % (version, SUPPORTED_VERSIONS))
    if expected_version is not None and version != expected_version:
        raise SeedError("user_version=%d，与 --expected-version=%d 不符" % (version, expected_version))
    for table in ("dim_knowledge_points", "chapter_knowledge_map"):
        count = int(conn.execute("SELECT COUNT(*) FROM " + table).fetchone()[0])
        if count:
            raise SeedError("%s 已有 %d 行，只接受空表，绝不删除或覆盖" % (table, count))
    return version


def check_chapters(conn: sqlite3.Connection, plan: Plan) -> dict[int, tuple[str, int]]:
    """章节侧校验：id 存在、属于人教A版五册、是节（parent_id 非空）、75 节全覆盖。"""
    used = sorted({chapter_id for chapter_id, _, _ in plan.links})
    placeholders = ", ".join(["?"] * len(used))
    found: dict[int, tuple[str, int]] = {}
    for row in conn.execute(
        "SELECT id, name, textbook_id FROM dim_textbook_chapters WHERE id IN (" + placeholders + ")",
        used,
    ):
        found[int(row[0])] = (str(row[1]), int(row[2]))
    missing = [chapter_id for chapter_id in used if chapter_id not in found]
    if missing:
        raise SeedError("章节 id 不存在：%s" % missing)
    outside = [f"{cid}={found[cid][0]}" for cid in used if found[cid][1] not in TEXTBOOK_IDS]
    if outside:
        raise SeedError("章节不属于人教A版五册（9101–9105）：%s" % "、".join(outside))
    not_section: list[str] = []
    for chapter_id in used:
        row = conn.execute(
            "SELECT parent_id FROM dim_textbook_chapters WHERE id = ?", (chapter_id,)
        ).fetchone()
        if row is None or row[0] is None:
            not_section.append(f"{chapter_id}={found[chapter_id][0]}")
    if not_section:
        raise SeedError("映射目标不是节（parent_id 为空）：%s" % "、".join(not_section))
    book_marks = ", ".join(["?"] * len(TEXTBOOK_IDS))
    sections = {
        int(row[0]): str(row[1])
        for row in conn.execute(
            "SELECT id, name FROM dim_textbook_chapters "
            "WHERE textbook_id IN (" + book_marks + ") AND parent_id IS NOT NULL",
            TEXTBOOK_IDS,
        )
    }
    uncovered = sorted(set(sections) - set(used))
    if uncovered:
        raise SeedError(
            "人教A版有 %d 节未被任何知识点覆盖：%s"
            % (len(uncovered), "、".join("%d=%s" % (cid, sections[cid]) for cid in uncovered))
        )
    return found


def backup_database(db: Path, backup_dir: Path) -> Path:
    """sqlite3 backup API 落一份一致性备份，文件名带时间戳，不覆盖旧备份。"""
    backup_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    target = backup_dir / ("%s.bak-knowledge-dict-%s" % (db.name, stamp))
    suffix = 1
    while target.exists():
        target = backup_dir / ("%s.bak-knowledge-dict-%s-%d" % (db.name, stamp, suffix))
        suffix += 1
    source = connect_readonly(db)
    sink = sqlite3.connect(str(target))
    try:
        source.backup(sink)
    finally:
        sink.close()
        source.close()
    return target


def insert_plan(conn: sqlite3.Connection, plan: Plan) -> dict[str, int]:
    """父在子前逐行参数化插入，返回 code → id。"""
    cursor = conn.cursor()
    ids: dict[str, int] = {}
    for row in plan.rows:
        parent_id = None if row.parent_code is None else ids[row.parent_code]
        initials, full = pinyin_pair(row.name)
        cursor.execute(
            "INSERT INTO dim_knowledge_points "
            "(name, code, sort_order, subject_id, parent_id, initials, pinyin) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (row.name, row.code, row.sort_order, SUBJECT_ID, parent_id, initials, full),
        )
        ids[row.code] = int(cursor.lastrowid)
    for chapter_id, code, order in plan.links:
        cursor.execute(
            "INSERT INTO chapter_knowledge_map "
            "(chapter_id, knowledge_point_id, sort_order) VALUES (?, ?, ?)",
            (chapter_id, ids[code], order),
        )
    return ids


def collect_counts(conn: sqlite3.Connection) -> dict[str, int]:
    """写后核对用的六个数字：全部从库里现算，不信内存账。"""
    total = int(
        conn.execute("SELECT COUNT(*) FROM dim_knowledge_points WHERE subject_id = ?", (SUBJECT_ID,))
        .fetchone()[0]
    )
    top = int(
        conn.execute(
            "SELECT COUNT(*) FROM dim_knowledge_points WHERE subject_id = ? AND parent_id IS NULL",
            (SUBJECT_ID,),
        ).fetchone()[0]
    )
    subs = int(
        conn.execute(
            "SELECT COUNT(*) FROM dim_knowledge_points WHERE subject_id = ? AND parent_id IN "
            "(SELECT id FROM dim_knowledge_points WHERE subject_id = ? AND parent_id IS NULL)",
            (SUBJECT_ID, SUBJECT_ID),
        ).fetchone()[0]
    )
    leaf_ids = (
        "SELECT id FROM dim_knowledge_points WHERE subject_id = ? AND parent_id IN "
        "(SELECT id FROM dim_knowledge_points WHERE parent_id IS NOT NULL)"
    )
    links = int(
        conn.execute(
            "SELECT COUNT(*) FROM chapter_knowledge_map WHERE knowledge_point_id IN (" + leaf_ids + ")",
            (SUBJECT_ID,),
        ).fetchone()[0]
    )
    mapped_leaves = int(
        conn.execute(
            "SELECT COUNT(DISTINCT knowledge_point_id) FROM chapter_knowledge_map "
            "WHERE knowledge_point_id IN (" + leaf_ids + ")",
            (SUBJECT_ID,),
        ).fetchone()[0]
    )
    covered = int(conn.execute("SELECT COUNT(DISTINCT chapter_id) FROM chapter_knowledge_map").fetchone()[0])
    return {
        "total": total,
        "modules": top,
        "subs": subs,
        "leaves": total - top - subs,
        "links": links,
        "mapped_leaves": mapped_leaves,
        "covered": covered,
    }


def assert_counts(counts: dict[str, int], expected_links: int, expected_sections: int) -> None:
    """事务内自检：任一数字不符即抛错回滚。"""
    checks = (
        ("总行数", counts["total"], EXPECTED_TOTAL),
        ("顶层模块", counts["modules"], EXPECTED_MODULES),
        ("小模块", counts["subs"], EXPECTED_SUBS),
        ("知识点叶子", counts["leaves"], EXPECTED_LEAVES),
        ("映射行数", counts["links"], expected_links),
        ("挂到至少一节的叶子", counts["mapped_leaves"], EXPECTED_LEAVES),
        ("被覆盖的节", counts["covered"], expected_sections),
    )
    bad = ["%s=%d（期望 %d）" % (name, actual, want) for name, actual, want in checks if actual != want]
    if bad:
        raise SeedError("写后自检不符：" + "；".join(bad))


def section_rows(conn: sqlite3.Connection) -> dict[int, str]:
    book_marks = ", ".join(["?"] * len(TEXTBOOK_IDS))
    return {
        int(row[0]): str(row[1])
        for row in conn.execute(
            "SELECT id, name FROM dim_textbook_chapters "
            "WHERE textbook_id IN (" + book_marks + ") AND parent_id IS NOT NULL ORDER BY id",
            TEXTBOOK_IDS,
        )
    }


def module_distribution(conn: sqlite3.Connection) -> list[tuple[str, int, int]]:
    """大模块 → （小模块数, 叶子数），只做两次单表聚合。"""
    subs = {
        str(row[0]): int(row[1])
        for row in conn.execute(
            "SELECT p.code, COUNT(*) FROM dim_knowledge_points c "
            "JOIN dim_knowledge_points p ON p.id = c.parent_id "
            "WHERE c.subject_id = ? AND p.parent_id IS NULL GROUP BY p.code",
            (SUBJECT_ID,),
        )
    }
    leaves = {
        str(row[0]): int(row[1])
        for row in conn.execute(
            "SELECT p.code, COUNT(*) FROM dim_knowledge_points l "
            "JOIN dim_knowledge_points s ON s.id = l.parent_id "
            "JOIN dim_knowledge_points p ON p.id = s.parent_id "
            "WHERE l.subject_id = ? GROUP BY p.code",
            (SUBJECT_ID,),
        )
    }
    return [(code, subs.get(code, 0), leaves.get(code, 0)) for code in sorted(subs)]


def write_report(
    path: Path,
    db: Path,
    backup: Path,
    version: int,
    counts: dict[str, int],
    sections: dict[int, str],
    modules: tuple[Module, ...],
) -> None:
    """人可读的 Markdown 报告：总量、分布、逐个知识点对照的节、抽查入口。"""
    stamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    conn = connect_readonly(db)
    try:
        distribution = module_distribution(conn)
        covered = covered_sections(conn)
    finally:
        conn.close()
    total_sections = len(sections)
    lines: list[str] = [
        "# 高中数学知识点字典播种报告（人教A版）",
        "",
        "- 库文件：`%s`" % db,
        "- 备份文件：`%s`" % backup,
        "- 写入时间：%s（本机本地钟）" % stamp,
        "- `PRAGMA user_version`：%d · `subject_id`：%d" % (version, SUBJECT_ID),
        "- 拼音：%s"
        % (
            "与插件 bank_engine/pinyin.py 的 pinyin_pair 同源"
            if pinyin_ready()
            else "拼音参考不可用，initials / pinyin 落空串"
        ),
        "",
        "## 1. 总量",
        "",
        "| 项 | 实测 | 期望 |",
        "|---|---|---|",
        "| 知识点总行数 | %d | %d |" % (counts["total"], EXPECTED_TOTAL),
        "| 顶层大模块 | %d | %d |" % (counts["modules"], EXPECTED_MODULES),
        "| 小模块 | %d | %d |" % (counts["subs"], EXPECTED_SUBS),
        "| 知识点叶子 | %d | %d |" % (counts["leaves"], EXPECTED_LEAVES),
        "| 章节映射行数 | %d | — |" % counts["links"],
        "| 挂到至少一节的叶子 | %d | %d |" % (counts["mapped_leaves"], EXPECTED_LEAVES),
        "| 人教A版节总数 | %d | 75 |" % total_sections,
        "| 被覆盖的节 | %d | %d |" % (counts["covered"], total_sections),
        "| 未被覆盖的节 | %d | 0 |" % (total_sections - counts["covered"]),
        "| 未挂章节的知识点 | %d | 0 |" % (EXPECTED_LEAVES - counts["mapped_leaves"]),
        "",
        "## 2. 模块分布",
        "",
        "| 模块 | 小模块 | 知识点 |",
        "|---|---|---|",
    ]
    for code, sub_count, leaf_count in distribution:
        lines.append("| %s | %d | %d |" % (code, sub_count, leaf_count))
    uncovered = sorted(set(sections) - covered)
    lines += ["", "## 3. 未覆盖的节", "", "无（0 条）。" if not uncovered else "、".join(
        "%d=%s" % (cid, sections[cid]) for cid in uncovered
    ), "", "## 4. 知识点与教材节对照", ""]
    for module_index, module in enumerate(modules):
        lines.append("### %s %s" % (module_codes(module_index), module.name))
        lines.append("")
        for sub_index, sub in enumerate(module.subs):
            lines.append("- **%s**" % sub.name)
            for leaf in sub.leaves:
                names = "；".join("%s（%d）" % (sections.get(cid, "缺失"), cid) for cid in leaf.chapter_ids)
                lines.append("  - %s → %s" % (leaf.name, names))
        lines.append("")
    lines += [
        "## 5. 抽查入口",
        "",
        "```sql",
        "-- 总量与层级",
        "SELECT COUNT(*) FROM dim_knowledge_points WHERE subject_id = 2;",
        "SELECT COUNT(*) FROM dim_knowledge_points WHERE subject_id = 2 AND parent_id IS NULL;",
        "SELECT COUNT(*) FROM chapter_knowledge_map;",
        "-- 某知识点挂了哪些节",
        "SELECT k.name, c.name FROM chapter_knowledge_map m",
        "  JOIN dim_knowledge_points k ON k.id = m.knowledge_point_id",
        "  JOIN dim_textbook_chapters c ON c.id = m.chapter_id",
        " WHERE k.code = 'math.M03.S02.K01' ORDER BY c.id;",
        "-- 未被任何知识点覆盖的节（应为 0 行）",
        "SELECT c.id, c.name FROM dim_textbook_chapters c",
        " WHERE c.textbook_id IN (9101, 9102, 9103, 9104, 9105) AND c.parent_id IS NOT NULL",
        "   AND NOT EXISTS (SELECT 1 FROM chapter_knowledge_map m WHERE m.chapter_id = c.id);",
        "```",
        "",
        "- 接口：`GET /api/bank/engine/knowledge-points?subject_id=2&q=导数&limit=20`"
        "（返回 code / name / parent_id / initials / pinyin / module_codes）。",
        "- 控制台：题库引擎 → 字典 → 知识点，应能看到 15 个顶层模块逐级展开。",
        "",
    ]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines), encoding="utf-8")


def covered_sections(conn: sqlite3.Connection) -> set[int]:
    return {int(row[0]) for row in conn.execute("SELECT DISTINCT chapter_id FROM chapter_knowledge_map")}


def parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="高中数学知识点三级字典一次性播种（人教A版）")
    parser.add_argument("--db", type=Path, default=DEFAULT_DB, help="题库 SQLite 路径")
    parser.add_argument("--confirm", action="store_true", help="确认写库；不传只做 dry-run 校验")
    parser.add_argument("--expected-version", type=int, default=None, help="要求 user_version 等于该值")
    parser.add_argument("--backup-dir", type=Path, default=DEFAULT_BACKUP_DIR, help="备份目录")
    parser.add_argument("--report", type=Path, default=DEFAULT_REPORT, help="Markdown 报告路径")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, OSError):
        pass
    args = parse_args(argv)
    if not pinyin_ready():
        print("[WARN] 未装载插件 bank_engine/pinyin.py（或它缺 pypinyin）：initials / pinyin 将落空串")
    db: Path = args.db
    if not db.is_file():
        print("[ABORT] 库文件不存在：%s" % db)
        return 1
    try:
        plan = build_plan(MATH_MODULES)
        conn = connect_readonly(db)
        try:
            version = check_database(conn, args.expected_version)
            check_chapters(conn, plan)
            sections = section_rows(conn)
        finally:
            conn.close()
    except SeedError as exc:
        print("[ABORT] %s" % exc)
        return 1
    print("[CHECK] %s · user_version=%d · 章节 %d 节全部覆盖" % (db.name, version, len(sections)))
    print(
        "[CHECK] 计划写入 %d 行（顶层 %d / 小模块 %d / 叶子 %d）+ 映射 %d 行"
        % (len(plan.rows), EXPECTED_MODULES, EXPECTED_SUBS, EXPECTED_LEAVES, len(plan.links))
    )
    if not args.confirm:
        print("[DRY-RUN] 校验通过，未写库；加 --confirm 才会备份并写入。")
        return 0
    try:
        backup = backup_database(db, args.backup_dir)
        print("[BACKUP] %s" % backup)
        conn = sqlite3.connect(str(db))
        conn.isolation_level = None
        conn.execute("PRAGMA busy_timeout = 30000")
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("BEGIN IMMEDIATE")
        try:
            insert_plan(conn, plan)
            assert_counts(collect_counts(conn), len(plan.links), len(sections))
            conn.execute("COMMIT")
        except BaseException:
            conn.execute("ROLLBACK")
            raise
        finally:
            conn.close()
    except SeedError as exc:
        print("[ABORT] %s（已回滚，库未改动）" % exc)
        return 1
    except sqlite3.Error as exc:
        print("[ABORT] 数据库错误：%s（已回滚，库未改动）" % exc)
        return 1
    conn = connect_readonly(db)
    try:
        counts = collect_counts(conn)
        sections = section_rows(conn)
    finally:
        conn.close()
    print(
        "[DONE] 总行数 %d（顶层 %d / 小模块 %d / 叶子 %d）· 映射 %d 行 · "
        "挂到至少一节的叶子 %d · 覆盖节 %d/%d"
        % (
            counts["total"],
            counts["modules"],
            counts["subs"],
            counts["leaves"],
            counts["links"],
            counts["mapped_leaves"],
            counts["covered"],
            len(sections),
        )
    )
    write_report(args.report, db, backup, version, counts, sections, MATH_MODULES)
    print("[REPORT] %s" % args.report)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
