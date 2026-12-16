"""Shared static asset loaders (CSS stylesheets, SVG icons, logos, HTML templates)."""

from __future__ import annotations

import base64
from functools import lru_cache
from pathlib import Path

import streamlit as st

UI_DIR = Path(__file__).resolve().parents[1]
STYLES_PATH = UI_DIR / "styles" / "main.css"
ICONS_DIR = UI_DIR / "styles" / "icons"
LOGO_PATH = ICONS_DIR / "foxlab_logo.png"
SAVE_AS_TEMPLATE_PATH = UI_DIR / "styles" / "save_as_button.html"


@lru_cache(maxsize=32)
def load_svg_icon(name: str) -> str:
    """Load an SVG icon file from styles/icons/<name>.svg."""
    svg_path = ICONS_DIR / f"{name}.svg"
    if not svg_path.is_file():
        return ""
    return svg_path.read_text(encoding="utf-8").strip()


@lru_cache(maxsize=8)
def load_image_data_uri(path: Path) -> str:
    """Encode a local PNG/SVG image as an inline data URI for HTML embedding."""
    if not path.is_file():
        return ""
    suffix = path.suffix.lower()
    mime = "image/svg+xml" if suffix == ".svg" else "image/png"
    encoded = base64.b64encode(path.read_bytes()).decode("ascii")
    return f"data:{mime};base64,{encoded}"


def load_logo_data_uri() -> str:
    """Return the FoxLab logo encoded as a PNG data URI."""
    return load_image_data_uri(LOGO_PATH)


def load_styles() -> None:
    """Inject external CSS stylesheet from styles/main.css."""
    if STYLES_PATH.is_file():
        css = STYLES_PATH.read_text(encoding="utf-8")
        st.markdown(f"<style>{css}</style>", unsafe_allow_html=True)
