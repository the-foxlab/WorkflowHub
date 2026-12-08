"""Single-page Galaxy-inspired UI for virHEAT."""

from __future__ import annotations

import csv
import io
import shlex
from pathlib import Path
from typing import Any

import pandas as pd
import streamlit as st

from WorkflowHub.apps.virheat.core.discovery import (
    Gff3Summary,
    VcfSummary,
    discover_run_vcfs,
    parse_gff3_text,
    resolve_reference_contig,
    summarize_contigs,
    summarize_vcf_bytes,
)
from WorkflowHub.apps.virheat.core.runner import (
    CLUSTER_METHODS,
    CLUSTER_METRICS,
    EUCLIDEAN_ONLY_METHODS,
    OUTPUT_FORMATS,
    ScoreTrack,
    VcfInput,
    VirHeatConfig,
    VirHeatResult,
    run_virheat,
    validate_config,
)
from WorkflowHub.apps.virheat.views.sidebar import render_sidebar
from WorkflowHub.common.formatters import format_mtime
from WorkflowHub.common.paths import discover_result_directories, get_workspace_paths
from WorkflowHub.common.ui import bump_state_version, data_editor_height, render_page_header, render_step_header

_CUSTOM_REF = "__custom__"
_CUSTOM_DIR = "__custom_dir__"


@st.cache_data(show_spinner=False)
def _cached_uploaded_vcf(filename: str, content: bytes) -> VcfSummary:
    return summarize_vcf_bytes(filename, content)


@st.cache_data(show_spinner=False)
def _cached_gff3_summary(content: bytes) -> Gff3Summary:
    return parse_gff3_text(content.decode("utf-8", errors="replace"))


@st.cache_data(show_spinner=False)
def _cached_csv_columns(content: bytes) -> list[str]:
    text = content.decode("utf-8-sig", errors="replace")
    reader = csv.reader(io.StringIO(text))
    header = next(reader, [])
    return [c.strip() for c in header if c.strip()]


def _pick_reference(contig_stats: list[dict[str, Any]], scope_key: str) -> str:
    """Render reference ID selectbox populated from discovered contigs with custom fallback."""
    if not contig_stats:
        return st.text_input(
            "Reference identifier (-r)",
            placeholder="e.g. NC_045512 or HSV_1_UL23",
            key=f"vh_ref_free_{scope_key}",
        ).strip()

    stats_by_id = {c["contig"]: c for c in contig_stats}
    options = [c["contig"] for c in contig_stats] + [_CUSTOM_REF]

    def _fmt(cid: str) -> str:
        if cid == _CUSTOM_REF:
            return "Custom reference ID…"
        info = stats_by_id[cid]
        return f"{cid}  ({info['variant_samples']} samples with variants · {info['total_variants']} variants)"

    chosen = st.selectbox(
        "Reference identifier (-r)",
        options=options,
        format_func=_fmt,
        key=f"vh_ref_sel_{scope_key}",
    )
    if chosen == _CUSTOM_REF:
        return st.text_input(
            "Custom reference identifier",
            placeholder="Exact #CHROM / contig ID",
            key=f"vh_ref_custom_{scope_key}",
        ).strip()
    return chosen


def _toggle_all_samples(bulk_key: str, ver_key: str, select_all: bool) -> None:
    st.session_state[bulk_key] = select_all
    bump_state_version(ver_key)


