"""Delivery-package regression tests.

These guard what a buyer actually receives.  A paid archive must not advertise
a capability it does not contain: every ``.py`` shipped must be standard
library only, and any package whose catalog copy names ``compose.py`` has to
include a working composer.
"""

import ast
import hashlib
import pathlib
import subprocess
import sys
import tempfile
import unittest
import wave
import zipfile

REPO_ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))

import pack_distribution  # noqa: E402


class TestDeliveryPackages(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory(prefix="termfx-dist-test-")
        cls.dist = pathlib.Path(cls._tmp.name)
        original = pack_distribution.DIST_DIR
        pack_distribution.DIST_DIR = cls.dist
        try:
            pack_distribution.build_dist()
        finally:
            pack_distribution.DIST_DIR = original
        cls.manifest = pack_distribution.json.loads(
            pack_distribution.MANIFEST_FILE.read_text(encoding="utf-8")
        )

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    def _archives(self):
        return sorted(self.dist.glob("*.zip"))

    def _python_sources(self, archive):
        with zipfile.ZipFile(archive) as zf:
            for name in zf.namelist():
                if name.endswith(".py"):
                    yield name, zf.read(name).decode("utf-8")

    def test_checksums_match_built_archives(self):
        sums = {}
        for line in (self.dist / "SHA256SUMS.txt").read_text().splitlines():
            if line.strip():
                digest, name = line.split()
                sums[name.strip()] = digest

        built = {p.name for p in self._archives()}
        self.assertEqual(built, set(sums), "SHA256SUMS.txt must list every archive")
        for name, expected in sums.items():
            actual = hashlib.sha256((self.dist / name).read_bytes()).hexdigest()
            self.assertEqual(expected, actual, f"checksum mismatch for {name}")

    def test_shipped_scripts_are_stdlib_only(self):
        stdlib = set(sys.stdlib_module_names)
        for archive in self._archives():
            for name, source in self._python_sources(archive):
                for node in ast.walk(ast.parse(source, filename=name)):
                    if isinstance(node, ast.Import):
                        modules = [a.name.split(".")[0] for a in node.names]
                    elif isinstance(node, ast.ImportFrom):
                        if node.level:  # relative import: not standalone-safe
                            self.fail(f"{archive.name}:{name} has a relative import")
                        modules = [(node.module or "").split(".")[0]]
                    else:
                        continue
                    for module in filter(None, modules):
                        self.assertIn(
                            module,
                            stdlib,
                            f"{archive.name}:{name} imports non-stdlib '{module}'",
                        )

    def test_promised_composer_is_actually_shipped(self):
        """Catalog copy naming compose.py must be backed by a compose.py."""
        produced = [
            line.split()[1].strip()
            for line in (self.dist / "SHA256SUMS.txt").read_text().splitlines()
            if line.strip()
        ]
        for item in self.manifest["items"]:
            if "compose.py" not in item.get("blurb", ""):
                continue
            archive = f"termfx-{item['id']}.zip"
            self.assertIn(archive, produced)
            with zipfile.ZipFile(self.dist / archive) as zf:
                self.assertIn("compose.py", zf.namelist(), f"{archive} over-promises")
                readme = zf.read("README.txt").decode("utf-8")
            self.assertIn("python3 compose.py", readme)
            self.assertIn("compose.py", readme)

    def test_bundle_ships_composer_and_all_pieces(self):
        with zipfile.ZipFile(self.dist / "termfx-sacred-collection-bundle.zip") as zf:
            names = set(zf.namelist())
            readme = zf.read("README.txt").decode("utf-8")
        self.assertIn("compose.py", names)
        self.assertIn("ars-subtilior.wav", names)
        for piece in ("ars", "sophia", "maria", "david", "light", "sinai", "deseret", "stars"):
            self.assertIn(f"{piece}.py", names)
        self.assertIn("python3 compose.py", readme)

    def test_extracted_composer_writes_a_playable_wav(self):
        work = self.dist / "_extract"
        work.mkdir(exist_ok=True)
        with zipfile.ZipFile(self.dist / "termfx-ars.zip") as zf:
            zf.extractall(work)
        out = work / "motet.wav"
        result = subprocess.run(
            [sys.executable, str(work / "compose.py"), "--measures", "1",
             "--seed", "3", "--out", str(out)],
            capture_output=True,
            text=True,
            cwd=str(work),
            timeout=120,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(out.exists())
        with wave.open(str(out), "rb") as wav:
            self.assertEqual(wav.getnchannels(), 1)
            self.assertGreater(wav.getnframes(), wav.getframerate())  # > 1 second


if __name__ == "__main__":
    unittest.main()
