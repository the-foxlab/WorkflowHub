"""Unit tests for virHEAT discovery, validation, staging, and CLI command building."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from WorkflowHub.apps.virheat.core.discovery import (
    discover_run_vcfs,
    parse_gff3_text,
    resolve_reference_contig,
    summarize_contigs,
    summarize_vcf_bytes,
)
from WorkflowHub.apps.virheat.core.runner import (
    ScoreTrack,
    VcfInput,
    VirHeatConfig,
    build_virheat_command,
    stage_inputs,
    validate_config,
)

_SAMPLE_VCF = """##fileformat=VCFv4.2
##contig=<ID=HSV_1_UL23>
#CHROM\tPOS\tID\tREF\tALT\tQUAL\tFILTER\tINFO
HSV_1_UL23\t100\t.\tA\tG\t.\tPASS\tAF=0.5;DP=100
HSV_1_UL23\t200\t.\tC\tT\t.\tPASS\tAF=0.9;DP=80
"""


class TestVirHeatCore(unittest.TestCase):
    def test_discover_nested_and_flat_vcfs_with_sheet_fallback(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            run_dir = root / "results" / "Run_1__20261208_100000"
            (run_dir / "S1").mkdir(parents=True)
            (run_dir / "S2").mkdir(parents=True)
            (run_dir / "S1" / "S1.vcf").write_text(_SAMPLE_VCF, encoding="utf-8")
            (run_dir / "S2" / "S2.vcf").write_text(
                "##fileformat=VCFv4.2\n#CHROM\tPOS\tID\tREF\tALT\tQUAL\tFILTER\tINFO\n",
                encoding="utf-8",
            )

            ref_fasta = root / "HSV1_UL23.fasta"
            ref_fasta.write_text(">HSV_1_UL23\n" + "A" * 1619 + "\n", encoding="utf-8")
            ui_runs = root / ".runs"
            (ui_runs / run_dir.name).mkdir(parents=True)
            (ui_runs / run_dir.name / "sample_sheet.csv").write_text(
                f"sample,reference_fasta,respro_db,bed,r1,r2\nS2,{ref_fasta},,,,\n",
                encoding="utf-8",
            )

            vcfs = discover_run_vcfs(run_dir, ui_runs_dir=ui_runs)
            self.assertEqual([v.sample for v in vcfs], ["S1", "S2"])
            self.assertEqual(vcfs[0].variant_count_for("HSV_1_UL23"), 2)
            self.assertTrue(vcfs[1].matches_contig("HSV_1_UL23"))
            self.assertEqual(vcfs[1].variant_count_for("HSV_1_UL23"), 0)

            contigs = summarize_contigs(vcfs)
            self.assertEqual(contigs[0]["contig"], "HSV_1_UL23")
            self.assertEqual(contigs[0]["variant_samples"], 1)
            self.assertEqual(contigs[0]["mapped_samples"], 2)
            self.assertEqual(contigs[0]["total_variants"], 2)

            matched = resolve_reference_contig("HSV_1_UL23", root)
            self.assertIsNotNone(matched)
            assert matched is not None
            self.assertEqual(matched.length, 1619)

            # Historical sample sheets pointing to a moved reference dir fall back to ref_dir by filename
            (ui_runs / run_dir.name / "sample_sheet.csv").write_text(
                "sample,reference_fasta,respro_db,bed,r1,r2\nS2,/old/input/reference/HSV1_UL23.fasta,,,,\n",
                encoding="utf-8",
            )
            vcfs_fallback = discover_run_vcfs(run_dir, ui_runs_dir=ui_runs, ref_dir=root)
            self.assertTrue(vcfs_fallback[1].matches_contig("HSV_1_UL23"))

    def test_uploaded_vcf_and_gff3_parsing(self) -> None:
        summary = summarize_vcf_bytes("day_0.vcf", _SAMPLE_VCF.encode("utf-8"))
        self.assertEqual(summary.sample, "day_0")
        self.assertEqual(summary.variant_count_for("HSV_1_UL23"), 2)

        gff = parse_gff3_text(
            "##gff-version 3\n"
            "NC_045512\tRefSeq\tgene\t21563\t25384\t.\t+\t.\tID=gene-S;Name=S\n"
            "NC_045512\tRefSeq\tCDS\t21563\t25384\t.\t+\t0\tID=cds-S\n"
        )
        self.assertEqual(gff.seqids, ("NC_045512",))
        self.assertEqual(gff.feature_types, ("gene", "CDS"))
        self.assertEqual(gff.max_end_by_seqid["NC_045512"], 25384)

    def test_validation_and_cli_builder(self) -> None:
        bad_cfg = VirHeatConfig(
            reference="",
            genome_length=0,
            threshold_min=0.8,
            threshold_max=0.2,
            zoom_enabled=True,
            zoom_start=500,
            zoom_stop=100,
            ordering="cluster",
            cluster_method="ward",
            cluster_metric="cosine",
        )
        errs, _ = validate_config(bad_cfg, vcf_count=0)
        self.assertTrue(any("at least one VCF" in e for e in errs))
        self.assertTrue(any("Reference identifier" in e for e in errs))
        self.assertTrue(any("threshold" in e for e in errs))
        self.assertTrue(any("Zoom range" in e for e in errs))
        self.assertTrue(any("euclidean" in e for e in errs))

        good_cfg = VirHeatConfig(
            reference="NC_045512",
            genome_length=29903,
            gff3_name="SARS-CoV-2.gff3",
            gff3_bytes=b"##gff-version 3\n",
            gff3_annotations=("gene", "CDS"),
            gene_arrows=True,
            threshold_min=0.1,
            threshold_max=0.95,
            delete_common=False,
            delete_n=2,
            zoom_enabled=True,
            zoom_start=21500,
            zoom_stop=25400,
            ordering="cluster",
            cluster_method="average",
            cluster_metric="cosine",
            min_cov=30,
            scores=(ScoreTrack("mave.csv", b"AA,score\nT1A,0.5\n", "AA", "score", "binding"),),
            output_name="my plot",
            output_format="pdf",
        )
        ok_errs, _ = validate_config(good_cfg, vcf_count=3)
        self.assertEqual(ok_errs, [])

        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            local_vcf = work / "orig.vcf"
            local_vcf.write_text(_SAMPLE_VCF, encoding="utf-8")

            in_dir, gff_path, staged_scores = stage_inputs(
                work / "stage",
                [VcfInput("S1", path=local_vcf), VcfInput("S2", content=_SAMPLE_VCF.encode("utf-8"))],
                good_cfg,
                coverage_tsvs=[("S1.tsv", b"#chr\tpos\tcoverage\n")],
            )
            self.assertTrue((in_dir / "S1.vcf").is_symlink())
            self.assertTrue((in_dir / "S2.vcf").is_file())
            self.assertTrue((in_dir / "S1.tsv").is_file())
            self.assertIsNotNone(gff_path)

            cmd = build_virheat_command(
                in_dir,
                work / "out",
                good_cfg,
                gff3_path=gff_path,
                staged_scores=staged_scores,
                executable="virheat",
            )
            self.assertIn("-r", cmd)
            self.assertIn("NC_045512", cmd)
            self.assertIn("--gene-arrows", cmd)
            self.assertIn("--no-delete", cmd)
            self.assertIn("--cluster", cmd)
            self.assertIn("cosine", cmd)
            self.assertIn("-s", cmd)
            self.assertIn("my_plot.pdf", cmd)


if __name__ == "__main__":
    unittest.main()
