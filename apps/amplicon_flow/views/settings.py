"""View 4: Pipeline Settings driven dynamically by the workflow's base config.yaml."""

from __future__ import annotations

import math
from typing import Any, Iterable

import pandas as pd
import streamlit as st

from WorkflowHub.apps.amplicon_flow.core.config_io import (
    DUPLICATED_REGIONS_MAPQ_KEY,
    PATH_KEYS,
    MasterRegulatorSpec,
    build_duplicated_regions_update,
    build_master_regulator_updates,
    diff_configs,
    get_results_dir_config_key,
    parse_workflow_config_schema,
    read_config_yaml,
    resolve_master_regulators,
    summarize_regulator_state,
    sync_config_with_workflow_defaults,
    update_config_yaml_in_place,
)
from WorkflowHub.apps.amplicon_flow.core.paths import get_paths
from WorkflowHub.apps.amplicon_flow.core.runner import get_active_run
from WorkflowHub.apps.amplicon_flow.views.ui_helpers import render_page_header
from WorkflowHub.common.ui import render_step_header


def _clear_settings_widget_state(
    param_keys: Iterable[str] = (),
    *,
    clear_all_params: bool = False,
    clear_regulators: bool = True,
) -> None:
    if clear_all_params:
        for k in [k for k in st.session_state if k.startswith("af_cfg_input_")]:
            st.session_state.pop(k, None)
    else:
        for key in param_keys:
            st.session_state.pop(f"af_cfg_input_{key}", None)
    if clear_regulators:
        for k in [k for k in st.session_state if k.startswith("af_master_reg_")]:
            st.session_state.pop(k, None)
        st.session_state.pop("af_master_dup_regions", None)


def _regulator_value_changed(spec: MasterRegulatorSpec, current: int | float, chosen: int | float) -> bool:
    if spec.value_type == "int":
        return int(current) != int(chosen)
    return not math.isclose(float(current), float(chosen), rel_tol=0.0, abs_tol=1e-9)


