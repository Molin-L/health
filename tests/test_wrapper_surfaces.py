import json
import os
import subprocess
import unittest
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[1]


class WrapperSurfaceTests(unittest.TestCase):
    def test_plugin_and_skill_metadata_exist(self) -> None:
        plugin_path = REPO_ROOT / ".codex-plugin" / "plugin.json"
        skill_path = REPO_ROOT / "skills" / "health" / "SKILL.md"

        self.assertTrue(plugin_path.exists())
        self.assertTrue(skill_path.exists())

        plugin = json.loads(plugin_path.read_text(encoding="utf-8"))
        skill_text = skill_path.read_text(encoding="utf-8")

        self.assertEqual(plugin["name"], "health")
        self.assertEqual(plugin["skills"], "./skills/")
        self.assertIn("python3 -m health", skill_text)

    def test_wrapper_scripts_expose_help(self) -> None:
        env = {
            **os.environ,
            "PYTHONPATH": f"{REPO_ROOT}{os.pathsep}{os.environ.get('PYTHONPATH', '')}".rstrip(
                os.pathsep
            ),
        }

        for path in (
            REPO_ROOT / "bin" / "health",
            REPO_ROOT / "skills" / "health" / "scripts" / "run-health.sh",
        ):
            result = subprocess.run(
                [str(path), "--help"],
                cwd=REPO_ROOT,
                capture_output=True,
                text=True,
                env=env,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("usage:", result.stdout.lower())
            self.assertIn("python3 -m health", result.stdout)


if __name__ == "__main__":
    unittest.main()
