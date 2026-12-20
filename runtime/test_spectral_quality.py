import csv, tempfile, unittest
from pathlib import Path
import spectral_quality as sq

class SpectralQualityTests(unittest.TestCase):
    def test_hyperion_calibration_and_spectral_families(self):
        self.assertEqual(sq.classify_hyperion_band(1)["quality_status"], "UNCALIBRATED")
        self.assertEqual(sq.hyperion_band_type(8), "VNIR")
        self.assertEqual(sq.hyperion_band_type(77), "SWIR")
        self.assertEqual(sq.classify_hyperion_band(8)["quality_status"], "UNVERIFIED")

    def test_absorption_is_flagged_not_deleted(self):
        result = sq.classify_hyperion_band(120, 1400.0, {"valid_pixels": 100, "std": 1})
        self.assertEqual(result["quality_status"], "ABSORPTION")
        self.assertEqual(result["calibration_status"], "CALIBRATED")

    def test_bad_and_valid_raster_metrics(self):
        bad = sq.classify_hyperion_band(8, None, {
            "valid_pixels": 100, "sample_count": 100, "std": 0, "all_zero": True,
            "nodata_pct": 0, "saturation_pct": 0,
        })
        self.assertEqual(bad["quality_status"], "BAD")
        good = sq.classify_hyperion_band(8, None, {
            "valid_pixels": 100, "sample_count": 100, "std": 2, "all_zero": False,
            "nodata_pct": 0, "saturation_pct": 0, "stripe_score": 0,
        })
        self.assertEqual(good["quality_status"], "VALID")

    def test_198_calibrated_channel_mapping(self):
        mapping = list(range(8, 58)) + list(range(77, 225))
        self.assertEqual(len(mapping), 198)
        self.assertEqual(mapping[0], 8)
        self.assertEqual(mapping[49], 57)
        self.assertEqual(mapping[50], 77)
        self.assertEqual(mapping[-1], 224)

    def test_filename_and_csv_report(self):
        name = sq.hyperion_filename("scene.tif", 8, "VNIR", "VALID", True, True, True)
        self.assertEqual(name, "B008_VNIR_VALID_scene.tif")
        self.assertEqual(
            sq.hyperion_filename("B008_VNIR_VALID_scene.tif", 8, "VNIR", "VALID", True, True, True),
            "B008_VNIR_VALID_scene.tif",
        )
        with tempfile.TemporaryDirectory() as folder:
            path = sq.write_quality_report([{
                "scene_id": "EO1H1", "band_number": 8, "spectral_type": "VNIR",
                "quality_status": "VALID", "filename": name,
            }], Path(folder) / "report.csv")
            with open(path, encoding="utf-8-sig", newline="") as stream:
                rows = list(csv.DictReader(stream))
            self.assertEqual(rows[0]["quality_status"], "VALID")
            self.assertEqual(rows[0]["band_number"], "8")

if __name__ == "__main__":
    unittest.main(verbosity=2)
