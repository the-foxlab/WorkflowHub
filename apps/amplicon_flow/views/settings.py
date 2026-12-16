"""View 4: Pipeline Settings driven dynamically by the workflow's base config.yaml."""

from __future__ import annotations

import math
from typing import Any

import pandas as pd
import streamlit as st

from WorkflowHub.apps.amplicon_flow.core.config_io import (
    DUPLICATED_REGIONS_MAPQ_KEY,
    PATH_KEYS,
    MasterRegulatorSpec,
    build_duplicated_regions_update,
    build_master_regulator_updates,
    get_results_dir_config_key,
    parse_workflow_config_schema,
    read_config_yaml,
    reset_config_to_workflow_defaults,
    resolve_master_regulators,
    summarize_config_deviations,
    summarize_regulator_state,
    update_config_yaml_in_place,
)
from WorkflowHub.apps.amplicon_flow.core.paths import get_paths
from WorkflowHub.apps.amplicon_flow.core.runner import get_active_run
from WorkflowHub.apps.amplicon_flow.views.ui_helpers import (
    clear_config_widget_state,
    render_page_header,
)
from WorkflowHub.common.ui import render_step_header


def _fmt_val(val: Any) -> str:
    if isinstance(val, bool):
        return "True" if val else "False"
    if isinstance(val, float):
        return f"{val:g}"
    if isinstance(val, list):
        return ", ".join(str(x) for x in val)
    return str(val)


def _format_regulator_help(spec: MasterRegulatorSpec) -> str:
    targets = ", ".join(f"`{k}`" for k in spec.target_keys)
    text = f"{spec.description}\n\n**Controls:** {targets}"
    if spec.cap_keys:
        caps = ", ".join(f"`{k}`" for k in spec.cap_keys)
        text += f"\n\n**Upstream cap:** {caps}"
    return text


def _widget_value_for_param(value: Any, default_val: Any) -> Any:
    """Convert a YAML config value into the exact Python type expected by its Streamlit widget."""
    effective = default_val if value is None else value
    if isinstance(default_val, bool) or isinstance(effective, bool):
        return bool(effective)
    if isinstance(default_val, int) or (isinstance(effective, int) and not isinstance(effective, bool)):
        return int(effective)
    if isinstance(default_val, float) or isinstance(effective, float):
        return float(effective)
    if isinstance(default_val, list) or isinstance(effective, list):
        items = effective if isinstance(effective, list) else [effective]
        return ", ".join(str(x) for x in items)
    return "" if effective is None else str(effective)


def _sync_widget_state(widget_key: str, expected: Any) -> None:
    """Assign session_state when missing or stale so Streamlit emits proto.set_value=True."""
    if widget_key not in st.session_state:
        st.session_state[widget_key] = expected
        return
    cur = st.session_state[widget_key]
    if isinstance(expected, bool) or isinstance(cur, bool):
        if type(cur) is not type(expected) or cur != expected:
            st.session_state[widget_key] = expected
    elif isinstance(expected, float) and isinstance(cur, (int, float)):
        if not math.isclose(float(cur), float(expected), rel_tol=0.0, abs_tol=1e-9):
            st.session_state[widget_key] = expected
    elif cur != expected:
        st.session_state[widget_key] = expected


def _on_master_regulator_change(spec: MasterRegulatorSpec, widget_key: str) -> None:
    if widget_key not in st.session_state:
        return
    new_val = st.session_state[widget_key]
    _, wf_defaults = parse_workflow_config_schema()
    effective_cfg = {**wf_defaults, **read_config_yaml()}
    updates = build_master_regulator_updates(spec, new_val, effective_cfg)
    if not updates:
        return
    update_config_yaml_in_place(updates)
    for key, val in updates.items():
        st.session_state[f"af_cfg_input_{key}"] = _widget_value_for_param(val, wf_defaults.get(key, val))
    st.session_state["af_settings_toast"] = (
        f"Updated **{spec.label}** to `{_fmt_val(new_val)}` across {len(updates)} parameter(s)."
    )


