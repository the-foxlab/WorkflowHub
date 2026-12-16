"""Pure-logic tests for AmpliconFlow dynamic config.yaml parsing, diffing, and atomic updates."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from WorkflowHub.apps.amplicon_flow.core.config_io import (
    build_duplicated_regions_update,
    build_master_regulator_updates,
    diff_configs,
    get_results_dir_config_key,
    parse_workflow_config_schema,
    read_config_yaml,
    reset_config_to_workflow_defaults,
    resolve_master_regulators,
    summarize_config_deviations,
    summarize_regulator_state,
    sync_config_with_workflow_defaults,
    update_config_yaml_in_place,
)

SAMPLE_WORKFLOW_YAML = """\
# Paths
sample_sheet: input/sample_sheet.csv
res_dir: results/default

# Alignment & Trimming
min_depth: 20 # minimum read depth
min_af: 0.05 # minimum allele frequency
enable_masking: True # mask primers
extra_args: "--foo # not a comment" # real inline comment
targets: ["UL23", "UL30"]
"""


class TestConfigIO(unittest.TestCase):
    def test_parse_schema_sections_and_inline_comments(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            wf_cfg = Path(tmp) / "workflow_config.yaml"
            wf_cfg.write_text(SAMPLE_WORKFLOW_YAML, encoding="utf-8")

            sections, defaults = parse_workflow_config_schema(wf_cfg)
            self.assertEqual(len(sections), 1)
            self.assertEqual(sections[0].title, "Alignment & Trimming")
            keys = [f.key for f in sections[0].fields]
            self.assertEqual(keys, ["min_depth", "min_af", "enable_masking", "extra_args", "targets"])
            self.assertNotIn("sample_sheet", keys)
            self.assertNotIn("res_dir", keys)

            by_key = {f.key: f for f in sections[0].fields}
            self.assertEqual(by_key["min_depth"].help_text, "minimum read depth")
            self.assertEqual(by_key["extra_args"].help_text, "real inline comment")
            self.assertEqual(defaults["targets"], ["UL23", "UL30"])

    def test_update_in_place_preserves_comments_and_roundtrips_special_strings(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg = Path(tmp) / "active_config.yaml"
            cfg.write_text(SAMPLE_WORKFLOW_YAML, encoding="utf-8")

            update_config_yaml_in_place(
                {
                    "min_depth": 50,
                    "enable_masking": False,
                    "extra_args": 'val: with # hash and "quote" and \\slash',
                    "new_key": "added",
                },
                config_path=cfg,
                remove_keys={"targets"},
            )
            raw = cfg.read_text(encoding="utf-8")
            self.assertIn("# Alignment & Trimming", raw)
            self.assertIn("# minimum read depth", raw)
            self.assertIn("# real inline comment", raw)

            parsed = read_config_yaml(cfg)
            self.assertEqual(parsed["min_depth"], 50)
            self.assertFalse(parsed["enable_masking"])
            self.assertEqual(parsed["extra_args"], 'val: with # hash and "quote" and \\slash')
            self.assertEqual(parsed["new_key"], "added")
            self.assertNotIn("targets", parsed)

    def test_diff_and_sync_preserves_path_keys(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            wf_cfg = Path(tmp) / "workflow.yaml"
            active_cfg = Path(tmp) / "active.yaml"
            wf_cfg.write_text(SAMPLE_WORKFLOW_YAML, encoding="utf-8")
            active_cfg.write_text(
                "sample_sheet: custom/sheet.csv\n"
                "res_dir: custom/res\n"
                "min_depth: 99\n"
                "obsolete_param: 123\n",
                encoding="utf-8",
            )

            diff = diff_configs(read_config_yaml(wf_cfg), read_config_yaml(active_cfg))
            self.assertIn("min_depth", diff["modified"])
            self.assertIn("min_af", diff["missing_in_active"])
            self.assertIn("obsolete_param", diff["only_in_active"])

            res = sync_config_with_workflow_defaults(
                config_path=active_cfg,
                workflow_config_path=wf_cfg,
                reset_all=False,
                prune_removed=True,
            )
            self.assertEqual(res["removed"], 1)
            self.assertGreaterEqual(res["updated"], 3)

            synced = read_config_yaml(active_cfg)
            self.assertEqual(synced["sample_sheet"], "custom/sheet.csv")
            self.assertEqual(synced["res_dir"], "custom/res")
            self.assertEqual(synced["min_depth"], 99)  # custom value preserved
            self.assertEqual(synced["min_af"], 0.05)  # missing default added
            self.assertNotIn("obsolete_param", synced)

    def test_master_regulators_summary_updates_and_upstream_cap(self) -> None:
        wf_defaults = {
            "sample_sheet": "sheet.csv",
            "results_dir": "results",
            "fastp_min_base_quality": 20,
            "ivar_trim_min_base_quality": 20,
            "consensus_min_base_quality": 20,
            "ivar_variants_min_base_quality": 20,
            "bamdash_min_base_quality": 20,
            "consensus_mpileup_min_base_quality": 0,
            "consensus_min_depth": 10,
            "variant_filter_min_depth": 10,
            "bamdash_min_coverage_threshold": 10,
            "respro_min_depth": 10,
            "ivar_variants_min_allele_frequency": 0.03,
            "variant_filter_min_allele_frequency": 0.1,
            "respro_min_allele_frequency": 0.1,
            "consensus_min_allele_frequency": 0.75,
            "consensus_min_insertion_frequency": 0.75,
        }
        regulators = {r.id: r for r in resolve_master_regulators(wf_defaults)}
        self.assertEqual(
            set(regulators.keys()),
            {"base_quality", "min_depth", "variant_min_af", "consensus_cutoff"},
        )
        self.assertEqual(get_results_dir_config_key(wf_defaults), "results_dir")

        # All four start synced on harmonized defaults
        for reg in regulators.values():
            state = summarize_regulator_state(reg, wf_defaults)
            self.assertTrue(state["is_synced"], msg=f"Expected {reg.id} synced")

        # Base quality leaves mpileup -Q untouched and detects mixed state
        bq_updates = build_master_regulator_updates(regulators["base_quality"], 30, wf_defaults)
        self.assertEqual(len(bq_updates), 5)
        self.assertNotIn("consensus_mpileup_min_base_quality", bq_updates)
        mixed_cfg = {**wf_defaults, "bamdash_min_base_quality": 30}
        mixed_state = summarize_regulator_state(regulators["base_quality"], mixed_cfg)
        self.assertFalse(mixed_state["is_synced"])
        self.assertEqual(mixed_state["distinct_values"], [20, 30])

        # Depth updates all 4 depth parameters
        depth_updates = build_master_regulator_updates(regulators["min_depth"], 25, wf_defaults)
        self.assertEqual(
            depth_updates,
            {
                "consensus_min_depth": 25,
                "variant_filter_min_depth": 25,
                "bamdash_min_coverage_threshold": 25,
                "respro_min_depth": 25,
            },
        )

        # Variant min AF: above 0.03 leaves ivar caller untouched; below 0.03 lowers ivar caller too
        af_high = build_master_regulator_updates(regulators["variant_min_af"], 0.05, wf_defaults)
        self.assertEqual(
            af_high,
            {
                "variant_filter_min_allele_frequency": 0.05,
                "respro_min_allele_frequency": 0.05,
            },
        )
        af_low = build_master_regulator_updates(regulators["variant_min_af"], 0.01, wf_defaults)
        self.assertEqual(
            af_low,
            {
                "variant_filter_min_allele_frequency": 0.01,
                "respro_min_allele_frequency": 0.01,
                "ivar_variants_min_allele_frequency": 0.01,
            },
        )

        # Consensus cutoffs update both -t and -c
        cons_updates = build_master_regulator_updates(regulators["consensus_cutoff"], 0.6, wf_defaults)
        self.assertEqual(
            cons_updates,
            {
                "consensus_min_allele_frequency": 0.6,
                "consensus_min_insertion_frequency": 0.6,
            },
        )

        # Duplicated regions toggle sets mapping_min_mapq to 0 and restores workflow default when off
        wf_with_mapq = {**wf_defaults, "mapping_min_mapq": 15}
        self.assertEqual(build_duplicated_regions_update(True, wf_with_mapq), {"mapping_min_mapq": 0})
        self.assertEqual(build_duplicated_regions_update(False, wf_with_mapq), {"mapping_min_mapq": 15})
        self.assertEqual(build_duplicated_regions_update(True, wf_defaults), {})

    def test_sync_migrates_legacy_res_dir_to_results_dir(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            wf_cfg = Path(tmp) / "workflow.yaml"
            active_cfg = Path(tmp) / "active.yaml"
            wf_cfg.write_text(
                "sample_sheet: default.csv\n"
                "results_dir: results\n"
                "# Consensus\n"
                "consensus_min_depth: 10\n",
                encoding="utf-8",
            )
            active_cfg.write_text(
                "sample_sheet: /data/sheet.csv\n"
                "res_dir: /data/results/run_1\n"
                "cons_ivar_min_depth: 20\n",
                encoding="utf-8",
            )
            sync_config_with_workflow_defaults(
                config_path=active_cfg,
                workflow_config_path=wf_cfg,
                reset_all=False,
                prune_removed=True,
            )
            synced = read_config_yaml(active_cfg)
            self.assertEqual(synced["sample_sheet"], "/data/sheet.csv")
            self.assertEqual(synced["results_dir"], "/data/results/run_1")
            self.assertNotIn("res_dir", synced)
            self.assertNotIn("cons_ivar_min_depth", synced)
            self.assertEqual(synced["consensus_min_depth"], 10)

    def test_reset_to_workflow_defaults_and_deviation_summary(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            wf_cfg = Path(tmp) / "workflow.yaml"
            active_cfg = Path(tmp) / "active.yaml"
            wf_cfg.write_text(
                "# Paths\n"
                "sample_sheet: default.csv\n"
                "results_dir: results\n\n"
                "# Consensus\n"
                "consensus_min_depth: 10 # min depth\n"
                "variant_filter_min_allele_frequency: 0.1 # min af\n",
                encoding="utf-8",
            )
            active_cfg.write_text(
                "sample_sheet: /run/sheet.csv\n"
                "res_dir: /run/out\n"
                "consensus_min_depth: 25\n"
                "variant_filter_min_allele_frequency: 0.10000000000000002\n"
                "stale_key: true\n",
                encoding="utf-8",
            )

            wf_defaults = read_config_yaml(wf_cfg)
            dev_before = summarize_config_deviations(wf_defaults, read_config_yaml(active_cfg))
            self.assertFalse(dev_before["is_default"])
            self.assertEqual(dev_before["modified_count"], 1)  # float noise not flagged
            self.assertIn("consensus_min_depth", dev_before["modified"])
            self.assertTrue(dev_before["has_legacy_results_key"])

            reset_config_to_workflow_defaults(config_path=active_cfg, workflow_config_path=wf_cfg)
            raw = active_cfg.read_text(encoding="utf-8")
            self.assertIn("# Consensus", raw)
            self.assertIn("# min depth", raw)

            reset_parsed = read_config_yaml(active_cfg)
            self.assertEqual(reset_parsed["sample_sheet"], "/run/sheet.csv")
            self.assertEqual(reset_parsed["results_dir"], "/run/out")
            self.assertNotIn("res_dir", reset_parsed)
            self.assertNotIn("stale_key", reset_parsed)
            self.assertEqual(reset_parsed["consensus_min_depth"], 10)

            dev_after = summarize_config_deviations(wf_defaults, reset_parsed)
            self.assertTrue(dev_after["is_default"])
            self.assertEqual(dev_after["modified_count"], 0)
            self.assertEqual(dev_after["out_of_sync_count"], 0)


if __name__ == "__main__":
    unittest.main()
