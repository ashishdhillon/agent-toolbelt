import os
from contextlib import redirect_stderr
from io import StringIO
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from skilllib import render_cursor_rule
from validate_skills import main, validate


class ValidatorTests(unittest.TestCase):
    def test_valid_skill_and_stale_generated_rule(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp) / "demo"
            folder.mkdir()
            description = "A fixture for validator tests"
            body = "# Demo\n"
            (folder / "SKILL.md").write_text(
                f"---\nname: demo\ndescription: {description}\n---\n\n{body}",
                encoding="utf-8",
            )
            rule = folder / "rule.mdc"
            rule.write_text(render_cursor_rule({"description": description}, body), encoding="utf-8")
            self.assertEqual(validate([folder]), [])
            rule.write_text("stale\n", encoding="utf-8")
            self.assertIn("rule.mdc is out of date", validate([folder])[0])
            self.assertEqual(validate([folder], check_rules=False), [])

    def test_unreadable_rule_does_not_hide_later_errors(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp) / "demo"
            folder.mkdir()
            (folder / "SKILL.md").write_text(
                "---\nname: demo\ndescription: A fixture for validator tests\n---\n\n# Demo\n",
                encoding="utf-8",
            )
            rule = folder / "rule.mdc"
            rule.touch()
            other = Path(temp) / "other"
            other.mkdir()
            read_text = Path.read_text

            def read(path, *args, **kwargs):
                if path == rule:
                    raise PermissionError("access denied")
                return read_text(path, *args, **kwargs)

            with patch.object(Path, "read_text", read):
                self.assertEqual(validate([folder, other]), [
                    "skills/demo: rule.mdc: access denied",
                    "skills/other: missing SKILL.md",
                ])

    def test_refresh_preserves_colon_and_unicode_in_description(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp) / "skills" / "demo"
            folder.mkdir(parents=True)
            description = "Review CLI output: keep café labels readable"
            (folder / "SKILL.md").write_text(
                f"---\nname: demo\ndescription: {description}\n---\n\n# Demo\n",
                encoding="utf-8",
            )
            with patch("validate_skills.skill_dirs", return_value=[folder]):
                self.assertEqual(main(["--refresh"]), 0)
                self.assertIn(description, (folder / "rule.mdc").read_text(encoding="utf-8"))
                self.assertEqual(main([]), 0)

    def test_refresh_preserves_matching_rule_and_repairs_changed_rules(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp) / "demo"
            folder.mkdir()
            description = "A fixture for validator tests"
            body = "# Demo\n"
            (folder / "SKILL.md").write_text(
                f"---\nname: demo\ndescription: {description}\n---\n\n{body}",
                encoding="utf-8",
            )
            rule = folder / "rule.mdc"
            expected = render_cursor_rule({"description": description}, body)
            with patch("validate_skills.skill_dirs", return_value=[folder]):
                for initial in (None, b"old rule", "café".encode("latin-1")):
                    with self.subTest(initial=initial):
                        if initial is not None:
                            rule.write_bytes(initial)
                        self.assertEqual(main(["--refresh"]), 0)
                        self.assertEqual(rule.read_text(encoding="utf-8"), expected)

                os.utime(rule, (1_000_000_000, 1_000_000_000))
                before = rule.stat().st_mtime_ns
                self.assertEqual(main(["--refresh"]), 0)
                self.assertEqual(rule.stat().st_mtime_ns, before)

    def test_invalid_utf8_rule_does_not_stop_validation(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp) / "demo"
            folder.mkdir()
            (folder / "SKILL.md").write_text(
                "---\nname: demo\ndescription: A fixture for validator tests\n---\n\n# Demo\n",
                encoding="utf-8",
            )
            (folder / "rule.mdc").write_bytes(b"\xff")
            other = Path(temp) / "other"
            other.mkdir()

            stderr = StringIO()
            with patch("validate_skills.skill_dirs", return_value=[folder, other]):
                with redirect_stderr(stderr):
                    self.assertEqual(main([]), 1)
            message = stderr.getvalue()
            self.assertIn("skills/demo: rule.mdc", message)
            self.assertIn("UTF-8", message)
            self.assertIn("skills/other: missing SKILL.md", message)
            self.assertNotIn("Traceback", message)

    def test_unreadable_skill_does_not_stop_validation(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp) / "demo"
            folder.mkdir()
            source = folder / "SKILL.md"
            source.touch()
            other = Path(temp) / "other"
            other.mkdir()

            with patch.object(Path, "read_text", side_effect=OSError("read failed")):
                errors = validate([folder, other])
            self.assertIn("skills/demo: SKILL.md: read failed", errors)
            self.assertIn("skills/other: missing SKILL.md", errors)

    def test_invalid_utf8_skill_reports_both_source_errors_without_traceback(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp) / "demo"
            folder.mkdir()
            (folder / "SKILL.md").write_bytes(b"\xff")
            other = Path(temp) / "other"
            other.mkdir()

            stderr = StringIO()
            with patch("validate_skills.skill_dirs", return_value=[folder, other]), redirect_stderr(stderr):
                self.assertEqual(main([]), 1)
            errors = stderr.getvalue()
            self.assertIn("skills/demo: SKILL.md:", errors)
            self.assertIn("utf-8", errors.lower())
            self.assertIn("skills/other: missing SKILL.md", errors)
            self.assertNotIn("Traceback", errors)

    def test_skill_becomes_unreadable_during_refresh(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp) / "demo"
            folder.mkdir()
            source = folder / "SKILL.md"
            source.write_text(
                "---\nname: demo\ndescription: A fixture for validator tests\n---\n\n# Demo\n",
                encoding="utf-8",
            )
            stderr = StringIO()
            reads = [source.read_text(encoding="utf-8"), OSError("read failed")]
            with patch("validate_skills.skill_dirs", return_value=[folder]), redirect_stderr(stderr):
                with patch.object(Path, "read_text", side_effect=reads):
                    self.assertEqual(main(["--refresh"]), 1)
            self.assertIn("skills/demo: SKILL.md: read failed", stderr.getvalue())
            self.assertFalse((folder / "rule.mdc").exists())

    def test_missing_skill_and_empty_repository(self):
        with tempfile.TemporaryDirectory() as temp:
            self.assertIn("missing SKILL.md", validate([Path(temp)])[0])
        self.assertEqual(validate([]), ["no skills found in skills/"])