def _on_dup_regions_change(widget_key: str) -> None:
    if widget_key not in st.session_state:
        return
    toggled = bool(st.session_state[widget_key])
    _, wf_defaults = parse_workflow_config_schema()
    updates = build_duplicated_regions_update(toggled, wf_defaults)
    if not updates:
        return
    new_mapq = updates[DUPLICATED_REGIONS_MAPQ_KEY]
    update_config_yaml_in_place(updates)
    st.session_state[f"af_cfg_input_{DUPLICATED_REGIONS_MAPQ_KEY}"] = int(new_mapq)
    st.session_state["af_settings_toast"] = (
        f"Set `{DUPLICATED_REGIONS_MAPQ_KEY}` to `{new_mapq}` "
        + ("(duplicated regions enabled)." if toggled else "(workflow default restored).")
    )


def _on_param_change(key: str, widget_key: str, default_val: Any) -> None:
    if widget_key not in st.session_state:
        return
    raw = st.session_state[widget_key]
    if isinstance(default_val, bool):
        val: Any = bool(raw)
    elif isinstance(default_val, int):
        val = int(raw)
    elif isinstance(default_val, float):
        val = round(float(raw), 6)
    elif isinstance(default_val, list):
        parsed = [item.strip() for item in str(raw).split(",") if item.strip()]
        if not parsed and default_val:
            st.session_state["af_settings_toast"] = f"`{key}` requires at least one entry; change skipped."
            st.session_state[widget_key] = _widget_value_for_param(read_config_yaml().get(key), default_val)
            return
        val = parsed
    else:
        val = str(raw)

    update_config_yaml_in_place({key: val})


def _on_path_change(key: str, widget_key: str, legacy_prune: str | None = None) -> None:
    if widget_key not in st.session_state:
        return
    val = str(st.session_state[widget_key]).strip()
    prune = {legacy_prune} if legacy_prune else set()
    update_config_yaml_in_place({key: val}, remove_keys=prune)


def _render_config_widget(
    *,
    key: str,
    label: str,
    help_text: str,
    value: Any,
    default_val: Any,
    is_modified: bool,
    disabled: bool,
) -> None:
    widget_key = f"af_cfg_input_{key}"
    effective = default_val if value is None else value
    widget_val = _widget_value_for_param(value, default_val)
    _sync_widget_state(widget_key, widget_val)
    container_key = f"af_cfg_mod_{key}" if is_modified else f"af_cfg_std_{key}"
    cb_args = (key, widget_key, default_val)

    with st.container(key=container_key):
        if isinstance(effective, bool):
            st.checkbox(
                label,
                help=help_text,
                key=widget_key,
                disabled=disabled,
                on_change=_on_param_change,
                args=cb_args,
            )
        elif isinstance(effective, int):
            st.number_input(
                label,
                step=1,
                help=help_text,
                key=widget_key,
                disabled=disabled,
                on_change=_on_param_change,
                args=cb_args,
            )
        elif isinstance(effective, float):
            step = 0.01 if abs(float(effective)) < 1.0 else 0.1
            st.number_input(
                label,
                step=step,
                format="%.4g",
                help=help_text,
                key=widget_key,
                disabled=disabled,
                on_change=_on_param_change,
                args=cb_args,
            )
        elif isinstance(effective, list):
            st.text_input(
                label,
                help=(help_text + " " if help_text else "") + "(Comma-separated list)",
                key=widget_key,
                disabled=disabled,
                on_change=_on_param_change,
                args=cb_args,
            )
        else:
            st.text_input(
                label,
                help=help_text,
                key=widget_key,
                disabled=disabled,
                on_change=_on_param_change,
                args=cb_args,
            )


