"""Regression test: a release build must refuse incomplete product inputs.

Without this guard, build_dist() printed a warning, skipped the missing product,
and still wrote SHA256SUMS.txt plus "Done!" — so a buyer could receive a
catalog that advertised a package which was never built.
"""

import json
import pathlib
import shutil
import tempfile
import unittest

REPO_ROOT = pathlib.Path(__file__).resolve().parents[1]
import pack_distribution  # noqa: E402


class TestDistributionCompleteness(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="termfx-dist-complete-")
        self.tmp = pathlib.Path(self._tmp.name)
        self.dist = self.tmp / "dist"
        self.products = self.tmp / "products"
        self.packed = self.products / "packed"
        self.packed.mkdir(parents=True)
        self._orig = {
            "DIST_DIR": pack_distribution.DIST_DIR,
            "PRODUCTS_DIR": pack_distribution.PRODUCTS_DIR,
            "PACKED_DIR": pack_distribution.PACKED_DIR,
            "MANIFEST_FILE": pack_distribution.MANIFEST_FILE,
        }
        pack_distribution.DIST_DIR = self.dist
        pack_distribution.PRODUCTS_DIR = self.products
        pack_distribution.PACKED_DIR = self.packed
        pack_distribution.MANIFEST_FILE = self.products / "manifest.json"

    def tearDown(self):
        for attr, value in self._orig.items():
            setattr(pack_distribution, attr, value)
        self._tmp.cleanup()

    def _write_inputs(self, missing="sophia"):
        # Two real products; `missing` has no source file on disk.
        for name in ("ars", "sophia"):
            (self.packed / f"{name}.py").write_text("print('ok')\n", encoding="utf-8")
        (self.packed / "ars-subtilior.wav").write_bytes(b"RIFF")
        (self.products / "manifest.json").write_text(
            json.dumps(
                {
                    "items": [
                        {"id": "ars", "title": "Ars", "file": "packed/ars.py"},
                        {"id": "sophia", "title": "Sophia", "file": f"packed/{missing}.py"},
                    ]
                }
            ),
            encoding="utf-8",
        )

    def test_build_refuses_when_a_manifest_product_has_no_source(self):
        self._write_inputs(missing="sophia")
        (self.packed / "sophia.py").unlink()

        with self.assertRaises(pack_distribution.DistributionBuildError):
            pack_distribution.build_dist()

        # No release artifact may exist after a refused build.
        leftovers = [p.name for p in self.dist.rglob("*")] if self.dist.exists() else []
        self.assertEqual(
            leftovers,
            [],
            "a refused build must not leave archives or checksums behind",
        )

    def test_build_succeeds_when_every_manifest_product_has_a_source(self):
        self._write_inputs()
        pack_distribution.build_dist()
        self.assertTrue((self.dist / "SHA256SUMS.txt").is_file())
        self.assertEqual(
            len(list(self.dist.glob("*.zip"))), 3  # 2 products + bundle
        )


if __name__ == "__main__":
    unittest.main()