def _format_regulator_help(spec: MasterRegulatorSpec) -> str:
    targets = ", ".join(f"`{k}`" for k in spec.target_keys)
    text = f"{spec.description}\n\n**Controls:** {targets}"
    if spec.cap_keys:
        caps = ", ".join(f"`{k}`" for k in spec.cap_keys)
        text += f"\n\n**Upstream cap:** {caps}"
    return text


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
    chosen_values: dict[str, int | float] = {}
    states: dict[str, dict[str, Any]] = {}
    any_actionable = False

    with st.container(border=True):
        render_step_header("Master Regulators")
        st.caption(
            "Adjust shared thresholds across multiple pipeline tools at once. "
            "Changes save directly to `config.yaml` and update the tool sections below."
        )

        if regulators:
            cols = st.columns(len(regulators))
            for col, spec in zip(cols, regulators):
                state = summarize_regulator_state(spec, effective_cfg)
                states[spec.id] = state
                help_text = _format_regulator_help(spec)
                widget_key = f"af_master_reg_{spec.id}"

                with col:
                    if spec.value_type == "int":
                        chosen: int | float = int(
                            st.number_input(
                                spec.label,
                                min_value=int(spec.min_value),
                                max_value=int(spec.max_value) if spec.max_value is not None else None,
                                value=int(state["value"]),
                                step=int(spec.step),
                                help=help_text,
                                key=widget_key,
                                disabled=active_run,
                            )
                        )
                    else:
                        chosen = float(
                            st.number_input(
                                spec.label,
                                min_value=float(spec.min_value),
                                max_value=float(spec.max_value) if spec.max_value is not None else None,
                                value=float(state["value"]),
                                step=float(spec.step),
                                format="%.4g",
                                help=help_text,
                                key=widget_key,
                                disabled=active_run,
                            )
                        )
                    chosen_values[spec.id] = chosen

                    changed = _regulator_value_changed(spec, state["value"], chosen)
                    actionable = changed or not state["is_synced"]
                    if actionable:
                        any_actionable = True

                    if state["is_synced"]:
                        st.caption(f"Synced · {len(spec.target_keys)} params")
                    elif not state["targets_synced"]:
                        mixed = ", ".join(f"{v:g}" for v in state["distinct_values"])
                        st.caption(f"Mixed: {mixed}")
                    else:
                        st.caption(f"Upstream cap > {state['value']:g}")

                    btn_label = "Sync" if (not state["is_synced"] and not changed) else "Apply"
                    if st.button(
                        btn_label,
                        key=f"af_master_apply_{spec.id}",
                        type="primary" if changed else "secondary",
                        width="stretch",
                        disabled=active_run or not actionable,
                    ):
                        updates = build_master_regulator_updates(spec, chosen, effective_cfg)
                        update_config_yaml_in_place(updates)
                        _clear_settings_widget_state(updates.keys(), clear_regulators=True)
                        st.session_state["af_settings_toast"] = (
                            f"Updated **{spec.label}** to `{chosen:g}` across {len(updates)} parameter(s)."
                        )
                        st.rerun()

            st.divider()
        dup_col, action_col = st.columns([3, 1], vertical_alignment="center")
        with dup_col:
            if has_mapq_toggle:
                default_mapq = int(wf_defaults.get(DUPLICATED_REGIONS_MAPQ_KEY, 15))
                try:
                    current_mapq = int(effective_cfg.get(DUPLICATED_REGIONS_MAPQ_KEY, default_mapq))
                except (TypeError, ValueError):
                    current_mapq = default_mapq
                currently_duplicated = current_mapq == 0

                toggled = st.toggle(
                    "Do you expect duplicated regions?",
                    value=currently_duplicated,
                    key="af_master_dup_regions",
                    disabled=active_run,
                    help=(
                        f"Sets `{DUPLICATED_REGIONS_MAPQ_KEY}` to `0` so multi-mapping reads in unmasked "
                        "duplicated viral regions (e.g., inverted or terminal repeats where BWA MEM assigns "
                        f"MAPQ=0) are retained. Turn off to restore the workflow default (`{default_mapq}`). "
                        "Masking one repeat copy in the reference FASTA is generally preferred when possible."
                    ),
                )
                if toggled != currently_duplicated:
                    updates = build_duplicated_regions_update(toggled, wf_defaults)
                    if updates:
                        new_mapq = updates[DUPLICATED_REGIONS_MAPQ_KEY]
                        update_config_yaml_in_place(updates)
                        _clear_settings_widget_state(updates.keys(), clear_regulators=True)
                        st.session_state["af_settings_toast"] = (
                            f"Set `{DUPLICATED_REGIONS_MAPQ_KEY}` to `{new_mapq}` "
                            + ("(duplicated regions enabled)." if toggled else "(workflow default restored).")
                        )
                        st.rerun()

                if currently_duplicated:
                    st.caption(f"Active: `{DUPLICATED_REGIONS_MAPQ_KEY} = 0` (multi-mapping reads retained)")
                elif current_mapq == default_mapq:
                    st.caption(f"Current: `{DUPLICATED_REGIONS_MAPQ_KEY} = {current_mapq}` (workflow default)")
                else:
                    st.caption(f"Current: `{DUPLICATED_REGIONS_MAPQ_KEY} = {current_mapq}` (custom)")

        with action_col:
            if regulators and st.button(
                f"Apply all {len(regulators)}",
                key="af_master_apply_all",
                type="primary" if any_actionable else "secondary",
                width="stretch",
                disabled=active_run or not any_actionable,
                help="Apply all master regulator values to their linked parameters in config.yaml.",
            ):
                combined: dict[str, int | float] = {}
                for spec in regulators:
                    combined.update(
                        build_master_regulator_updates(spec, chosen_values[spec.id], effective_cfg)
                    )
                update_config_yaml_in_place(combined)
                _clear_settings_widget_state(combined.keys(), clear_regulators=True)
                st.session_state["af_settings_toast"] = (
                    f"Applied all {len(regulators)} master regulators ({len(combined)} parameter(s) updated)."
                )
                st.rerun()