def _render_status_and_reset_bar(
    deviations: dict[str, Any],
    active_run: bool,
) -> None:
    is_default = deviations["is_default"]
    mod_count = deviations["modified_count"]
    out_of_sync = deviations["out_of_sync_count"]

    container_key = "af_default_cfg_banner" if is_default else "af_custom_cfg_banner"
    with st.container(key=container_key):
        c_msg, c_btn = st.columns([3.4, 1], vertical_alignment="center")
        if is_default:
            with c_msg:
                st.caption("✓ All parameters match workflow defaults · Changes save automatically to `config.yaml`.")
            with c_btn:
                st.button(
                    "Reset to defaults",
                    key="af_settings_reset_btn",
                    icon=":material/restart_alt:",
                    width="stretch",
                    disabled=True,
                    help="Active config already matches workflow defaults.",
                )
            return

        parts: list[str] = []
        if mod_count:
            parts.append(f"**{mod_count}** parameter{'s' if mod_count != 1 else ''} modified")
        if out_of_sync:
            parts.append(f"**{out_of_sync}** out-of-sync key{'s' if out_of_sync != 1 else ''}")
        summary = " and ".join(parts)

        with c_msg:
            st.markdown(
                f":material/tune: **Custom configuration active** — {summary} vs workflow defaults. "
                "Changes save automatically."
            )
        with c_btn:
            if st.button(
                "Reset to defaults",
                key="af_settings_reset_btn",
                icon=":material/restart_alt:",
                type="primary",
                width="stretch",
                disabled=active_run,
                help="Reset all tool parameters to workflow defaults (keeps sample_sheet and results directory).",
            ):
                reset_config_to_workflow_defaults()
                clear_config_widget_state(clear_all_params=True, clear_regulators=True)
                st.session_state["af_settings_toast"] = "Reset `config.yaml` to workflow defaults."
                st.rerun()


