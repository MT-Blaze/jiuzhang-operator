from __future__ import annotations
from typing import Any
DERIVED_IMAGE_FIELDS = ("tikz_uri", "tikz_engine", "tikz_error")
def _image_target(reference: str) -> str:
    if "{" in reference and "}" in reference:
        return reference[reference.find("{") + 1 : reference.rfind("}")].strip()
    if "](" in reference and reference.endswith(")"):
        return reference[reference.find("](") + 2 : -1].strip()
    return reference.strip()
def is_remote_image(reference: str) -> bool:
    target = _image_target(reference).strip("\"'")
    lowered = target.lower()
    if lowered.startswith(("asset://", "uploads/", "/static/", "./", "../")):
        return False
    return lowered.startswith(("http://", "https://", "//", "data:", "file:"))
def strip_derived_fields(images: Any) -> None:
    if not isinstance(images, list):
        return
    for image in images:
        if isinstance(image, dict):
            for key in DERIVED_IMAGE_FIELDS:
                image.pop(key, None)
