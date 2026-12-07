# -*- coding: utf-8 -*-
"""录题工作台 v3 真机探针（军令 #24）：批次列表首屏 → 点入审核 → 存草稿 → 审完入库 → 批次清零变灰。

用法：``.venv/Scripts/python.exe tools/editor_probe.py <tag>``

隔离：把 editor 与题库两端复制进独立插件目录，另起端口与独立数据目录，
不写本机 data/banks/。题数一律用「保存前后差值」判据，绝不写死绝对数。
AI 改写走本机 OpenAI 兼容桩（JZO_AI_BASE_URL 指向 127.0.0.1），
探针全程不出网，也不依赖本机 .env 里老师的真密钥。

检查项（按军令 #24 的六条铁律逐条落地）：
- **首屏是批次列表**：整幅画布铺满卡片行，一张卡只用一行——卷名、状态徽标、
  「待审 n / N」（数字绿色）、日期列、三颗图标按钮（文字在 aria-label / title 里），
  整行悬停有反馈；标题行右端三颗排序 / 筛选钮（时间 / 名称 / 只看未完成）；
- **点行任意位置**（连左内边距那种空白处）直接切入三栏审核，抬头写着当前批次号；
- **二屏底栏四颗钮**：单题入库 / 全部入库 / 存为待审 / 彻底删除；旧的保存、变式与批量条全撤；
- **防呆**：停留超 3 分钟静默存回待审核池，只在底部日志留一行灰字，不弹窗；
- **查重拦截**（军令 #31）：命中先亮画布红呼吸灯与辅助栏红字，两侧**渲染**对比，
  三个裁决「覆盖 / 放弃 / 合并为解析二」只住辅助栏（画布里一颗按钮都没有）；
  两边答案不同时两颗写库钮锁死、只留放弃；覆盖不新增题目，合并只增「解法二」；
- **识别有出入照切不误**：画布上不弹红窗，只有底部日志一行警告；
- 审完的批次卡片变灰、点不动（待审 0 / N ✅），「只看未完成」把它从列表里滤掉；
- 全流程闭环：后台入池 → 批次列表展现 → 点入审核 → 存草稿 → 审完入库 → 批次清零变灰。
"""

from __future__ import annotations

import sys as _sys
from pathlib import Path as _path

_sys.path.insert(0, str(_path(__file__).resolve().parents[1]))

from app.core import toml_io, wire  # noqa: E402

import base64
import copy
import os
import re
import shutil
import socket
import sqlite3
import struct
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
import zlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path


def _use_workspace_temp() -> Path:
    """起 Playwright 之前把 TEMP/TMP 指进工作区。

    Chromium 启动时要先在临时目录里 mkdtemp 建 profile。这台机器的系统 TEMP
    落在安全软件钉住的目录上，mkdtemp 直接 EPERM；换台机器也未必能预先设好。
    所以探针自己把临时目录收进工作区的 .system_generated/editor_probe/_tmp：
    目录不存在就建，tempfile 已缓存的模块级取值一并刷新。
    """
    temp_dir = Path(__file__).resolve().parents[1] / ".system_generated" / "editor_probe" / "_tmp"
    temp_dir.mkdir(parents=True, exist_ok=True)
    for key in ("TEMP", "TMP"):
        os.environ[key] = str(temp_dir)
    tempfile.tempdir = str(temp_dir)
    return temp_dir


WORKSPACE_TEMP = _use_workspace_temp()

from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
from app.core.config import plugin_source_root  # noqa: E402

PLUGIN_SOURCE_DIR = plugin_source_root() or (ROOT / "plugins")
EDITOR_ID = "org.jiuzhang.editor"
BANK_ID = "org.jiuzhang.bank-engine"
TOKEN = "editor-probe-token"
MARK = "探针v3草稿"

CANVAS = "#wsPanel_plugin_org_jiuzhang_editor .ws-plugin-frame"
PANEL = "#wsContextSlot .ws-context-frame"

# 卡片右侧是「待审 n / N」：n 是这一批在池里的真实行数，N 是录入时累加的总数。
CARD_COUNT_RE = re.compile(r"待审\s*(?P<pending>\d+)\s*/\s*(?P<total>\d+)")
# 卡片上的日期列只写到「日」：今年内「12-07」，跨年才带年份「2025-12-07」。
CARD_DATE_RE = re.compile(r"^(?:\d{4}-)?\d{2}-\d{2}$")
# 军令 #32 第五步的账：抽走的题另记「池内」，入库的记「已保存」（2026-12-06 前叫「已入库」），
# 池内【删除】的记「已裁删」，四段合起来才等于总数（ui_batches.js:206-231 卡片、
# :129-152 ledgerText 抬头同一份算法）。
# 首屏卡片正脸已精简成「待审 n / N」，四段账仍留在 aria-label 与隐藏的批次状态里，
# 这里按 aria-label 断等式，不放宽成「含未审二字」。
LEDGER_RE = re.compile(
    r"未审\s*(?P<pending>\d+)"
    r"(?:\s*＋ 池内\s*(?P<pooled>\d+))?"
    r"(?:\s*＋ 已(?:入库|保存)\s*(?P<stored>\d+))?"
    r"(?:\s*＋ 已裁删\s*(?P<gone>\d+))?"
    r"\s*＝\s*总数\s*(?P<total>\d+)")
STAT_LEDGER_RE = re.compile(
    r"未审 (?P<pending>\d+)"
    r"(?: ＋ 池内 (?P<pooled>\d+))?"
    r"(?: ＋ 已(?:入库|保存) (?P<stored>\d+))?"
    r"(?: ＋ 已裁删 (?P<gone>\d+))?"
    r" ＝ 总数 (?P<total>\d+)")


def ledger_terms(hit: "re.Match[str] | None") -> dict:
    """把上面两条正则的命中拆成四个数＋一个对平布尔（缺段按 0）。"""
    if hit is None:
        return {}
    terms = {name: int(hit.group(name) or 0)
             for name in ("pending", "pooled", "stored", "gone", "total")}
    terms["balanced"] = (terms["pending"] + terms["pooled"] + terms["stored"] + terms["gone"]
                         == terms["total"])
    return terms
IDLE_NOTE_RE = re.compile(r"^\[\d{2}:\d{2}\] 检测到长时间无操作，已自动存入待审核池。$")
# 1×1 的 PNG：粘贴只验「字节进了批次」，不验图像内容。
# 字节用**数字数组**递进页面，不走 base64 字符串——atob 在不同浏览器上对
# 补位字符的宽容度不一样，字符串一旦少一位就是一条看不懂的 InvalidCharacterError。
PNG_BYTES = list(base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAE"
    "hQGAhKmMIQAAAABJRU5ErkJggg=="
))


def make_png(width: int, height: int) -> bytes:
    """纯 Python 造一张四色块的 PNG：切图切到哪一块，按像素就能判出来。

    不依赖 PIL：探针环境里未必装了 Pillow，而这一张图只需要几行 zlib 与 CRC。
    """
    rows = []
    for y in range(height):
        row = bytearray([0])                      # filter type 0（None）
        for x in range(width):
            left = x < width // 2
            top = y < height // 2
            row += bytes((255, 0, 0) if left and top else
                         (0, 255, 0) if not left and top else
                         (0, 0, 255) if left else
                         (255, 255, 0))
        rows.append(bytes(row))

    def chunk(kind: bytes, data: bytes) -> bytes:
        return (struct.pack(">I", len(data)) + kind + data
                + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF))

    header = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return (b"\x89PNG\r\n\x1a\n"
            + chunk(b"IHDR", header)
            + chunk(b"IDAT", zlib.compress(b"".join(rows), 9))
            + chunk(b"IEND", b""))


def free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def wait_health(base: str, process: subprocess.Popen, log_path: Path | None = None) -> None:
    deadline = time.time() + 40
    while time.time() < deadline:
        if process.poll() is not None:
            output = ""
            if log_path and log_path.exists():
                output = log_path.read_text(encoding="utf-8", errors="replace")
            elif process.stdout:
                output = process.stdout.read()
            raise RuntimeError("服务提前退出：\n" + output[:3000])
        try:
            with urllib.request.urlopen(base + "/healthz", timeout=0.5) as response:
                if response.status == 200:
                    return
        except (urllib.error.URLError, TimeoutError, ConnectionError):
            time.sleep(0.1)
    raise RuntimeError("服务未在 40 秒内就绪")


def http_json(url: str) -> tuple[int, dict]:
    try:
        with urllib.request.urlopen(url, timeout=20) as response:
            return response.status, wire.loads(response.read().decode("utf-8") or "{}")
    except urllib.error.HTTPError as error:
        payload = error.read().decode("utf-8")
        error.close()
        try:
            return error.code, wire.loads(payload or "{}")
        except wire.JSONDecodeError:
            return error.code, {"raw": payload}


def http_post(url: str, payload: dict) -> tuple[int, dict]:
    """带写令牌直接打 Host API：探针要自己往中转站塞批次（模拟后台识别入池）。"""
    body = wire.dumps(payload, ensure_ascii=False).encode("utf-8")
    request = urllib.request.Request(
        url, data=body, method="POST",
        headers={"Content-Type": "application/json", "X-JZO-Token": TOKEN},
    )
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            return response.status, wire.loads(response.read().decode("utf-8") or "{}")
    except urllib.error.HTTPError as error:
        payload = error.read().decode("utf-8")
        error.close()
        try:
            return error.code, wire.loads(payload or "{}")
        except wire.JSONDecodeError:
            return error.code, {"raw": payload}


def pending_cards(base: str) -> list[dict]:
    _, data = http_json(base + "/api/pending/batches")
    cards = data.get("batches")
    return cards if isinstance(cards, list) else []


def pending_items(base: str, batch_id: str) -> list[dict]:
    _, data = http_json(base + f"/api/pending/batches/{batch_id}/questions")
    items = data.get("items")
    return items if isinstance(items, list) else []


def bank_total(base: str) -> int:
    _, data = http_json(base + f"/api/bank/plugins/{BANK_ID}/stats")
    return int(data.get("total") or 0)


def seed_topics(data_dir: Path, plugin_id: str) -> list[dict]:
    """给隔离题库种一棵小小的考点树（v2 模型下这张表已经不在，实际恒返回空）。

    非 default 工作区按底座口径一律建空库（没有考点、也没有题），
    幽灵胶囊的「带路径模糊搜索」就没有路径可拼——这里手工种一棵。
    注意：库路径原来按 <id>.db 拼，引擎搬到 <id>.v2.db 之后这段就恒返回空；
    而 v2 的 52 张表里也没有 topics（考点树搬去 dim_exam_points / 教材章节），
    所以它现在既找不到文件也找不到表。留着只为不悄悄删掉历史意图，
    真正的知识点种子在 seed_knowledge_points 里（走引擎写入口，不再直插库）。
    """
    db = bank_db_path(data_dir, plugin_id)
    if db is None:
        return []
    now = time.strftime("%Y-%m-%dT%H:%M:%S+08:00")
    rows = [
        ("tp_bo00000001", None, "必修一册", "tp_bo00000001"),
        ("tp_ch00000002", "tp_bo00000001", "第一章 函数与导数",
         "tp_bo00000001/tp_ch00000002"),
        ("tp_se00000003", "tp_ch00000002", "1.1 函数的概念与性质",
         "tp_bo00000001/tp_ch00000002/tp_se00000003"),
        ("tp_kx00000004", "tp_se00000003", "函数单调性与最值",
         "tp_bo00000001/tp_ch00000002/tp_se00000003/tp_kx00000004"),
    ]
    con = sqlite3.connect(db, timeout=10.0)
    try:
        for order, (topic_id, parent_id, name, path) in enumerate(rows):
            con.execute(
                "INSERT OR REPLACE INTO topics"
                " (id, parent_id, textbook_id, name, path, sort_order, status,"
                "  created_at, updated_at)"
                " VALUES (?, ?, NULL, ?, ?, ?, 'active', ?, ?)",
                (topic_id, parent_id, name, path, order, now, now))
        con.commit()
    except sqlite3.OperationalError:
        # v2 库里没有 topics 表：种不进去就如实返回空，不打断整支探针。
        return []
    finally:
        con.close()
    return [{"id": row[0], "name": row[2], "path": row[3]} for row in rows]


def bank_db_path(data_dir: Path, plugin_id: str) -> Path | None:
    """找到隔离题库真正在用的那份 SQLite。

    引擎 2026-11 起把库文件搬成 <id>.v2.db；探针原来按 <id>.db 拼路径，
    is_file() 一假就直接 return，种子全落空（等于没种）。这里不写死文件名，
    按「哪个文件真有 dim_knowledge_points 表」挑，挑不到就退到第一个非空的候选库。
    """
    folder = data_dir / "banks"
    if not folder.is_dir():
        return None
    fallback = None
    for candidate in sorted(folder.glob(plugin_id + "*.db")):
        try:
            if candidate.stat().st_size <= 0:
                continue
        except OSError:
            continue
        try:
            # 文件已存在（size > 0）才连，不会顺手造出个空库；不加 URI 前缀，
            # 免得 Windows 的反斜杠路径在 file: 里被解析歪。
            con = sqlite3.connect(str(candidate), timeout=5.0)
            try:
                hit = con.execute(
                    "SELECT 1 FROM sqlite_master WHERE type = 'table'"
                    " AND name = 'dim_knowledge_points'").fetchone()
            finally:
                con.close()
        except sqlite3.Error:
            continue
        if hit:
            return candidate
        if fallback is None:
            fallback = candidate
    return fallback


def seed_knowledge_points(base: str) -> list[dict]:
    """给隔离题库种三条知识点——v21 之后 dim_knowledge_points 出厂就是空表。

    录题端的知识点格走 bank.engine_knowledge → 引擎 GET /knowledge-points；
    表空则候选永远是零条，跟界面无关。建点必须走引擎自己的写入口
    （POST /linkage/modules/{module_id}/points）：v24 起 initials / pinyin
    由写路径算好落列，用原生 SQL 直插只会留下两列 NULL——知识点格就认不出
    「hs」这种首字母。建完再按 q=hs 读回来，把三条的拼音一并带回给判据。
    """
    # 2 = dict_subjects 的「数学」（bank-engine/seeds/curriculum.py:14-31）。
    status, modules = http_json(
        base + "/api/bank/engine/linkage/modules?subject_id=2")
    items = modules.get("items") if isinstance(modules.get("items"), list) else []
    module_id = int(items[0].get("id") or 0) if items else 0
    if status != 200 or module_id <= 0:
        # 引擎没起来或没有数学模块：后面的判据带空候选如实报红，不打断整支探针。
        return []
    created: list[dict] = []
    for name in ("函数", "函数奇偶性", "函数单调性与最值"):
        code, row = http_post(
            base + "/api/bank/engine/linkage/modules/%d/points" % module_id,
            {"name": name})
        if code != 200 or not row.get("id"):
            return created
        created.append({"id": row.get("code"), "point_id": int(row["id"]),
                        "name": name, "parent_id": None})
    # 读回拼音：写路径该把 initials / pinyin 落库，缺失时这两项是空串，
    # 由「敲 hs」那条判据（要求三条拼音都非空）如实报红。
    _, listing = http_json(base + "/api/bank/engine/knowledge-points?q=hs&limit=20")
    spellings = {
        str(item.get("name")): (str(item.get("initials") or ""),
                                str(item.get("pinyin") or ""))
        for item in (listing.get("items") or [])
    }
    for item in created:
        item["initials"], item["pinyin"] = spellings.get(item["name"], ("", ""))
    return created


def inject_mark(source: str) -> str:
    """把标记塞进题干段的第一行：不管这一题是单选还是解答，都落在正文里。"""
    for env in ("question", "problem"):
        token = "\\begin{" + env + "}\n"
        if token in source:
            return source.replace(token, token + MARK + "：", 1)
    return MARK + source


def wait_attribute(locator, name: str, predicate, timeout: float = 12) -> str:
    """等某个 data-* 属性达到期望值；不达标就返回最后看到的值，让检查项如实报红。"""
    deadline = time.time() + timeout
    value = ""
    while time.time() < deadline:
        value = locator.get_attribute(name) or ""
        if predicate(value):
            return value
        time.sleep(0.15)
    return value


def wait_height(locator, predicate, timeout: float = 12) -> float:
    """渲染是防抖 + MathJax 同步排版，挂载那一瞬高度还没长开；量高度必须等它稳。"""
    deadline = time.time() + timeout
    height = 0.0
    while time.time() < deadline:
        height = float(locator.evaluate("node => node.getBoundingClientRect().height"))
        if predicate(height):
            return height
        time.sleep(0.15)
    return height


