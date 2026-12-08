"""Static left navigation rail for the virHEAT app."""

from __future__ import annotations

import html

import streamlit as st

from WorkflowHub.common.ui import NavItem, render_app_sidebar

_NAV_ITEMS: tuple[NavItem, ...] = (
    NavItem("heatmap", "Heatmap Builder", ":material/grid_view:", slug="vh_heatmap"),
)


def _go_home() -> None:
    st.session_state["active_app"] = None


def _reset_state() -> None:
    for key in [k for k in st.session_state if k.startswith("vh_")]:
        st.session_state.pop(key, None)


def render_sidebar(
    *,
    source_label: str = "Run folder",
    vcf_count: int = 0,
    ref_id: str = "",
    coord_label: str = "",
) -> None:
    """Render the shared static left navigation rail with a live selection summary."""
    src_html = html.escape(source_label)
    ref_html = html.escape(ref_id or "—")
    coord_html = html.escape(coord_label or "—")

    def _render_footer() -> None:
        st.markdown(
            f"""
            <div class="rail-divider"></div>
            <div class="rail-section-label">Selection</div>
            <div class="ssg-rail-summary">
              <div class="ssg-rail-row">
                <span class="ssg-rail-k">Source</span>
                <span class="ssg-rail-v">{src_html}</span>
              </div>
              <div class="ssg-rail-row">
                <span class="ssg-rail-k">VCFs</span>
                <span class="ssg-rail-v">{vcf_count}</span>
              </div>
              <div class="ssg-rail-row">
                <span class="ssg-rail-k">Reference</span>
                <span class="ssg-rail-v" title="{ref_html}">{ref_html}</span>
              </div>
              <div class="ssg-rail-row">
                <span class="ssg-rail-k">Genome</span>
                <span class="ssg-rail-v" title="{coord_html}">{coord_html}</span>
              </div>
            </div>
            """,
            unsafe_allow_html=True,
        )
        st.button(
            "Reset Form",
            key="vh_reset_btn",
            icon=":material/restart_alt:",
            width="stretch",
            on_click=_reset_state,
        )

    render_app_sidebar(
        title="virHEAT",
        subtitle="Variant Heatmap",
        icon_name="virheat",
        section_label="Workspace",
        items=_NAV_ITEMS,
        active_id="heatmap",
        on_select=lambda _id: None,
        on_home=_go_home,
        footer=_render_footer,
    )
