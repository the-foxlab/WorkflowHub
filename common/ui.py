"""Shared Streamlit UI chrome reused across all FoxLab WorkflowHub apps."""

from __future__ import annotations

import html
from dataclasses import dataclass
from typing import Callable, Sequence

import streamlit as st

from WorkflowHub.common.assets import load_logo_data_uri, load_svg_icon

WORKFLOWHUB_GITHUB_URL = "https://github.com/the-foxlab/WorkflowHub"


@dataclass(frozen=True)
class NavItem:
    """Single navigation button in the static left rail."""

    id: str
    label: str
    icon: str
    slug: str = ""

    @property
    def key_slug(self) -> str:
        return self.slug or self.id


def render_app_sidebar(
    *,
    title: str,
    subtitle: str,
    icon_name: str,
    on_home: Callable[[], None],
    section_label: str = "",
    items: Sequence[NavItem] = (),
    active_id: str = "",
    on_select: Callable[[str], None] | None = None,
    footer: Callable[[], None] | None = None,
) -> None:
    """Render the shared static left navigation rail with optional nav items and footer."""
    with st.sidebar:
        logo_uri = load_logo_data_uri()
        logo_img = (
            f'<img class="rail-hub-logo" src="{logo_uri}" alt="FoxLab Logo" />'
            if logo_uri
            else ""
        )
        st.markdown(
            f"""
            <div class="rail-hub-brand">
              {logo_img}
              <span class="rail-hub-name">FoxLab WorkflowHub</span>
            </div>
            """,
            unsafe_allow_html=True,
        )

        st.button(
            "All Apps",
            key="nav_back_home",
            icon=":material/arrow_back:",
            width="stretch",
            on_click=on_home,
        )

        nav_header = (
            f'<div class="rail-divider"></div>'
            f'<div class="rail-section-label">{html.escape(section_label)}</div>'
            if items and section_label
            else ""
        )
        st.markdown(
            f"""
            <div class="rail-brand">
              <div class="rail-brand-icon">{load_svg_icon(icon_name)}</div>
              <div class="rail-brand-text">
                <div class="rail-brand-title">{html.escape(title)}</div>
                <div class="rail-brand-sub">{html.escape(subtitle)}</div>
              </div>
            </div>
            {nav_header}
            """,
            unsafe_allow_html=True,
        )

        for item in items:
            st.button(
                item.label,
                key=f"nav_tile_{item.key_slug}",
                icon=item.icon,
                type="primary" if active_id == item.id else "secondary",
                width="stretch",
                on_click=on_select,
                args=(item.id,),
            )

        if footer is not None:
            footer()

        gh_svg = load_svg_icon("github")
        st.markdown(
            f"""
            <div class="rail-hub-footer">
              <a class="rail-github-link" href="{WORKFLOWHUB_GITHUB_URL}" target="_blank" rel="noopener noreferrer">
                {gh_svg}
                <span>the-foxlab/WorkflowHub</span>
                <span class="rail-github-ext">↗</span>
              </a>
            </div>
            """,
            unsafe_allow_html=True,
        )


def render_page_header(
    title: str,
    subtitle: str,
    *,
    subtitle_is_html: bool = False,
    right_slot: Callable[[], None] | None = None,
) -> None:
    """Render standard page title/subtitle with an optional top-right slot."""
    sub_html = subtitle if subtitle_is_html else html.escape(subtitle)
    subtitle_markup = f'<div class="page-subtitle">{sub_html}</div>'

    if right_slot is None:
        st.title(title)
        st.markdown(subtitle_markup, unsafe_allow_html=True)
        return

    hdr_l, hdr_r = st.columns([2.8, 2.0], vertical_alignment="top")
    with hdr_l:
        st.title(title)
        st.markdown(subtitle_markup, unsafe_allow_html=True)
    with hdr_r:
        right_slot()


def render_step_header(step_label: str, heading: str = "") -> None:
    """Render the standard uppercase step eyebrow label and optional section heading."""
    st.markdown(f'<div class="step-label">{html.escape(step_label)}</div>', unsafe_allow_html=True)
    if heading:
        st.markdown(f"#### {heading}")


def data_editor_height(num_rows: int, *, min_height: int = 120, max_height: int = 480) -> int:
    """Compute a consistent pixel height for ``st.data_editor`` tables."""
    return min(max_height, max(min_height, 42 + 35 * max(0, num_rows)))


def bump_state_version(key: str) -> int:
    """Increment and return an integer widget-version counter in ``st.session_state``."""
    new_ver = int(st.session_state.get(key, 0)) + 1
    st.session_state[key] = new_ver
    return new_ver


_CLIPBOARD_SHIM_HTML = """<script>
(function () {
  try {
    const win = window.parent;
    if (!win || !win.navigator || win.__workflowHubClipboardShim) return;
    const orig = win.navigator.clipboard;
    const patched = {
      write: orig && typeof orig.write === "function" ? orig.write.bind(orig) : undefined,
      writeText:
        orig && typeof orig.writeText === "function"
          ? orig.writeText.bind(orig)
          : function () { return Promise.resolve(); },
    };
    Object.defineProperty(win.navigator, "clipboard", {
      configurable: true,
      get: function () { return patched; },
    });
    win.__workflowHubClipboardShim = true;
  } catch (_) {}
})();
</script>"""


def enable_data_editor_clipboard_fallback() -> None:
    """Ensure ``st.data_editor`` paste uses synchronous ``ClipboardEvent.clipboardData``.

    Streamlit's glide-data-grid paste handler accesses ``navigator.clipboard.read``
    without null-checking ``navigator.clipboard``, which throws on plain HTTP origins
    (where ``navigator.clipboard`` is undefined) and triggers clipboard permission
    prompts on secure origins. Omitting ``read``/``readText`` while preserving
    ``write``/``writeText`` lets glide-data-grid fall straight through to
    ``event.clipboardData`` for multi-cell copy & paste on both HTTP and HTTPS.
    """
    with st.container(key="hub_clipboard_shim"):
        st.iframe(_CLIPBOARD_SHIM_HTML, height=1)
