"""SQLite 连接与结构自举。

结构版本写入 ``PRAGMA user_version``。任何后续迁移都必须在这里按版本递增，
并在改动结构前生成可验证备份（见 docs/AGENTS.md 第 4 节）。

v1 → v2：difficulty 的 CHECK 由 basic/medium/hard/novel 改为 L1/L2/L3/L4
（app/core/question_contract.py 2.0 的连带项）。SQLite 不能就地改 CHECK，因此走
「备份 → 建新表 → 按映射搬值 → 换名 → 校验行数」的重建路径。
"""

from __future__ import annotations

import os
import sqlite3
import uuid
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

from app.core.config import DATABASE_FILENAME, settings
from app.core.contract import LEGACY_DIFFICULTY

SCHEMA_VERSION = 2

# 等锁口径只留一处：连接 timeout 与 PRAGMA busy_timeout 必须同值，
# 避免 sqlite3.connect(timeout=10) 被后面的 busy_timeout=5000 悄悄改短。
BUSY_TIMEOUT_SECONDS = 10.0
BUSY_TIMEOUT_MS = int(BUSY_TIMEOUT_SECONDS * 1000)

_QUESTIONS_TABLE_V2 = """
CREATE TABLE {target} (
    id              TEXT PRIMARY KEY,
    schema_version  TEXT NOT NULL,
    type            TEXT NOT NULL CHECK (
        type IN ('single_choice','multiple_choice','fill_blank','solution','proof')
    ),
    stem            TEXT NOT NULL,
    options_json    TEXT,
    answer_json     TEXT,
    solution        TEXT,
    difficulty      TEXT NOT NULL CHECK (
        difficulty IN ('L1','L2','L3','L4')
    ),
    tags_json       TEXT,
    taxonomy_json   TEXT,
    source_json     TEXT,
    images_json     TEXT,
    extensions_json TEXT,
    status          TEXT NOT NULL CHECK (
        status IN ('draft','published','archived')
    ),
    revision        INTEGER NOT NULL CHECK (revision >= 1),
    author          TEXT,
    created_at      TEXT NOT NULL,
    updated_at      TEXT NOT NULL
);
"""

_QUESTIONS_INDEXES = (
    "CREATE INDEX IF NOT EXISTS idx_questions_created_at ON questions (created_at DESC, id DESC);",
    "CREATE INDEX IF NOT EXISTS idx_questions_type ON questions (type);",
    "CREATE INDEX IF NOT EXISTS idx_questions_difficulty ON questions (difficulty);",
    "CREATE INDEX IF NOT EXISTS idx_questions_status ON questions (status);",
)

_DDL = (
    _QUESTIONS_TABLE_V2.format(target="questions"),
    *_QUESTIONS_INDEXES,
    """CREATE TABLE IF NOT EXISTS question_tombstones (
    id         TEXT PRIMARY KEY,
    deleted_at TEXT NOT NULL
);
""",
)

# 旧表搬到新表时难度按契约 2.0 的映射改值；映射外的脏值原样搬，
# 由新表 CHECK 挡下并让整次迁移回滚——宁可拒绝打开，不悄悄编造难度。
_MIGRATE_COLUMNS = (
    "id", "schema_version", "type", "stem", "options_json", "answer_json", "solution",
    "difficulty", "tags_json", "taxonomy_json", "source_json", "images_json",
    "extensions_json", "status", "revision", "author", "created_at", "updated_at",
)


def database_path() -> Path:
    return Path(settings.data_dir) / DATABASE_FILENAME


def connect() -> sqlite3.Connection:
    path = database_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(path, timeout=BUSY_TIMEOUT_SECONDS)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys = ON")
    con.execute(f"PRAGMA busy_timeout = {BUSY_TIMEOUT_MS}")
    return con


def run_statements(con: sqlite3.Connection, statements) -> None:
    """逐句 ``execute``，不用 ``executescript``。

    ``executescript`` 会先把挂起的事务隐式提交——本机制品（Python 3.14.6）实测：
    ``BEGIN IMMEDIATE`` 之后调它，``in_transaction`` 立刻变 False，尾部的 ``rollback``
    空转。于是建库/表结构升级失败时，会留下「结构已改、``user_version`` 还是旧值」的半套库，
    下一次启动再按旧版本跑一遍迁移就直接打不开。逐句执行不提交，整段仍在同一个事务里。
    """
    for statement in statements:
        con.execute(statement)


@contextmanager
def transaction() -> Iterator[sqlite3.Connection]:
    con = connect()
    try:
        con.execute("BEGIN IMMEDIATE")
        yield con
        con.commit()
    except BaseException:
        con.rollback()
        raise
    finally:
        con.close()