def _render_sample_table(
    rows: list[dict[str, Any]],
    table_id: str,
    *,
    min_height: int = 120,
    max_height: int = 340,
) -> pd.DataFrame:
    """Render sample selection table with a single-click Select all / Unselect all toggle."""
    bulk_key = f"vh_bulk_use_{table_id}"
    ver_key = f"vh_ed_ver_{table_id}"
    ver = int(st.session_state.get(ver_key, 0))
    editor_key = f"vh_editor_{table_id}_{ver}"

    base_use = bool(st.session_state.get(bulk_key, True))
    edited_rows = (st.session_state.get(editor_key) or {}).get("edited_rows", {})
    live_use = [bool(edited_rows.get(i, {}).get("Use", base_use)) for i in range(len(rows))]
    all_selected = bool(live_use) and all(live_use)

    c_info, c_btn = st.columns([3.6, 1.0], vertical_alignment="center")
    with c_info:
        st.caption(f"{sum(live_use)} / {len(rows)} sample(s) selected")
    with c_btn:
        st.button(
            "Unselect all" if all_selected else "Select all",
            key=f"vh_toggle_all_{table_id}",
            width="stretch",
            on_click=_toggle_all_samples,
            args=(bulk_key, ver_key, not all_selected),
        )

    df = pd.DataFrame([{**row, "Use": base_use} for row in rows])
    return st.data_editor(
        df,
        hide_index=True,
        width="stretch",
        height=data_editor_height(len(df), min_height=min_height, max_height=max_height),
        disabled=["Sample", "Variants", "Contigs"],
        column_config={
            "Use": st.column_config.CheckboxColumn("Use", width="small"),
            "Variants": st.column_config.NumberColumn("Variants", width="small"),
        },
        key=editor_key,
    )


def _render_run_folder_inputs() -> tuple[list[VcfInput], str, str]:
    """Mode A: pick a previous run folder (or local directory), ref ID, and samples."""
    ws = get_workspace_paths()
    runs = discover_result_directories(ws.results_dir)

    options: list[Any] = list(runs) + [_CUSTOM_DIR]

    def _fmt_run(item: Any) -> str:
        if item == _CUSTOM_DIR:
            return "Custom local folder path…"
        return f"{item['label']}  ·  {format_mtime(item['mtime'])}  ({item['sample_count']} samples)"

    c_dir, c_ref = st.columns([1.2, 1.0])
    with c_dir:
        selected_opt = st.selectbox(
            "Previous run folder",
            options=options,
            format_func=_fmt_run,
            key="vh_run_selector",
        )
        if selected_opt == _CUSTOM_DIR:
            raw_path = st.text_input(
                "Local folder containing VCF files",
                value=str(ws.results_dir),
                key="vh_custom_run_path",
            ).strip()
            run_dir = Path(raw_path).expanduser() if raw_path else None
            default_plot_stem = run_dir.name if run_dir else "virHEAT_plot"
        else:
            run_dir = selected_opt["path"]
            default_plot_stem = selected_opt["label"]

    if run_dir is None or not run_dir.is_dir():
        st.info("Select an existing run folder or enter a valid local directory path.")
        return [], "", "virHEAT_plot"

    vcfs = discover_run_vcfs(run_dir, ui_runs_dir=ws.ui_runs_dir)
    if not vcfs:
        st.warning(f"No `.vcf` files found in `{ws.display_rel(run_dir)}`.")
        return [], "", default_plot_stem

    contig_stats = summarize_contigs(vcfs)
    scope_key = str(run_dir.resolve())
    with c_ref:
        ref_id = _pick_reference(contig_stats, scope_key=scope_key)

    t1, t2 = st.columns(2)
    with t1:
        include_zero = st.checkbox(
            "Include 0-variant samples mapped to this reference",
            value=False,
            key="vh_include_zero",
        )
    with t2:
        show_all = st.checkbox(
            "Show all samples in run (ignore reference filter)",
            value=False,
            key="vh_show_all_samples",
        )

    rows: list[dict[str, Any]] = []
    vcf_by_sample: dict[str, VcfSummary] = {}
    for vcf in vcfs:
        n_var = vcf.variant_count_for(ref_id) if ref_id else vcf.total_variants
        matches = (not ref_id) or vcf.matches_contig(ref_id)
        if not show_all and ref_id and not matches:
            continue
        if not show_all and not include_zero and ref_id and n_var == 0:
            continue
        rows.append(
            {
                "Use": True,
                "Sample": vcf.sample,
                "Variants": n_var,
                "Contigs": ", ".join(vcf.all_contigs[:4]) + ("…" if len(vcf.all_contigs) > 4 else ""),
            }
        )
        vcf_by_sample[vcf.sample] = vcf

    if not rows:
        st.info("No samples match the current filter. Enable *Include 0-variant samples* or choose another reference.")
        return [], ref_id, default_plot_stem

    edited = _render_sample_table(
        rows,
        table_id=f"run_{scope_key}_{ref_id}_{include_zero}_{show_all}",
        min_height=140,
        max_height=340,
    )

    selected_vcfs = [
        VcfInput(sample=row.Sample, path=vcf_by_sample[row.Sample].source_path)
        for row in edited.itertuples(index=False)
        if bool(row.Use) and row.Sample in vcf_by_sample
    ]
    plot_stem = f"{default_plot_stem}_{ref_id}" if ref_id else default_plot_stem
    return selected_vcfs, ref_id, plot_stem


