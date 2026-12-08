"""Unit tests for shared FASTA/BED parsing and reference FASTA indexing."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from WorkflowHub.common.genomics import (
    index_reference_fastas,
    read_bed_names,
    read_fasta_lengths,
    read_fasta_names,
)


class TestGenomics(unittest.TestCase):
    def test_fasta_lengths_names_and_cache_invalidation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            fasta = Path(tmp) / "panel.fasta"
            fasta.write_text(">UL23 desc\nACGT\nACGT\n>UL30\nTTT\n", encoding="utf-8")

            self.assertEqual(read_fasta_lengths(fasta), {"UL23": 8, "UL30": 3})
            self.assertEqual(read_fasta_names(fasta), ["UL23", "UL30"])

            # Edit invalidates stat-keyed cache
            fasta.write_text(">UL23\nACGT\n", encoding="utf-8")
            self.assertEqual(read_fasta_lengths(fasta), {"UL23": 4})

    def test_duplicate_or_empty_fasta_raises(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            dup = Path(tmp) / "dup.fasta"
            dup.write_text(">A\nACGT\n>A\nTT\n", encoding="utf-8")
            with self.assertRaises(ValueError):
                read_fasta_lengths(dup)

            empty = Path(tmp) / "empty.fasta"
            empty.write_text("# comment only\n", encoding="utf-8")
            with self.assertRaises(ValueError):
                read_fasta_lengths(empty)

    def test_index_reference_fastas_dedup_and_conflict(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ref_dir = Path(tmp)
            (ref_dir / "HSV1_UL23.fasta").write_text(">HSV_1_UL23\n" + "A" * 100 + "\n", encoding="utf-8")
            (ref_dir / "HSV1_panel.fa").write_text(
                ">HSV_1_UL23\n" + "A" * 100 + "\n>HSV_1_UL30\n" + "C" * 200 + "\n",
                encoding="utf-8",
            )
            (ref_dir / "conflict.fna").write_text(">HSV_1_UL30\n" + "G" * 250 + "\n", encoding="utf-8")

            idx = index_reference_fastas(ref_dir)
            self.assertEqual(idx["HSV_1_UL23"].length, 100)
            self.assertEqual(len(idx["HSV_1_UL23"].fasta_paths), 2)
            self.assertEqual(idx["HSV_1_UL23"].conflicting_lengths, ())

            self.assertEqual(idx["HSV_1_UL30"].conflicting_lengths, (200, 250))

    def test_read_bed_names(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            bed = Path(tmp) / "a.bed"
            bed.write_text("track name=x\n# comment\nUL23\t0\t10\nUL23\t10\t20\nUL30\t0\t5\n", encoding="utf-8")
            self.assertEqual(read_bed_names(bed), ["UL23", "UL30"])


if __name__ == "__main__":
    unittest.main()
