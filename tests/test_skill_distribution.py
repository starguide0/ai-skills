from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
BUILDER = ROOT / "tools" / "build_skill_distribution.py"


def git(repo, *args):
    return subprocess.check_output(["git", *args], cwd=repo, text=True).strip()


class SkillDistributionTest(unittest.TestCase):
    def test_install_and_update_from_distribution_branch(self):
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp)
            source = workspace / "source"
            source.mkdir()
            git(source, "init", "-q")
            git(source, "config", "user.name", "Packaging Test")
            git(source, "config", "user.email", "packaging@example.invalid")

            files = {
                ".claude-plugin/marketplace.json": "{}",
                ".claude-plugin/plugin.json": "{}",
                ".cursor-plugin/plugin.json": "{}",
                "skills/spec-guided-development/SKILL.md": "SDD",
                "skills/spec-guided-development/scripts/sdd.py": "pass\n",
                "skills/spec-guided-development/tests/test_sdd.py": "pass\n",
                "skills/e2e_test/SKILL.md": "Test skill",
                "skills/e2e_test/tools/validator.py": "pass\n",
                "skills/e2e_test/tools/tests/test_validator.py": "pass\n",
                "skills/incident/SKILL.md": "Incident skill",
                "skills/incident/settings/providers.json.example": "{}",
                "skills/incident/settings/providers.json": "{}",
                "skills/incident/scripts/incidents/record.json": "{}",
                "tools/sdd_benchmark/scenario.json": "{}",
                ".local/sdd/runs/result.json": "{}",
                "docs/SKILL.md": "Development notes",
            }
            for name, contents in files.items():
                path = source / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(contents, encoding="utf-8")
            git(source, "add", ".")
            git(source, "commit", "-qm", "Source with benchmarks")
            remote = workspace / "release.git"
            git(workspace, "init", "-q", "--bare", str(remote))
            git(source, "remote", "add", "origin", remote.as_uri())

            def build(*args):
                result = subprocess.run(
                    [sys.executable, str(BUILDER), "HEAD", *args],
                    cwd=source, capture_output=True, text=True,
                )
                self.assertEqual(result.returncode, 0, result.stderr)
                return result.stdout.strip()

            first = build()
            ref = "refs/heads/skill-distribution"
            git(source, "push", "-q", "origin", f"{first}:{ref}")
            install = workspace / "installed"
            git(workspace, "clone", "-q", "--depth", "1", "--single-branch",
                "--branch", "skill-distribution", remote.as_uri(), str(install))
            expected = {
                ".claude-plugin/marketplace.json",
                ".claude-plugin/plugin.json",
                ".cursor-plugin/plugin.json",
                "skills/spec-guided-development/SKILL.md",
                "skills/spec-guided-development/scripts/sdd.py",
                "skills/e2e_test/SKILL.md",
                "skills/e2e_test/tools/validator.py",
                "skills/incident/SKILL.md",
                "skills/incident/settings/providers.json.example",
            }
            installed = {
                path.relative_to(install).as_posix()
                for path in install.rglob("*")
                if path.is_file() and ".git" not in path.relative_to(install).parts
            }
            self.assertEqual(installed, expected)
            self.assertEqual(git(source, "rev-list", "--count", first), "1")
            self.assertEqual(build("--parent", first), first)

            updated = source / "skills/e2e_test/SKILL.md"
            updated.write_text("Updated test skill", encoding="utf-8")
            git(source, "commit", "-qam", "Update another skill")
            git(source, "fetch", "-q", "--no-tags", "origin", ref)
            second = build("--parent", git(source, "rev-parse", "FETCH_HEAD"))
            self.assertEqual(git(source, "rev-parse", second + "^"), first)
            git(source, "push", "-q", "origin", f"{second}:{ref}")
            git(install, "pull", "-q", "--ff-only")
            self.assertEqual(
                (install / "skills/e2e_test/SKILL.md").read_text(encoding="utf-8"),
                "Updated test skill",
            )
            self.assertTrue((source / "tools/sdd_benchmark/scenario.json").exists())
            self.assertFalse((install / "tools").exists())


if __name__ == "__main__":
    unittest.main()