def _render_upload_inputs() -> tuple[list[VcfInput], str, str]:
    """Mode B: upload VCF files directly in the browser."""
    uploaded = st.file_uploader(
        "Upload VCF files",
        type=["vcf"],
        accept_multiple_files=True,
        key="vh_vcf_uploader",
    )
    if not uploaded:
        st.caption("Upload one or more `.vcf` files (filenames are used as sample labels).")
        return [], "", "virHEAT_plot"

    summaries: list[VcfSummary] = []
    payloads: dict[str, bytes] = {}
    for uf in uploaded:
        data = uf.getvalue()
        summary = _cached_uploaded_vcf(uf.name, data)
        summaries.append(summary)
        payloads[summary.sample] = data

    contig_stats = summarize_contigs(summaries)
    upload_sig = "_".join(sorted(f"{uf.name}:{uf.size}" for uf in uploaded))
    ref_id = _pick_reference(contig_stats, scope_key=f"upload_{upload_sig}")

    rows = [
        {
            "Use": True,
            "Sample": s.sample,
            "Variants": s.variant_count_for(ref_id) if ref_id else s.total_variants,
            "Contigs": ", ".join(s.all_contigs[:4]) + ("…" if len(s.all_contigs) > 4 else ""),
        }
        for s in summaries
    ]
    edited = _render_sample_table(
        rows,
        table_id=f"upload_{upload_sig}_{ref_id}",
        min_height=120,
        max_height=300,
    )

    selected_vcfs = [
        VcfInput(sample=row.Sample, content=payloads[row.Sample])
        for row in edited.itertuples(index=False)
        if bool(row.Use) and row.Sample in payloads
    ]
    plot_stem = f"virHEAT_{ref_id}" if ref_id else "virHEAT_plot"
    return selected_vcfs, ref_id, plot_stem