def _render_config_widget(key: str, label: str, help_text: str, value: Any, default_val: Any = None) -> Any:
    widget_key = f"af_cfg_input_{key}"
    effective = default_val if value is None else value

    if isinstance(effective, bool):
        return st.checkbox(label, value=bool(effective), help=help_text, key=widget_key)
    if isinstance(effective, int):
        return int(st.number_input(label, value=int(effective), step=1, help=help_text, key=widget_key))
    if isinstance(effective, float):
        step = 0.01 if abs(float(effective)) < 1.0 else 0.1
        return float(
            st.number_input(
                label,
                value=float(effective),
                step=step,
                format="%.4g",
                help=help_text,
                key=widget_key,
            )
        )
    if isinstance(effective, list):
        joined = ", ".join(str(x) for x in effective)
        raw = st.text_input(
            label,
            value=joined,
            help=(help_text + " " if help_text else "") + "(Comma-separated list)",
            key=widget_key,
        )
        return [item.strip() for item in raw.split(",") if item.strip()]
    return st.text_input(label, value="" if effective is None else str(effective), help=help_text, key=widget_key)


def _render_diff_card(diff: dict[str, Any], active_run: bool) -> None:
    modified = diff["modified"]
    missing = diff["missing_in_active"]
    only_active = diff["only_in_active"]
    if not (modified or missing or only_active):
        st.caption("✓ Active config is in sync with the workflow's base `config.yaml`.")
        return

    rows = [
        {"Parameter": k, "Status": "New in workflow", "Workflow default": repr(v), "Active value": "—"}
        for k, v in missing.items()
    ] + [
        {
            "Parameter": k,
            "Status": "Modified",
            "Workflow default": repr(v["default"]),
            "Active value": repr(v["active"]),
        }
        for k, v in modified.items()
    ] + [
        {"Parameter": k, "Status": "Only in active config", "Workflow default": "—", "Active value": repr(v)}
        for k, v in only_active.items()
    ]

    with st.expander(f"Diff vs workflow default config ({len(rows)} difference(s))", expanded=False):
        st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch")
        c1, c2 = st.columns(2)
        with c1:
            if st.button(
                "Sync missing defaults & prune obsolete keys",
                width="stretch",
                disabled=active_run or (not missing and not only_active),
                help="Adds keys introduced in the workflow config and removes obsolete keys while keeping your customized values.",
            ):
                res = sync_config_with_workflow_defaults(reset_all=False, prune_removed=True)
                _clear_settings_widget_state((*missing.keys(), *only_active.keys()), clear_regulators=True)
                st.session_state["af_settings_toast"] = (
                    f"Synced {res['updated']} new key(s), pruned {res['removed']} obsolete key(s)."
                )
                st.rerun()
        with c2:
            if st.button(
                "Reset all parameters to workflow defaults",
                width="stretch",
                disabled=active_run,
                help="Resets all tool parameters to match the workflow's base config.yaml (keeps sample_sheet and results directory).",
            ):
                res = sync_config_with_workflow_defaults(reset_all=True, prune_removed=True)
                _clear_settings_widget_state(clear_all_params=True, clear_regulators=True)
                st.session_state["af_settings_toast"] = (
                    f"Reset {res['updated']} parameter(s) to workflow defaults."
                )
                st.rerun()


