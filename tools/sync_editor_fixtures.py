from __future__ import annotations
import sys as _sys
from pathlib import Path as _path
_sys.path.insert(0, str(_path(__file__).resolve().parents[1]))
import sys
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from app.core.config import plugin_source_root  # noqa: E402
PLUGIN_SOURCE_DIR = plugin_source_root() or (ROOT / "plugins")
from app.core import toml_io, wire
PLUGIN_DIR = PLUGIN_SOURCE_DIR / "org.jiuzhang.editor"
FIXTURES = PLUGIN_DIR / "dev" / "fixtures.toml"
SCRIPT = PLUGIN_DIR / "dist" / "dev_fixtures.js"
BEGIN = "  //# FIXTURES-BEGIN"
END = "  //# FIXTURES-END"
DECL = "  var DEV_FIXTURES = "
def rendered() -> str:
    document = toml_io.load(FIXTURES, {})
    data = document.get("questions")
    if not isinstance(data, list):
        raise SystemExit("fixtures.toml 必须包含 questions 数组")
    return DECL + wire.dumps(data, ensure_ascii=False, indent=2) + ";"
def main() -> int:
    text = SCRIPT.read_text(encoding="utf-8")
    start = text.index(BEGIN)
    end = text.index(END)
    head = text[: start + len(BEGIN) + 1]
    tail = text[end:]
    SCRIPT.write_text(head + rendered() + "\n" + tail, encoding="utf-8")
    print(f"已同步假数据到 {SCRIPT}（来源 {FIXTURES}）")
    return 0
if __name__ == "__main__":
    sys.exit(main())
