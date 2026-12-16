"""virHEAT variant-frequency heatmap application entrypoint."""

from __future__ import annotations


def render_app() -> None:
    """Render the virHEAT application inside FoxLab WorkflowHub."""
    from WorkflowHub.apps.virheat.views.main_view import render_virheat_page

    render_virheat_page()