def render_settings_page() -> None:
    paths = get_paths()
    render_page_header(
        "Pipeline Settings",
        (
            f"Schema loaded from <code>{paths.display_rel(paths.workflow_config)}</code>; "
            f"saves to <code>{paths.display_rel(paths.config_file)}</code>."
        ),
        subtitle_is_html=True,
    )

    if toast_msg := st.session_state.pop("af_settings_toast", None):
        st.toast(toast_msg)

    active = get_active_run()
    if active:
        st.info("Saving settings is paused while a pipeline run is active.")

    sections, wf_defaults = parse_workflow_config_schema()
    active_cfg = read_config_yaml()
    diff = diff_configs(wf_defaults, active_cfg)

    _render_master_regulators_card(wf_defaults, active_cfg, active_run=bool(active))
    _render_diff_card(diff, active_run=bool(active))

    results_key = get_results_dir_config_key(wf_defaults)
    legacy_results_key = "res_dir" if results_key == "results_dir" else "results_dir"
    current_results_val = active_cfg.get(
        results_key,
        active_cfg.get(legacy_results_key, wf_defaults.get(results_key, "")),
    )

    edited_values: dict[str, Any] = {}
    rendered_keys: set[str] = set(PATH_KEYS)

    with st.form("af_full_config_form"):
        with st.expander(f"Paths (`sample_sheet` & `{results_key}`)", expanded=False):
            p1, p2 = st.columns(2)
            with p1:
                edited_values["sample_sheet"] = st.text_input(
                    "Sample sheet path",
                    value=str(active_cfg.get("sample_sheet", wf_defaults.get("sample_sheet", ""))),
                    help="Normally updated automatically when launching a run.",
                )
            with p2:
                edited_values[results_key] = st.text_input(
                    f"Results directory (`{results_key}`)",
                    value=str(current_results_val),
                    help="Normally updated automatically when launching a run.",
                )

        for section in sections:
            badges: list[str] = []
            sec_new = sum(1 for f in section.fields if f.key in diff["missing_in_active"])
            sec_mod = sum(1 for f in section.fields if f.key in diff["modified"])
            if sec_new:
                badges.append(f"{sec_new} new")
            if sec_mod:
                badges.append(f"{sec_mod} modified")
            title = f"{section.title}  ({', '.join(badges)})" if badges else section.title

            with st.expander(title, expanded=False):
                cols = st.columns(2)
                for f_idx, field in enumerate(section.fields):
                    rendered_keys.add(field.key)
                    cur_val = active_cfg.get(field.key, field.default)
                    help_parts = [field.help_text] if field.help_text else []
                    if field.key in diff["missing_in_active"]:
                        help_parts.append(f"New in workflow config (default: {field.default!r}).")
                    elif field.key in diff["modified"]:
                        help_parts.append(f"Workflow default: {field.default!r}.")
                    with cols[f_idx % 2]:
                        edited_values[field.key] = _render_config_widget(
                            key=field.key,
                            label=f"`{field.key}`",
                            help_text=" ".join(help_parts),
                            value=cur_val,
                            default_val=field.default,
                        )

        only_in_active = [k for k in active_cfg if k not in rendered_keys]
        if only_in_active:
            with st.expander(
                f"Active-only parameters not in workflow config ({len(only_in_active)})",
                expanded=False,
            ):
                cols = st.columns(2)
                for f_idx, key in enumerate(only_in_active):
                    with cols[f_idx % 2]:
                        edited_values[key] = _render_config_widget(
                            key=key,
                            label=f"`{key}`",
                            help_text="Present in active config.yaml but not in workflow base config.yaml.",
                            value=active_cfg[key],
                        )

        st.markdown("")
        if st.form_submit_button("Save `config.yaml`", type="primary", disabled=bool(active)):
            prune = {legacy_results_key} if legacy_results_key not in wf_defaults else set()
            update_config_yaml_in_place(edited_values, remove_keys=prune)
            _clear_settings_widget_state(clear_regulators=True)
            st.session_state["af_settings_toast"] = (
                f"Saved {len(edited_values)} settings to `{paths.display_rel(paths.config_file)}`."
            )
            st.rerun()

    st.markdown("")
    with st.expander("Project structure (startup paths)", expanded=False):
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
