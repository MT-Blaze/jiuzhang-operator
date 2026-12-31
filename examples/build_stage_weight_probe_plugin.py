from __future__ import annotations
import zipfile
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
SOURCE_DIR = ROOT / "examples" / "stage_weight_probe_plugin"
OUTPUT_ZIP = ROOT / "examples" / "stage_weight_probe_plugin.zip"
PLUGIN_ID = "org.example.stage-weight"
INCLUDED_FILES = (
    "plugin.toml",
    "dist/index.html",
    "dist/plugin.js", )
def main() -> None:
    if OUTPUT_ZIP.exists():
        OUTPUT_ZIP.unlink()
    with zipfile.ZipFile(OUTPUT_ZIP, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for relative in INCLUDED_FILES:
            source = SOURCE_DIR / relative
            if not source.is_file():
                raise SystemExit(f"缺少文件：{source}")
            zf.write(source, f"{PLUGIN_ID}/{relative}")
        zf.write(ROOT / "LICENSE", f"{PLUGIN_ID}/LICENSE")
    print(f"OK: {OUTPUT_ZIP} ({OUTPUT_ZIP.stat().st_size} bytes)")
if __name__ == "__main__":
    main()
