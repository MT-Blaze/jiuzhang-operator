# -*- coding: utf-8 -*-
"""宿主中继的公共元数据白名单：面板发的字段，一个都不许在中继这一层被丢掉。

2026-12-05 的 P0 现场：``static/js/stage_relay_io.js`` 的 ``metaBody`` 白名单里没有
``exam_level``（也没有昨天新加的 7 枚字典主键）。面板选完层级点【确定】，层级在宿主
中继这一层被丢掉 → 底座回执里没有它 → ``renderMetaView`` 把面板值回写成空 →
保存被「考试层级必填」拦下。真机等于用不了，而单测全绿——因为没人量过这张白名单。

这个模块把「面板实际会发什么」与「中继实际放行什么」钉在一起：

1. 面板载荷（``ui_std_name.js`` 的 ``payload`` + ``ui_meta_fields.js`` 的 ``metaIds()``）
   里的每一个键，必须在 ``metaBody`` 白名单里出现；
2. 白名单里的每个文本字段，取值表达式必须引到它自己那个键名——防的是
   ``exam_level: textValue(payload, "exam_lvl")`` 这种复制粘贴改一半；
3. 字典主键集合必须与插件后端 ``META_ID_FIELDS`` 逐枚相同，多一枚少一枚都判红；
4. 机构 / 多校 / 场景下线（2026-12-05）：``exam_org_name`` / ``schools`` / ``scene_type``
   三个键恒空，从白名单移除后不许回来；``exam_org_id`` 暂时保留，与 ``META_ID_FIELDS`` 对齐。

插件源码在兄弟仓库 ``jiuzhang-plugins``；那份源码不在场时，第 1/3 条的交叉核对
跳过（测试名、原因都会打出来），只用内置的载荷清单先顶着——不许假绿。

运行：``.venv/Scripts/python.exe -m unittest tests.test_relay_meta_whitelist``
"""

from __future__ import annotations

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

from app.core.config import plugin_source_root  # noqa: E402

PLUGIN_SOURCE_DIR = plugin_source_root()
RELAY_JS = ROOT / "static/js/stage_relay_io.js"
STD_NAME_JS = "org.jiuzhang.editor/dist/ui_std_name.js"
META_FIELDS_JS = "org.jiuzhang.editor/dist/ui_meta_fields.js"
META_IDS_PY = "org.jiuzhang.editor/backend/pending/meta/ids.py"

# 面板【确定】时真正会发的公共字段（快照）。exam_level 与 7 枚字典主键是本轮 P0 修的对象。
# 机构 / 多校 / 场景下线（2026-12-05）：exam_org_name、schools 已从面板载荷里退场。
PANEL_META_FIELDS = (
    "year", "region", "grade", "body",
    "exam_level",
    "exam_type", "month", "mock_round", "semester",
    "school_ids",
    "source_name", "display_name",
    "region_id", "exam_level_id", "exam_type_id",
    "grade_id", "exam_org_id",
)

# 白名单里「文本直取」的字段：每一枚都得在自己的取值表达式里点自己的键名。
TEXT_FIELDS = (
    "region", "grade", "body", "exam_level", "exam_type",
    "semester", "source_name", "display_name",
)

# 面板发的 batch_id 走 URL 路径，不进 PATCH 请求体，核对时排除。
URL_ONLY_FIELDS = {"batch_id"}


def _block(text: str, marker: str, opener: str = "{", closer: str = "}") -> str:
    """取 marker 之后第一对括号里的原文（括号按层数配对，不靠缩进猜）。"""
    start = text.index(marker)
    open_at = text.index(opener, start)
    depth = 0
    for index in range(open_at, len(text)):
        char = text[index]
        if char == opener:
            depth += 1
        elif char == closer:
            depth -= 1
            if depth == 0:
                return text[open_at + 1:index]
    raise AssertionError(f"找不到 {marker} 的闭合 {closer}")


def _object_entries(block: str) -> dict[str, str]:
    """把对象字面量的顶层 key: 表达式 拆出来（只认行首键名，够用且不易误伤）。"""
    entries: dict[str, str] = {}
    for line in block.splitlines():
        match = re.match(r"\s*([A-Za-z_][A-Za-z0-9_]*)\s*:\s*(.+)$", line)
        if match:
            entries[match.group(1)] = match.group(2).strip()
    return entries


def relay_meta_whitelist() -> dict[str, str]:
    """中继白名单：metaBody 字面量 + 之后补写的字典主键。"""
    text = RELAY_JS.read_text(encoding="utf-8")
    body = _object_entries(_block(text, "var metaBody = {"))

    # 字典主键是字面量之后按 META_ID_KEYS 逐枚补写的，测试要跟着那张表走。
    # 表被整段删掉时不当场炸：交给 test_01 报「漏了哪几枚」，那份证词才好读。
    if "var META_ID_KEYS =" in text:
        keys_block = _block(text, "var META_ID_KEYS =", "[", "]")
        for key in re.findall(r'"([a-z_]+)"', keys_block):
            body.setdefault(key, "META_ID_KEYS")
    for key in re.findall(r"metaBody\.([a-z_]+)\s*=", text):
        body.setdefault(key, "metaBody." + key)
    return body


