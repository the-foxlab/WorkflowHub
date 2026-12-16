"""Pure-logic tests for AmpliconFlow path configuration and run-ID naming."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from WorkflowHub.apps.amplicon_flow.core.paths import build_project_paths, make_run_id
from WorkflowHub.common.paths import display_run_name, sanitize_run_name


class TestPaths(unittest.TestCase):
    def test_precedence_cli_over_env_over_yaml_over_defaults(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cfg_yaml = root / "project.yaml"
            cfg_yaml.write_text(
                f"workspace_root: {root}\n"
                "results_dir: yaml_results\n"
                "ref_dir: yaml_refs\n"
                "max_cores: 12\n"
                "snakemake_conda_env: yaml_env\n",
                encoding="utf-8",
            )
            paths = build_project_paths(
                argv=["--results-dir", "cli_results", "--max-cores", "8"],
                env={
                    "CVG_PROJECT_CONFIG": str(cfg_yaml),
                    "CVG_RESULTS_DIR": "env_results",
                    "CVG_REF_DIR": "env_refs",
                    "CVG_SNAKEMAKE_ENV": "env_conda",
                },
            )
            self.assertEqual(paths.workspace_root, root.resolve())
            self.assertEqual(paths.results_dir, root.resolve() / "cli_results")
            self.assertEqual(paths.ref_dir, root.resolve() / "env_refs")
            self.assertEqual(paths.max_cores, 8)
            self.assertEqual(paths.snakemake_conda_env, "env_conda")
            self.assertEqual(paths.display_rel(root.resolve() / "cli_results"), "cli_results")

    def test_restructured_ampliconflow_layout_and_legacy_fallback(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)

            # Empty workspace defaults to restructured AmpliconFlow layout
            paths_default = build_project_paths(argv=["--workspace-root", str(root)], env={})
            self.assertEqual(
                paths_default.snakefile,
                root.resolve() / "pipelines" / "AmpliconFlow" / "workflow" / "Snakefile",
            )
            self.assertEqual(
                paths_default.workflow_config,
                root.resolve() / "pipelines" / "AmpliconFlow" / "config" / "config.yaml",
            )
            amplicon_in = root.resolve() / "input" / "amplicon_flow"
            self.assertEqual(paths_default.input_dir, amplicon_in)
            self.assertEqual(paths_default.bed_dir, amplicon_in / "bed_files")
            self.assertEqual(paths_default.ref_dir, amplicon_in / "fasta_references")
            self.assertEqual(paths_default.config_file, amplicon_in / "config.yaml")
            self.assertEqual(paths_default.fastq_dir, amplicon_in / "fastq_files")
            self.assertEqual(paths_default.respro_dir, amplicon_in / "respro_databases")
            self.assertEqual(paths_default.sample_sheets_dir, amplicon_in / "sample_sheets")

            # Legacy CVG_Amplicon_Flow flat layout fallback
            legacy_sf = root / "pipelines" / "CVG_Amplicon_Flow" / "Snakefile"
            legacy_sf.parent.mkdir(parents=True)
            legacy_sf.write_text("# legacy", encoding="utf-8")
            paths_legacy = build_project_paths(argv=["--workspace-root", str(root)], env={})
            self.assertEqual(paths_legacy.snakefile, legacy_sf.resolve())
            self.assertEqual(paths_legacy.workflow_config, legacy_sf.parent.resolve() / "config.yaml")

            # In-place restructured CVG_Amplicon_Flow/workflow/Snakefile takes priority over flat legacy
            legacy_new_sf = root / "pipelines" / "CVG_Amplicon_Flow" / "workflow" / "Snakefile"
            legacy_new_sf.parent.mkdir(parents=True)
            legacy_new_sf.write_text("# restructured legacy dir", encoding="utf-8")
            paths_legacy_new = build_project_paths(argv=["--workspace-root", str(root)], env={})
            self.assertEqual(paths_legacy_new.snakefile, legacy_new_sf.resolve())
            self.assertEqual(
                paths_legacy_new.workflow_config,
                root.resolve() / "pipelines" / "CVG_Amplicon_Flow" / "config" / "config.yaml",
            )

            # Canonical pipelines/AmpliconFlow/workflow/Snakefile wins over legacy checkouts
            new_sf = root / "pipelines" / "AmpliconFlow" / "workflow" / "Snakefile"
            new_sf.parent.mkdir(parents=True)
            new_sf.write_text("# canonical", encoding="utf-8")
            paths_new = build_project_paths(argv=["--workspace-root", str(root)], env={})
            self.assertEqual(paths_new.snakefile, new_sf.resolve())
            self.assertEqual(
                paths_new.workflow_config,
                root.resolve() / "pipelines" / "AmpliconFlow" / "config" / "config.yaml",
            )

            # Explicit --snakefile derives sibling config/config.yaml for workflow/Snakefile
            paths_explicit = build_project_paths(
                argv=["--workspace-root", str(root), "--snakefile", "custom/workflow/Snakefile"],
                env={},
            )
            self.assertEqual(
                paths_explicit.workflow_config,
                root.resolve() / "custom" / "config" / "config.yaml",
            )

    def test_run_naming_and_unique_run_id(self) -> None:
        self.assertEqual(sanitize_run_name("Run 194 / HSV!"), "Run_194_HSV")
        self.assertEqual(display_run_name("Run_194__20261204_095944"), "Run_194")
        self.assertEqual(display_run_name("Run_194__20261204_095944_2"), "Run_194")
        self.assertEqual(display_run_name("PlainRun"), "PlainRun")

        with tempfile.TemporaryDirectory() as tmp:
            res_dir = Path(tmp) / "results"
            runs_dir = Path(tmp) / "runs"
            res_dir.mkdir()
            runs_dir.mkdir()

            rid1 = make_run_id("Run_194", results_root=res_dir, ui_runs_dir=runs_dir)
            self.assertTrue(rid1.startswith("Run_194__"))
            (res_dir / rid1).mkdir()
            rid2 = make_run_id("Run_194", results_root=res_dir, ui_runs_dir=runs_dir)
            self.assertNotEqual(rid1, rid2)


if __name__ == "__main__":
    unittest.main()
