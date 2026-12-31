from __future__ import annotations
import sys
import zipfile
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
SOURCE_DIR = ROOT / "examples" / "template-plugin"
OUTPUT_ZIP = ROOT / "examples" / "template-plugin.zip"
PLUGIN_ID = "org.example.template"
INCLUDED_FILES = (
    "plugin.toml",
    "LICENSE",
    "dist/index.html",
    "dist/layout.css",
    "dist/ui.css",
    "dist/core_host.js",
    "dist/ui_render.js",
    "dist/plugin.js", )
def main() -> None:
    if OUTPUT_ZIP.exists():
        OUTPUT_ZIP.unlink()
    with zipfile.ZipFile(OUTPUT_ZIP, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for relative in INCLUDED_FILES:
            source = SOURCE_DIR / relative
            if not source.is_file():
                raise SystemExit(f"缺少文件：{source}")
            zf.writestr(f"{PLUGIN_ID}/{relative}", source.read_bytes())
    print(f"OK: {OUTPUT_ZIP} ({OUTPUT_ZIP.stat().st_size} bytes, {len(INCLUDED_FILES)} files)")
    return sys.exit(0)
if __name__ == "__main__":
    main()