def plugin_payload_fields() -> tuple[set[str], set[str]]:
    """插件侧的真载荷：payload 的键集 与 metaIds() 里的字典主键键集。"""
    namer = PLUGIN_SOURCE_DIR / STD_NAME_JS
    fields = PLUGIN_SOURCE_DIR / META_FIELDS_JS
    payload = set(_object_entries(_block(namer.read_text(encoding="utf-8"), "var payload = {")))
    ids = set(_object_entries(_block(fields.read_text(encoding="utf-8"), "function metaIds()", "{", "}")))
    return payload, {key for key in ids if key.endswith("_id")}


class RelayMetaWhitelistTest(unittest.TestCase):
    """白名单 ⊇ 面板载荷，且每个字段都接在自己的键上。"""

    def test_01_full_panel_payload_survives_relay(self) -> None:
        whitelist = relay_meta_whitelist()
        missing = [name for name in PANEL_META_FIELDS if name not in whitelist]
        self.assertEqual(
            missing, [],
            "中继白名单漏字段：" + "、".join(missing)
            + "（漏了就在宿主这一层被丢掉，回执再把面板值刷回空）")
        # 本轮 P0 的主角单独点名，免得日后被「重构」顺手删掉。
        for name in ("exam_level", "region_id", "exam_level_id", "exam_type_id",
                     "grade_id", "school_id", "exam_org_id"):
            self.assertIn(name, whitelist)
        self.assertNotIn("subject", whitelist, "学科已退出批次公共元数据")
        self.assertNotIn("subject_id", whitelist, "学科已退出批次公共元数据")

    def test_02_text_fields_are_wired_to_their_own_key(self) -> None:
        whitelist = relay_meta_whitelist()
        for name in TEXT_FIELDS:
            expression = whitelist.get(name, "")
            self.assertIn(f'"{name}"', expression,
                          f"{name} 的取值表达式没点到自己的键名：{expression}")

    def test_03_id_keys_match_plugin_backend(self) -> None:
        source = PLUGIN_SOURCE_DIR / META_IDS_PY
        if not source.exists():
            self.skipTest(f"插件源码不在场：{source}")
        declared = tuple(re.findall(r'"([a-z_]+)"', _block(source.read_text(encoding="utf-8"),
                                                           "META_ID_FIELDS = (", "(", ")")))
        relay = tuple(re.findall(r'"([a-z_]+)"', _block(
            RELAY_JS.read_text(encoding="utf-8"), "var META_ID_KEYS =", "[", "]")))
        self.assertEqual(sorted(relay), sorted(declared),
                         "中继的字典主键表与插件后端的 META_ID_FIELDS 不一致")

    def test_04_plugin_payload_is_fully_whitelisted(self) -> None:
        namer = PLUGIN_SOURCE_DIR / STD_NAME_JS
        fields = PLUGIN_SOURCE_DIR / META_FIELDS_JS
        if not (namer.exists() and fields.exists()):
            self.skipTest(f"插件源码不在场：{PLUGIN_SOURCE_DIR}")
        whitelist = relay_meta_whitelist()
        payload, ids = plugin_payload_fields()
        intent = (payload - URL_ONLY_FIELDS) | ids
        self.assertTrue(intent, "插件载荷解析出空集合，判据失效")
        missing = sorted(intent - set(whitelist))
        self.assertEqual(missing, [], "插件会发、中继却不放行：" + "、".join(missing))

    def test_05_patch_body_is_the_whitelisted_object(self) -> None:
        """白名单对象必须原样成为 PATCH 请求体，中间不许再套一层裁剪。"""
        text = RELAY_JS.read_text(encoding="utf-8")
        self.assertIn("body: JSON.stringify(metaBody)", text)
        self.assertIn('method: "PATCH"', text.split("var metaBody = {")[1])

    def test_06_retired_fields_have_left_the_whitelist(self) -> None:
        """机构 / 多校 / 场景下线：这三枚键恒空，白名单里不许再挂着纯噪声。

        exam_org_id 暂时保留（与 META_ID_KEYS / 后端 META_ID_FIELDS 对齐），这里只钉三枚
        文本/数组键——少删一枚就等于每批 PATCH 多送一个空字段。
        """
        text = RELAY_JS.read_text(encoding="utf-8")
        body = _object_entries(_block(text, "var metaBody = {"))
        for gone in ("exam_org_name", "schools", "scene_type"):
            self.assertNotIn(gone, body, f"{gone} 已下线，不许留在白名单里")
        self.assertIn("exam_org_id", relay_meta_whitelist(),
                      "exam_org_id 暂时保留：与 META_ID_KEYS 对齐")


if __name__ == "__main__":
    unittest.main()