def _render_master_regulators_card(
    wf_defaults: dict[str, Any],
    active_cfg: dict[str, Any],
    active_run: bool,
) -> None:
    regulators = resolve_master_regulators(wf_defaults)
    has_mapq_toggle = DUPLICATED_REGIONS_MAPQ_KEY in wf_defaults
    if not regulators and not has_mapq_toggle:
        return

    effective_cfg = {**wf_defaults, **active_cfg}

    with st.container(border=True):
        render_step_header("Master Regulators")
        st.caption(
            "Adjust shared thresholds across multiple pipeline tools at once — changes write directly to `config.yaml`."
        )

        if regulators:
            cols = st.columns(len(regulators))
            for col, spec in zip(cols, regulators):
                state = summarize_regulator_state(spec, effective_cfg)
                wf_state = summarize_regulator_state(spec, wf_defaults)
                wf_val = wf_state["value"]

                if spec.value_type == "int":
                    val_differs = int(state["value"]) != int(wf_val)
                else:
                    val_differs = not math.isclose(float(state["value"]), float(wf_val), rel_tol=0.0, abs_tol=1e-9)
                is_modified = (not state["is_synced"]) or val_differs

                label = (
                    f"{spec.label} :orange-badge[Modified]"
                    if is_modified
                    else spec.label
                )
                help_text = _format_regulator_help(spec)
                widget_key = f"af_master_reg_{spec.id}"
                box_key = f"af_cfg_mod_reg_{spec.id}" if is_modified else f"af_cfg_std_reg_{spec.id}"

                with col:
                    with st.container(key=box_key):
                        if spec.value_type == "int":
                            _sync_widget_state(widget_key, int(state["value"]))
                            st.number_input(
                                label,
                                min_value=int(spec.min_value),
                                max_value=int(spec.max_value) if spec.max_value is not None else None,
                                step=int(spec.step),
                                help=help_text,
                                key=widget_key,
                                disabled=active_run,
                                on_change=_on_master_regulator_change,
                                args=(spec, widget_key),
                            )
                        else:
                            _sync_widget_state(widget_key, float(state["value"]))
                            st.number_input(
                                label,
                                min_value=float(spec.min_value),
                                max_value=float(spec.max_value) if spec.max_value is not None else None,
                                step=float(spec.step),
                                format="%.4g",
                                help=help_text,
                                key=widget_key,
                                disabled=active_run,
                                on_change=_on_master_regulator_change,
                                args=(spec, widget_key),
                            )

                        if not state["targets_synced"]:
                            mixed = ", ".join(_fmt_val(v) for v in state["distinct_values"])
                            st.caption(f"Mixed: {mixed} (default: {_fmt_val(wf_val)})")
                            if st.button(
                                f"Sync all to {_fmt_val(state['value'])}",
                                key=f"af_master_sync_{spec.id}",
                                width="stretch",
                                disabled=active_run,
                            ):
                                updates = build_master_regulator_updates(spec, state["value"], effective_cfg)
                                update_config_yaml_in_place(updates)
                                for k, v in updates.items():
                                    st.session_state[f"af_cfg_input_{k}"] = _widget_value_for_param(
                                        v, wf_defaults.get(k, v)
                                    )
                                st.session_state["af_settings_toast"] = (
                                    f"Synced **{spec.label}** to `{_fmt_val(state['value'])}` "
                                    f"across {len(updates)} parameter(s)."
                                )
                                st.rerun()
                        elif state["cap_exceeded"]:
                            st.caption(f"Upstream cap > {_fmt_val(state['value'])}")
                        elif val_differs:
                            st.caption(f"Default: {_fmt_val(wf_val)} · {len(spec.target_keys)} params")
                        else:
                            st.caption(f"Default · {len(spec.target_keys)} params")

        if has_mapq_toggle:
            if regulators:
                st.divider()
            default_mapq = int(wf_defaults.get(DUPLICATED_REGIONS_MAPQ_KEY, 15))
            try:
                current_mapq = int(effective_cfg.get(DUPLICATED_REGIONS_MAPQ_KEY, default_mapq))
            except (TypeError, ValueError):
                current_mapq = default_mapq
            currently_duplicated = current_mapq == 0
            mapq_modified = current_mapq != default_mapq
            dup_box_key = "af_cfg_mod_dup_regions" if mapq_modified else "af_cfg_std_dup_regions"
            dup_label = (
                "Do you expect duplicated regions? :orange-badge[Modified]"
                if mapq_modified
                else "Do you expect duplicated regions?"
            )

            with st.container(key=dup_box_key):
                _sync_widget_state("af_master_dup_regions", currently_duplicated)
                st.toggle(
                    dup_label,
                    key="af_master_dup_regions",
                    disabled=active_run,
                    on_change=_on_dup_regions_change,
                    args=("af_master_dup_regions",),
                    help=(
                        f"Sets `{DUPLICATED_REGIONS_MAPQ_KEY}` to `0` so multi-mapping reads in unmasked "
                        "duplicated viral regions (e.g., inverted or terminal repeats where BWA MEM assigns "
                        f"MAPQ=0) are retained. Turn off to restore the workflow default (`{default_mapq}`). "
                        "Masking one repeat copy in the reference FASTA is generally preferred when possible."
                    ),
                )
                if currently_duplicated:
                    st.caption(
                        f"Active: `{DUPLICATED_REGIONS_MAPQ_KEY} = 0` (multi-mapping reads retained; default: {default_mapq})"
                    )
                elif mapq_modified:
                    st.caption(
                        f"Custom: `{DUPLICATED_REGIONS_MAPQ_KEY} = {current_mapq}` (default: {default_mapq})"
                    )
                else:
                    st.caption(f"Default: `{DUPLICATED_REGIONS_MAPQ_KEY} = {default_mapq}`")