def render_virheat_page() -> None:
    """Render the complete single-page virHEAT workflow."""
    ws = get_workspace_paths()

    render_page_header(
        "virHEAT",
        "Generate multi-sample variant-frequency heatmaps from VCF files with optional genomic annotations and hierarchical clustering.",
    )

    # ── Step 1: Input Source ──────────────────────────────────────────────────
    with st.container(border=True):
        render_step_header("Step 1 · Input VCFs")
        source_mode = st.segmented_control(
            "Input source",
            options=["Previous Run Folder", "Upload VCF Files"],
            default="Previous Run Folder",
            label_visibility="collapsed",
            key="vh_source_mode",
        ) or "Previous Run Folder"

        if source_mode == "Previous Run Folder":
            selected_vcfs, ref_id, suggested_stem = _render_run_folder_inputs()
        else:
            selected_vcfs, ref_id, suggested_stem = _render_upload_inputs()

    # ── Step 2: Reference Length / GFF3 Annotation ────────────────────────────
    matched_ref = resolve_reference_contig(ref_id, ws.ref_dir) if ref_id else None
    genome_length: int | None = None
    gff3_name: str | None = None
    gff3_bytes: bytes | None = None
    gff3_annotations: tuple[str, ...] = ("gene",)
    gene_arrows = False
    coord_summary = "—"

    with st.container(border=True):
        render_step_header("Step 2 · Genome Coordinates & Annotation")

        if matched_ref is not None:
            fasta_names = ", ".join(p.name for p in matched_ref.fasta_paths[:2])
            extra = f" (+{len(matched_ref.fasta_paths) - 2} more)" if len(matched_ref.fasta_paths) > 2 else ""
            st.success(
                f"Matched `{matched_ref.contig}` (**{matched_ref.length:,} bp**) in `{fasta_names}`{extra}.",
                icon=":material/check_circle:",
            )
            if matched_ref.conflicting_lengths:
                st.warning(
                    f"Multiple FASTAs in `{ws.display_rel(ws.ref_dir)}` define `{matched_ref.contig}` "
                    f"with differing lengths: {list(matched_ref.conflicting_lengths)}."
                )

        coord_mode = st.segmented_control(
            "Annotation source",
            options=["Sequence Length (-l)", "GFF3 Annotation (-g)"],
            default="Sequence Length (-l)",
            label_visibility="collapsed",
            key="vh_coord_mode",
        ) or "Sequence Length (-l)"

        if coord_mode == "Sequence Length (-l)":
            default_len = matched_ref.length if matched_ref is not None else 0
            genome_length = int(
                st.number_input(
                    "Reference sequence length (bp)",
                    min_value=0,
                    step=100,
                    value=default_len,
                    key=f"vh_genome_len_{ref_id}_{default_len}",
                )
            )
            coord_summary = f"{genome_length:,} bp" if genome_length > 0 else "Length missing"
        else:
            gff_file = st.file_uploader(
                "Upload GFF3 annotation file",
                type=["gff", "gff3"],
                key="vh_gff3_uploader",
            )
            if gff_file is not None:
                gff3_name = gff_file.name
                gff3_bytes = gff_file.getvalue()
                gff_meta = _cached_gff3_summary(gff3_bytes)
                available_types = list(gff_meta.feature_types) or ["gene"]
                default_types = ["gene"] if "gene" in available_types else [available_types[0]]

                c_ann, c_arr = st.columns([2.2, 1.0], vertical_alignment="bottom")
                with c_ann:
                    picked_types = st.multiselect(
                        "GFF3 feature types (-a)",
                        options=available_types,
                        default=default_types,
                        key=f"vh_gff_ann_{gff_file.name}_{gff_file.size}",
                    )
                    gff3_annotations = tuple(picked_types) if picked_types else ("gene",)
                with c_arr:
                    gene_arrows = st.checkbox(
                        "Draw gene arrows (--gene-arrows)",
                        value=False,
                        key="vh_gene_arrows",
                    )

                if ref_id and gff_meta.seqids and ref_id not in gff_meta.seqids:
                    st.warning(
                        f"Reference `{ref_id}` was not found in GFF3 seqids ({', '.join(gff_meta.seqids[:5])})."
                    )

                override_len = int(
                    st.number_input(
                        "Optional sequence length override (-l, 0 = infer from GFF3)",
                        min_value=0,
                        step=100,
                        value=matched_ref.length if matched_ref is not None else 0,
                        key=f"vh_gff_len_override_{ref_id}",
                    )
                )
                genome_length = override_len if override_len > 0 else None
                coord_summary = gff3_name
            else:
                coord_summary = "No GFF3"

    # ── Step 3: Plot & Filtering Options ──────────────────────────────────────
    with st.container(border=True):
        render_step_header("Step 3 · Plot & Filtering Options")

        col_l, col_r = st.columns(2, gap="large")
        with col_l:
            t_min, t_max = st.slider(
                "Variant frequency threshold (-t)",
                min_value=0.0,
                max_value=1.0,
                value=(0.0, 1.0),
                step=0.01,
                key="vh_threshold",
            )
            delete_common = st.checkbox(
                "Hide mutations present in all samples with max divergence < 0.5 (--delete)",
                value=True,
                key="vh_delete_common",
            )
            delete_n = int(
                st.number_input(
                    "Hide mutations occurring ≤ n times (-n, 0 = disabled)",
                    min_value=0,
                    step=1,
                    value=0,
                    key="vh_delete_n",
                )
            )
            ordering_label = st.selectbox(
                "Sample ordering",
                options=["Original order", "Sort alphanumerically (--sort)", "Hierarchical clustering (--cluster)"],
                key="vh_ordering",
            )
            ordering = {
                "Original order": "original",
                "Sort alphanumerically (--sort)": "sort",
                "Hierarchical clustering (--cluster)": "cluster",
            }[ordering_label]

            cluster_method = "average"
            cluster_metric = "euclidean"
            if ordering == "cluster":
                cm1, cm2 = st.columns(2)
                with cm1:
                    cluster_method = st.selectbox(
                        "Linkage method",
                        options=list(CLUSTER_METHODS),
                        index=0,
                        key="vh_cluster_method",
                    )
                with cm2:
                    if cluster_method in EUCLIDEAN_ONLY_METHODS:
                        st.selectbox(
                            "Distance metric",
                            options=["euclidean"],
                            disabled=True,
                            help=f"'{cluster_method}' linkage requires Euclidean distance.",
                            key="vh_cluster_metric_locked",
                        )
                        cluster_metric = "euclidean"
                    else:
                        cluster_metric = st.selectbox(
                            "Distance metric",
                            options=list(CLUSTER_METRICS),
                            index=0,
                            key="vh_cluster_metric",
                        )

        with col_r:
            zoom_enabled = st.checkbox("Restrict to genomic region (-z)", value=False, key="vh_zoom_enabled")
            zoom_start = 0
            zoom_stop = 0
            if zoom_enabled:
                z1, z2 = st.columns(2)
                max_bound = genome_length if genome_length and genome_length > 0 else None
                with z1:
                    zoom_start = int(
                        st.number_input(
                            "Zoom start",
                            min_value=0,
                            max_value=max_bound,
                            value=0,
                            step=50,
                            key="vh_zoom_start",
                        )
                    )
                with z2:
                    default_stop = max_bound or max(zoom_start + 100, 1000)
                    zoom_stop = int(
                        st.number_input(
                            "Zoom stop",
                            min_value=0,
                            max_value=max_bound,
                            value=default_stop,
                            step=50,
                            key="vh_zoom_stop",
                        )
                    )

            output_format = st.selectbox(
                "Output format",
                options=list(OUTPUT_FORMATS),
                format_func=str.upper,
                index=0,
                key="vh_output_format",
            )
            output_name = st.text_input(
                "Output filename (without extension)",
                value=suggested_stem,
                key=f"vh_output_name_{suggested_stem}",
            )

        # Optional advanced features matching Galaxy (kept collapsed)
        coverage_tsvs: list[tuple[str, bytes]] = []
        min_cov = 20
        score_tracks: list[ScoreTrack] = []

        with st.expander("Advanced options (Coverage TSVs & Score Tracks)", expanded=False):
            adv_c1, adv_c2 = st.columns(2, gap="large")
            with adv_c1:
                st.markdown("**Per-base coverage filtering (`--min-cov`)**")
                cov_uploads = st.file_uploader(
                    "Qualimap per-base coverage TSVs (matching VCF sample stems)",
                    type=["tsv"],
                    accept_multiple_files=True,
                    key="vh_cov_uploader",
                )
                coverage_tsvs = [(f.name, f.getvalue()) for f in (cov_uploads or [])]
                min_cov = int(
                    st.number_input(
                        "Minimum coverage (--min-cov)",
                        min_value=0,
                        value=20,
                        step=5,
                        key="vh_min_cov",
                    )
                )
            with adv_c2:
                st.markdown("**Additional score tracks (`-s / --scores`)**")
                st.caption("Requires SnpEff `EFF` annotations in the VCFs.")
                score_uploads = st.file_uploader(
                    "Upload score CSV file(s)",
                    type=["csv"],
                    accept_multiple_files=True,
                    key="vh_score_uploader",
                )
                for idx, sf in enumerate(score_uploads or []):
                    s_bytes = sf.getvalue()
                    cols = _cached_csv_columns(s_bytes)
                    st.markdown(f"`{sf.name}`")
                    sc1, sc2, sc3 = st.columns(3)
                    with sc1:
                        pos_col = st.selectbox(
                            "Mutation col",
                            options=cols,
                            index=0 if cols else None,
                            key=f"vh_sc_pos_{idx}_{sf.name}",
                        ) or ""
                    with sc2:
                        score_col = st.selectbox(
                            "Score col",
                            options=cols,
                            index=min(1, len(cols) - 1) if cols else None,
                            key=f"vh_sc_val_{idx}_{sf.name}",
                        ) or ""
                    with sc3:
                        score_name = st.text_input(
                            "Track label",
                            value=Path(sf.name).stem,
                            key=f"vh_sc_lbl_{idx}_{sf.name}",
                        )
                    score_tracks.append(
                        ScoreTrack(
                            filename=sf.name,
                            content=s_bytes,
                            pos_col=pos_col,
                            score_col=score_col,
                            score_name=score_name,
                        )
                    )

    # Sync sidebar with live state before rendering action/result
    render_sidebar(
        source_label="Run folder" if source_mode == "Previous Run Folder" else "Upload",
        vcf_count=len(selected_vcfs),
        ref_id=ref_id,
        coord_label=coord_summary,
    )

    cfg = VirHeatConfig(
        reference=ref_id,
        genome_length=genome_length,
        gff3_name=gff3_name,
        gff3_bytes=gff3_bytes,
        gff3_annotations=gff3_annotations,
        gene_arrows=gene_arrows,
        threshold_min=float(t_min),
        threshold_max=float(t_max),
        delete_common=delete_common,
        delete_n=delete_n,
        zoom_enabled=zoom_enabled,
        zoom_start=zoom_start,
        zoom_stop=zoom_stop,
        ordering=ordering,
        cluster_method=cluster_method,
        cluster_metric=cluster_metric,
        min_cov=min_cov,
        scores=tuple(score_tracks),
        output_name=output_name,
        output_format=output_format,
    )

    errors, warnings = validate_config(cfg, len(selected_vcfs))
    for w in warnings:
        st.warning(w)
    if errors:
        st.error("\n".join(f"- {e}" for e in errors))

    if st.button(
        "Generate Heatmap",
        type="primary",
        icon=":material/play_arrow:",
        disabled=bool(errors),
        key="vh_generate_btn",
    ):
        with st.spinner("Running virHEAT…"):
            st.session_state["vh_result"] = run_virheat(
                cfg,
                selected_vcfs,
                coverage_tsvs=coverage_tsvs,
            )

    # ── Output Preview & Download ─────────────────────────────────────────────
    result: VirHeatResult | None = st.session_state.get("vh_result")
    if result is None:
        return

    with st.container(border=True):
        if not result.success:
            st.error(f"virHEAT failed: {result.error}")
        else:
            hdr_l, hdr_r = st.columns([2.6, 1.4], vertical_alignment="center")
            with hdr_l:
                render_step_header("Result", f"`{result.filename}`")
            with hdr_r:
                st.download_button(
                    f"Download {result.filename}",
                    data=result.plot_bytes or b"",
                    file_name=result.filename,
                    mime=result.mime_type,
                    type="primary",
                    icon=":material/download:",
                    width="stretch",
                    key="vh_download_plot",
                )

            preview = result.preview_png_bytes or (
                result.plot_bytes if result.mime_type in {"image/png", "image/jpeg"} else None
            )
            if preview:
                st.image(preview, width="stretch")
            else:
                st.info("Inline preview unavailable for this format; use the download button above.")

        with st.expander("Command & Logs", expanded=not result.success):
            if result.command:
                st.code(" ".join(shlex.quote(arg) for arg in result.command), language="bash")
            combined = "\n".join(part for part in (result.stdout.strip(), result.stderr.strip()) if part)
            if combined:
                st.text(combined)
            else:
                st.caption("No warnings or console output.")
