import glob
import os
import subprocess
import sys
import tempfile
import unittest
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class TestApplicationScript(unittest.TestCase):
    def test_zips_all_documents_without_api(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = dict(os.environ, JOBWATCH_DATA=tmp)
            env.pop("JOBWATCH_DOCS", None)
            subprocess.run([sys.executable, os.path.join(ROOT, "tools", "test_application.py")], env=env, check=True,
                           capture_output=True)
            [target] = glob.glob(os.path.join(tmp, "test-output", "*.zip"))
            with zipfile.ZipFile(target) as z:
                names = z.namelist()
            self.assertEqual(sum(n.endswith(".pdf") for n in names), 3)
            self.assertEqual(sum(n.endswith(".txt") for n in names), 3)


if __name__ == "__main__":
    unittest.main()
