"""Regression tests for the audited ChatGPT release target."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile

import yaml

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
SOURCE = Path(os.environ.get("CHATGPT_TEST_SOURCE", ROOT))
COMMIT = "0123456789abcdef0123456789abcdef01234567"
BUILDER = HERE / "build-chatgpt-plugin.py"
TARGET = ROOT / "targets" / "chatgpt"


class PackageTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.source = self.root / "source"
        self.source.mkdir()
        shutil.copytree(SOURCE / "skills", self.source / "skills")
        for name in ("package.json", "LICENSE", "THIRD_PARTY_NOTICES.md"):
            shutil.copy2(SOURCE / name, self.source / name)
        self.target = self.root / "target"
        shutil.copytree(TARGET, self.target)

    def build(self, name="out"):
        return subprocess.run([
            sys.executable, str(BUILDER), "--source", str(self.source),
            "--target", str(self.target), "--source-commit", COMMIT,
            "--output", str(self.root / name),
        ], check=False, capture_output=True, text=True)

    def archive(self, name):
        return next((self.root / name).glob("*.zip"))

    def test_reproducible_complete_archive(self):
        for name in ("first", "second"):
            result = self.build(name)
            self.assertEqual(result.returncode, 0, result.stderr)
        first, second = self.archive("first"), self.archive("second")
        self.assertEqual(first.read_bytes(), second.read_bytes())
        self.assertEqual(hashlib.sha256(first.read_bytes()).hexdigest(),
                         Path(str(first) + ".sha256").read_text().split()[0])
        rules = json.loads((self.target / "compatibility.json").read_text())["skills"]
        expected = {Path(k).name for k, v in rules.items() if v["status"] != "Excluded"}
        with zipfile.ZipFile(first) as z:
            actual = {Path(n).parent.name for n in z.namelist() if n.endswith("/SKILL.md")}
            self.assertEqual(actual, expected)
            self.assertIsNone(z.testzip())
            manifest = json.loads(z.read("plugin.json"))
            self.assertEqual(manifest["name"], "jeff-engineering-skills")
            self.assertEqual(manifest["version"], json.loads((self.source / "package.json").read_text())["version"])
            self.assertFalse(any(n.startswith("skills/engineering/") for n in z.namelist()))
            self.assertIn("LICENSE", z.namelist())
            self.assertIn("THIRD_PARTY_NOTICES.md", z.namelist())
            self.assertIn(COMMIT, z.read("AUDIT.md").decode())
            meta = yaml.safe_load(z.read("skills/to-spec/agents/openai.yaml"))
            self.assertIs(meta["policy"]["allow_implicit_invocation"], False)
            self.assertIn("read-only", z.read("skills/graphify/SKILL.md").decode())
            self.assertNotIn("skills/graphify/references/full-build.md", z.namelist())

    def test_rejects_changed_audited_source(self):
        p = self.source / "skills/engineering/to-spec/SKILL.md"
        p.write_bytes(p.read_bytes() + b"\nChanged.\n")
        result = self.build()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Compatibility review required", result.stderr)
        self.assertFalse((self.root / "out").exists())

    def test_rejects_added_support_file(self):
        p = self.source / "skills/engineering/to-spec/extra.md"
        p.write_text("new reference")
        result = self.build()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("added=['extra.md']", result.stderr)

    def test_rejects_unclassified_skill(self):
        p = self.source / "skills/engineering/unreviewed"
        p.mkdir()
        (p / "SKILL.md").write_text("---\nname: unreviewed\ndescription: New skill\n---\n")
        result = self.build()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("unclassified", result.stderr)

    def test_rejects_policy_regression(self):
        p = self.target / "compatibility.json"
        policy = json.loads(p.read_text())
        rule = policy["skills"]["skills/engineering/to-spec"]
        # The source sidecar retains explicit-only policy. Mutate the output
        # overlay to remove it; the output validator must catch the regression.
        rule["edits"].pop("agents/openai.yaml", None)
        rule["deleteFiles"].append("agents/openai.yaml")
        p.write_text(json.dumps(policy))
        result = self.build()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Invocation policy changed", result.stderr)

    def test_rejects_duplicate_names(self):
        p = self.source / "skills/misc/to-spec"
        shutil.copytree(self.source / "skills/engineering/to-spec", p)
        policy = self.target / "compatibility.json"
        data = json.loads(policy.read_text())
        data["skills"]["skills/misc/to-spec"] = {
            "status": "Excluded", "reason": "duplicate fixture",
        }
        policy.write_text(json.dumps(data))
        result = self.build()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Duplicate skill name", result.stderr)


if __name__ == "__main__":
    unittest.main()
