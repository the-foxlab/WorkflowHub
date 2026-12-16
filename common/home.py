"""Start home page: FoxLab WorkflowHub application launcher."""

from __future__ import annotations

from dataclasses import dataclass

import streamlit as st

from WorkflowHub.common.assets import load_logo_data_uri, load_svg_icon

WORKFLOWHUB_GITHUB_URL = "https://github.com/the-foxlab/WorkflowHub"
RESISTANCE_PROFILER_URL = "https://resistanceprofiler.uniklinik-freiburg.de/"


@dataclass(frozen=True)
class _HubTile:
    key: str
    title: str
    face_html: str
    description: str
    github_url: str
    github_label: str
    app_id: str | None = None
    external_url: str | None = None


HUB_TILES: tuple[_HubTile, ...] = (
    _HubTile(
        key="amplicon_flow",
        title="AmpliconFlow",
        face_html="AMPLICONFLOW",
        description=(
            "Scan paired FASTQ sequencing runs, assign target reference panels and ResPro "
            "databases per sample, launch and monitor Snakemake runs, and browse interactive "
            "summary reports."
        ),
        github_url="https://github.com/the-foxlab/AmpliconFlow",
        github_label="the-foxlab/AmpliconFlow",
        app_id="amplicon_flow",
    ),
    _HubTile(
        key="resistance_profiler",
        title="ResistanceProfiler Online",
        face_html='RESISTANCEPROFILER<br>ONLINE <span class="hub-ext-arrow">↗</span>',
        description=(
            "External web portal hosted by Universitätsklinikum Freiburg for viral "
            "antiviral resistance profiling. Opens in a new browser tab."
        ),
        github_url="https://github.com/the-foxlab/ResistanceProfiler",
        github_label="the-foxlab/ResistanceProfiler",
        external_url=RESISTANCE_PROFILER_URL,
    ),
    _HubTile(
        key="sample_sheet_generator",
        title="Illumina Sample Sheet Generator",
        face_html="ILLUMINA SAMPLE<br>SHEET GENERATOR",
        description=(
            "Build, validate, and export Illumina MiSeq i100 Series Sample Sheet v2 files "
            "using an interactive 96-well index plate selector, bulk sample-name paste, "
            "and auto-synced BCL Convert settings."
        ),
        github_url="https://github.com/the-foxlab/WorkflowHub/tree/main/apps/sample_sheet_generator",
        github_label="the-foxlab/WorkflowHub",
        app_id="sample_sheet_generator",
    ),
    _HubTile(
        key="virheat",
        title="virHEAT",
        face_html="VIRHEAT",
        description=(
            "Visualize allele frequencies across VCF files as a genomic heatmap with "
            "automatic reference FASTA matching, GFF3 gene annotations, and hierarchical clustering."
        ),
        github_url="https://github.com/jonas-fuchs/virHEAT",
        github_label="jonas-fuchs/virHEAT",
        app_id="virheat",
    ),
)


def _open_app(app_id: str) -> None:
    st.session_state["active_app"] = app_id


def _apply_home_canvas() -> None:
    """Hide sidebar and apply a soft ambient backdrop for the frosted-glass hub tiles."""
    st.markdown(
        """
        <style>
          [data-testid="stSidebar"],
          [data-testid="stSidebarCollapsedControl"],
          [data-testid="collapsedControl"] {
            display: none !important;
          }
          .stApp,
          [data-testid="stAppViewContainer"] {
            background:
              radial-gradient(ellipse 60% 50% at 15% 15%, rgba(15, 118, 110, 0.14) 0%, transparent 65%),
              radial-gradient(ellipse 55% 50% at 85% 20%, rgba(14, 165, 233, 0.13) 0%, transparent 65%),
              radial-gradient(ellipse 65% 50% at 50% 92%, rgba(20, 184, 166, 0.10) 0%, transparent 65%),
              linear-gradient(160deg, #EBF1F6 0%, #E4ECF3 50%, #E9F2F2 100%) !important;
          }
          [data-testid="stMain"],
          [data-testid="stHeader"] {
            background: transparent !important;
          }
          .block-container {
            max-width: 1060px !important;
            padding-top: 4.25rem !important;
            padding-bottom: 4rem !important;
          }
        </style>
        """,
        unsafe_allow_html=True,
    )


def _render_tile(tile: _HubTile) -> None:
    with st.container(key=f"hub_tile_{tile.key}"):
        link_overlay = (
            f'<a class="hub-tile-link-overlay" href="{tile.external_url}" target="_blank" '
            f'rel="noopener noreferrer" aria-label="Open {tile.title} in a new tab"></a>'
            if tile.external_url
            else ""
        )
        st.markdown(
            f'{link_overlay}<div class="hub-tile-face">'
            f'<div class="hub-card-title">{tile.face_html}</div></div>',
            unsafe_allow_html=True,
        )
        if tile.app_id:
            st.button(
                tile.title,
                key=f"open_app_{tile.app_id}",
                width="stretch",
                on_click=_open_app,
                args=(tile.app_id,),
            )
        with st.popover("", icon=":material/info:", type="tertiary", key=f"info_{tile.key}"):
            st.markdown(f"**{tile.title}**")
            st.caption(tile.description)
            if tile.external_url:
                st.caption(tile.external_url)
            if tile.github_url:
                gh_svg = load_svg_icon("github")
                st.markdown(
                    f'<a class="hub-popover-gh" href="{tile.github_url}" target="_blank" '
                    f'rel="noopener noreferrer">{gh_svg}'
                    f'<span>{tile.github_label}</span>'
                    f'<span class="hub-popover-gh-ext">↗</span></a>',
                    unsafe_allow_html=True,
                )


def render_home_page() -> None:
    """Render the FoxLab WorkflowHub start page with centered frosted-glass tiles."""
    _apply_home_canvas()

    logo_uri = load_logo_data_uri()
    logo_html = (
        f'<img class="hub-logo" src="{logo_uri}" alt="FoxLab Logo" />'
        if logo_uri
        else ""
    )

    st.markdown(
        f"""
        <div class="hub-hero">
          {logo_html}
          <h1 class="hub-title">FoxLab WorkflowHub</h1>
          <p class="hub-subtitle">Select an application to get started.</p>
        </div>
        """,
        unsafe_allow_html=True,
    )

    cols_per_row = 2 if len(HUB_TILES) == 4 else min(3, len(HUB_TILES))
    for start in range(0, len(HUB_TILES), cols_per_row):
        row_tiles = HUB_TILES[start : start + cols_per_row]
        for col, tile in zip(st.columns(cols_per_row, gap="large"), row_tiles):
            with col:
                _render_tile(tile)

    gh_svg = load_svg_icon("github")
    st.markdown(
        f"""
        <div class="hub-footer">
          <a class="hub-footer-link" href="{WORKFLOWHUB_GITHUB_URL}" target="_blank" rel="noopener noreferrer">
            {gh_svg}
            <span>the-foxlab/WorkflowHub</span>
            <span class="hub-ext-arrow">↗</span>
          </a>
        </div>
        """,
        unsafe_allow_html=True,
    )
