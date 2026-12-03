"""Exercise the extract contract with small synthetic CSVs."""

import stat
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from scripts.scale_up import read_csv, scale_bundle, validate_source_headers


class ScaleUpTests(TestCase):
    def setUp(self) -> None:
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name)
        self.source = root / "input"
        self.output = root / "output"
        (self.source / "data").mkdir(parents=True)
        source = {
            "specialties": ("specialty_id,specialty_name", "1,Cardiology"),
            "departments": ("department_id,department_name", "1,Cardiology"),
            "providers": ("provider_id,department_id", "1,1"),
            "patients": ("patient_id,note,second_note", '1,"",'),
            "encounters": ("encounter_id,patient_id", "10,9"),
            "diagnoses": ("diagnosis_id,encounter_id", "11,10"),
            "procedures": ("procedure_id,encounter_id", "12,10"),
            "billing": ("billing_id,encounter_id", "13,10"),
        }
        copy_commands: list[str] = []
        for table, (header, row) in source.items():
            self.write_csv(table, f"{header}\n{row}\n")
            copy_commands.append(f"\\copy {table} ({header}) FROM 'data/{table}.csv'")
        (self.source / "schema.sql").write_text("-- Synthetic fixture\n")
        (self.source / "load.sql").write_text("\n".join(copy_commands) + "\n")

    def write_csv(self, table: str, text: str) -> None:
        (self.source / "data" / f"{table}.csv").write_text(text)

    def read_scaled(self, table: str) -> list[list[str | None]]:
        path = self.output / "data" / f"{table}.csv"
        with path.open(newline="", encoding="utf-8") as stream:
            _, rows = read_csv(stream, path)
            return list(rows)

    def test_rejects_swapped_columns_before_publishing(self) -> None:
        self.write_csv("encounters", "patient_id,encounter_id\n9,10\n")
        with self.assertRaisesRegex(ValueError, "header must match loader order"):
            scale_bundle(self.source, self.output, 2)
        self.assertFalse(self.output.exists())

    def test_rejects_duplicate_headers_on_fixed_tables(self) -> None:
        self.write_csv("providers", "provider_id,provider_id\n1,1\n")
        with self.assertRaisesRegex(ValueError, "duplicate column names"):
            validate_source_headers(self.source)

    def test_preserves_links_nulls_and_private_permissions(self) -> None:
        scale_bundle(self.source, self.output, 2)
        self.assertEqual(self.read_scaled("patients"), [["1", "", None], ["10", "", None]])
        self.assertEqual(self.read_scaled("encounters"), [["10", "9"], ["11", "18"]])
        self.assertEqual(self.read_scaled("billing"), [["13", "10"], ["14", "11"]])
        self.assertEqual(stat.S_IMODE(self.output.stat().st_mode), 0o700)
        self.assertEqual(stat.S_IMODE((self.output / "data/patients.csv").stat().st_mode), 0o600)