@unittest.skipUnless(os.name == "posix", "installer requires Bash")
class InstallerTests(unittest.TestCase):
    def test_reinstall_preserves_existing_files(self):
        with tempfile.TemporaryDirectory() as temp:
            skill = Path(temp) / ".claude" / "skills" / "code-review"
            skill.mkdir(parents=True)
            note = skill / "note.txt"
            note.write_text("keep me\n")
            subprocess.run(
                ["bash", str(ROOT / "scripts" / "install.sh"), "claude", "--project", "code-review"],
                cwd=temp, check=True, capture_output=True,
            )
            self.assertEqual(note.read_text(), "keep me\n")
            self.assertEqual((skill / "SKILL.md").read_bytes(),
                             (ROOT / "skills" / "code-review" / "SKILL.md").read_bytes())

    def test_project_install_does_not_require_home(self):
        with tempfile.TemporaryDirectory() as temp:
            env = os.environ.copy()
            env.pop("HOME", None)
            result = subprocess.run(
                ["bash", str(ROOT / "scripts" / "install.sh"), "claude", "--project", "code-review"],
                cwd=temp, env=env, capture_output=True, text=True,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            installed = Path(temp) / ".claude" / "skills" / "code-review" / "SKILL.md"
            self.assertEqual(installed.read_bytes(),
                             (ROOT / "skills" / "code-review" / "SKILL.md").read_bytes())

    def test_global_install_still_uses_home(self):
        with tempfile.TemporaryDirectory() as temp:
            project = Path(temp) / "project"
            project.mkdir()
            home = Path(temp) / "home"
            home.mkdir()
            env = dict(os.environ, HOME=str(home))
            result = subprocess.run(
                ["bash", str(ROOT / "scripts" / "install.sh"), "claude", "code-review"],
                cwd=project, env=env, capture_output=True, text=True,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            installed = home / ".claude" / "skills" / "code-review" / "SKILL.md"
            self.assertEqual(installed.read_bytes(),
                             (ROOT / "skills" / "code-review" / "SKILL.md").read_bytes())
            self.assertFalse((project / ".claude").exists())

    def test_invalid_skill_leaves_project_unmodified(self):
        with tempfile.TemporaryDirectory() as temp:
            result = subprocess.run(
                ["bash", str(ROOT / "scripts" / "install.sh"), "cursor", "code-review", "Unknown"],
                cwd=temp, capture_output=True, text=True,
            )
            self.assertEqual(result.returncode, 1)
            self.assertIn("unknown skill", result.stderr)
            self.assertFalse((Path(temp) / ".cursor").exists())

    def test_project_install_does_not_follow_destination_symlink(self):
        with tempfile.TemporaryDirectory() as temp:
            project = Path(temp) / "project"
            project.mkdir()
            elsewhere = Path(temp) / "elsewhere"
            elsewhere.mkdir()
            (project / ".cursor").symlink_to(elsewhere, target_is_directory=True)
            result = subprocess.run(
                ["bash", str(ROOT / "scripts" / "install.sh"), "cursor", "code-review"],
                cwd=project, capture_output=True, text=True,
            )
            self.assertEqual(result.returncode, 1)
            self.assertEqual(list(elsewhere.iterdir()), [])

    def test_cursor_installs_only_selected_rules(self):
        with tempfile.TemporaryDirectory() as temp:
            names = ("code-review", "commit-message")
            result = subprocess.run(
                ["bash", str(ROOT / "scripts" / "install.sh"), "cursor", *names],
                cwd=temp, capture_output=True, text=True,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            rules = Path(temp) / ".cursor" / "rules"
            self.assertEqual({path.name for path in rules.iterdir()},
                             {f"{name}.mdc" for name in names})
            for name in names:
                self.assertEqual((rules / f"{name}.mdc").read_bytes(),
                                 (ROOT / "skills" / name / "rule.mdc").read_bytes(), name)

    def test_cursor_install_from_project_path_with_spaces(self):
        with tempfile.TemporaryDirectory() as temp:
            project = Path(temp) / "my project"
            project.mkdir()
            result = subprocess.run(
                ["bash", str(ROOT / "scripts" / "install.sh"), "cursor", "code-review"],
                cwd=project, capture_output=True, text=True,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            installed = project / ".cursor" / "rules" / "code-review.mdc"
            self.assertEqual(installed.read_bytes(),
                             (ROOT / "skills" / "code-review" / "rule.mdc").read_bytes())
            self.assertEqual([path.name for path in (project / ".cursor" / "rules").iterdir()],
                             ["code-review.mdc"])

    def test_explicit_rule_list_installs_only_selected_rules(self):
        with tempfile.TemporaryDirectory() as temp:
            project = Path(temp) / "project"
            project.mkdir()
            result = subprocess.run(
                ["bash", str(ROOT / "scripts" / "install.sh"), "cursor", "code-review", "commit-message"],
                cwd=project, capture_output=True, text=True,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            rules_dir = project / ".cursor" / "rules"
            self.assertEqual(
                sorted(path.name for path in rules_dir.iterdir()),
                ["code-review.mdc", "commit-message.mdc"],
            )
            for name in ("code-review", "commit-message"):
                self.assertEqual(
                    (rules_dir / f"{name}.mdc").read_bytes(),
                    (ROOT / "skills" / name / "rule.mdc").read_bytes(),
                )