def render_settings_page() -> None:
    paths = get_paths()
    render_page_header(
        "Pipeline Settings",
        (
            f"Live editor for <code>{paths.display_rel(paths.config_file)}</code> "
            f"(defaults from <code>{paths.display_rel(paths.workflow_config)}</code>)."
        ),
        subtitle_is_html=True,
    )

    if toast_msg := st.session_state.pop("af_settings_toast", None):
        st.toast(toast_msg)

    active = bool(get_active_run())
    if active:
        st.info("Settings are read-only while a pipeline run is active.")

    sections, wf_defaults = parse_workflow_config_schema()
    active_cfg = read_config_yaml()
    deviations = summarize_config_deviations(wf_defaults, active_cfg)
    modified_map = deviations["modified"]

    _render_status_and_reset_bar(deviations, active_run=active)
    _render_master_regulators_card(wf_defaults, active_cfg, active_run=active)

    results_key = get_results_dir_config_key(wf_defaults)
    legacy_results_key = "res_dir" if results_key == "results_dir" else "results_dir"
    prune_legacy = legacy_results_key if legacy_results_key not in wf_defaults else None
    current_results_val = active_cfg.get(
        results_key,
        active_cfg.get(legacy_results_key, wf_defaults.get(results_key, "")),
    )

    rendered_keys: set[str] = set(PATH_KEYS)

    with st.expander(f"Paths (`sample_sheet` & `{results_key}`)", expanded=False, key="af_cfg_sec_paths"):
        p1, p2 = st.columns(2)
        with p1:
            _sync_widget_state(
                "af_cfg_path_sample_sheet",
                str(active_cfg.get("sample_sheet", wf_defaults.get("sample_sheet", ""))),
            )
            st.text_input(
                "Sample sheet path",
                key="af_cfg_path_sample_sheet",
                disabled=active,
                on_change=_on_path_change,
                args=("sample_sheet", "af_cfg_path_sample_sheet", None),
                help="Updated automatically when launching a run.",
            )
        with p2:
            path_res_key = f"af_cfg_path_{results_key}"
            _sync_widget_state(path_res_key, str(current_results_val))
            st.text_input(
                f"Results directory (`{results_key}`)",
                key=path_res_key,
                disabled=active,
                on_change=_on_path_change,
                args=(results_key, path_res_key, prune_legacy),
                help="Updated automatically when launching a run.",
            )

    for sec_idx, section in enumerate(sections):
        sec_mod = sum(1 for f in section.fields if f.key in modified_map)
        title = (
            f"{section.title}  :orange-badge[{sec_mod} modified]"
            if sec_mod
            else section.title
        )

        with st.expander(title, expanded=False, key=f"af_cfg_sec_{sec_idx}"):
            cols = st.columns(2)
            for f_idx, field in enumerate(section.fields):
                rendered_keys.add(field.key)
                cur_val = active_cfg.get(field.key, field.default)
                is_mod = field.key in modified_map
                label = (
                    f"`{field.key}` :orange-badge[default: {_fmt_val(field.default)}]"
                    if is_mod
                    else f"`{field.key}`"
                )
                help_parts = [field.help_text] if field.help_text else []
                if is_mod:
                    help_parts.append(f"Workflow default: {field.default!r}.")
                with cols[f_idx % 2]:
                    _render_config_widget(
                        key=field.key,
                        label=label,
                        help_text=" ".join(help_parts),
                        value=cur_val,
                        default_val=field.default,
                        is_modified=is_mod,
                        disabled=active,
                    )

    st.markdown("")
    with st.expander("View raw `config.yaml`", expanded=False, key="af_cfg_sec_raw"):
        if paths.config_file.is_file():
            st.caption(f"Live contents of `{paths.display_rel(paths.config_file)}`")
            st.code(
                paths.config_file.read_text(encoding="utf-8"),
                language="yaml",
                line_numbers=True,
            )
        else:
            st.info(f"Config file does not exist yet: `{paths.display_rel(paths.config_file)}`.")

    with st.expander("Project structure (startup paths)", expanded=False, key="af_cfg_sec_project_paths"):
        path_rows = [
            {"Setting": "Workspace root", "Path": str(paths.workspace_root)},
            {"Setting": "Snakefile", "Path": str(paths.snakefile)},
            {"Setting": "Workflow base config", "Path": str(paths.workflow_config)},
            {"Setting": "Active config.yaml", "Path": str(paths.config_file)},
            {"Setting": "Input directory", "Path": str(paths.input_dir)},
            {"Setting": "FASTQ directory", "Path": str(paths.fastq_dir)},
            {"Setting": "Reference FASTA dir", "Path": str(paths.ref_dir)},
            {"Setting": "BED directory", "Path": str(paths.bed_dir)},
            {"Setting": "ResPro DB dir", "Path": str(paths.respro_dir)},
            {"Setting": "Sample sheets dir", "Path": str(paths.sample_sheets_dir)},
            {"Setting": "Results directory", "Path": str(paths.results_dir)},
            {"Setting": "Snakemake Conda env", "Path": paths.snakemake_conda_env or "(active PATH)"},
        ]
        st.dataframe(pd.DataFrame(path_rows), hide_index=True, width="stretch")