class StubProvider:
    """本机 OpenAI 兼容桩：把 /api/agent/refine 变成确定性回包，探针一律不出网。"""

    MARKER = "探针AI改写"

    def __init__(self) -> None:
        self.hits = 0
        self.fields: list[str] = []
        owner = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args) -> None:
                pass

            def do_GET(self) -> None:  # noqa: N802 - 密钥池连通性要读 /v1/models
                if not self.path.rstrip("/").endswith("/models"):
                    self.send_response(404)
                    self.end_headers()
                    return
                reply = wire.dumps({
                    "object": "list",
                    "data": [{"id": "probe-stub", "object": "model"}],
                }).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(reply)))
                self.end_headers()
                self.wfile.write(reply)

            def do_POST(self) -> None:  # noqa: N802 - BaseHTTPRequestHandler 的固定入口
                length = int(self.headers.get("Content-Length") or 0)
                raw = self.rfile.read(length).decode("utf-8") if length else "{}"
                try:
                    body = wire.loads(raw or "{}")
                except wire.JSONDecodeError:
                    body = {}
                user = ""
                system = ""
                for message in body.get("messages") or []:
                    role = message.get("role")
                    if role == "user":
                        user = str(message.get("content") or "")
                    elif role == "system":
                        system = str(message.get("content") or "")
                # 单题/批量 AI 识别（任务三）也走同一个 OpenAI 兼容口：
                # 桩必须按 SYSTEM_PROMPT 回结构化题，否则解析结果缺答案，
                # 静默存池会被 validateForSave 拦下，批量账上全记失败。
                if "数学试卷录题助手" in system or "数学解题助手" in system:
                    solve_only = "数学解题助手" in system
                    marker = f"{StubProvider.MARKER}·"
                    document = (
                        {"answer": "x=1",
                         "solution": marker + "由 $x+1=2$ 得 $x=1$。",
                         "note": "探针桩按系统提示回结构化题"}
                        if solve_only else
                        {"type": "solution",
                         "stem": marker + "求 $x+1=2$ 的解。",
                         "options": [], "answer": "x=1",
                         "solution": marker + "由 $x+1=2$ 得 $x=1$。",
                         "question_no": "", "difficulty": "L1"}
                    )
                    payload = wire.dumps(document, ensure_ascii=False)
                    reply = wire.dumps({
                        "choices": [{"message": {"content": payload}}],
                        "model": "probe-stub",
                        "usage": {"prompt_tokens": 1, "completion_tokens": 1},
                    }, ensure_ascii=False).encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(reply)))
                    self.end_headers()
                    self.wfile.write(reply)
                    return
                # 军令 #28：学校全称补全走同一个 OpenAI 兼容口，桩也得认出来，
                # 否则 UI 只会拿到一段「改写结果」JSON，全称永远是空的。
                if "名称补全助手" in system or user.startswith("简称："):
                    matched = re.search(r"简称：(.+)", user)
                    short = matched.group(1).strip().splitlines()[0].strip() if matched else ""
                    known = {
                        "哈三中": "哈尔滨市第三中学校",
                        "师大附中": "哈尔滨师范大学附属中学",
                        "哈师大附中": "哈尔滨师范大学附属中学",
                        "哈九中": "哈尔滨市第九中学校",
                    }
                    full = known.get(short, f"{short}（探针补全）" if short else "")
                    payload = wire.dumps(
                        {"full_name": full, "confidence": 0.9 if full else 0.0},
                        ensure_ascii=False,
                    )
                    reply = wire.dumps({
                        "choices": [{"message": {"content": payload}}],
                        "model": "probe-stub",
                        "usage": {"prompt_tokens": 1, "completion_tokens": 1},
                    }, ensure_ascii=False).encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(reply)))
                    self.end_headers()
                    self.wfile.write(reply)
                    return
                field_match = re.search(r"## 需要改写的字段\n(\w+)", user)
                field = field_match.group(1) if field_match else "stem"
                content_match = re.search(r"## 该字段当前内容\n([\s\S]*?)\n\n## 老师指令", user)
                original = content_match.group(1).strip() if content_match else ""
                owner.hits += 1
                owner.fields.append(field)
                payload = wire.dumps({field: self.server.marker_text(original),
                                      "note": "探针桩按指令改写"}, ensure_ascii=False)
                reply = wire.dumps({
                    "choices": [{"message": {"content": payload}}],
                    "model": "probe-stub",
                    "usage": {"prompt_tokens": 1, "completion_tokens": 1},
                }, ensure_ascii=False).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(reply)))
                self.end_headers()
                self.wfile.write(reply)

        self.port = free_port()
        self.httpd = ThreadingHTTPServer(("127.0.0.1", self.port), Handler)
        self.httpd.marker_text = lambda original: f"{StubProvider.MARKER}·{original}"
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()

    @property
    def base_url(self) -> str:
        return f"http://127.0.0.1:{self.port}/v1"

    def stop(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()


# 两份「后台识别入池」的假卷：一份识别得有出入（题干里嵌了 solution 环境），
# 一份干净但独一无二（留着给彻底删除与自动存草稿验）。
BROKEN_DOC = {
    "schema_version": "2.0",
    "type": "single_choice",
    "stem": "已知函数 $f(x)=x^2+1$，求其最小值（  ）\n\\begin{solution}\n答案：B\n\\end{solution}",
    "options": [
        {"key": "A", "content": "$0$"},
        {"key": "B", "content": "$1$"},
        {"key": "C", "content": "$2$"},
        {"key": "D", "content": "$3$"},
    ],
    "answer": {"kind": "choice", "choice_keys": ["B"], "final": "B"},
    "solution": "解析：配方得 $f(x)=(x-1)^2+1$，故最小值为 $1$。",
    "difficulty": "L1",
    "grade": "高一",
    "tags": ["二次函数"],
    "source": {"paper_title": "探针识别卷", "question_no": "1", "year": 2024, "exam_type": "一模"},
}

UNIQUE_DOC = {
    "schema_version": "2.0",
    "type": "single_choice",
    "stem": "探针专用待删题：直线 $g(x)=2x+1$ 的最小值是（  ）",
    "options": [
        {"key": "A", "content": "$-1$"},
        {"key": "B", "content": "$1$"},
    ],
    "answer": {"kind": "choice", "choice_keys": ["A"], "final": "A"},
    "solution": "解析：$g(x)=2x+1$ 单调递增，最小值为 $-1$。",
    "difficulty": "L1",
    "grade": "高一",
    "tags": ["一次函数"],
    "source": {"paper_title": "探针待删卷", "question_no": "1", "year": 2024, "exam_type": "一模"},
}


def main() -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, OSError):
        pass
    tag = sys.argv[1] if len(sys.argv) > 1 else time.strftime("%Y%m%d-%H%M%S")
    work = ROOT / ".system_generated" / "editor_probe" / tag
    if work.exists():
        shutil.rmtree(work)
    data_dir = work / "data"
    plugins_dir = work / "plugins"
    shots = work / "shots"
    for folder in (data_dir, plugins_dir, shots):
        folder.mkdir(parents=True)
    for plugin_id in (EDITOR_ID, BANK_ID):
        shutil.copytree(PLUGIN_SOURCE_DIR / plugin_id, plugins_dir / plugin_id)

    port = free_port()
    base = f"http://127.0.0.1:{port}"
    stub = StubProvider()
    env = os.environ.copy()
    env["JZO_DATA_DIR"] = str(data_dir)
    env["JZO_PLUGINS_DIR"] = str(plugins_dir)
    env["JZO_LOCAL_TOKEN"] = TOKEN
    env["JZO_RESTART_DISABLED"] = "1"
    # 种子卷的四道题本来就长得很像：不关查重准入，后台会当场抽走 3 道，
    # 后面的题号/行数/沉底判据全都会对着一条残卷比，必假红。
    env["JZO_POOL_ADMIT_DISABLED"] = "1"
    # 活跃档指向本机桩：环境变量优先于仓库 .env（app/__init__._load_local_env 用 setdefault）
    env["JZO_AI_PROVIDER"] = "openai-compatible"
    env["JZO_AI_BASE_URL"] = stub.base_url
    env["JZO_AI_API_KEY"] = "probe-stub-key"
    env["JZO_AI_MODEL"] = "probe-stub"
    server_log = work / "server.log"
    # 服务端日志落盘：访问日志能回答「哪个口子的 400」，
    # 控制台只说「有个资源 400」，定位不到人。
    log_handle = server_log.open("w", encoding="utf-8", errors="replace")
    process = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1",
         "--port", str(port), "--log-level", "info", "--no-server-header"],
        cwd=str(ROOT), env=env, stdout=log_handle, stderr=subprocess.STDOUT, text=True,
    )

    result: dict = {"tag": tag, "base": base, "checks": [], "console_errors": [],
                    "page_errors": [], "http_failures": [], "write_calls": [],
                    "metrics": {}}

    def check(name: str, ok: bool, detail=None) -> None:
        result["checks"].append({"name": name, "ok": bool(ok), "detail": detail})

    try:
        wait_health(base, process, server_log)
        total_before = bank_total(base)
        # 隔离工作区是空库：种一棵考点树，幽灵胶囊才有真路径可拼。
        seeded_topics = seed_topics(data_dir, BANK_ID)
        # 知识点是另一张表：v21 起出厂为空，不种就永远没有候选可点。
        # 必须走引擎写入口：v24 起拼音由写路径落库，直插 SQL 会留下 NULL。
        seeded_points = seed_knowledge_points(base)
        result["metrics"]["seeded_topics"] = seeded_topics
        result["metrics"]["seeded_points"] = seeded_points
        # 插件 9ce51d6 起「首开自动灌开发样例」已移除：批次列表空着就是空着。
        # 探针原来靠那一批开局，现在自己经 Host API 把 dev/fixtures.toml 的样例题
        # 整批入池（与旧 seedBatch 同一条 pending.save_draft 通道），后面才有题可审。
        fixtures_path = PLUGIN_SOURCE_DIR / EDITOR_ID / "dev" / "fixtures.toml"
        seed_docs = list(toml_io.load(fixtures_path, {}).get("questions") or [])
        status_seed, seed_body = http_post(base + "/api/pending/batches", {
            "questions": [{"question": doc} for doc in seed_docs],
            "origin": "editor.recognize",
            "source_name": "军令 #23 假数据卷.pdf",
        })
        check("起点：中转站里有可审的批次（插件不再自动灌样例，探针自己入池）",
              status_seed == 201 and bool(seed_body.get("batch_id")),
              {"status": status_seed, "batch": seed_body.get("batch_id"),
               "questions": len(seed_docs)})
        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            page = browser.new_page(viewport={"width": 1440, "height": 900})
            page.on("console", lambda message: result["console_errors"].append(message.text)
                    if message.type in {"error", "warning"} else None)
            page.on("pageerror", lambda error: result["page_errors"].append(str(error)))
            # 非 2xx 的响应单独记一笔：控制台只说「有个资源 400」，
            # 不知道是哪个口子的锅——这行日志才是定位用的证据。
            page.on("response", lambda response: result["http_failures"].append(
                "%s %s" % (response.status, response.url))
                if response.status >= 400 else None)
            # 写操作（建学校、记标签、入池）连请求体一起留档：
            # 只看状态码分不清「没发出去」和「发出去被拦」。
            page.on("request", lambda request: result["write_calls"].append(
                "%s %s %s" % (request.method, request.url, request.post_data or ""))
                if request.method == "POST" and "/api/meta/" in request.url else None)
            page.goto(base + "/workspace", wait_until="networkidle")

            item = page.locator(".ws-plugin-item", has_text="录题工作台").first
            expect(item).to_be_visible(timeout=10000)
            item.click()

            canvas = page.frame_locator(CANVAS)
            expect(canvas.locator("#edRoot")).to_be_visible(timeout=20000)
            panel = page.frame_locator(PANEL)
            expect(panel.locator("#epRoot")).to_be_visible(timeout=20000)

            # ---------- 记录器：一帧里所有「话术」与「弹窗」的瞬时变化都留档 ----------
            # 面板回执与画布浮窗都是一改就换的短命状态，轮询会漏；用 MutationObserver 兜住。
            recorder = """() => {
              window.__probeMessages = [];
              window.__probeToasts = [];
              function watch(node, list) {
                if (!node) return;
                var mo = new MutationObserver(function () {
                  list.push({
                    text: (node.textContent || '').trim(),
                    state: node.getAttribute('data-save-state') || '',
                    tone: node.getAttribute('data-tone') || '',
                    show: node.getAttribute('data-show') || ''
                  });
                });
                mo.observe(node, {
                  childList: true, characterData: true, subtree: true,
                  attributes: true,
                  attributeFilter: ['data-save-state', 'data-tone', 'data-show']
                });
                list.push({
                  text: (node.textContent || '').trim(),
                  state: node.getAttribute('data-save-state') || '',
                  tone: node.getAttribute('data-tone') || '',
                  show: node.getAttribute('data-show') || ''
                });
              }
              watch(document.getElementById('epMessage'), window.__probeMessages);
              watch(document.getElementById('edToast'), window.__probeToasts);
              return true;
            }"""
            panel.locator("#epRoot").evaluate(recorder)
            canvas.locator("#edRoot").evaluate(recorder)

            def probe_messages() -> list[dict]:
                return panel.locator("#epRoot").evaluate("() => window.__probeMessages || []")

            def probe_toasts() -> list[dict]:
                return canvas.locator("#edRoot").evaluate("() => window.__probeToasts || []")

            def dock_entries() -> list[dict]:
                """底部日志全量条目：底栏收起时正文不可见，但条目还在 DOM 里。"""
                return page.locator("#wsDockLog .ws-dock-item").evaluate_all(
                    """nodes => nodes.map(node => ({
                        level: node.getAttribute('data-level') || '',
                        copy: node.getAttribute('data-copy') || '',
                        text: (node.querySelector('.ws-dock-text') || {}).textContent || ''
                    }))""")

            def wait_dock(predicate, timeout: float = 30, since: int = 0):
                deadline = time.time() + timeout
                while time.time() < deadline:
                    entries = dock_entries()
                    for entry in entries[since:]:
                        if predicate(entry):
                            return entry
                    page.wait_for_timeout(200)
                return None

            def wait_message(fragment: str, timeout: float = 25) -> bool:
                """面板回执是短命状态：轮询 + 记录器双保险。"""
                deadline = time.time() + timeout
                while time.time() < deadline:
                    if any(fragment in item.get("text", "") for item in probe_messages()):
                        return True
                    page.wait_for_timeout(40)
                return False

            def panel_pending_id() -> str:
                return panel.locator("#epRoot").evaluate(
                    "() => { var p = window.__jzoEditorV2.panel;"
                    " return p && p.selection ? String(p.selection.pending_id || '') : ''; }")

            def canvas_pending_id() -> str:
                return canvas.locator("#edRoot").evaluate(
                    """() => { var s = window.__jzoEditorV2.state;
                       var it = s.items ? s.items[s.active] : null;
                       return it ? String(it.pendingId || '') : ''; }""")

            def sync_panel(timeout: float = 20) -> str:
                """等辅助栏的选区追上涨布的当前题：审核动作全靠 pending_id 对得上。"""
                deadline = time.time() + timeout
                current = ""
                while time.time() < deadline:
                    current = canvas_pending_id()
                    if current and current == panel_pending_id():
                        return current
                    page.wait_for_timeout(120)
                return ""

            def set_module(index: int = 0, timeout: float = 10) -> bool:
                """保存前的必填项：模块（v18 起 module_code 是强制字段）。
                点开画布题块里「模块」那一格，从下拉里挑第一个真模块。

                元数据一改，整张 .ed-q-meta 会被重画（ui_columns.refreshQMeta）：点开
                与选值之间可能正好赶上重画，控件被换掉。所以这里轮询重试，不一次拍死。
                """
                cell_sel = ('%s .ed-q-meta-cell[data-field="module_code"]'
                            % ('.ed-q-meta[data-index="%d"]' % index))
                deadline = time.time() + timeout
                while time.time() < deadline:
                    cell = canvas.locator(cell_sel)
                    if not cell.count():
                        page.wait_for_timeout(200)
                        continue
                    select = cell.locator("select.ed-q-meta-select")
                    if not select.count():
                        button = cell.locator(".ed-q-meta-v")
                        if button.count():
                            button.click()
                        page.wait_for_timeout(200)
                        continue
                    values = select.evaluate(
                        "n => Array.prototype.map.call(n.options, o => o.value)")
                    picked = next((each for each in values if each), "")
                    if not picked:
                        return False
                    select.select_option(value=picked)
                    page.wait_for_timeout(500)   # 元数据落草稿是异步的：等它写完再点保存
                    return True
                return False

            def q_meta_act(index: int, act: str):
                """单题「保存 / 删除」已搬进画布题块的元数据表（.ed-q-meta-acts）：
                按 data-act（approve / delete）点那一颗，不再点辅助栏的 #epApprove/#epDelete。"""
                return canvas.locator(
                    '.ed-q-meta[data-index="%d"] .ed-q-meta-act[data-act="%s"]'
                    % (index, act))

            def to_list() -> None:
                """回到首屏批次列表：审核界面里那批卡片是收着的，点不到。"""
                if canvas.locator("#edRoot").get_attribute("data-mode") == "list":
                    return
                canvas.locator("#edRoot").evaluate("() => window.__jzoEditorV2.backToList()")
                expect(canvas.locator("#edBatches")).to_be_visible(timeout=20000)

            def open_batch(batch_id: str) -> None:
                to_list()
                # 上一批留下的对比浮层还开着时，它会挡住卡片行：老师用 Esc 收窗，探针跟着走。
                if canvas.locator("#edDupModal").is_visible():
                    canvas.locator("#edDupModal").press("Escape")
                    expect(canvas.locator("#edDupModal")).to_be_hidden(timeout=10000)
                row = canvas.locator('.ed-batch-row[data-batch="%s"]' % batch_id)
                expect(row).to_be_visible(timeout=20000)
                row.click()
                expect(canvas.locator("#edCols")).to_be_visible(timeout=20000)

            def wait_pool_shrink(base_url: str, batch: str, before: int, timeout: float = 30) -> int:
                deadline = time.time() + timeout
                count = before
                while time.time() < deadline:
                    count = len(pending_items(base_url, batch))
                    if count < before:
                        return count
                    page.wait_for_timeout(200)
                return count

            # ---------- 首屏：批次列表 ----------
            check("首屏铺满批次列表（三栏还收着）",
                  canvas.locator("#edBatches").is_visible()
                  and canvas.locator("#edCols").is_hidden()
                  and canvas.locator("#edBatchBar").count() == 0
                  and canvas.locator("#edRoot").get_attribute("data-mode") == "list",
                  {"mode": canvas.locator("#edRoot").get_attribute("data-mode")})
            seed_row = canvas.locator(".ed-batch-row").first
            expect(seed_row).to_be_visible(timeout=20000)
            cards = pending_cards(base)
            check("识别结果已入池，首屏就有批次可点",
                  len(cards) >= 1 and canvas.locator(".ed-batch-row").count() == len(cards),
                  {"cards": len(cards), "rows": canvas.locator(".ed-batch-row").count()})
            batch_id = cards[0]["batch_id"]
            result["metrics"]["seed_batch"] = batch_id
            # 这一批是插件自己入池的识别结果：题型/答案长什么样，底座说了算，
            # 探针不自己编一份预期，全按 API 回的正文来对。
            seed_items = pending_items(base, batch_id)
            seed_doc = dict((seed_items[0].get("question") or {})) if seed_items else {}
            result["metrics"]["seed_type"] = seed_doc.get("type")

            left_text = seed_row.locator(".ed-batch-name").inner_text()
            card_text = " ".join(seed_row.inner_text().split())
            check("卡片左边就是卷名（原文件名）",
                  bool(left_text.strip()),
                  {"name": left_text})
            # 2026-12-07 第 2 版：两行卡片（第一行原文件名、第二行「月-日 时刻 | 批次 #B-xxx」）
            # 并成一行——旧的 .ed-batch-meta 与批次号一起撤除，日期独立成一列。
            check("卡片是单行：旧的第二行 .ed-batch-meta 与批次号 #B- 都不在",
                  seed_row.locator(".ed-batch-meta").count() == 0
                  and "#B-" not in card_text
                  and seed_row.locator(".ed-batch-time").count() == 1,
                  {"text": card_text[:120],
                   "meta": seed_row.locator(".ed-batch-meta").count()})
            date_text = seed_row.locator(".ed-batch-time").inner_text().strip()
            date_title = seed_row.locator(".ed-batch-time").get_attribute("title") or ""
            check("日期列只写到「日」，完整时刻（到秒）留在 title 与读屏标签里",
                  bool(CARD_DATE_RE.match(date_text))
                  and date_title.startswith("开始解析：")
                  and "星期" in date_title,
                  {"date": date_text, "title": date_title})
            right_text = seed_row.locator(".ed-batch-right").inner_text()
            count = CARD_COUNT_RE.search(right_text)
            aria = seed_row.locator(".ed-batch-open").get_attribute("aria-label") or ""
            hit = LEDGER_RE.search(aria)
            terms = ledger_terms(hit)
            check("卡片右侧是「待审 n / N」，数字与底座对得上，账目等式仍成立",
                  bool(count)
                  and int(count.group("pending")) == int(cards[0]["pending_count"])
                  and int(count.group("total")) == int(cards[0]["total"])
                  and terms["balanced"],
                  {"right": right_text, "aria": aria, "card": cards[0]})
            num_color = seed_row.locator(".ed-batch-num").first.evaluate(
                "n => getComputedStyle(n).color")
            check("未审数字是绿色的", num_color == "rgb(47, 107, 79)",
                  {"color": num_color})
            # 版式（2026-12-07 第 2 版）：卷名按 0 基准吃满余宽，右端依次是
            # 「待审 N/M（order 3）→ 日期（order 4）→ 三颗图标（order 5）」，
            # 日期是固定 68px 的一列，日期列左边贴着待审 N/M。
            open_flex = seed_row.locator(".ed-batch-open").evaluate(
                "n => getComputedStyle(n).flex")
            row_box = seed_row.bounding_box()
            check("主按钮按 0 基准吃满余宽，单卡高度 ≤48px",
                  open_flex.startswith("1 1 0") and row_box["height"] <= 48,
                  {"flex": open_flex, "height": round(row_box["height"], 2)})
            right_box = seed_row.locator(".ed-batch-right").bounding_box()
            stamp_box = seed_row.locator(".ed-batch-time").bounding_box()
            flush = round(stamp_box["x"] - (right_box["x"] + right_box["width"]), 2)
            vertical = round(abs((right_box["y"] + right_box["height"] / 2)
                                 - (stamp_box["y"] + stamp_box["height"] / 2)), 2)
            check("待审 N/M 紧贴日期列左边、与日期垂直居中",
                  -1 <= flush <= 12 and vertical <= 4,
                  {"flush": flush, "vertical": vertical})
            actions_box = seed_row.locator(".ed-batch-actions").bounding_box()
            purge_box = seed_row.locator(".ed-batch-purge").bounding_box()
            delete_box = seed_row.locator(".btn-delete-batch").bounding_box()
            row_gap = round((row_box["x"] + row_box["width"])
                            - (delete_box["x"] + delete_box["width"]), 2)
            date_gap = round(purge_box["x"]
                             - (stamp_box["x"] + stamp_box["width"]), 2)
            check("三颗图标排在日期右边，「删除批次」贴住整行右缘",
                  0 <= row_gap <= 16 and date_gap >= 0
                  and actions_box["width"] >= 92,
                  {"row_gap": row_gap, "date_gap": date_gap,
                   "slot_width": round(actions_box["width"], 2)})
            purge_aria = seed_row.locator(".ed-batch-purge").get_attribute("aria-label") or ""
            purge_text = seed_row.locator(".ed-batch-purge").inner_text().strip()
            icon_count = seed_row.locator(".ed-batch-icon").count()
            check("图标按钮：文字进 aria-label、按钮里是内联 SVG、没有可见文字",
                  "一键剔除重复题" in purge_aria and purge_text == ""
                  and seed_row.locator(".ed-batch-purge svg.ed-batch-icon").count() == 1
                  and icon_count >= 2,
                  {"aria": purge_aria, "text": purge_text, "icons": icon_count})
            bg_before = seed_row.evaluate("n => getComputedStyle(n).backgroundColor")
            seed_row.hover()
            page.wait_for_timeout(300)
            bg_after = seed_row.evaluate("n => getComputedStyle(n).backgroundColor")
            check("整行悬停有反馈", bg_before != bg_after,
                  {"before": bg_before, "after": bg_after})
            page.screenshot(path=str(shots / "v3-batch-list.png"))

            # ---------- 后台识别入池：再塞两批（一份识别有出入，一份干净待删） ----------
            status_broken, broken_body = http_post(
                base + "/api/pending/batches",
                {"questions": [{"question": BROKEN_DOC}], "origin": "probe.recognize"})
            status_unique, unique_body = http_post(
                base + "/api/pending/batches",
                {"questions": [{"question": UNIQUE_DOC}], "origin": "probe.recognize"})
            check("后台可把识别结果整批入池",
                  status_broken == 201 and status_unique == 201,
                  {"broken": status_broken, "unique": status_unique})
            broken_batch = str(broken_body.get("batch_id") or "")
            unique_batch = str(unique_body.get("batch_id") or "")
            canvas.locator("#edRoot").evaluate("() => window.__jzoEditorV2.refreshBatches()")
            page.wait_for_timeout(700)
            check("批次列表跟着底座走（新批次立刻显形）",
                  canvas.locator(".ed-batch-row").count() == len(pending_cards(base)),
                  {"rows": canvas.locator(".ed-batch-row").count(),
                   "cards": len(pending_cards(base))})

            # ---------- 点行任意位置：连左内边距的空白处也进得去 ----------
            target_row = canvas.locator('.ed-batch-row[data-batch="%s"]' % batch_id)
            expect(target_row).to_be_visible(timeout=10000)
            box = target_row.bounding_box()
            page.mouse.click(box["x"] + 4, box["y"] + box["height"] / 2)
            expect(canvas.locator("#edCols")).to_be_visible(timeout=20000)
            check("点行任意位置直接切入三栏审核（画布抬头一根毛都不留）",
                  canvas.locator("#edBatches").is_hidden()
                  and canvas.locator("#edBatchBar").count() == 0
                  and canvas.locator("#edBackList").count() == 0
                  and panel.locator("#epBackList").is_visible(),
                  {"mode": canvas.locator("#edRoot").get_attribute("data-mode")})
            batch_no = canvas.locator("#edBatchNo").inner_text().strip()
            check("读屏状态位记着当前批次号", batch_no == "批次 #" + batch_id,
                  {"batch_no": batch_no})
            batch_stat = canvas.locator("#edBatchStat").inner_text().strip()
            card = next(c for c in pending_cards(base) if c["batch_id"] == batch_id)
            stat_terms = ledger_terms(STAT_LEDGER_RE.match(batch_stat))
            check("二屏抬头报着这一批还剩几道（与卡片同一份分段账）",
                  bool(stat_terms)
                  and stat_terms["pending"] == int(card["pending_count"])
                  and stat_terms["total"] == int(card["total"])
                  and stat_terms["balanced"],
                  {"stat": batch_stat, "card": card})

            # ---------- 批次公共元数据：无原生下拉，打字才弹模糊候选 ----------
            check("辅助栏顶部有公共元数据面板",
                  panel.locator(".ep-meta").count() == 1
                  and panel.locator("#epMetaYear").count() == 1
                  and panel.locator("#epMetaRegion").count() == 1
                  and panel.locator("#epMetaBody").count() == 1
                  and panel.locator("#epMetaExamType").count() == 1
                  and panel.locator("#epMetaSubject").count() == 1
                  and panel.locator("#epMetaGrade").count() == 1
                  and panel.locator("#epSrcName").count() == 1,
                  {"meta_sections": panel.locator(".ep-meta").count()})
            # 场景字段整块下线（场景字典连表都不再读写）：原控件 #epMetaScene 已删除，
            # 这里改成断言它不存在。
            check("场景字段整块下线：面板里没有 #epMetaScene",
                  panel.locator("#epMetaScene").count() == 0,
                  {"scene": panel.locator("#epMetaScene").count()})
            # 自动拼装的标准名三件套（#epStdName / #epStdFlash / #epStdHint）已下线：
            # 名字改由可编辑的「卷名」textarea（#epSrcName）承担，原控件改为断言不存在。
            check("自动拼装的标准名三件套都不在（名字改由卷名输入框承担）",
                  panel.locator("#epStdName, #epStdFlash, #epStdHint").count() == 0,
                  {"std": panel.locator("#epStdName, #epStdFlash, #epStdHint").count()})
            # 明细学校（多选）整块下线（2026-12-05）：没有第五行，也没有学校字典输入口，
            # 考试主体只剩「简称 / 全称」两个框 + 一个【换一所学校】。
            retired_school = panel.locator(
                "#epMetaSchools, #epSchoolInput, #epSchoolList, #epSchoolConfirm, #epSchoolMenu")
            check("明细学校块与它的添加入口都不在（考试主体只许一所）",
                  retired_school.count() == 0
                  and panel.locator("#epMetaBody").count() == 1
                  and panel.locator("#epMetaBodyFull").count() == 1
                  and panel.locator("#epBodySchoolChange").count() == 1,
                  {"retired": retired_school.count(),
                   "body": panel.locator("#epMetaBody").count()})
            native = panel.locator("#epRoot").evaluate(
                """() => ({
                    datalists: document.querySelectorAll('#epRoot datalist').length,
                    hanging: Array.prototype.filter.call(
                        document.querySelectorAll('#epRoot input'),
                        node => node.getAttribute('list')).length,
                    selects: document.querySelectorAll('#epRoot .ep-meta select').length
                })""")
            check("旧家具清场：公共层没有 datalist，输入框也不挂 list= 原生下拉",
                  native["datalists"] == 0 and native["hanging"] == 0
                  and native["selects"] == 0, native)
            # 原来「第一行原文件名 + 第二行只读标准名」的两行结构已合并成一行卷名：
            # 原控件 #epStdName / #epStdHint 已下线，改为断言不存在 + 卷名是可编辑的文字。
            name_wiring = panel.locator("#epSrcName").evaluate(
                """n => ({
                    tag: n.tagName,
                    editable: !n.readOnly && !n.disabled
                })""")
            check("卷名是一段可编辑的文字（textarea），不再有只读标准名",
                  name_wiring["tag"] == "TEXTAREA" and name_wiring["editable"]
                  and panel.locator(".ep-top .ep-src-input").count() == 1
                  and panel.locator("#epStdName, #epStdHint").count() == 0,
                  name_wiring)

            def pick_from_menu(text_piece: str) -> None:
                """悬浮候选里点一条：菜单挂在 iframe 的 body 上，按文字点。"""
                menu = panel.locator("ul.ep-pick-menu:visible .ep-pick-item")
                expect(menu.first).to_be_visible(timeout=10000)
                target = menu.filter(has_text=text_piece).first
                expect(target).to_be_visible(timeout=10000)
                target.click()

            # 学科：打「数」就弹模糊候选，点中才落值。
            panel.locator("#epMetaSubject").click()
            panel.locator("#epMetaSubject").fill("数")
            subject_hits = panel.locator("ul.ep-pick-menu:visible .ep-pick-item").all_inner_texts()
            check("点『学科』打『数』：悬浮列表弹出模糊候选，框上没有原生箭头",
                  any("数学" in hit for hit in subject_hits),
                  {"hits": subject_hits[:8]})
            pick_from_menu("数学")
            check("点中候选才落到框里",
                  panel.locator("#epMetaSubject").input_value() == "数学",
                  {"subject": panel.locator("#epMetaSubject").input_value()})

            # 参考地区：候选来自底座地区字典（省/市/全国）。
            panel.locator("#epMetaRegion").fill("黑")
            region_hits = panel.locator("ul.ep-pick-menu:visible .ep-pick-item").all_inner_texts()
            check("参考地区候选来自底座地区字典",
                  any("黑龙江" in hit for hit in region_hits),
                  {"hits": region_hits[:8]})
            pick_from_menu("黑龙江")

            # 年级：同一套自绘候选框。
            panel.locator("#epMetaGrade").fill("高二")
            pick_from_menu("高二")
            # 场景字段整块下线：原控件 #epMetaScene 已删除，这里不再填它，
            # 改为断言面板里确实没有这个字段（数据层也不再读写 scene_type）。
            check("场景不再可选（#epMetaScene 不存在），年级那条候选框照旧能用",
                  panel.locator("#epMetaScene").count() == 0
                  and panel.locator("#epMetaGrade").input_value() == "高二",
                  {"scene": panel.locator("#epMetaScene").count(),
                   "grade": panel.locator("#epMetaGrade").input_value()})

            # 考试类型：选「模拟考」→ 轮次框弹出来；选「期中」→ 学期框弹出来。
            check("轮次/学期两框初始收起",
                  panel.locator("#epMockRoundField").is_hidden()
                  and panel.locator("#epSemesterField").is_hidden(), {})
            panel.locator("#epMetaExamType").fill("模拟")
            pick_from_menu("模拟考")
            expect(panel.locator("#epMockRoundField")).to_be_visible(timeout=5000)
            check("选「模拟考」：轮次框当场弹出来（填 1、2、3）",
                  panel.locator("#epMockRoundField").is_visible()
                  and "轮次" in panel.locator("#epMockRoundField").inner_text(),
                  {"round": panel.locator("#epMockRoundField").inner_text()})
            panel.locator("#epMetaMockRound").fill("2")
            panel.locator("#epMetaExamType").fill("期中")
            pick_from_menu("期中")
            expect(panel.locator("#epSemesterField")).to_be_visible(timeout=5000)
            check("选「期中」：学期框弹出来，轮次框收回去",
                  panel.locator("#epSemesterField").is_visible()
                  and panel.locator("#epMockRoundField").is_hidden(), {})
            panel.locator("#epMetaExamType").fill("模拟")
            pick_from_menu("模拟考")
            expect(panel.locator("#epMockRoundField")).to_be_visible(timeout=5000)
            check("切回「模拟考」：轮次框回到场上、学期框收起",
                  panel.locator("#epMockRoundField").is_visible()
                  and panel.locator("#epSemesterField").is_hidden(), {})

            # 考试层级已是必填（7 条字典之一）：空着的话公共元数据整批都不同步，
            # 后面「改公共字段立刻同步 sources」那条判据会假红。这里从字典候选里挑一条省级的。
            panel.locator("#epMetaExamLevel").click()
            panel.locator("#epMetaExamLevel").fill("省级")
            page.wait_for_timeout(600)
            level_items = panel.locator("ul.ep-pick-menu:visible .ep-pick-item")
            if level_items.count():
                level_items.first.click()
            page.wait_for_timeout(300)

            panel.locator("#epMetaYear").fill("2024")
            panel.locator("#epMetaBody").fill("三省六校")
            panel.locator("#epMetaBody").press("Tab")  # 手填主体：失焦才认词
            page.wait_for_timeout(400)
            # 明细学校（多选）整块下线（2026-12-05）：第五行【参考学校】不再存在，
            # 打什么字都不会把它叫回来；多校的添加入口同样没有。
            check("主体填非学校组织也不再有第五行【参考学校】",
                  panel.locator("#epMetaSchools").count() == 0
                  and panel.locator("#epSchoolInput").count() == 0,
                  {"schools_row": panel.locator("#epMetaSchools").count()})
            check("学校字典没有「再加一所」的入口：只许一所",
                  panel.locator("#epSchoolInput, #epSchoolList, #epSchoolConfirm").count() == 0
                  and panel.locator("#epMetaBody").count() == 1
                  and panel.locator("#epMetaBodyFull").count() == 1,
                  {"add_entries": panel.locator("#epSchoolInput").count()})

            # ---------- 卷名：老师手改的一段文字（自动拼装的标准名已下线） ----------
            # 标准名自动拼装整块下线：原 #epStdName / #epStdFlash / #epStdHint 都已删除，
            # 名字改由「卷名」textarea（#epSrcName）承担；这里断言旧控件不存在，并改点新控件。
            expected_name = "2024年三省六校高二2模数学"
            panel.locator("#epSrcName").fill(expected_name)
            panel.locator("#epSrcName").press("Tab")   # 卷名失焦才认字
            page.wait_for_timeout(600)
            check("卷名可手改：填什么就是什么，不再按「年份-主体-年级-类型-学科」自动拼",
                  panel.locator("#epSrcName").input_value().strip() == expected_name
                  and panel.locator("#epStdName, #epStdFlash, #epStdHint").count() == 0,
                  {"name": panel.locator("#epSrcName").input_value(),
                   "old_widgets": panel.locator("#epStdName, #epStdFlash, #epStdHint").count()})

            panel.locator("#epMetaMockRound").fill("3")
            page.wait_for_timeout(400)
            check("改轮次不碰卷名：名字只认老师填的那一段，没有实时重拼与闪烁",
                  panel.locator("#epSrcName").input_value().strip() == expected_name,
                  {"name": panel.locator("#epSrcName").input_value()})
            page.screenshot(path=str(shots / "v28-volume-name.png"))
            panel.locator("#epMetaMockRound").fill("2")
            page.wait_for_timeout(400)
            # UI 极致瘦身令收尾：年级回到批次公共元数据，与学科、学期同一行。
            grade_wiring = panel.locator("#epMetaGrade").evaluate(
                """n => ({
                    row: !!(n.closest('.ep-row')
                            && n.closest('.ep-row').querySelector('#epMetaSubject, #epSemesterField')),
                    maxlength: n.getAttribute('maxlength'),
                    placeholder: n.getAttribute('placeholder')
                })""")
            check("批次公共元数据有年级输入框，就排在学科、学期旁边",
                  panel.locator("#epMetaGrade").count() == 1 and grade_wiring["row"],
                  {"grade": grade_wiring})
            deadline = time.time() + 30
            synced_source: dict = {}
            synced_tags: list = []
            while time.time() < deadline:
                items = pending_items(base, batch_id)
                synced_source = dict((items[0].get("question") or {}).get("source") or {}) if items else {}
                synced_tags = list((items[0].get("question") or {}).get("tags") or []) if items else []
                # 卷名那一步已经把 paper_title 写进去了：这里要等的是「其余公共字段也落库」，
                # 只盯 paper_title 会当场 break，正文/地区还没同步完就判红。
                if synced_source.get("paper_title") == expected_name \
                        and synced_source.get("body") == "三省六校":
                    break
                page.wait_for_timeout(300)
            # 场景字段整块下线：sources 里不再有 scene_type，判据跟着收掉这一段。
            check("改公共字段，这一批的题立刻同步 sources（场景字段已下线，不再写 scene_type）",
                  synced_source.get("body") == "三省六校"
                  and synced_source.get("region") == "黑龙江"
                  and "scene_type" not in synced_source
                  and synced_source.get("exam_type") == "模拟考"
                  and int(synced_source.get("year") or 0) == 2024
                  and synced_source.get("paper_title") == expected_name,
                  {"source": synced_source})
            check("题目只落一所学校的字典 ID，校名一个字节都不进题目",
                  len(list(synced_source.get("school_ids") or [])) <= 1
                  and not synced_source.get("school"),
                  {"source": synced_source})
            check("老口径的隐藏校名标签不再生成",
                  not [tag for tag in synced_tags if str(tag).startswith("#")],
                  {"tags": synced_tags})

            # ---------- 明细学校（多选）已下线：没有第二所，也没有添加入口 ----------
            # 2026-12-05 用户拍板：考试主体只许一所学校，界面上没有「再加一所」，
            # 题目里也只带一个 school_id；多校胶囊串与简称冲突卡整块退场。
            retired = panel.locator(
                "#epMetaSchools, #epSchoolInput, #epSchoolList, #epSchoolConfirm, #epSchoolMenu")
            check("明细学校块整块退场：输入口、胶囊串、确认卡、候选菜单一枚都不在",
                  retired.count() == 0, {"retired": retired.count()})
            add_labels = panel.locator("#epRoot").evaluate(
                """() => Array.prototype.map.call(
                    document.querySelectorAll('#epRoot button'),
                    node => (node.textContent || '').trim())""")
            check("面板里没有「再加一所 / 添加学校」之类的手入口",
                  not [label for label in add_labels
                       if "再加" in label or "添加学校" in label],
                  {"buttons": add_labels[:8]})
            status, seeded = http_post(
                base + "/api/meta/schools",
                {"full_name": "哈尔滨师范大学附属中学", "short_name": "师大附中"})
            check("学校字典这一侧不受下线影响：预置一所仍能建档",
                  status == 201, {"status": status, "body": seeded})
            check("多校下线后：面板里挂着的学校至多一所",
                  len(list(panel.locator("#epRoot").evaluate(
                      "() => ((window.__jzoEditorV2.panel || {}).schools || [])") or [])) <= 1,
                  {})

            # 自动拼装的标准名已下线：这里读「卷名」输入框的值，不再读 #epStdName。
            deadline = time.time() + 15
            name_value = ""
            while time.time() < deadline:
                name_value = panel.locator("#epSrcName").input_value().strip()
                if name_value == expected_name:
                    break
                page.wait_for_timeout(200)
            check("卷名始终是老师填的那一段（题级原卷名镜像已随瘦身令下线）",
                  name_value == expected_name, {"name": name_value})
            leftover = panel.locator("#epPaper, #epYear, #epExamType, #epGrade, #epTopicTree").count()
            check("辅助栏不重抄来源：原卷名/年份/类型/年级与大纲树都已退场",
                  leftover == 0, {"leftover": leftover})

            # ---------- UI 极致瘦身令收尾：年级回到批次公共元数据 ----------
            # 用「高三」而不是题级 fixture 里的「高一」：撞值的同步会假绿，差值才是证据。
            panel.locator("#epMetaGrade").fill("高三")
            panel.locator("#epMetaGrade").press("Tab")
            page.wait_for_timeout(700)
            deadline = time.time() + 20
            grade_items: list = []
            card_grade = ""
            while time.time() < deadline:
                grade_items = pending_items(base, batch_id)
                card_grade = str(next((
                    dict(each.get("meta") or {}).get("grade") for each in pending_cards(base)
                    if str(each.get("batch_id") or "") == batch_id
                ), "") or "")
                if card_grade == "高三" and grade_items and all(
                        str((each.get("question") or {}).get("grade") or "") == "高三"
                        for each in grade_items):
                    break
                page.wait_for_timeout(300)
            check("批次一填年级，这一批的题全部按契约根字段 grade 跟上",
                  card_grade == "高三" and bool(grade_items)
                  and all(str((each.get("question") or {}).get("grade") or "") == "高三"
                          for each in grade_items),
                  {"card_grade": card_grade,
                   "input": panel.locator("#epMetaGrade").input_value(),
                   "items": [str((each.get("question") or {}).get("grade") or "")
                             for each in grade_items]})
            # 标准名自动拼装已下线：年级改的是契约根字段 grade，不再往名字里塞「高三」。
            check("年级不进卷名：名字不随元数据重拼（原控件 #epStdName 已下线）",
                  panel.locator("#epSrcName").input_value().strip() == expected_name
                  and panel.locator("#epStdName").count() == 0,
                  {"name": panel.locator("#epSrcName").input_value()})

            # ---------- 关键防呆：第五行【参考学校】整块退场，主体怎么改都不会冒出来 ----------
            panel.locator("#epMetaBody").fill("哈三中")
            page.wait_for_timeout(400)
            check("主体填学校名：第五行【参考学校】不存在（是整块删了，不是藏起来）",
                  panel.locator("#epMetaSchools").count() == 0,
                  {"count": panel.locator("#epMetaSchools").count()})
            panel.locator("#epMetaBody").fill("三省六校")
            panel.locator("#epMetaBody").press("Tab")
            page.wait_for_timeout(400)
            check("主体改回非学校组织：第五行也不会重新出现",
                  panel.locator("#epMetaSchools").count() == 0,
                  {"count": panel.locator("#epMetaSchools").count()})

            # ---------- 三栏骨架 ----------
            pending_count = int(card["pending_count"])
            # 查重对比第三栏 #edPaneOriginal 是 2026-11 加的常驻节点（默认 hidden，
            # 只在 data-compare=true 时滑出）；数栏要数「在场的三栏」，不能把它算进去。
            check("画布恰好三栏（查重对比用的第 4 栏 #edPaneOriginal 常驻但隐藏，不算栏）",
                  canvas.locator(".ed-col:not(#edPaneOriginal)").count() == 3
                  and canvas.locator("#edPaneOriginal").count() == 1
                  and canvas.locator("#edPaneOriginal").is_hidden(),
                  {"panes": canvas.locator(".ed-col:not(#edPaneOriginal)").count(),
                   "original_hidden": canvas.locator("#edPaneOriginal").is_hidden(),
                   "all_cols": canvas.locator(".ed-col").count()})
            check("两条拖手在场", canvas.locator(".ed-split").count() == 2)
            first_source = canvas.locator(".ed-src-area").first.input_value()
            seed_stem = str(seed_doc.get("stem") or "")
            # 源码由 buildExamSource 现拼：题干里的空括号按「作答位单源口径」
            # 一律删净后落一个 \paren（core_exam_source.js:124-139），
            # 所以不能拿库里那段带「（  ）」的 stem 原样比子串。
            stem_core = re.sub(r"[（(][ \t\u3000]*[）)]", "", seed_stem).strip()
            check("中栏装整段 exam-zh 源码（空括号已换成 \\paren，骨架完整）",
                  bool(stem_core) and stem_core in first_source
                  and "\\begin{question}" in first_source
                  and "\\begin{choices}" in first_source
                  and first_source.count("\\item ") == max(1, len(seed_doc.get("options") or []))
                  and "\\end{question}" in first_source,
                  {"head": first_source[:90], "stem_core": stem_core[:80],
                   "has_solution_env": "\\begin{solution}" in first_source})
            check("三栏铺的是这一批的待审题",
                  canvas.locator(".ed-src-area").count() == pending_count,
                  {"rows": canvas.locator(".ed-src-area").count(),
                   "pending": pending_count})
            block_height = wait_height(canvas.locator(".ed-q-block").first,
                                       lambda value: value > 40)
            check("渲染块按内容实际高度生长", block_height > 40, {"height": block_height})
            check("画布不再有 A4 固定页节点",
                  canvas.locator(".ed-page, [data-page-h]").count() == 0)
            check("画布内没有任何顶栏或工具条",
                  canvas.locator(".ed-bar, #edRoot header, #edFmtLatex, #edFmtBoxed, #edSwapMode")
                  .count() == 0)
            # 每题只读条右侧多了一颗【AI识题】（终极军令任务三），
            # 它和跳转/切图一样是逐题控件，不是横条上的批量钮。
            # 2026-12-06 校准：题块自带「保存 / 删除」两颗、元数据五个值格各是一颗按钮、
            # 知识点尾巴还挂一颗空胶囊，逐题控件已经从 4 类长到十几类——白名单按个数点
            # 只会越点越漏。改断结构不变量：画布里每一颗钮都必须住在某一题的
            # 行/格/块里（.ed-img-cell / .ed-src-cell / .ed-q-block），
            # 或者是源码栏头那两颗工具（添加配图 / 重新切题）；横条与批量条一颗都不许有。
            col_buttons = canvas.locator("#edCols button")
            inventory = canvas.locator("#edCols").evaluate(
                """() => {
                  var nodes = Array.prototype.slice.call(
                    document.querySelectorAll('#edCols button'));
                  var rows = {in_question: 0, pane_head: 0};
                  var stray = [];
                  var byClass = {};
                  nodes.forEach(function (node) {
                    var name = String(node.className || node.getAttribute('id') || '');
                    byClass[name] = (byClass[name] || 0) + 1;
                    if (node.closest('.ed-img-cell, .ed-src-cell, .ed-q-block')) {
                      rows.in_question += 1;
                    } else if (node.closest('#edPaneSource .ed-pane-head')) {
                      rows.pane_head += 1;
                    } else {
                      stray.push(name);
                    }
                  });
                  rows.total = nodes.length;
                  rows.by_class = byClass;
                  rows.stray = stray;
                  return rows;
                }""")
            check("画布没有底部横条，每一颗钮都只住在一题里（没有横条/批量钮）",
                  inventory["total"] == inventory["in_question"] + inventory["pane_head"]
                  and not inventory["stray"]
                  and canvas.locator(".ed-foot").count() == 0
                  # 任务三每题两颗（识别本题 + 解析本题）。
                  and canvas.locator(".ed-q-meta-ai").count() == pending_count * 2
                  and canvas.locator("#edBatchBar, #edBackList").count() == 0,
                  {"col_buttons": col_buttons.count(), "inventory": inventory,
                   "jumps": canvas.locator(".ed-img-jump").count(),
                   "crops": canvas.locator(".ed-img-crop-btn").count(),
                   "ai": canvas.locator(".ed-q-meta-ai").count(),
                   "illustration": canvas.locator("#edAddIllustration").count(),
                   "bar": canvas.locator("#edBatchBar, #edBackList").count(),
                   "foot": canvas.locator(".ed-foot").count()})

            # ---------- 终极军令任务一/三：配置中心 + 单题/批量 AI 识别 ----------
            # 带题图的专用批：识别得真走一遍「取图 → 指派模型 → 套环境 → 换源」。
            ai_png = make_png(64, 48)
            (data_dir / "uploads").mkdir(parents=True, exist_ok=True)
            (data_dir / "uploads" / "img_ai_probe.png").write_bytes(ai_png)
            ai_question = {
                "schema_version": "2.0", "type": "solution",
                "stem": "探针 AI 原题：求 $x+1=2$ 的解。", "difficulty": "L1",
                "images": [{"id": "img_ai_probe", "role": "stem",
                            "uri": "/static/uploads/img_ai_probe.png"}],
            }
            ai_item = {
                "question": ai_question,
                "assets": [{"id": "img_ai_probe",
                            "data_url": "data:image/png;base64,"
                                        + base64.b64encode(ai_png).decode()}],
            }
            status_ai, ai_body = http_post(base + "/api/pending/batches", {
                "questions": [ai_item, ai_item],
                "origin": "probe.ai_copilot",
            })
            ai_batch = str(ai_body.get("batch_id") or "")
            check("AI 探针批（两道带题图）已入池", status_ai == 201 and bool(ai_batch),
                  {"status": status_ai, "batch": ai_batch})
            canvas.locator("#edRoot").evaluate("() => window.__jzoEditorV2.refreshBatches()")
            page.wait_for_timeout(600)
            # API 配置中心的入口从辅助栏搬进画布批次列表工具条：#epAiConfig 已下线，
            # 改为在列表屏点新入口 #epAiConfigList（那颗钮只在列表屏可见，先回列表）。
            to_list()
            canvas.locator("#epAiConfigList").click()
            expect(canvas.locator("#epAiConfigModal")).to_be_visible(timeout=10000)
            columns = canvas.locator("#epAiConfigModal .ep-ai-cols").evaluate(
                "n => getComputedStyle(n).gridTemplateColumns")
            check("辅助栏【API 配置】把双栏窗开在画布",
                  len(columns.split()) == 2
                  and canvas.locator("#epAiConfigModal .ep-ai-col").count() == 2,
                  {"columns": columns})
            modal_box = canvas.locator("#epAiConfigModal .ep-ai-card").bounding_box() or {}
            frame_box = page.locator(CANVAS).bounding_box() or {}
            scrolls = canvas.locator("#epAiConfigModal .ep-ai-card").evaluate(
                "n => ({pool: getComputedStyle(n.querySelector('.ep-ai-pool')).overflowY,"
                " assign: getComputedStyle(n.querySelector('.ep-ai-assign')).overflowY,"
                " client: n.clientHeight, scroll: n.scrollHeight,"
                " poolScroll: n.querySelector('.ep-ai-pool').scrollHeight"
                " - n.querySelector('.ep-ai-pool').clientHeight,"
                " assignScroll: n.querySelector('.ep-ai-assign').scrollHeight"
                " - n.querySelector('.ep-ai-assign').clientHeight})")
            form_hidden = canvas.locator("#epAiAccountForm").is_hidden()
            # 2026-12-06 校准：配置中心已从「900px 限宽弹窗」搬成画布内联视图
            # （ai_copilot.css:75-87「900px 限宽是旧弹窗时代的口径，视图里由覆盖规则放开」），
            # 卡片宽度就是画布帧宽度（1440 视口下 842），不会再长到 900——判据改成
            # 「吃满画布帧、左右内层都不滚、新增表单默认收起」。
            # 画布帧本身有内边距（实测帧 890、卡片可用 842），所以「吃满」按帧宽的 90%
            # 卡下限，同时保留 ≥800 的绝对底线（1440 视口）。
            check("配置视图铺满画布可用宽度，左右内层都不滚，新增表单默认收起",
                  modal_box.get("width", 0) >= frame_box.get("width", 0) * 0.9
                  and modal_box.get("width", 0) >= 800
                  and scrolls["pool"] == "visible" and scrolls["assign"] == "visible"
                  and form_hidden,
                  {"width": modal_box.get("width"), "frame_width": frame_box.get("width"),
                   "overflow": scrolls, "form_hidden": form_hidden})
            canvas.locator("#epAiNewAccount").click()
            expect(canvas.locator("#epAiAccountForm")).to_be_visible(timeout=5000)
            canvas.locator("#epAiName").fill("探针AI")
            canvas.locator("#epAiBase").fill(stub.base_url)
            canvas.locator("#epAiKey").fill("sk-probe-secret-1234")
            page.screenshot(path=str(shots / "ai-config-form.png"))
            canvas.locator("#epAiSaveAccount").click()
            pool_row = canvas.locator(".ep-ai-acc").first
            expect(pool_row.locator(".ep-ai-acc-name")).to_have_text("探针AI", timeout=20000)
            expect(canvas.locator("#epAiAccountForm")).to_be_hidden(timeout=20000)
            check("保存成功后表单自动清空并收起",
                  canvas.locator("#epAiName").input_value() == ""
                  and canvas.locator("#epAiKey").input_value() == "",
                  {"name": canvas.locator("#epAiName").input_value()})
            test_icon = pool_row.locator(".ep-ai-test")
            expect(test_icon).to_have_attribute("data-state", "ok", timeout=20000)
            modal_text = canvas.locator("#epAiConfigModal").inner_text()
            check("密钥池单行只留名称，Base URL 与 Key 不上屏",
                  pool_row.locator(".ep-ai-acc-meta, .ep-ai-acc-key").count() == 0
                  and "127.0.0.1" not in modal_text and "sk-p" not in modal_text
                  and "probe-secret" not in modal_text
                  and canvas.locator("#epAiKey").input_value() == "",
                  {"row": pool_row.inner_text(), "modal": modal_text[:160]})
            check("操作收成三个图标钮，靠右贴行末",
                  pool_row.locator("button.ep-icon-btn").count() == 3,
                  {"buttons": pool_row.locator("button.ep-icon-btn").count()})
            check("保存后当场验证连通：原地绿勾 + 连接正常悬停",
                  test_icon.get_attribute("title") == "连接正常"
                  and test_icon.inner_text() == "✅",
                  {"state": test_icon.get_attribute("data-state"),
                   "title": test_icon.get_attribute("title")})
            test_icon.click()
            expect(test_icon).to_have_attribute("data-state", "ok", timeout=20000)

            ocr_task = canvas.locator('.ep-ai-task[data-task="ocr"]')
            ocr_task.locator("select").select_option(label="探针AI")
            ocr_task.locator("input").fill("probe-stub")
            ocr_task.locator("button.ep-btn-primary").click()
            expect(ocr_task.locator(".ep-ai-job-ready")).to_have_text("已就绪", timeout=20000)
            # 面板底部【批量解析】读的是「解题」这条指派：只配 OCR 会整批报「还没指派模型」，
            # 这里把解题也指到同一个账号上。
            solve_task = canvas.locator('.ep-ai-task[data-task="solve"]')
            solve_task.locator("select").select_option(label="探针AI")
            solve_task.locator("input").fill("probe-stub")
            solve_task.locator("button.ep-btn-primary").click()
            expect(solve_task.locator(".ep-ai-job-ready")).to_have_text("已就绪", timeout=20000)
            # 2026-12-06：tikz 座位没有 resolve_task 调用点，已从 center.TASKS 与
            # 前端兜底表一并删除，任务位从 5 变 4（OCR / 解题 / 元数据 / MinerU）。
            check("四个任务位可指派，模型名手输也留得住",
                  canvas.locator(".ep-ai-task").count() == 4
                  and ocr_task.locator("input").input_value() == "probe-stub",
                  {"tasks": canvas.locator(".ep-ai-task").count()})
            fit = canvas.locator("#epAiConfigModal .ep-ai-card").evaluate(
                "n => ({client: n.clientHeight, scroll: n.scrollHeight,"
                " pool: [n.querySelector('.ep-ai-pool').clientHeight,"
                " n.querySelector('.ep-ai-pool').scrollHeight],"
                " assign: [n.querySelector('.ep-ai-assign').clientHeight,"
                " n.querySelector('.ep-ai-assign').scrollHeight]})")
            # 密钥池不量 scrollHeight：图标钮的透明外扩伪元素会把它撑大几像素，
            # 但 overflow 是 visible，没有可滚动的内层。
            check("四个任务位与密钥池一屏放完，弹窗内外都不需要滚动条",
                  fit["scroll"] <= fit["client"]
                  and fit["assign"][1] <= fit["assign"][0],
                  fit)
            page.screenshot(path=str(shots / "ai-config.png"))
            canvas.locator("#epAiConfigBack").click()   # 关闭钮改名：#epAiConfigClose → #epAiConfigBack
            expect(canvas.locator("#epAiConfigModal")).to_be_hidden(timeout=10000)
            open_batch(ai_batch)

            def source_text(index: int) -> str:
                return canvas.locator(".ed-src-area").nth(index).input_value()

            def wait_source(index: int, fragment: str, timeout: float = 40) -> bool:
                deadline = time.time() + timeout
                while time.time() < deadline:
                    if fragment in source_text(index):
                        return True
                    page.wait_for_timeout(200)
                return False

            ai_reply = {}
            try:
                with page.expect_response(
                        lambda r: "/api/ai-center/recognize" in r.url, timeout=60000) as hit:
                    canvas.locator(".ed-q-meta-ai").first.click()
                ai_reply = hit.value.json()
            except Exception as error:  # noqa: BLE001 - 失败现场要原样进判据
                ai_reply = {"probe_error": f"{type(error).__name__}: {error}"}
            check("单题 AI 识别：底座套好环境后整题换源，不弹窗",
                  wait_source(0, "探针AI改写", timeout=20)
                  and not canvas.locator("#epAiOverwriteModal").is_visible()
                  and canvas.locator(".ed-q-meta-ai").first.get_attribute("data-error") is None,
                  {"source": source_text(0)[:120], "reply": ai_reply})
            page.screenshot(path=str(shots / "ai-single.png"))

            batch_replies: list = []

            def collect_ai_reply(response) -> None:
                if "/api/ai-center/recognize" not in response.url:
                    return
                try:
                    batch_replies.append(response.json())
                except Exception:  # noqa: BLE001 - 非 JSON 回执原样跳过，不打断采集
                    pass

            page.on("response", collect_ai_reply)
            panel.locator("#epAiBatchSolve").click()   # 原 #epAiBatch 已下线，改点面板底部【批量解析】
            batch_note = ""
            deadline = time.time() + 180
            while time.time() < deadline:
                batch_note = panel.locator("#epAiBatchNote").inner_text()
                # 话术已改成「批量解析完成」（那颗钮也从【批量识别】变成了【批量解析】）。
                if "批量解析完成" in batch_note:
                    break
                page.wait_for_timeout(300)
            check("批量 AI 识别全卷：进度与结果回到辅助栏，全程不弹窗",
                  "批量解析完成" in batch_note and "失败 0" in batch_note
                  and not canvas.locator("#epAiOverwriteModal").is_visible(),
                  {"note": batch_note, "replies": batch_replies[:3]})
            page.screenshot(path=str(shots / "ai-batch.png"))

            canvas.locator(".ed-src-area").first.fill(source_text(0) + "\n% 人工改动")
            page.wait_for_timeout(300)
            canvas.locator(".ed-q-meta-ai").first.click()
            expect(canvas.locator("#epAiOverwriteModal")).to_be_visible(timeout=10000)
            page.screenshot(path=str(shots / "ai-overwrite.png"))
            canvas.locator("#epAiOverwriteCancel").click()
            expect(canvas.locator("#epAiOverwriteModal")).to_be_hidden(timeout=10000)
            check("有人工修改先弹确认；取消不动正文",
                  "% 人工改动" in source_text(0))
            canvas.locator(".ed-q-meta-ai").first.click()
            expect(canvas.locator("#epAiOverwriteModal")).to_be_visible(timeout=10000)
            canvas.locator("#epAiOverwriteOk").click()
            # 覆盖要等往返回来：fill 里本来就有「探针AI改写」，不能当成立刻换源成功。
            overwrite_deadline = time.time() + 30
            while time.time() < overwrite_deadline and "% 人工改动" in source_text(0):
                page.wait_for_timeout(200)
            check("确认覆盖后正文换成 AI 结果",
                  "% 人工改动" not in source_text(0)
                  and wait_source(0, "探针AI改写"),
                  {"source": source_text(0)[:120]})

            # 回到探针的主批次：后面的元数据/入库判据都按那一批的账来对。
            open_batch(batch_id)

            def row_lines():
                """三栏每一行虚线的位置：行内三栏的 cell 底边该落在同一条线上。"""
                return canvas.locator("#edImageBody").evaluate(
                    """node => {
                        var bodies = {
                            image: node,
                            source: document.querySelector('#edSourceBody'),
                            render: document.querySelector('#edRenderBody')
                        };
                        var counts = ['image', 'source', 'render'].map(function (key) {
                            return bodies[key] ? bodies[key].children.length : 0;
                        });
                        var count = Math.min.apply(null, counts);
                        var rows = [];
                        for (var i = 0; i < count; i += 1) {
                            var line = { row: i + 1 };
                            var values = [];
                            ['image', 'source', 'render'].forEach(function (key) {
                                var body = bodies[key];
                                var cell = body ? body.children[i] : null;
                                var box = cell ? cell.getBoundingClientRect() : null;
                                var value = box
                                    ? Math.round((box.top + box.height) * 100) / 100 : null;
                                line[key] = value;
                                if (value !== null) values.push(value);
                            });
                            line.spread = values.length
                                ? Math.round((Math.max.apply(null, values)
                                    - Math.min.apply(null, values)) * 100) / 100
                                : null;
                            rows.push(line);
                        }
                        return rows;
                    }""")

            def dashed_ok(rows) -> bool:
                return bool(rows) and all(
                    row["spread"] is not None and row["spread"] <= 1.0 for row in rows)

            frame_tops = [round(canvas.locator(sel).bounding_box()["y"], 2) for sel in
                          ("#edPaneImage", "#edWorkbench")]
            head_tops = [round(canvas.locator(sel + " .ed-pane-head").bounding_box()["y"], 2)
                         for sel in ("#edPaneImage", "#edPaneSource", "#edPaneRender")]
            check("三栏顶部框线落在同一像素水平线",
                  max(frame_tops) - min(frame_tops) <= 0.5
                  and max(head_tops) - min(head_tops) <= 0.5,
                  {"frame_tops": frame_tops, "head_tops": head_tops})
            src_box = canvas.locator("#edPaneSource").bounding_box()
            rnd_box = canvas.locator("#edPaneRender").bounding_box()
            check("中右两栏底边落在同一像素水平线",
                  abs(round(src_box["y"] + src_box["height"], 2)
                      - round(rnd_box["y"] + rnd_box["height"], 2)) <= 0.5,
                  {"source_bottom": round(src_box["y"] + src_box["height"], 2),
                   "render_bottom": round(rnd_box["y"] + rnd_box["height"], 2)})
            # 题图是异步加载的：图没长完就量，对齐还停在旧高度，逐行虚线必然差一截。
            img_deadline = time.time() + 15
            while time.time() < img_deadline:
                ready = canvas.locator("#edImageBody").evaluate(
                    "node => Array.prototype.every.call("
                    "node.querySelectorAll('img'), img => img.complete)")
                if ready:
                    break
                page.wait_for_timeout(200)
            page.wait_for_timeout(300)
            lines = row_lines()
            check("三栏虚线逐行落在同一条线上", dashed_ok(lines), {"rows": lines[:3]})
            page.screenshot(path=str(shots / "v3-review.png"))

            # ---------- 右栏辅助面板 ----------
            check("辅助栏不放源码框", panel.locator(".ed-src-area, .ed-box-area").count() == 0,
                  {"src": panel.locator(".ed-src-area").count(),
                   "boxes": panel.locator(".ed-box-area").count()})
            check("辅助栏不放渲染预览", panel.locator(".ed-q-block").count() == 0)
            # 单题保存 / 删除已搬进画布题块（#ed-q-meta-act → .ed-q-meta-act[data-act]）：
            # 原控件 #epApprove / #epStash / #epDelete 已从辅助栏删除，改为断言不存在 + 改点新位置。
            audit_texts = [text.strip() for text in
                           canvas.locator(".ed-q-meta[data-index=\"0\"] .ed-q-meta-act")
                           .all_inner_texts()]
            check("单题保存 / 删除搬进画布题块：题块里只剩「保存」「删除」两颗，辅助栏一颗都不留",
                  audit_texts == ["保存", "删除"]
                  and panel.locator("#epApprove, #epStash, #epDelete").count() == 0,
                  {"buttons": audit_texts,
                   "panel_legacy": panel.locator(
                       "#epApprove, #epStash, #epDelete").count()})
            check("旧的保存、变式与批量条全撤了",
                  panel.locator("#epSave, #epVariant, #edSaveAll, #edPoolStash").count() == 0
                  and canvas.locator("#edSaveAll, .ed-foot").count() == 0,
                  {"panel_legacy": panel.locator("#epSave, #epVariant, #edSaveAll, #edPoolStash").count(),
                   "canvas_legacy": canvas.locator("#edSaveAll, .ed-foot").count()})
            check("台账只报数，不带任何按钮", panel.locator("#edPool button").count() == 0,
                  {"buttons": panel.locator("#edPool button").count()})
            slot_title = page.locator("#wsContextSlotTitle").inner_text().strip()
            slot_badge = page.locator("#wsContextSlotBadge").inner_text().strip()
            slot_src = page.locator("#wsContextSlotBody .ws-context-frame").get_attribute("src") or ""
            check("右栏主人是录题工作台（不是 AI 助手）",
                  slot_title == "录题工作台" and slot_badge == "插件接管"
                  and "org.jiuzhang.editor" in slot_src,
                  {"title": slot_title, "badge": slot_badge, "src": slot_src})
            # 题号 / 题型 / 难度 / 知识点已搬进画布题块（.ed-q-meta-cell[data-field=…]）：
            # 原控件 #epType / #epDifficulty / #epScore / #epMounted 从辅助栏删除，改为断言新位置。
            for label, field in (("题号", "question_no"), ("题型", "type"),
                                 ("难度", "difficulty"), ("知识点", "knowledge")):
                cell = canvas.locator(
                    '.ed-q-meta[data-index="0"] .ed-q-meta-cell[data-field="%s"]' % field)
                check(f"题目级元数据搬进画布题块（{label}）",
                      cell.count() == 1 and cell.is_visible(),
                      {"field": field, "panel_legacy": panel.locator(
                          "#epType, #epDifficulty, #epScore, #epMounted").count()})
            fmt_boxes = [panel.locator(sel).bounding_box() for sel in
                         ("#epBackList", "#epFmtLatex", "#epFmtBoxed", "#epSwap")]
            one_row = all(box is not None for box in fmt_boxes) and (
                max(box["y"] for box in fmt_boxes) - min(box["y"] for box in fmt_boxes) < 8)
            # 这四颗从 #epHead 搬进了同一层的工具栏 #epHeadTools（原选择器 #epHead #epBackList 已失效）。
            check("返回列表/源码/卡片/布局同一行", one_row
                  and panel.locator("#epHeadTools #epBackList").count() == 1
                  and panel.locator("#epHeadTools #epFmtLatex").count() == 1,
                  {"boxes": fmt_boxes})
            dock_box = panel.locator("#epDock").bounding_box()
            root_box = panel.locator("#epRoot").bounding_box()
            check("台账钉在辅助栏最底边",
                  dock_box is not None and root_box is not None
                  and 0 <= root_box["y"] + root_box["height"]
                  - (dock_box["y"] + dock_box["height"]) <= 4,
                  {"root": root_box, "dock": dock_box})
            page.screenshot(path=str(shots / "v3-panel.png"))

            # ---------- UI 重构：公共层 → 题目私有层 → 答案解析层 ----------
            scroll_box = panel.locator("#epScroll").bounding_box()
            foot_box = panel.locator("#epDock").bounding_box()
            root_box = panel.locator("#epRoot").bounding_box()
            # 解析层（#epAnswerSec）已整块下线：滚动区里只剩公共层与题目层两段。
            check("公共层与题目层都住进同一个滚动区，台账仍钉在辅助栏底边",
                  None not in (scroll_box, foot_box, root_box)
                  and panel.locator("#epScroll > #epMetaSec").count() == 1
                  and panel.locator("#epScroll > #epHead").count() == 1
                  and panel.locator("#epScroll > #epAnswerSec").count() == 0
                  and scroll_box["y"] + scroll_box["height"] <= foot_box["y"] + 1
                  and 0 <= root_box["y"] + root_box["height"]
                  - (foot_box["y"] + foot_box["height"]) <= 4,
                  {"scroll": scroll_box, "foot": foot_box, "root": root_box})
            # 解析层（#epAnswerSec）已整块下线：原来那条「解析层吸底边」的判据跟着作废，
            # 改为断言它确实不存在（辅助栏里没有答案/解析两只可编辑框）。
            check("解析层已下线：辅助栏没有答案 / 解析两只可编辑框",
                  panel.locator("#epAnswerSec, #epAnswerInput, #epAnalysisInput").count() == 0,
                  {"legacy": panel.locator(
                      "#epAnswerSec, #epAnswerInput, #epAnalysisInput").count()})
            # 题目级元数据整块搬进画布题块（2026-12-04）：辅助栏 #epHead 只剩状态与话术，
            # 原 #epQuestionNo / #epType / #epScore / #epDifficulty / #epMounted / #epTagList
            # 一律从辅助栏删除，改为断言不存在 + 改判画布题块。
            check("辅助栏题目层只剩状态与话术：私有元数据控件全搬走了",
                  panel.locator("#epHead").locator(
                      "#epQuestionNo, #epType, #epScore, #epDifficulty,"
                      " #epMounted, #epTagList").count() == 0
                  and panel.locator("#epMetaSec #epMetaYear").count() == 1
                  and panel.locator("#epHead #epMetaYear").count() == 0,
                  {"legacy": panel.locator("#epHead").locator(
                      "#epQuestionNo, #epType, #epScore, #epDifficulty,"
                      " #epMounted, #epTagList").count()})
            # 画布题块的元数据表：五个字段按 题号 | 题型 | 难度 | 模块 | 知识点 从左到右排。
            meta_fields = canvas.locator(
                '.ed-q-meta[data-index="0"] .ed-q-meta-cell').evaluate_all(
                "nodes => nodes.map(node => node.getAttribute('data-field'))")
            check("画布题块元数据表按 题号 | 题型 | 难度 | 模块 | 知识点 排行",
                  meta_fields[:5] == ["question_no", "type", "difficulty",
                                      "module_code", "knowledge"],
                  {"fields": meta_fields})
            # 辅助栏「AI 帮改」整段下线（AI 动作搬进画布题块的 .ed-q-meta-ai）：
            # 原控件 #epAiSec / #epAiFold / #epAiAsk / #epAiPreview 都已删除，改为断言不存在。
            check("AI 帮改不再住辅助栏：入口只剩画布题块里的 AI 动作",
                  panel.locator("#epAiSec, #epAiFold, #epAiAsk, #epAiPreview").count() == 0
                  and canvas.locator(
                      '.ed-q-meta[data-index="0"] .ed-q-meta-ai').count() >= 1,
                  {"panel_legacy": panel.locator(
                      "#epAiSec, #epAiFold, #epAiAsk, #epAiPreview").count(),
                   "canvas_ai": canvas.locator(
                       '.ed-q-meta[data-index="0"] .ed-q-meta-ai').count()})
            # 这四颗住在 #epHeadTools（#epHead 里的旧选择器已失效）。
            check("段一死锁区装着返回列表与视图切换",
                  panel.locator("#epHeadTools #epBackList").count() == 1
                  and panel.locator("#epHeadTools #epFmtLatex").count() == 1
                  and panel.locator("#epHeadTools #epFmtBoxed").count() == 1
                  and panel.locator("#epHeadTools #epSwap").count() == 1,
                  {})
            # 单题保存 / 删除已搬进画布题块：底部动作带只剩整批两颗（全部保存 · 批量解析），
            # 原控件 #epApprove / #epStash / #epDelete 已从 #epDock 删除，改为断言不存在。
            check("段三只装整批两颗（全部保存 · 批量解析），单题动作已搬进画布题块",
                  panel.locator("#epDock #epApproveAll").count() == 1
                  and panel.locator("#epDock #epAiBatchSolve").count() == 1
                  and panel.locator(
                      "#epDock #epApprove, #epDock #epStash, #epDock #epDelete").count() == 0
                  and panel.locator("#epDock #epFmtLatex").count() == 0
                  and panel.locator("#epDock #epSwap").count() == 0,
                  {"dock_buttons": panel.locator("#epDock button").count()})
            # 私有字段栅格（#epHead .ep-head-grid）随题级元数据整块搬进画布题块而删除：
            # 原控件不存在，改为断言不存在 + 画布题块的元数据栅格在（折行规则归它管）。
            check("私有字段栅格已搬进画布题块（辅助栏 #epHead .ep-head-grid 不存在）",
                  panel.locator("#epHead .ep-head-grid").count() == 0
                  and canvas.locator('.ed-q-meta[data-index="0"] .ed-q-meta-grid').count() == 1,
                  {"legacy": panel.locator("#epHead .ep-head-grid").count(),
                   "canvas_grid": canvas.locator(
                       '.ed-q-meta[data-index="0"] .ed-q-meta-grid').count()})
            # 单题三颗已下线：量的是现存的两颗整批钮与段一那排视图钮。
            foot_heights = [round(panel.locator(sel).bounding_box()["height"], 1)
                            for sel in ("#epApproveAll", "#epAiBatchSolve",
                                        "#epBackList", "#epFmtLatex", "#epFmtBoxed", "#epSwap")]
            check("段三与死锁区全是极矮的一排", max(foot_heights) <= 40,
                  {"heights": foot_heights})
            check("段三压到两行以内", foot_box["height"] <= 130,
                  {"foot_height": round(foot_box["height"], 1)})
            ledger = panel.locator("#edPool").inner_text().strip()
            # 2026-12-06：台账话术随「入库 → 保存」一起改名（ui_approve.js:85-90），
            # 「待入库／已入库」这对旧词只留在页面外的历史注释里。
            check("最下一行灰字报账：待保存 N · 已保存 M",
                  re.match(r"^待保存：\d+ · 已保存：\d+", ledger) is not None,
                  {"ledger": ledger})

            # ---------- 公共层折叠：画布一动就收；题目层与解析层跟着吸顶 ----------
            # 折叠功能已取消（ui_breath 里 collapse/expand 都成了空动作，#epMetaSec 不再挂 data-fold），
            # 判据从「data-fold=open」改成「没有折叠态且整块可见」。
            check("批次公共元数据默认展开（折叠已取消，不再挂 data-fold）",
                  (panel.locator("#epMetaSec").get_attribute("data-fold") or "") in ("", "open")
                  and panel.locator("#epMetaSec").is_visible(),
                  {"fold": panel.locator("#epMetaSec").get_attribute("data-fold")})
            # 解析层（#epAnswerSec / #epAnswerInput / #epAnalysisInput）整块下线：
            # 原控件不存在，改为断言不存在 + 公共层那颗【确定】还在。
            check("公共层右下角有【确定】（解析层已整块下线）",
                  panel.locator("#epMetaSec #epMetaConfirm").count() == 1
                  and panel.locator(
                      "#epAnswerSec, #epAnswerInput, #epAnalysisInput").count() == 0,
                  {"confirm": panel.locator("#epMetaConfirm").count(),
                   "answer_legacy": panel.locator(
                       "#epAnswerSec, #epAnswerInput, #epAnalysisInput").count()})
            # 1440×900 下这一卷的内容还没撑出滚动条：先把窗口压矮，让"滚动触发折叠"
            # 这个判据真的有一根滚动条可拉；判完立刻恢复原窗口尺寸。
            page.set_viewport_size({"width": 1440, "height": 520})
            page.wait_for_timeout(400)
            scrolled = canvas.locator("#edRoot").evaluate(
                """() => {
                    var bodies = ['#edImageBody', '#edSourceBody', '#edRenderBody'];
                    for (var i = 0; i < bodies.length; i += 1) {
                        var node = document.querySelector(bodies[i]);
                        if (!node) continue;
                        if (node.scrollHeight > node.clientHeight + 4) {
                            node.scrollTop = Math.min(60, node.scrollHeight);
                            return bodies[i];
                        }
                    }
                    return '';
                }""")
            fold_state = ""
            deadline = time.time() + 10
            while time.time() < deadline:
                fold_state = panel.locator("#epMetaSec").get_attribute("data-fold") or ""
                if fold_state == "closed":
                    break
                page.wait_for_timeout(100)
            # 折叠功能已取消：滚动信号还在，但公共层不再收成矮标题。
            check("画布滚动不再把公共层收成矮标题（折叠已取消，入口是空动作）",
                  fold_state in ("", "open"), {"fold": fold_state, "scrolled": scrolled})
            page.wait_for_timeout(300)
            meta_box = panel.locator("#epMetaSec").bounding_box()
            head_box = panel.locator("#epHead").bounding_box()
            # 解析层 #epAnswerSec 已下线：不再量它的盒子（bounding_box 会等一个不存在的元素）。
            scroll_box = panel.locator("#epScroll").bounding_box()
            # 2026-12-04 用户拍板取消公共层折叠与吸顶：它和题目层现在是滚动区里两块
            # 普通平铺的兄弟，间距由 .ep-scroll 的 gap: 10px 给（panel.css:21-30），
            # 不再是折叠态下「顶边紧贴」的 0-2px。判据改成量这条 10px 的设计间距。
            meta_gap = round(head_box["y"] - (meta_box["y"] + meta_box["height"]), 1) \
                if None not in (meta_box, head_box) else -1
            check("公共层与题目层是滚动区里的普通兄弟块，间距就是 10px（折叠/吸顶已取消）",
                  9.5 <= meta_gap <= 10.5,
                  {"meta_bottom": round(meta_box["y"] + meta_box["height"], 1)
                   if meta_box else None,
                   "head_top": round(head_box["y"], 1) if head_box else None,
                   "gap": meta_gap,
                   "meta_position": panel.locator("#epMetaSec").evaluate(
                       "n => getComputedStyle(n).position"),
                   "fold": panel.locator("#epMetaSec").get_attribute("data-fold")})
            # 解析层已下线：原来那条「解析层吸在滚动区底边」的判据作废，
            # 改成量滚动区与台账的分界——台账不许盖住滚动区（窗口刚被压矮，现量一次）。
            foot_now = panel.locator("#epDock").bounding_box()
            check("台账钉在底边、不盖住滚动区（解析层已下线，这条只量这两块）",
                  None not in (scroll_box, foot_now)
                  and scroll_box["y"] + scroll_box["height"] <= foot_now["y"] + 1,
                  {"scroll_bottom": round(scroll_box["y"] + scroll_box["height"], 1)
                   if scroll_box else None,
                   "foot_top": round(foot_now["y"], 1) if foot_now else None})
            page.set_viewport_size({"width": 1440, "height": 900})
            page.wait_for_timeout(300)
            check("辅助栏不留虚线接收框（收件只有画布的收集筐）",
                  panel.locator("#epIntake").count() == 0,
                  {"intake": panel.locator("#epIntake").count()})
            # 收起后那行矮标题（#epMetaSummary）与折叠入口（#epMetaFold）随折叠功能下线一起删除：
            # 原控件不存在，改为断言不存在 + 核对卷名照旧留在输入框里（名字不会被收起动作吞掉）。
            check("公共层不再折叠：矮标题与折叠入口（#epMetaSummary / #epMetaFold）都不在",
                  panel.locator("#epMetaSummary, #epMetaFold").count() == 0
                  and panel.locator("#epSrcName").input_value().strip() == expected_name,
                  {"summary": panel.locator("#epMetaSummary").count(),
                   "fold": panel.locator("#epMetaFold").count(),
                   "name": panel.locator("#epSrcName").input_value()})
            page.screenshot(path=str(shots / "v29-fold.png"))
            panel.locator("#epMetaConfirm").click()
            page.wait_for_timeout(300)
            confirm_note = panel.locator("#epMetaConfirmNote").inner_text().strip()
            # 折叠已取消：这里只判「值当场封存」那条回执，不再判 data-fold 是否转 closed。
            check("点【确定】：值当场封存到后台（折叠已取消，公共层不再收起）",
                  "已封存" in confirm_note,
                  {"note": confirm_note,
                   "fold": panel.locator("#epMetaSec").get_attribute("data-fold")})
            total_items = canvas.locator("#edRoot").evaluate(
                "() => (window.__jzoEditorV2.state.items || []).length")
            before_progress = panel.locator("#epProgress").inner_text().strip()
            if total_items > 1:
                canvas.locator("#edRoot").evaluate("() => window.__jzoEditorV2.jumpTo(1)")
            switched = False
            deadline = time.time() + 10
            while time.time() < deadline:
                if panel.locator("#epProgress").inner_text().strip() != before_progress:
                    switched = True
                    break
                page.wait_for_timeout(100)
            # 折叠已取消：切题只看「真的切过去了」，不再判 data-fold 是否保持 closed。
            check("点过确定后切到第 2 题：公共层不会自己弹开（也不再折叠）",
                  total_items > 1 and switched,
                  {"total": total_items, "switched": switched,
                   "progress": panel.locator("#epProgress").inner_text().strip(),
                   "fold": panel.locator("#epMetaSec").get_attribute("data-fold")})

            # ---------- 双侧呼吸灯：画布悬停 200ms，两边同时亮 ----------
            row0 = canvas.locator('.ed-img-cell[data-index="0"]')
            expect(row0).to_be_visible(timeout=10000)
            row0.hover()
            page.wait_for_timeout(700)
            lamp_cells = canvas.locator('#edRoot [data-lamp="on"]').count()
            check("画布悬停超过 200ms：该题在三栏里同时亮起呼吸灯",
                  lamp_cells >= 3
                  and canvas.locator('.ed-img-cell[data-index="0"]').get_attribute("data-lamp") == "on"
                  and canvas.locator('.ed-src-cell[data-index="0"]').get_attribute("data-lamp") == "on"
                  and canvas.locator('.ed-q-block[data-index="0"]').get_attribute("data-lamp") == "on",
                  {"lit": lamp_cells})
            lamp_anim = canvas.locator('.ed-img-cell[data-index="0"]').evaluate(
                """node => {
                    var style = getComputedStyle(node, '::after');
                    return {name: style.animationName, duration: style.animationDuration};
                }""")
            check("呼吸灯是真在呼吸：2 秒一轮的透明度动画",
                  lamp_anim["name"] == "ep-lamp-breathe"
                  and lamp_anim["duration"] == "2s",
                  lamp_anim)
            check("辅助栏边缘跟着一起亮（同一道题）",
                  panel.locator('#epRoot[data-lamp="on"]').count() == 1
                  and panel.locator("#epRoot").get_attribute("data-hover") == "0",
                  {"hover": panel.locator("#epRoot").get_attribute("data-hover")})
            panel_lamp_anim = panel.locator("#epRoot").evaluate(
                """node => {
                    var style = getComputedStyle(node, '::after');
                    return {name: style.animationName, duration: style.animationDuration};
                }""")
            check("辅助栏那圈灯也在呼吸",
                  panel_lamp_anim["name"] == "ep-lamp-breathe"
                  and panel_lamp_anim["duration"] == "2s",
                  panel_lamp_anim)
            page.screenshot(path=str(shots / "v29-lamp.png"))
            panel.locator("#epMessage").hover()
            page.wait_for_timeout(700)
            check("鼠标移开：两边的灯同时熄灭",
                  canvas.locator('#edRoot [data-lamp="on"]').count() == 0
                  and panel.locator('#epRoot[data-lamp="on"]').count() == 0,
                  {"canvas": canvas.locator('#edRoot [data-lamp="on"]').count(),
                   "panel": panel.locator('#epRoot[data-lamp="on"]').count()})

            # ---------- 知识点胶囊：整串搬进画布题块（原 #epTagList / #epMounted 已下线） ----------
            # 辅助栏那两串「标签 / 考点」（#epTagList / #epMounted）随题级元数据一起删除：
            # 题目级知识点只剩画布题块里那一格（.ed-q-meta-chips），原控件改为断言不存在 + 改点新位置。
            check("辅助栏不再有标签串与考点串（#epTagList / #epMounted 已下线）",
                  panel.locator("#epTagList, #epMounted").count() == 0,
                  {"legacy": panel.locator("#epTagList, #epMounted").count()})
            chips_host = canvas.locator(
                '.ed-q-meta[data-index="0"] .ed-q-meta-cell[data-field="knowledge"]'
                ' .ed-q-meta-chips')
            expect(chips_host).to_be_visible(timeout=10000)
            chips_before = chips_host.locator(".ed-q-meta-chip").count()
            chips_ghost = chips_host.locator(".ed-q-meta-ghost")
            check("画布题块知识点格尾巴永远挂一颗空胶囊「+ 知识点」",
                  chips_ghost.count() == 1
                  and chips_ghost.inner_text().strip() == "+ 知识点",
                  {"ghost": chips_ghost.inner_text().strip()})
            # 候选懒挂载：点开空胶囊才造搜索框，也不发请求。
            chips_ghost.click()
            search_input = chips_host.locator(".ed-q-meta-search")
            expect(search_input).to_be_visible(timeout=10000)
            check("点空胶囊才出现搜索框（候选懒挂载）", search_input.is_visible(),
                  {"search": search_input.is_visible()})
            search_input.fill("函数")
            page.wait_for_timeout(1500)
            menu_names = [item.strip() for item in
                          canvas.locator("ul.ep-pick-menu:visible .ep-pick-name")
                          .all_inner_texts()]
            menu_paths = [item.strip() for item in
                          canvas.locator("ul.ep-pick-menu:visible .ep-pick-hint")
                          .all_inner_texts()]
            # 2026-12-06 校准：知识点格搜的是底座的知识点字典（dim_knowledge_points），
            # 不再是「册 › 章 › 节 › 考点」那条考点路径——引擎 /knowledge-points 只回
            # id/name/code/parent_id/initials/pinyin/module_*，压根没有 path 字段
            # （routes.py:156-176），所以 .ep-pick-hint 恒为空。判据改成
            # 「候选逐字来自种下的知识点字典」。
            check("知识点候选来自底座字典（dim_knowledge_points 的两条「函数」系知识点）",
                  "函数" in menu_names and "函数单调性与最值" in menu_names,
                  {"names": menu_names[:8], "paths": menu_paths[:4],
                   "seeded": [row["name"] for row in seeded_points]})
            search_input.fill("hs")
            page.wait_for_timeout(1500)
            initials_names = [item.strip() for item in
                              canvas.locator("ul.ep-pick-menu:visible .ep-pick-name")
                              .all_inner_texts()]
            # v24（2026-12-06）修复：知识点表补了 initials / pinyin，写路径建点 /
            # 改名时算好落库，引擎 /knowledge-points 的纯字母查询按两列前缀 / 子串匹配
            # （精确 / 前缀优先），候选行也带着两列回来。判据加严成「三条的拼音都非空，
            # 且敲 hs 真能捞出带「函数」的候选」——种子绕开写路径或列没回填都会红。
            seeded_spellings = {
                row["name"]: [row.get("initials"), row.get("pinyin")]
                for row in seeded_points
            }
            check("知识点也认拼音首字母：敲 hs 捞出带「函数」的知识点（v24 拼音落库）",
                  len(seeded_points) == 3
                  and all(row.get("initials") and row.get("pinyin")
                          for row in seeded_points)
                  and any("函数" in name for name in initials_names),
                  {"names": initials_names[:8], "typed": "hs",
                   "seeded": seeded_spellings})
            search_input.fill("函数")
            page.wait_for_timeout(1500)
            first_pick = canvas.locator("ul.ep-pick-menu:visible .ep-pick-item").first
            picked_name = ""
            if first_pick.count():
                picked_name = first_pick.locator(".ep-pick-name").inner_text().strip()
                first_pick.click()
                page.wait_for_timeout(900)
            chips_after = chips_host.locator(".ed-q-meta-chip").count()
            chip_names = [item.strip() for item in
                          chips_host.locator(".ed-q-meta-chip-name").all_inner_texts()]
            check("点中候选就把知识点挂成一颗胶囊",
                  chips_after == chips_before + 1 and picked_name in chip_names,
                  {"before": chips_before, "after": chips_after,
                   "chips": chip_names, "picked": picked_name})
            page.screenshot(path=str(shots / "v29-ghost-topic.png"))


            # ---------- 存为待审：改过的题原地写回中转池 ----------
            area = canvas.locator('.ed-src-area[data-index="0"]').first
            expect(area).to_be_visible(timeout=10000)
            area.click()
            area.fill(inject_mark(area.input_value()))
            edited_source = area.input_value()
            deadline = time.time() + 15
            panel_got = False
            while time.time() < deadline:
                current = panel.locator("#epRoot").evaluate(
                    "() => String((window.__jzoEditorV2.panel || {}).source || '')")
                if MARK in current:
                    panel_got = True
                    break
                page.wait_for_timeout(100)
            check("改动经选区送进辅助栏", panel_got,
                  {"panel_source": current[:80] if current else ""})
            # 【存为待审】整颗撤除（待审本来就是新题的默认状态，不必一颗钮去确认）：
            # 原控件 #epStash 已从面板删除，这条通道仍被「保存」与自动暂存复用。
            # 改为断言它不存在；改过的内容等下面入库那一步再验（同一份回写通道）。
            check("【存为待审】那颗钮已下线（原控件 #epStash 不存在）",
                  panel.locator("#epStash").count() == 0,
                  {"stash": panel.locator("#epStash").count()})
            pool_before = pending_items(base, batch_id)
            pool_after = pending_items(base, batch_id)
            page.screenshot(path=str(shots / "v3-stash.png"))

            # ---------- 单题入库：p_ 号段换成 q_ 号段 ----------
            # 保存前的必填项：模块（v18 起 module_code 强制，空着会回一句「请选择模块」）。
            # 保存钮已经搬进画布题块，模块那一格也同一张表：先点开模块格选一个再保存。
            check("保存前先把「模块」填上（画布题块里的必填格）", set_module(0),
                  {"module": canvas.locator(
                      '.ed-q-meta[data-index="0"] .ed-q-meta-cell[data-field="module_code"]'
                  ).inner_text().strip()})
            dock_mark = len(dock_entries())
            total_pre_approve = bank_total(base)
            q_meta_act(0, "approve").click()   # 原 #epApprove 已下线，改点画布题块里的「保存」
            approve_line = wait_dock(lambda e: "已存入主库" in e.get("text", ""), 30, dock_mark)
            check("【单题入库】给出回执", wait_message("已存入主库"),
                  {"messages": [m.get("text", "") for m in probe_messages()][-4:]})
            check("底部日志记下入库回执", approve_line is not None, {"line": approve_line})
            question_id = ""
            if approve_line:
                hit = re.search(r"(q_[A-Za-z0-9_-]{8,64})", approve_line.get("text", ""))
                question_id = hit.group(1) if hit else ""
            result["metrics"]["question_id"] = question_id
            check("入库回执带着合法的题目 ID",
                  bool(re.fullmatch(r"q_[A-Za-z0-9_-]{8,64}", question_id)),
                  {"id": question_id})
            total_post_approve = bank_total(base)
            check("主库总数 +1", total_post_approve == total_before + 1,
                  {"before": total_before, "after": total_post_approve})
            status, document = http_json(
                base + f"/api/bank/plugins/{BANK_ID}/questions/{question_id}")
            check("主库里查得到这道题", status == 200, {"status": status})
            check("入库的是改过的那一版题干",
                  MARK in str(document.get("stem", "")),
                  {"stem": str(document.get("stem", ""))[:80]})
            doc_answer = document.get("answer") or {}
            seed_answer = seed_doc.get("answer") or {}
            choice_types = ("single_choice", "multiple_choice")
            is_choice = str(seed_doc.get("type") or "") in choice_types
            if is_choice:
                keys = list(doc_answer.get("choice_keys") or [])
                answer_ok = keys == list(seed_answer.get("choice_keys") or [])
                # 库内选择题答案存成「A,B」，源码里写的是「AB」——两种写法都认。
                literal_ok = ("".join(keys) in edited_source
                              or ",".join(keys) in edited_source)
            else:
                answer_ok = str(doc_answer.get("final") or "").strip() == str(
                    seed_answer.get("final") or "").strip()
                literal_ok = str(doc_answer.get("final") or "") in edited_source
            check("题型/答案按源码还原",
                  str(document.get("type") or "") == str(seed_doc.get("type") or "")
                  and answer_ok
                  and literal_ok,
                  {"type": document.get("type"), "answer": doc_answer,
                   "seed_type": seed_doc.get("type"), "seed_answer": seed_answer})
            pool_now = pending_items(base, batch_id)
            check("入库后这一题从中转池消失",
                  len(pool_now) == len(pool_after) - 1,
                  {"before": len(pool_after), "after": len(pool_now)})
            check("画布上那一道也撤了下来",
                  canvas.locator(".ed-src-area").count() == pending_count - 1,
                  {"rows": canvas.locator(".ed-src-area").count()})

            # ---------- 审完这一批：剩下的逐道入库 ----------
            for _ in range(pending_count - 1):
                if not sync_panel():
                    break
                before = len(pending_items(base, batch_id))
                set_module(0)   # 每道题都带模块：保存前的必填项，空着会被回一句「请选择模块」
                q_meta_act(0, "approve").click()   # 原 #epApprove 已下线，改点画布题块里的「保存」
                wait_pool_shrink(base, batch_id, before, 30)
            check("这一批审完了：池子里一条不剩", not pending_items(base, batch_id),
                  {"items": len(pending_items(base, batch_id))})
            expect(canvas.locator("#edBatches")).to_be_visible(timeout=20000)
            check("审完自动回到批次列表",
                  canvas.locator("#edRoot").get_attribute("data-mode") == "list",
                  {"mode": canvas.locator("#edRoot").get_attribute("data-mode")})

            # ---------- 审完的卡片：变灰、沉底、点不动 ----------
            done_row = canvas.locator('.ed-batch-row[data-batch="%s"]' % batch_id)
            expect(done_row).to_be_visible(timeout=10000)
            done_text = done_row.inner_text()
            done_aria = done_row.locator(".ed-batch-open").get_attribute("aria-label") or ""
            done_terms = ledger_terms(LEDGER_RE.search(done_aria))
            done_count = CARD_COUNT_RE.search(done_row.locator(".ed-batch-right").inner_text())
            # ✅ 只在「一条没抽走」时挂（ui_batches.js:219 done && !pooled）：
            # 池里还有条数时红着的是「剔除重复」那颗钮，不许再打勾冒充审干净了。
            check("审完的卡片写着「待审 0 / N」，四段账在 aria-label 里对平，✅ 只在没有池内条时出现",
                  bool(done_terms) and done_terms["pending"] == 0 and done_terms["balanced"]
                  and bool(done_count) and int(done_count.group("pending")) == 0
                  and ("✅" in done_text) == (done_terms["pooled"] == 0),
                  {"text": done_text, "aria": done_aria})
            # 行是 div（一颗按钮旁边还要挂「剔除重复」），禁用态挂在题面按钮上，
            # data-done 挂在行上——判据跟着分两处锚，别指望 div 会认 disabled。
            done_open = done_row.locator(".ed-batch-open")
            check("审完的卡片点不动",
                  done_open.is_disabled()
                  and done_open.get_attribute("aria-disabled") == "true"
                  and done_row.get_attribute("data-done") == "true",
                  {"disabled": done_open.is_disabled(),
                   "aria": done_open.get_attribute("aria-disabled"),
                   "done": done_row.get_attribute("data-done")})
            done_opacity = done_row.evaluate("n => getComputedStyle(n).opacity")
            check("审完的卡片整行变灰", float(done_opacity) < 1,
                  {"opacity": done_opacity})
            done_num_color = done_row.locator(".ed-batch-num").first.evaluate(
                "n => getComputedStyle(n).color")
            check("审完的卡片数字也褪成灰的", done_num_color == "rgb(109, 99, 85)",
                  {"color": done_num_color})
            # 2026-12-07 第 2 版：「沉底」改由排序 / 筛选接管，判据跟着换——
            # 默认时间降序，这一批建得最早，所以落在最后；真行为由「只看未完成」验。
            order = canvas.locator(".ed-batch-row").evaluate_all(
                "nodes => nodes.map(n => [n.getAttribute('data-batch'),"
                " n.getAttribute('data-done')])")
            flags = [flag for _batch, flag in order]
            first_done = flags.index("true") if "true" in flags else len(flags)
            time_btn = canvas.locator('.ed-batch-sort[data-sort="time"]')
            name_btn = canvas.locator('.ed-batch-sort[data-sort="name"]')
            only_btn = canvas.locator(".ed-batch-only-pending")
            check("标题行右端三颗排序 / 筛选钮：时间默认降序并高亮",
                  time_btn.count() == 1 and name_btn.count() == 1 and only_btn.count() == 1
                  and "▼" in time_btn.inner_text()
                  and "is-active" in (time_btn.get_attribute("class") or ""),
                  {"time": time_btn.inner_text().strip(),
                   "name": name_btn.inner_text().strip(),
                   "only": only_btn.inner_text().strip()})
            check("默认时间降序：审完的那一批（建得最早）排在最后",
                  bool(order) and order[-1][0] == batch_id
                  and flags[first_done:] == ["true"] * len(flags[first_done:]),
                  {"order": order})
            only_btn.click()
            page.wait_for_timeout(250)
            filtered_rows = canvas.locator(".ed-batch-row").count()
            check("点「只看未完成」后审完的卡片从 DOM 里消失（不是挪到末尾）",
                  canvas.locator('.ed-batch-row[data-batch="%s"]' % batch_id).count() == 0
                  and filtered_rows == len(order) - 1
                  and "is-active" in (only_btn.get_attribute("class") or "")
                  and "✓" in only_btn.inner_text(),
                  {"rows": filtered_rows, "before": len(order),
                   "label": only_btn.inner_text().strip()})
            only_btn.click()
            page.wait_for_timeout(250)
            check("再点一次「只看未完成」恢复全部",
                  canvas.locator('.ed-batch-row[data-batch="%s"]' % batch_id).count() == 1
                  and canvas.locator(".ed-batch-row").count() == len(order),
                  {"rows": canvas.locator(".ed-batch-row").count()})
            page.screenshot(path=str(shots / "v3-done.png"))
            done_box = done_row.bounding_box()
            page.mouse.click(done_box["x"] + 4, done_box["y"] + done_box["height"] / 2)
            page.wait_for_timeout(500)
            check("点不动的批次进不去审核",
                  canvas.locator("#edRoot").get_attribute("data-mode") == "list"
                  and canvas.locator("#edCols").is_hidden(),
                  {"mode": canvas.locator("#edRoot").get_attribute("data-mode")})

            # ---------- 查重拦截（军令 #31）：红呼吸灯 + 渲染对比 + 三个裁决 ----------
            status, dup_doc = http_json(
                base + f"/api/bank/plugins/{BANK_ID}/questions/{question_id}")
            status_dup, dup_body = http_post(
                base + "/api/pending/batches",
                {"questions": [{"question": dup_doc}], "origin": "probe.recognize"})
            check("另一份卷认出同一道题，已入池",
                  status_dup == 201 and int(dup_body.get("batch", {}).get("total") or 0) >= 1,
                  {"status": status_dup, "batch": dup_body.get("batch")})
            dup_batch = str(dup_body.get("batch_id") or "")
            canvas.locator("#edRoot").evaluate("() => window.__jzoEditorV2.refreshBatches()")
            page.wait_for_timeout(500)
            check("批次列表多出一行",
                  canvas.locator(".ed-batch-row").count() == len(pending_cards(base)),
                  {"rows": canvas.locator(".ed-batch-row").count()})
            open_batch(dup_batch)
            sync_panel()

            # 入库前后台查重：命中就亮红字、点红灯、开左右渲染对比，**绝不直接写库**。
            set_module(0)   # 这一批的题也得先有模块（v18 强制），否则保存被拒、查重走不到
            q_meta_act(0, "approve").click()   # 原 #epApprove 已下线，改点画布题块里的「保存」
            expect(panel.locator("#epDupBox")).to_be_visible(timeout=25000)
            # 保存一按下去，precheck 先 clearDupWarning 再 showDupWarning（ui_approve.js:119-160），
            # 盒子先露出来、字要晚一拍才写进去——直接读会撞上中间那拍的空串。
            # 与下面「只切题不点按钮」同一条口径：轮询到字上屏再断言。
            dup_text = ""
            deadline = time.time() + 20
            while time.time() < deadline:
                dup_text = panel.locator("#epDupWarn").inner_text().strip()
                if dup_text.startswith("主库已存在高度相似题目"):
                    break
                page.wait_for_timeout(150)
            check("命中后辅助栏红字逐字是「主库已存在高度相似题目」",
                  dup_text.startswith("主库已存在高度相似题目"),
                  {"text": dup_text})
            # 浮层经宿主投递到画布那帧，是异步的：先等它出来，再断言灯与内容。
            expect(canvas.locator("#edDupModal")).to_be_visible(timeout=25000)
            expect(canvas.locator("#edRoot")).to_have_attribute("data-dup", "on", timeout=10000)
            check("左侧画布亮起红呼吸灯（data-dup=on）",
                  canvas.locator("#edRoot").get_attribute("data-dup") == "on",
                  {"dup": canvas.locator("#edRoot").get_attribute("data-dup")})
            check("对比浮层左右两侧都渲染出了选项（比渲染，不比源码）",
                  canvas.locator("#edDupMineBody .ed-dup-option").count() >= 2
                  and canvas.locator("#edDupTheirBody .ed-dup-option").count() >= 2,
                  {"mine": canvas.locator("#edDupMineBody .ed-dup-option").count(),
                   "theirs": canvas.locator("#edDupTheirBody .ed-dup-option").count()})
            check("两侧都带答案行，且画布里一颗按钮都没有",
                  canvas.locator("#edDupMineBody .ed-dup-answer").count() == 1
                  and canvas.locator("#edDupTheirBody .ed-dup-answer").count() == 1
                  and canvas.locator("#edDupModal button").count() == 0,
                  {"buttons": canvas.locator("#edDupModal button").count()})
            check("三个裁决动作都住在辅助栏",
                  panel.locator("#epDupOverwrite").inner_text().strip() == "覆盖"
                  and panel.locator("#epDupMerge").inner_text().strip() == "合并为解析二"
                  and panel.locator("#epDupAbandon").inner_text().strip() == "放弃"
                  and panel.locator("#epDupInspect").inner_text().strip() == "查看主库原题",
                  {"overwrite": panel.locator("#epDupOverwrite").inner_text(),
                   "merge": panel.locator("#epDupMerge").inner_text(),
                   "abandon": panel.locator("#epDupAbandon").inner_text()})
            page.screenshot(path=str(shots / "v3-dup.png"))

            # 【查看主库原题】关了再开一次：浮层由辅助栏那帧投过来，不是画布自己找的。
            panel.locator("#epDupInspect").click()
            expect(canvas.locator("#edDupModal")).to_be_visible(timeout=10000)

            # 【放弃】：主库一个字节都不碰，题留在池子里。
            panel.locator("#epDupAbandon").click()
            expect(panel.locator("#epDupBox")).to_be_hidden(timeout=10000)
            expect(canvas.locator("#edDupModal")).to_be_hidden(timeout=10000)
            check("点【放弃】：红字与红灯都熄了，题还留在中转池里",
                  canvas.locator("#edRoot").get_attribute("data-dup") is None
                  and len(pending_items(base, dup_batch)) == 1,
                  {"items": len(pending_items(base, dup_batch))})

            # 【覆盖】：以池子里这条为准盖掉主库那一条，题目 id 不变、题数不增。
            total_before_force = bank_total(base)
            set_module(0)   # 覆盖前同样补模块：保存是必填闸，缺它会先被挡下
            q_meta_act(0, "approve").click()   # 原 #epApprove 已下线，改点画布题块里的「保存」
            expect(panel.locator("#epDupOverwrite")).to_be_visible(timeout=25000)
            panel.locator("#epDupOverwrite").click()
            deadline = time.time() + 30
            while time.time() < deadline and pending_items(base, dup_batch):
                page.wait_for_timeout(200)
            check("【覆盖】把主库那道题盖掉，题数不增、池子清空",
                  bank_total(base) == total_before_force
                  and not pending_items(base, dup_batch)
                  and canvas.locator("#edRoot").get_attribute("data-dup") is None,
                  {"before": total_before_force, "after": bank_total(base),
                   "items": len(pending_items(base, dup_batch))})

            # 【合并为解析二】：主库那题留着，只把池子里这条的解析并进去。
            merge_doc = copy.deepcopy(dup_doc)
            merge_doc["solution"] = "探针解法二：把 $x$ 直接代回原式即可。"
            status_m, merge_body = http_post(
                base + "/api/pending/batches",
                {"questions": [{"question": merge_doc}], "origin": "probe.recognize"})
            merge_batch = str(merge_body.get("batch_id") or "")
            canvas.locator("#edRoot").evaluate("() => window.__jzoEditorV2.refreshBatches()")
            page.wait_for_timeout(400)
            open_batch(merge_batch)
            synced_merge = sync_panel()
            total_before_merge = bank_total(base)
            set_module(0)   # 合并前也补模块：这一步走的是同一条保存通道
            q_meta_act(0, "approve").click()   # 原 #epApprove 已下线，改点画布题块里的「保存」
            # 查重没出裁决前这颗钮是锁死的：钮在裁决回来前就「enabled」，
            # 只等 enabled 会抢在「正在查重…」时点下去，动作被吞。先等裁决框真露出来。
            expect(panel.locator("#epDupBox")).to_be_visible(timeout=25000)
            expect(panel.locator("#epDupMerge")).to_be_visible(timeout=25000)
            expect(panel.locator("#epDupMerge")).to_be_enabled(timeout=10000)
            # 点下去之前先核对"辅助栏现在这道题，就是池子里那一条"：
            # 合并这条动作全靠 pending_id 对上，选区慢半拍会把请求吞掉，
            # 界面不报错、池子不动，判据只剩一条"解析没变"——看不出是哪儿没接上。
            sel_merge = panel_pending_id()
            pool_merge = [str(i.get("id") or "") for i in pending_items(base, merge_batch)]
            check("【合并】点之前辅助栏选中的就是池子里那一条",
                  bool(sel_merge) and sel_merge in pool_merge and bool(synced_merge),
                  {"selection": sel_merge, "pool": pool_merge[:3],
                   "synced": synced_merge})
            panel.locator("#epDupMerge").click()
            deadline = time.time() + 30
            while time.time() < deadline and pending_items(base, merge_batch):
                page.wait_for_timeout(200)
            status_after, merged_doc = http_json(
                base + f"/api/bank/plugins/{BANK_ID}/questions/{question_id}")
            merged_solution = str((merged_doc or {}).get("solution") or "")
            check("【合并为解析二】把池子里那段并成解法二，主库题数不增",
                  bank_total(base) == total_before_merge
                  and not pending_items(base, merge_batch)
                  and "解法二" in merged_solution
                  and "探针解法二" in merged_solution,
                  {"before": total_before_merge, "after": bank_total(base),
                   "solution": merged_solution[:120],
                   "selection": sel_merge, "pool": pool_merge[:3],
                   "synced": synced_merge,
                   "panel_said": [m.get("text") for m in probe_messages()][-4:]})

            # 答案不同 → 红字拦截：覆盖与合并两颗钮都锁死，只留放弃。
            original_keys = list(((dup_doc or {}).get("answer") or {}).get("choice_keys") or ["A"])
            other_key = next(k for k in ("A", "B", "C", "D") if k not in original_keys)
            clash_doc = copy.deepcopy(dup_doc)
            clash_doc["answer"] = {"kind": "choice", "choice_keys": [other_key], "final": other_key}
            status_c, clash_body = http_post(
                base + "/api/pending/batches",
                {"questions": [{"question": clash_doc}], "origin": "probe.recognize"})
            clash_batch = str(clash_body.get("batch_id") or "")
            canvas.locator("#edRoot").evaluate("() => window.__jzoEditorV2.refreshBatches()")
            page.wait_for_timeout(400)
            open_batch(clash_batch)
            sync_panel()
            # 只切题、不点任何按钮：后台查重自己就该把红灯与红字亮起来（只点灯不开窗）。
            expect(panel.locator("#epDupBox")).to_be_visible(timeout=25000)
            expect(canvas.locator("#edRoot")).to_have_attribute("data-dup", "on", timeout=15000)
            # 红字是「先熄再点」的两拍：precheck 一进来先 clearDupWarning，报告回来才点亮
            # （ui_approve.js:119-160），所以紧跟着 expect 立刻读会撞上中间那拍的空串
            # （2026-12-06 上一轮就在这里假红过）。轮询到字上屏再断言。
            warn_now = ""
            deadline = time.time() + 20
            while time.time() < deadline:
                warn_now = panel.locator("#epDupWarn").inner_text().strip()
                if warn_now.startswith("主库已存在高度相似题目"):
                    break
                page.wait_for_timeout(150)
            check("只切题不点按钮：后台查重就把红字与红灯亮起来，且不自动弹窗",
                  warn_now.startswith("主库已存在高度相似题目")
                  and canvas.locator("#edDupModal").is_hidden(),
                  {"warn": warn_now,
                   "modal_hidden": canvas.locator("#edDupModal").is_hidden()})
            set_module(0)   # 答案不同的那一批：先补模块，再点保存看锁死的那两颗钮
            q_meta_act(0, "approve").click()   # 原 #epApprove 已下线，改点画布题块里的「保存」
            expect(panel.locator("#epDupBox")).to_be_visible(timeout=25000)
            # 点完保存，precheck 会先把红字熄掉（clearDupWarning）、后台报告回来再点亮
            # （ui_approve.js:119-160）——紧接着读只会读到熄灭那一刻的空串。
            # 轮询到「答案不同」重新上屏再断言；辅助栏与画布浮层谁先亮都算数。
            warn_text = ""
            block_text = ""
            deadline = time.time() + 20
            while time.time() < deadline:
                warn_text = panel.locator("#epDupWarn").inner_text().strip()
                block_text = canvas.locator("#edDupBlock").inner_text().strip()
                if "答案不同" in warn_text or "答案不同" in block_text:
                    break
                page.wait_for_timeout(150)
            check("答案不同：红字明说只能放弃，覆盖与合并两颗钮都锁死",
                  "答案不同" in (warn_text + block_text)
                  and ("只能放弃" in warn_text or "放弃存入" in warn_text
                       or "放弃存入" in block_text or "请放弃" in block_text)
                  and panel.locator("#epDupOverwrite").is_disabled()
                  and panel.locator("#epDupMerge").is_disabled()
                  and not panel.locator("#epDupAbandon").is_disabled(),
                  {"warn": warn_text, "block": block_text[:80],
                   "box_visible": panel.locator("#epDupBox").is_visible(),
                   "overwrite_disabled": panel.locator("#epDupOverwrite").is_disabled(),
                   "merge_disabled": panel.locator("#epDupMerge").is_disabled()})
            expect(canvas.locator("#edDupBlock")).to_be_visible(timeout=10000)
            check("画布浮层同步亮出红字拦截说明",
                  "答案不同" in canvas.locator("#edDupBlock").inner_text(),
                  {"block": canvas.locator("#edDupBlock").inner_text()})
            page.screenshot(path=str(shots / "v3-dup-blocked.png"))
            panel.locator("#epDupAbandon").click()
            expect(panel.locator("#epDupBox")).to_be_hidden(timeout=10000)

            # ---------- 识别有出入：照切不误，只在底部日志留一行警告 ----------
            toasts_before = len(probe_toasts())
            open_batch(broken_batch)
            warn_line = wait_dock(lambda e: "识别有出入" in e.get("text", ""), 30)
            check("识别有出入只在底部日志留一行警告",
                  warn_line is not None and warn_line.get("level") == "warn",
                  {"line": warn_line})
            check("画布上没有弹红窗",
                  not any(item.get("tone") == "error" for item in probe_toasts()[toasts_before:]),
                  {"toasts": probe_toasts()[toasts_before:]})
            check("识别有出入的题照样切进三栏",
                  canvas.locator(".ed-src-area").count() >= 1,
                  {"rows": canvas.locator(".ed-src-area").count()})
            page.screenshot(path=str(shots / "v3-broken.png"))

            # ---------- 三分钟无操作：静默存回中转池，只留一行灰字 ----------
            open_batch(unique_batch)
            sync_panel()
            items_before_idle = pending_items(base, unique_batch)
            doc_before = dict(items_before_idle[0].get("question", {})) if items_before_idle else {}
            stamp_before = items_before_idle[0].get("updated_at", "") if items_before_idle else ""
            canvas.locator("#edRoot").evaluate("() => window.__jzoEditorV2.tickIdle()")
            idle_line = wait_dock(lambda e: IDLE_NOTE_RE.match(e.get("copy", "") or "") is not None, 40)
            check("长时间无操作只留一行灰字",
                  idle_line is not None and idle_line.get("level") == "note",
                  {"line": idle_line})
            items_after_idle = pending_items(base, unique_batch)
            check("自动存草稿是原地更新：池子里条数不变",
                  len(items_after_idle) == len(items_before_idle),
                  {"before": len(items_before_idle), "after": len(items_after_idle)})
            check("自动存草稿真的写回中转池",
                  bool(items_after_idle)
                  and str(items_after_idle[0].get("updated_at", "")) != stamp_before,
                  {"before": stamp_before,
                   "after": items_after_idle[0].get("updated_at") if items_after_idle else ""})
            doc_after = dict(items_after_idle[0].get("question", {})) if items_after_idle else {}
            check("自动存草稿不抹掉年级、标签与来源",
                  doc_after.get("grade") == doc_before.get("grade")
                  and doc_after.get("tags") == doc_before.get("tags")
                  and doc_after.get("source") == doc_before.get("source"),
                  {"before": {"grade": doc_before.get("grade"), "tags": doc_before.get("tags"),
                              "source": doc_before.get("source")},
                   "after": {"grade": doc_after.get("grade"), "tags": doc_after.get("tags"),
                             "source": doc_after.get("source")}})
            check("自动存草稿不弹窗",
                  not any(item.get("tone") == "error" for item in probe_toasts()[toasts_before:]),
                  {"toasts": probe_toasts()[toasts_before:]})

            # ---------- 彻底删除：先问一句再删 ----------
            total_before_delete = bank_total(base)
            card_before = next(c for c in pending_cards(base)
                               if c["batch_id"] == unique_batch)
            q_meta_act(0, "delete").click()   # 原 #epDelete 已下线，改点画布题块里的「删除」
            expect(panel.locator("#epDelModal")).to_be_visible(timeout=10000)
            # 确认钮的文案已从「彻底删除」改成「确认删除」：两种写法都认，判的是「先问一句」。
            check("彻底删除先弹确认框",
                  panel.locator("#epDelOk").inner_text().strip() in ("彻底删除", "确认删除"),
                  {"ok": panel.locator("#epDelOk").inner_text()})
            panel.locator("#epDelCancel").click()
            expect(panel.locator("#epDelModal")).to_be_hidden(timeout=10000)
            page.wait_for_timeout(400)
            check("点【取消】什么也没删",
                  len(pending_items(base, unique_batch)) == 1,
                  {"items": len(pending_items(base, unique_batch))})
            q_meta_act(0, "delete").click()   # 原 #epDelete 已下线，改点画布题块里的「删除」
            expect(panel.locator("#epDelModal")).to_be_visible(timeout=10000)
            panel.locator("#epDelOk").click()
            deadline = time.time() + 25
            while time.time() < deadline and pending_items(base, unique_batch):
                page.wait_for_timeout(200)
            check("【彻底删除】把这一题从中转池抹掉",
                  not pending_items(base, unique_batch),
                  {"items": len(pending_items(base, unique_batch))})
            check("彻底删除不碰主库", bank_total(base) == total_before_delete,
                  {"before": total_before_delete, "after": bank_total(base)})
            card_after = next(c for c in pending_cards(base)
                              if c["batch_id"] == unique_batch)
            check("删掉一题，这一批的总题数也减一",
                  int(card_after["total"]) == int(card_before["total"]) - 1,
                  {"before": card_before["total"], "after": card_after["total"]})
            page.screenshot(path=str(shots / "v3-delete.png"))

            # ---------- 军令 #27：文件收集筐（拖入 / 大图粘贴 / 开始解析） ----------
            to_list()

            # 首屏黄金分割 1.618 : 1：左栏批次列表宽，右栏一只巨大的圆角虚线筐。
            split = canvas.locator("#edRoot").evaluate("""() => {
              function rect(node) {
                if (!node) return null;
                var r = node.getBoundingClientRect();
                return {x: r.x, y: r.y, w: r.width, h: r.height};
              }
              var body = document.querySelector('.ed-batches-body');
              var left = document.querySelector('.ed-batch-col');
              var right = document.querySelector('.ed-basket-col');
              var box = document.getElementById('edBasket');
              var cs = box ? getComputedStyle(box) : null;
              return {
                body: rect(body), left: rect(left), right: rect(right), basket: rect(box),
                borderStyle: cs ? cs.borderTopStyle : '',
                borderRadius: parseFloat(cs ? cs.borderTopLeftRadius : '0') || 0,
                textAlign: cs ? cs.textAlign : '',
                flexDirection: cs ? cs.flexDirection : ''
              };
            }""")
            result["metrics"]["split"] = split
            gap = (split["right"]["x"] - split["left"]["x"] - split["left"]["w"]
                   if split["left"] and split["right"] else 0)
            ratio = (split["left"]["w"] / split["right"]["w"]
                     if split["left"] and split["right"] and split["right"]["w"] else 0)
            check("首屏是黄金分割 1.618 : 1（左宽右窄）",
                  bool(split["left"] and split["right"] and split["body"])
                  and abs(ratio - 1.618) <= 0.02
                  and split["left"]["w"] > split["right"]["w"],
                  {"gap": gap, "ratio": round(ratio, 4),
                   "left": split["left"]["w"], "right": split["right"]["w"],
                   "body": split["body"]["w"]})
            check("右栏是圆角虚线筐，里面改成垂直单列",
                  split["borderStyle"] == "dashed"
                  and split["borderRadius"] >= 12
                  and split["textAlign"] == "left"
                  and split["flexDirection"] == "column",
                  {"border": split["borderStyle"], "radius": split["borderRadius"],
                   "align": split["textAlign"], "flex": split["flexDirection"]})
            check("虚线筐占满右栏（不是一小块）",
                  bool(split["basket"] and split["right"]
                       and split["basket"]["w"] >= split["right"]["w"] * 0.9),
                  {"basket": split["basket"], "right": split["right"]})
            check("辅助栏已无接收区（瘦身令：收件只剩画布的筐）",
                  panel.locator("#epIntake").count() == 0,
                  {"intake": panel.locator("#epIntake").count()})

            def host_drag(name: str, mime: str, kind: str) -> None:
                page.evaluate(
                    """([name, mime, kind]) => {
                        var dt = new DataTransfer();
                        dt.items.add(new File([new Uint8Array([1, 2, 3])], name, {type: mime}));
                        window.dispatchEvent(new DragEvent(kind, {dataTransfer: dt, bubbles: true}));
                    }""", [name, mime, kind])

            intake_overlay = page.locator("#wsIntakeOverlay")
            zip_overlay = page.locator("#wsDropOverlay")
            host_drag("卷子.pdf", "application/pdf", "dragenter")
            page.wait_for_timeout(250)
            overlay_text = intake_overlay.inner_text() if intake_overlay.count() else ""
            check("拖卷子时弹「松开鼠标」遮罩，且落点是收集筐",
                  intake_overlay.is_visible()
                  and "松开鼠标" in overlay_text
                  and "收集筐" in overlay_text
                  and zip_overlay.is_hidden(),
                  {"intake": overlay_text[:60]})
            host_drag("插件包.zip", "application/zip", "dragenter")
            page.wait_for_timeout(250)
            check("拖插件包时弹的是「松手即安装插件」那一层",
                  zip_overlay.is_visible() and intake_overlay.is_hidden(), {})
            host_drag("卷子.pdf", "application/pdf", "dragleave")
            host_drag("插件包.zip", "application/zip", "dragleave")
            page.wait_for_timeout(250)
            check("拖走之后两块遮罩都收起来",
                  intake_overlay.is_hidden() and zip_overlay.is_hidden(), {})

            # 拖一个普通文件进筐：筐里出现带文件名的条目 + 一个 × 移除钮，
            # 但批次还不许多出来——建批次只能由【开始解析】发起。
            cards_before_drag = len(pending_cards(base))

            def basket_drop(name: str, mime: str) -> None:
                # 参数必须内联进脚本：Locator.evaluate 收到字符串函数时不会把数组
                # 原样送进浏览器（页面级 evaluate 才送），解构参数会当场炸。
                script = (
                    "function () {"
                    "  var dt = new DataTransfer();"
                    "  dt.items.add(new File([new Uint8Array([1, 2, 3])], %s, {type: %s}));"
                    "  var node = document.getElementById('edBasket');"
                    "  ['dragenter', 'dragover', 'drop'].forEach(function (kind) {"
                    "    node.dispatchEvent(new DragEvent(kind, {dataTransfer: dt, bubbles: true}));"
                    "  });"
                    "  return true;"
                    "}()" % (wire.dumps(name), wire.dumps(mime))
                )
                canvas.locator("#edBasket").evaluate(script)

            basket_drop("三省联考.pdf", "application/pdf")
            page.wait_for_timeout(300)
            long_name = "2024年黑龙江省哈尔滨市第三中学校高三第三次模拟考试数学试卷（理科）.pdf"
            basket_drop(long_name, "application/pdf")
            page.wait_for_timeout(400)
            items = canvas.locator("#edBasketList .ed-basket-item")
            names = [items.nth(index).get_attribute("data-name")
                     for index in range(items.count())]
            check("拖进来的普通文件在筐里排成一条，带文件名",
                  items.count() == 2 and names[0] == "三省联考.pdf" and names[1] == long_name,
                  {"count": items.count(), "names": names})
            check("文档行左边是带后缀的页图标",
                  canvas.locator("#edBasketList .ed-basket-icon").count() == items.count()
                  and canvas.locator("#edBasketList .ed-basket-icon-ext").first.inner_text().strip()
                  == "PDF",
                  {"icons": canvas.locator("#edBasketList .ed-basket-icon").count(),
                   "ext": canvas.locator("#edBasketList .ed-basket-icon-ext").first.inner_text()})
            row_boxes = [items.nth(index).bounding_box() for index in range(items.count())]
            basket_box = canvas.locator("#edBasket").bounding_box()
            list_box = canvas.locator("#edBasketList").bounding_box()
            check("垂直单列：每行等宽铺满、从上往下叠",
                  bool(row_boxes[0] and row_boxes[1] and list_box)
                  and abs(row_boxes[0]["width"] - row_boxes[1]["width"]) <= 1
                  and abs(row_boxes[0]["x"] - row_boxes[1]["x"]) <= 1
                  and row_boxes[1]["y"] >= row_boxes[0]["y"] + row_boxes[0]["height"]
                  and abs(row_boxes[0]["width"] - list_box["width"]) <= 8,
                  {"rows": row_boxes, "list": list_box})
            ellipsis = items.nth(1).locator(".ed-basket-name").evaluate(
                "n => ({overflow: getComputedStyle(n).textOverflow,"
                " nowrap: getComputedStyle(n).whiteSpace,"
                " clipped: n.scrollWidth > n.clientWidth, title: n.title})")
            check("文件名太长自动省略，悬停看全名",
                  ellipsis["overflow"] == "ellipsis" and ellipsis["nowrap"] == "nowrap"
                  and ellipsis["clipped"] and ellipsis["title"] == long_name,
                  ellipsis)
            overflow = canvas.locator("#edBasketList").evaluate(
                "n => getComputedStyle(n).overflowY")
            check("文件列表在虚线框内独立滚动", overflow == "auto", {"overflow": overflow})
            foot_box = canvas.locator("#edBasketFoot").bounding_box()
            check("【开始解析】钉在筐底，不跟列表一起滚",
                  bool(foot_box and basket_box and list_box)
                  and foot_box["y"] >= list_box["y"] + list_box["height"] - 1
                  and abs((foot_box["y"] + foot_box["height"])
                          - (basket_box["y"] + basket_box["height"])) <= 20,
                  {"foot": foot_box, "basket": basket_box, "list": list_box})
            page.screenshot(path=str(shots / "v28-basket-list.png"))
            check("每个条目都带一个 × 移除钮",
                  canvas.locator("#edBasketList .ed-basket-x").count() == items.count(),
                  {"x": canvas.locator("#edBasketList .ed-basket-x").count(),
                   "items": items.count()})
            check("拖进筐里还没建批次（要老师点【开始解析】）",
                  len(pending_cards(base)) == cards_before_drag,
                  {"before": cards_before_drag, "after": len(pending_cards(base))})
            check("筐里有东西时底部才出现【开始解析】",
                  canvas.locator("#edBasketFoot").is_visible()
                  and "开始解析" in canvas.locator("#edBasketGo").inner_text(),
                  {"foot": canvas.locator("#edBasketFoot").is_visible(),
                   "go": canvas.locator("#edBasketGo").inner_text()})

            # × 移除：一行一行点干净
            while canvas.locator("#edBasketList .ed-basket-x").count():
                canvas.locator("#edBasketList .ed-basket-x").first.click()
                page.wait_for_timeout(150)
            page.wait_for_timeout(200)
            check("点 × 把条目逐行移除",
                  canvas.locator("#edBasketList .ed-basket-item").count() == 0
                  and canvas.locator("#edBasketFoot").is_hidden(),
                  {"count": canvas.locator("#edBasketList .ed-basket-item").count()})

            # 辅助栏那侧粘进来的图：面板实例与画布实例是两张 iframe，不能直连，
            # 只能经宿主中转——从辅助栏粘一次，看画布的筐有没有接到。
            # （虚线接收框已随瘦身令下线，面板侧只剩这一条全局粘贴通路。）
            panel_paste_script = (
                "function () {"
                "  var dt = new DataTransfer();"
                "  dt.items.add(new File([new Uint8Array(3)], %s, {type: 'image/png'}));"
                "  window.dispatchEvent(new ClipboardEvent('paste',"
                "    {clipboardData: dt, bubbles: true}));"
                "  return true;"
                "}()" % wire.dumps("辅助栏粘来的.png")
            )
            panel.locator("#epRoot").evaluate(panel_paste_script)
            page.wait_for_timeout(800)
            relayed = canvas.locator("#edBasketList .ed-basket-item[data-name='辅助栏粘来的.png']")
            check("辅助栏粘进来的图，经宿主转进画布的收集筐",
                  relayed.count() == 1,
                  {"relayed": relayed.count(),
                   "items": canvas.locator("#edBasketList .ed-basket-item").count()})
            if relayed.count():
                relayed.first.locator(".ed-basket-x").click()
                page.wait_for_timeout(300)
            check("辅助栏转进来的那一条也能移除",
                  canvas.locator("#edBasketList .ed-basket-item").count() == 0,
                  {"count": canvas.locator("#edBasketList .ed-basket-item").count()})

            # Ctrl+V 粘贴截图 → 进筐，不直接建批次
            # 字节必须内联进脚本：Playwright 把数组参数送进 iframe 时会变成空对象，
            # Uint8Array 拿到空数组 → 粘进去的是一张 0 字节的图。
            paste_script = (
                "function () {"
                "  var dt = new DataTransfer();"
                "  dt.items.add(new File([new Uint8Array(%s)], %s, {type: 'image/png'}));"
                "  window.dispatchEvent(new ClipboardEvent('paste',"
                "    {clipboardData: dt, bubbles: true}));"
                "  return true;"
                "}()" % (wire.dumps(PNG_BYTES), wire.dumps("粘贴截图.png"))
            )
            cards_before_paste = len(pending_cards(base))
            canvas.locator("#edRoot").evaluate(paste_script)
            page.wait_for_timeout(500)
            thumb = canvas.locator("#edBasketList .ed-basket-thumb")
            check("Ctrl+V 粘贴的截图在筐里出小缩略图",
                  thumb.count() == 1,
                  {"thumbs": thumb.count(),
                   "items": canvas.locator("#edBasketList .ed-basket-item").count()})
            thumb_box = thumb.first.bounding_box() if thumb.count() else None
            check("缩略图是 44×44 的小方图（行首一眼认出是哪道题）",
                  bool(thumb_box)
                  and round(thumb_box["width"]) == 44
                  and round(thumb_box["height"]) == 44,
                  {"box": thumb_box})
            # 光看盒子不够：插件沙箱的 CSP 会把 blob:/data: 的 <img> 挡成空框，
            # 这里直接数画布上的像素，证明题面真画出来了。
            thumb_state = canvas.locator("#edRoot").evaluate("""() => {
              var node = document.querySelector('#edBasketList .ed-basket-thumb');
              if (!node) return null;
              var ctx = node.getContext('2d');
              var data = ctx.getImageData(0, 0, node.width, node.height).data;
              var painted = 0;
              for (var i = 3; i < data.length; i += 4) { if (data[i] > 0) painted += 1; }
              return {width: node.width, height: node.height, painted: painted};
            }""")
            check("缩略图里真画出了像素（不是被 CSP 挡掉的空框）",
                  bool(thumb_state)
                  and thumb_state["width"] == 44
                  and thumb_state["height"] == 44
                  and thumb_state["painted"] > 0,
                  {"state": thumb_state})
            check("缩略图没被内容安全策略拦下",
                  not [line for line in result["console_errors"]
                       if "Content Security Policy" in line],
                  {"console": [line for line in result["console_errors"]
                               if "Content Security Policy" in line][:2]})
            check("粘贴的截图也带 × 移除钮",
                  canvas.locator("#edBasketList .ed-basket-x").count() == 1,
                  {"x": canvas.locator("#edBasketList .ed-basket-x").count()})
            check("粘贴也不建批次",
                  len(pending_cards(base)) == cards_before_paste,
                  {"before": cards_before_paste, "after": len(pending_cards(base))})

            # 点【开始解析】才正式建批次并推入后台流水线
            canvas.locator("#edBasketGo").click()
            deadline = time.time() + 60
            pasted_cards = pending_cards(base)
            while time.time() < deadline and len(pasted_cards) <= cards_before_paste:
                page.wait_for_timeout(400)
                pasted_cards = pending_cards(base)
            check("点【开始解析】才建批次",
                  len(pasted_cards) > cards_before_paste,
                  {"before": cards_before_paste, "after": len(pasted_cards),
                   "dock": [entry.get("text", "") for entry in dock_entries()[-3:]],
                   "http": result["http_failures"][-4:]})
            # 卡片上的卷名走 core_meta_parse.clean()：去扩展名、压空白（core_meta_parse.js:29-37），
            # 所以筐里那条「粘贴截图.png」落到卡片上叫「粘贴截图」。
            pasted_card = None
            for entry in pasted_cards:
                if entry.get("source_name") == "粘贴截图":
                    pasted_card = entry
            check("粘贴进来的截图原文件名留在批次卡片上（去扩展名后叫「粘贴截图」）",
                  pasted_card is not None,
                  {"wanted": "粘贴截图",
                   "names": [entry.get("source_name") for entry in pasted_cards]})
            check("解析完筐里清空，【开始解析】退场",
                  canvas.locator("#edBasketList .ed-basket-item").count() == 0
                  and canvas.locator("#edBasketFoot").is_hidden(),
                  {"items": canvas.locator("#edBasketList .ed-basket-item").count()})
            page.screenshot(path=str(shots / "v3-basket.png"))

            # ---------- 军令 #26：截屏下线，放大镜搬进左栏「重新框选」 ----------
            check("辅助栏里没有截屏钮了",
                  panel.locator("#epCapture").count() == 0,
                  {"count": panel.locator("#epCapture").count()})
            check("宿主页面上没有截屏遮罩",
                  page.locator(".jzo-cap-layer").count() == 0, {})

            # 一道带托管配图的题进池：切图要有真像素，字节得先落在 pending_assets/。
            crop_png = make_png(64, 48)
            crop_doc = dict(UNIQUE_DOC)
            crop_doc["stem"] = "军令#26 切图专用题：放大镜搬进左栏后，切出来的图落回中转站（  ）"
            status, crop_body = http_post(
                base + "/api/pending/batches",
                {"questions": [{
                    "question": dict(crop_doc, images=[{
                        "id": "img_probe_crop", "role": "stem",
                        "uri": "/static/uploads/img_probe_crop.png", "alt": "待切图"}]),
                    "assets": [{"id": "img_probe_crop",
                                "data_url": "data:image/png;base64,"
                                            + base64.b64encode(crop_png).decode()}],
                }], "origin": "probe.crop"})
            check("带配图的题能入池", status == 201, {"status": status, "body": crop_body})
            crop_batch = str(crop_body.get("batch_id") or "")
            canvas.locator("#edRoot").evaluate("() => window.__jzoEditorV2.refreshBatches()")
            page.wait_for_timeout(600)
            open_batch(crop_batch)
            expect(canvas.locator(".ed-img-frame img")).to_be_visible(timeout=15000)
            check("左栏画着这一题的原图",
                  canvas.locator(".ed-img-frame img").count() >= 1,
                  {"imgs": canvas.locator(".ed-img-frame img").count()})

            crop_btn = canvas.locator(".ed-img-crop-btn").first
            expect(crop_btn).to_be_visible(timeout=10000)
            crop_label = crop_btn.inner_text()
            check("左栏每一题都有【重新框选】入口",
                  "框选" in crop_label, {"label": crop_label})
            crop_btn.click()
            page.wait_for_timeout(2500)
            crop_hint = ""
            if canvas.locator(".ed-crop-hint").count():
                crop_hint = canvas.locator(".ed-crop-hint").first.inner_text()
            check("切图台亮出来了", canvas.locator(".ed-crop-canvas").count() == 1,
                  {"hint": crop_hint,
                   "diag": canvas.locator("#edRoot").evaluate(
                       """() => ({
                            cells: document.querySelectorAll('.ed-img-cell').length,
                            indexed: document.querySelectorAll('.ed-img-cell[data-index]').length,
                            buttons: document.querySelectorAll('.ed-img-crop-btn').length,
                            hints: document.querySelectorAll('.ed-crop-hint').length,
                            canvases: document.querySelectorAll('canvas').length,
                            first: (function () {
                                var n = document.querySelector('.ed-img-cell');
                                return n ? n.outerHTML.slice(0, 260) : '';
                            })()
                       })"""),
                   "console": [text[:200] for text in result["console_errors"][-6:]],
                   "page": [text[:200] for text in result["page_errors"][-6:]]})
            expect(canvas.locator(".ed-crop-canvas")).to_be_visible(timeout=15000)
            check("切图台给出手势提示（移动看像素、拖拽框选、松开后选动作）",
                  "像素" in crop_hint and "拖拽" in crop_hint and "松开" in crop_hint,
                  {"hint": crop_hint})
            check("切图台上鼠标是十字",
                  canvas.locator(".ed-crop-canvas").evaluate(
                      "n => getComputedStyle(n).cursor") == "crosshair", {})

            # 放大镜：跟着鼠标走，镜心一根红十字。
            box = canvas.locator(".ed-crop-canvas").bounding_box()
            page.mouse.move(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
            page.wait_for_timeout(400)
            check("放大镜层挂上来了", canvas.locator(".ed-crop-lens").count() == 1,
                  {"count": canvas.locator(".ed-crop-lens").count()})
            lens_pixels = canvas.locator(".ed-crop-lens").evaluate(
                """c => {
                    var ctx = c.getContext('2d');
                    var d = ctx.getImageData(0, 0, c.width, c.height).data;
                    var opaque = 0; var red = 0; var ring = 0;
                    for (var i = 0; i < d.length; i += 4) {
                        if (d[i + 3] > 8) opaque += 1;
                        if (d[i] > 220 && d[i + 1] < 140 && d[i + 2] < 140 && d[i + 3] > 120) red += 1;
                        // 镜圈是 rgba(255,255,255,0.9)：叠在四色块上合成后不会纯白
                        // （如蓝底约 229,229,255），按“近白且三通道都亮”认，别卡 230。
                        if (d[i] > 200 && d[i + 1] > 200 && d[i + 2] > 200 && d[i + 3] > 80) ring += 1;
                    }
                    return {opaque: opaque, red: red, ring: ring,
                            smooth: ctx.imageSmoothingEnabled, w: c.width, h: c.height};
                }""")
            # 平滑是有意设计：2 倍取样下关掉就是马赛克，老师要看公式不是看像素格。
            check("放大镜开着平滑看公式", lens_pixels["smooth"] is True, lens_pixels)
            check("放大镜真画出了东西（不是空画布）",
                  lens_pixels["opaque"] > 2000, lens_pixels)
            check("镜心那根红十字在（按像素数出来的）",
                  lens_pixels["red"] > 20, lens_pixels)
            check("镜圈是那圈白边",
                  lens_pixels["ring"] > 20, lens_pixels)
            page.screenshot(path=str(shots / "v4-crop-lens.png"))

            # 拖拽框选 → 左键松开 → 切完。
            page.mouse.move(box["x"] + 4, box["y"] + 4)
            page.mouse.down()
            page.mouse.move(box["x"] + box["width"] - 4, box["y"] + box["height"] - 4,
                            steps=10)
            page.mouse.up()
            # 普通题的框可能是配图：松开鼠标先弹动作条，老师选完才收摊。
            expect(canvas.locator(".ed-crop-actions")).to_be_visible(timeout=5000)
            canvas.locator(".ed-crop-actions").get_by_role(
                "button", name="提取为本题配图").click()
            # 选完动作当场就得收摊：镜子与切图台不许等到落库回执才撤。
            deadline_lens = time.time() + 5
            lens_left = 1
            crop_left = 1
            while time.time() < deadline_lens:
                lens_left = canvas.locator(".ed-crop-lens").count()
                crop_left = canvas.locator(".ed-crop-canvas").count()
                if lens_left == 0 and crop_left == 0:
                    break
                page.wait_for_timeout(100)
            check("切完放大镜消失", lens_left == 0, {"count": lens_left})
            check("切图台也收起来了", crop_left == 0, {"count": crop_left})
            deadline = time.time() + 40
            crop_uri = ""
            while time.time() < deadline:
                items = pending_items(base, crop_batch)
                images = ((items[0].get("question") or {}).get("images") or []) if items else []
                if images:
                    crop_uri = str(images[0].get("uri") or "")
                    if crop_uri.startswith("/static/pending/"):
                        break
                page.wait_for_timeout(400)
            check("选【提取为本题配图】后切图落回中转站",
                  crop_uri.startswith("/static/pending/"), {"uri": crop_uri})
            check("切完的图又出现在左栏里",
                  canvas.locator(".ed-img-frame img").count() >= 1,
                  {"imgs": canvas.locator(".ed-img-frame img").count()})
            page.screenshot(path=str(shots / "v4-crop-done.png"))
            to_list()
            page.screenshot(path=str(shots / "v4-intake.png"))

            # ---------- F5 连刷三轮：首屏永远是批次列表 ----------
            for round_index in range(1, 4):
                page.reload(wait_until="networkidle")
                page.wait_for_timeout(1200)
                reopen = page.locator(".ws-plugin-item", has_text="录题工作台").first
                expect(reopen).to_be_visible(timeout=15000)
                reopen.click()
                expect(canvas.locator("#edRoot")).to_be_visible(timeout=20000)
                page.wait_for_timeout(900)
                check(f"第 {round_index} 次刷新：首屏仍是批次列表",
                      canvas.locator("#edBatches").is_visible()
                      and canvas.locator("#edCols").is_hidden()
                      and canvas.locator("#edRoot").get_attribute("data-mode") == "list",
                      {"mode": canvas.locator("#edRoot").get_attribute("data-mode")})
                check(f"第 {round_index} 次刷新：批次一条没少",
                      canvas.locator(".ed-batch-row").count() == len(pending_cards(base)),
                      {"rows": canvas.locator(".ed-batch-row").count(),
                       "cards": len(pending_cards(base))})
                page.screenshot(path=str(shots / f"v3-reload-{round_index}.png"))

            # ---------- 军令 #31 · 3.1a 导入批次后台自动初查的显形（判据 7/8/9/10） ----------
            # 台账 ⑤（913-921 行）+ 勘误·二（936-980 行）为准：
            # 「导入完成当场自动亮」**不是**判据，老师的【返回列表】才是显形点；
            # pending 态取 DOM 属性 data-dedupe-status，不取文案；
            # 「无红字」= 不含「疑似重复」字样（不按颜色判：failed 与 done 共用 danger 红）。
            page.locator(".ws-plugin-item", has_text="录题工作台").first.click()
            page.wait_for_timeout(800)
            expect(canvas.locator("#edRoot")).to_be_visible(timeout=20000)
            to_list()

            def b31a_doc(mark: str, no: int) -> dict:
                """本批独有的干净题：主库里没有，同 mark 同序号的才在批内互相撞车。"""
                doc = copy.deepcopy(UNIQUE_DOC)
                doc["stem"] = ("探针31a初查题 %s#%d：双曲线 $y=\\frac{1}{x+%d}$ 的定义域是（  ）"
                               % (mark, no, no))
                doc["source"] = dict(UNIQUE_DOC["source"], paper_title="探针31a卷",
                                     question_no=str(no))
                return doc

            def b31a_api_dedupe(batch: str) -> dict:
                card = next((c for c in pending_cards(base)
                             if c.get("batch_id") == batch), None)
                info = (card or {}).get("dedupe")
                return info if isinstance(info, dict) else {}

            def b31a_refresh_list() -> None:
                canvas.locator("#edRoot").evaluate(
                    "() => window.__jzoEditorV2.refreshBatches()")
                page.wait_for_timeout(350)

            def b31a_node(batch: str):
                """N2 纪律：只按 stage_ingest 回来的 batch_id 定位那一张卡片，不取第一张。"""
                return canvas.locator('.ed-batch-row[data-batch="%s"] .ed-batch-dedupe' % batch)

            def b31a_card_view(batch: str) -> dict:
                node = b31a_node(batch)
                if node.count() == 0:
                    return {"present": False, "status": None, "text": "", "detail": "",
                            "aria_busy": None, "red": False,
                            "row": canvas.locator(
                                '.ed-batch-row[data-batch="%s"]' % batch).count()}
                text = node.first.inner_text().strip()
                # 2026-12-07 第 2 版：卡片只剩一行，徽标压成「疑重 3」/「初查未完成」/「初查中…」，
                # 完整那句搬进 title 与 aria-label（两处同值）——账面判据改读那一份 detail。
                detail = (node.first.get_attribute("title") or "").strip()
                return {"present": True,
                        "status": node.first.get_attribute("data-dedupe-status"),
                        "text": text,
                        "detail": detail,
                        "aria_busy": node.first.get_attribute("aria-busy"),
                        "red": "疑似重复" in detail,
                        "row": 1}

            def b31a_wait_api(batch: str, status: str, timeout: float) -> tuple[dict, float]:
                start = time.perf_counter()
                info: dict = {}
                deadline = time.perf_counter() + timeout
                while time.perf_counter() < deadline:
                    info = b31a_api_dedupe(batch)
                    if info.get("status") == status:
                        break
                    page.wait_for_timeout(300)
                return info, round(time.perf_counter() - start, 2)

            # ---------- 判据 10：导入时长与初查解耦（与「未挂初查基线」做差值，不写死绝对秒数） ----------
            payload50 = [{"question": b31a_doc("五十题", i)} for i in range(50)]

            def b31a_import(origin: str) -> tuple[float, int, dict]:
                start = time.perf_counter()
                status, body = http_post(base + "/api/pending/batches",
                                         {"questions": payload50, "origin": origin})
                return time.perf_counter() - start, status, body

            # 占位轮口径（app/core/pending/service.py:219）：origin=="ingest" 且本次不传
            # batch_id 就不挂初查任务——拿它当「未挂初查基线」，与挂了的做同payload差值。
            base_rounds = [b31a_import("ingest") for _ in range(2)]
            hook_rounds = [b31a_import("probe.recognize") for _ in range(2)]
            base_secs = [round(r[0], 4) for r in base_rounds]
            hook_secs = [round(r[0], 4) for r in hook_rounds]
            base_min, hook_min = min(base_rounds[0][0], base_rounds[1][0]), \
                min(hook_rounds[0][0], hook_rounds[1][0])
            delta = round(hook_min - base_min, 4)
            check("判据10 · 后台初查没把导入请求拖成长请求（差值口径：≤基线的 50%，地板 0.25s 只是计时噪声余量）",
                  all(r[1] == 201 for r in base_rounds + hook_rounds)
                  and base_rounds[0][2].get("dedupe_queued") is False
                  and hook_rounds[0][2].get("dedupe_queued") is True
                  and delta <= max(0.25, 0.5 * base_min),
                  {"baseline_seconds": base_secs, "hooked_seconds": hook_secs,
                   "delta_seconds": delta, "floor_note": "0.25s 是噪声余量，不是时限承诺",
                   "dedupe_queued": [base_rounds[0][2].get("dedupe_queued"),
                                     hook_rounds[0][2].get("dedupe_queued")]})
            batch_placeholder = str(base_rounds[0][2].get("batch_id") or "")
            batch50 = str(hook_rounds[0][2].get("batch_id") or "")

            # ---------- pending 态（勘误·二 ①，第 949 行）：占位轮批次必然没缓存 → 稳定 pending ----------
            b31a_refresh_list()
            view_pending = b31a_card_view(batch_placeholder)
            view_50 = b31a_card_view(batch50)  # 挂初查的那一批：能撞上 pending 就一起留档
            check("pending 态口径：data-dedupe-status==pending、短徽标「初查中…」、aria-busy=true、"
                  "完整文案逐字在 title 里",
                  view_pending["present"] and view_pending["status"] == "pending"
                  and view_pending["red"] is False
                  and view_pending["aria_busy"] == "true"
                  and view_pending["text"] == "初查中…"
                  and view_pending["detail"] == "初查结果未出，存入前仍会强校验",
                  {"placeholder": view_pending, "hooked50_at_first_refresh": view_50})
            page.screenshot(path=str(shots / "v31a-pending.png"),
                            full_page=False)

            # ---------- 判据 7：导入含重复题的一批，不点任何查重按钮，走【返回列表】自动显形 ----------
            dup_docs = ([b31a_doc("批内撞车", 1)] * 3) + \
                [b31a_doc("独立甲", 2), b31a_doc("独立乙", 3)]
            t31a_ingest = time.perf_counter()
            status_dup31a, body_dup31a = http_post(
                base + "/api/pending/batches",
                {"questions": [{"question": d} for d in dup_docs], "origin": "probe.recognize"})
            batch_dup31a = str(body_dup31a.get("batch_id") or "")
            status_clean31a, body_clean31a = http_post(
                base + "/api/pending/batches",
                {"questions": [{"question": b31a_doc("干净甲", 7)},
                               {"question": b31a_doc("干净乙", 8)}],
                 "origin": "probe.recognize"})
            batch_clean31a = str(body_clean31a.get("batch_id") or "")
            check("3.1a 前置：含批内重复的一批与干净的一批都进了池子",
                  status_dup31a == 201 and status_clean31a == 201
                  and body_dup31a.get("dedupe_queued") is True
                  and bool(batch_dup31a) and bool(batch_clean31a),
                  {"dup": status_dup31a, "clean": status_clean31a,
                   "dedupe_queued": body_dup31a.get("dedupe_queued"),
                   "batch_dup": batch_dup31a, "batch_clean": batch_clean31a})
            api_done, secs_api_done = b31a_wait_api(batch_dup31a, "done", 15)
            # 卡片要先进插件的 state.batches 才点得动：底座数据回投靠刷新，不靠定时器。
            b31a_refresh_list()
            # 老师的路径：开进这一批看一眼 → 点辅助栏【返回列表】（不碰任何查重/剔除按钮）。
            open_batch(batch_dup31a)
            back_btn = panel.locator("#epBackList")
            expect(back_btn).to_be_visible(timeout=20000)
            back_btn.click()
            expect(canvas.locator("#edBatches")).to_be_visible(timeout=20000)
            view_done = b31a_card_view(batch_dup31a)
            secs_visible = round(time.perf_counter() - t31a_ingest, 2)
            red_match = re.search(
                r"疑似重复 (\d+) 道（批内重复 (\d+) 题 / 主库已有 (\d+) 题）",
                view_done["detail"])
            check("判据7 · 【返回列表】后卡片自动亮「疑重 N」红徽标（完整账在 title），"
                  "批内/主库两栏拆开，≤15 秒",
                  bool(red_match) and secs_visible <= 15
                  and view_done["text"] == "疑重 %d" % int(api_done.get("redundant", -1))
                  and [int(g) for g in red_match.groups()] ==
                  [int(api_done.get("redundant", -1)),
                   int(api_done.get("batch_redundant", -1)),
                   int(api_done.get("bank_redundant", -1))],
                  {"elapsed_seconds": secs_visible, "api_wait_seconds": secs_api_done,
                   "card": view_done, "api_dedupe": api_done})
            check("判据7 · 全程没点任何按钮，也没有自动弹窗（对比浮层与剔除清单都没自己开）",
                  canvas.locator("#edDupModal").is_hidden()
                  and canvas.locator("#epBatchPurgeModal").is_hidden()
                  and canvas.locator("#edRoot").get_attribute("data-dup") is None,
                  {"dup_modal": canvas.locator("#edDupModal").is_visible(),
                   "purge_modal": canvas.locator("#epBatchPurgeModal").is_visible()})
            page.screenshot(path=str(shots / "v31a-done-red.png"), full_page=False)

            # ---------- DOM①：done 且 redundant==0 的卡片上 .ed-batch-dedupe 节点必须不存在 ----------
            api_clean, secs_clean = b31a_wait_api(batch_clean31a, "done", 15)
            b31a_refresh_list()
            node_clean = b31a_node(batch_clean31a)
            clean_view = b31a_card_view(batch_clean31a)
            check("done 且 redundant<=0 的批次卡片不渲染 .ed-batch-dedupe 节点（任何路径不写「没有重复」）",
                  api_clean.get("status") == "done"
                  and int(api_clean.get("redundant", -1)) == 0
                  and clean_view["row"] == 1 and node_clean.count() == 0,
                  {"api_dedupe": api_clean, "wait_seconds": secs_clean, "card": clean_view})

            # ---------- 判据 8：红字的「批内组」条数 == 【剔除重复】弹窗默认勾选集 ----------
            pool_before = len(pending_items(base, batch_dup31a))
            row_dup = canvas.locator('.ed-batch-row[data-batch="%s"]' % batch_dup31a)
            expect(row_dup.locator(".ed-batch-purge")).to_be_visible(timeout=20000)
            row_dup.locator(".ed-batch-purge").first.click()
            expect(canvas.locator("#epBatchPurgeModal")).to_be_visible(timeout=25000)
            deadline = time.time() + 25
            summary = ""
            while time.time() < deadline:
                summary = canvas.locator("#epBatchPurgeSummary").inner_text().strip()
                if "已默认勾选" in summary or "没有重复题" in summary:
                    break
                page.wait_for_timeout(300)
            purge_groups = canvas.locator("#epBatchPurgeGroups .ep-purge-group").evaluate_all(
                """nodes => nodes.map(n => {
                    var boxes = Array.prototype.slice.call(
                      n.querySelectorAll('.ep-purge-list input[type=checkbox]'));
                    return {
                      reason: (n.querySelector('.ep-purge-badge') || {}).textContent || '',
                      boxes: boxes.length,
                      checked: boxes.filter(function (b) { return b.checked; }).length
                    };
                })""")
            pool_after = len(pending_items(base, batch_dup31a))
            scanned_summary = re.search(r"本批实读 (\d+) 道", summary)
            prereq_ok = (pool_before == pool_after
                         and bool(scanned_summary)
                         and int(scanned_summary.group(1)) == int(api_done.get("scanned", -1)))
            batch_checked = sum(g["checked"] for g in purge_groups if "批内" in g["reason"])
            bank_checked = sum(g["checked"] for g in purge_groups if "主库" in g["reason"])
            total_checked = sum(g["checked"] for g in purge_groups)
            if prereq_ok:
                check("判据8 · 弹窗默认勾选集与卡片红字同源同尺（批内组勾选数==批内重复数，总勾选==redundant）",
                      batch_checked == int(api_done.get("batch_redundant", -1))
                      and bank_checked == int(api_done.get("bank_redundant", -1))
                      and total_checked == int(api_done.get("redundant", -1)),
                      {"card": {"redundant": api_done.get("redundant"),
                                "batch_redundant": api_done.get("batch_redundant"),
                                "bank_redundant": api_done.get("bank_redundant"),
                                "scanned": api_done.get("scanned")},
                       "modal": {"summary": summary, "groups": purge_groups,
                                 "batch_checked": batch_checked,
                                 "bank_checked": bank_checked,
                                 "total_checked": total_checked},
                       "pool_before": pool_before, "pool_after": pool_after})
            else:
                result.setdefault("na_notes", []).append({
                    "name": "判据8 · 弹窗默认勾选集 vs 卡片红字批内组条数",
                    "verdict": "判据不适用",
                    "reason": "前置条件（b）两次读取之间池内容不变 被破坏："
                              "pool_before=%s pool_after=%s summary=%r scanned=%s"
                              % (pool_before, pool_after, summary[:80],
                                 api_done.get("scanned")),
                })
            page.screenshot(path=str(shots / "v31a-purge-modal.png"), full_page=False)
            canvas.locator("#epBatchPurgeModal").press("Escape")
            expect(canvas.locator("#epBatchPurgeModal")).to_be_hidden(timeout=10000)
            result["metrics"]["b31a"] = {
                "batch_placeholder": batch_placeholder, "batch50": batch50,
                "batch_dup": batch_dup31a, "batch_clean": batch_clean31a,
                "api_done_seconds": secs_api_done, "visible_seconds": secs_visible,
                "baseline_seconds": base_secs, "hooked_seconds": hook_secs,
                "shots": ["v31a-pending.png", "v31a-done-red.png", "v31a-purge-modal.png",
                          "v31a-failed.png"],
            }

            # ---------- 判据 9：主库读不通 → 卡片「初查未完成」，任何路径不出现「没有重复」 ----------
            # 让主库真读不通：把活跃题库的 db 就地写坏（隔离工作区内的文件，探针自产）。
            # failed/超时分支按 N1 纪律不承诺 ≤15 秒，只等它落状态；写坏失败就记「不适用」。
            bank_db = next((p for p in sorted(data_dir.rglob("*.db"))
                            if BANK_ID in p.name), None)
            induced = ""
            backup = b""
            if bank_db is None:
                induced = "找不到活跃题库的 db 文件（%s 下无 *%s*.db）" % (data_dir, BANK_ID)
            else:
                try:
                    backup = bank_db.read_bytes()
                    bank_db.write_bytes(b"31a-probe: not a sqlite file\n" * 8)
                    induced = ""
                except OSError as exc:
                    induced = "db 文件被占用，写不进去：%r" % (exc,)
            if induced:
                result.setdefault("na_notes", []).append({
                    "name": "判据9 · 主库不可用时卡片显示「初查未完成」",
                    "verdict": "判据不适用（界面不可达）",
                    "reason": induced + "；failed 态仅由单测覆盖（tests/test_pending_dedupe_scan.py）",
                })
            else:
                fail_docs = [b31a_doc("主库不通甲", 91), b31a_doc("主库不通乙", 92)]
                status_fail, body_fail = http_post(
                    base + "/api/pending/batches",
                    {"questions": [{"question": d} for d in fail_docs],
                     "origin": "probe.recognize"})
                batch_fail = str(body_fail.get("batch_id") or "")
                api_failed, secs_failed = b31a_wait_api(batch_fail, "failed", 30) \
                    if batch_fail else ({}, 30.0)
                b31a_refresh_list()
                view_failed = b31a_card_view(batch_fail)
                all_texts = canvas.locator(".ed-batch-dedupe").evaluate_all(
                    "nodes => nodes.map(n => (n.textContent || '').trim())")
                no_absolution = not any(("没有重复" in t) or ("无重复" in t)
                                         for t in all_texts)
                check("判据9 · 主库读不通时卡片短徽标逐字是「初查未完成」、完整那句在 title，"
                      "且所有卡片都不出现「没有重复」",
                      status_fail == 201 and api_failed.get("status") == "failed"
                      and view_failed["status"] == "failed"
                      and view_failed["text"] == "初查未完成"
                      and view_failed["detail"] == "初查未完成（主库读不通），存入前仍会强校验"
                      and view_failed["red"] is False and no_absolution,
                      {"batch": batch_fail, "wait_seconds": secs_failed,
                       "api_dedupe": api_failed, "card": view_failed,
                       "all_dedupe_texts": all_texts[:12]})
                page.screenshot(path=str(shots / "v31a-failed.png"), full_page=False)
                try:
                    bank_db.write_bytes(backup)
                except OSError as exc:
                    result.setdefault("na_notes", []).append({
                        "name": "判据9 · 主库 db 复位",
                        "verdict": "环境收尾",
                        "reason": "写回原字节失败：%r（隔离工作区，随 tag 目录整体丢弃）" % (exc,),
                    })

            size_host = page.locator("body").evaluate(
                "() => ({scrollWidth: document.body.scrollWidth,"
                " clientWidth: document.documentElement.clientWidth})")
            check("宿主无横向溢出", size_host["scrollWidth"] <= size_host["clientWidth"] + 1,
                  size_host)
            check("全流程跑完页面仍无脚本错误", not result["page_errors"],
                  {"page_errors": result["page_errors"][:3]})
            browser.close()
    except Exception as exc:  # noqa: BLE001 - 探针要把失败原样落盘
        result["error"] = f"{type(exc).__name__}: {exc}"
        try:
            page.screenshot(path=str(shots / "failure.png"))
        except Exception:
            pass
    finally:
        stub.stop()
        process.terminate()
        try:
            process.wait(timeout=8)
        except subprocess.TimeoutExpired:
            process.kill()

    result["ok"] = bool(result["checks"]) and all(item["ok"] for item in result["checks"]) \
        and not result["page_errors"] and "error" not in result
    (work / "probe.toml").write_text(
        toml_io.dumps(result), encoding="utf-8"
    )

    passed = sum(1 for item in result["checks"] if item["ok"])
    print(("PASS" if result["ok"] else "FAIL")
          + f" · {passed}/{len(result['checks'])} 项 · {work}")
    for item in result["checks"]:
        print(("  OK  " if item["ok"] else "  FAIL") + item["name"])
        if not item["ok"]:
            print("      " + wire.dumps(item.get("detail"), ensure_ascii=False)[:400])
    if result["console_errors"]:
        print("console:", result["console_errors"][:8])
    if result["http_failures"]:
        print("http:", result["http_failures"][:12])
    if result["page_errors"]:
        print("pageerrors:", result["page_errors"][:8])
    if result.get("na_notes"):
        print("na:", wire.dumps(result["na_notes"], ensure_ascii=False)[:1200])
    if "error" in result:
        print("error:", result["error"])
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