def _backup_is_sound(path: Path) -> bool:
    """旧备份还能不能算备份：非空、SQLite 自检通过且确实装了表。"""
    try:
        if not path.is_file() or path.stat().st_size == 0:
            return False
    except OSError:
        return False
    con: sqlite3.Connection | None = None
    try:
        con = sqlite3.connect(path)
        verdict = con.execute("PRAGMA quick_check").fetchone()
        if not verdict or verdict[0] != "ok":
            return False
        tables = con.execute(
            "SELECT COUNT(*) FROM sqlite_master WHERE type = 'table'").fetchone()[0]
        return int(tables) > 0
    except sqlite3.Error:
        return False
    finally:
        if con is not None:
            con.close()


def _backup_before_migration(path: Path) -> Path:
    stamp = Path(str(path) + ".pre-v2.bak")
    if _backup_is_sound(stamp):
        return stamp
    # 旧 .bak 缺失、空文件或损坏都不算备份：先写同目录临时文件，再用 os.replace
    # 原子替换，失败时只清理临时文件，绝不让半截内容顶着 .bak 的名字留在磁盘上。
    tmp = stamp.with_name(f".{stamp.name}.{uuid.uuid4().hex}.tmp")
    con = sqlite3.connect(path, timeout=BUSY_TIMEOUT_SECONDS)
    try:
        con.execute(f"PRAGMA busy_timeout = {BUSY_TIMEOUT_MS}")
        con.commit()
        target = sqlite3.connect(tmp)
        try:
            con.backup(target)
        finally:
            target.close()
        os.replace(tmp, stamp)
    except BaseException:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass
        raise
    finally:
        con.close()
    return stamp


def _migrate_v1_to_v2(con: sqlite3.Connection, path: Path) -> None:
    _backup_before_migration(path)
    before = int(con.execute("SELECT COUNT(*) FROM questions").fetchone()[0])
    case = "CASE difficulty " + " ".join(
        f"WHEN '{legacy}' THEN '{level}'" for legacy, level in LEGACY_DIFFICULTY.items()
    ) + " ELSE difficulty END"
    columns = ", ".join(_MIGRATE_COLUMNS)
    con.execute(_QUESTIONS_TABLE_V2.format(target="questions__v2"))
    con.execute(
        f"INSERT INTO questions__v2 ({columns}) "
        f"SELECT id, '2.0', type, stem, options_json, answer_json, solution, {case}, "
        "tags_json, taxonomy_json, source_json, images_json, extensions_json, status, "
        "revision, author, created_at, updated_at FROM questions"
    )
    moved = int(con.execute("SELECT COUNT(*) FROM questions__v2").fetchone()[0])
    if moved != before:
        raise RuntimeError(f"难度口径迁移行数不符：搬 {moved} 行，原表 {before} 行，已回滚。")
    con.execute("DROP TABLE questions")
    con.execute("ALTER TABLE questions__v2 RENAME TO questions")
    run_statements(con, _QUESTIONS_INDEXES)


def init_db() -> None:
    """幂等建库；拒绝打开高于当前程序支持版本的数据库。

    建表与迁移全程放在一个显式 ``BEGIN IMMEDIATE`` 事务里：Python sqlite3 的
    默认模式下 DDL 会自动提交，不显式开事务时迁移中途失败，``CREATE TABLE
    questions__v2`` 等结构已经落盘，``rollback`` 回滚不掉，下次启动再跑同一
    迁移就会撞上 ``already exists``，库永久打不开。PRAGMA（journal_mode /
    busy_timeout / foreign_keys）仍在事务外设置：``journal_mode`` 在事务内改
    会失败或被忽略。
    """

    con = connect()
    try:
        try:
            con.execute("PRAGMA journal_mode = WAL")
        except sqlite3.Error:
            # 只读或网络文件系统可能不支持 WAL，单机回退到默认日志模式。
            pass

        con.execute("BEGIN IMMEDIATE")
        version = int(con.execute("PRAGMA user_version").fetchone()[0])
        if version > SCHEMA_VERSION:
            raise RuntimeError(
                f"数据库结构版本 {version} 高于程序支持的 {SCHEMA_VERSION}，请升级程序或恢复备份。"
            )
        if version < 1:
            run_statements(con, _DDL)
        elif version == 1:
            _migrate_v1_to_v2(con, database_path())
        if version != SCHEMA_VERSION:
            con.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
        con.commit()
    except BaseException:
        con.rollback()
        raise
    finally:
        con.close()
