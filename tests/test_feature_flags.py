from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
SRC_PATH = PROJECT_ROOT / "src"
if str(SRC_PATH) not in sys.path:
    sys.path.insert(0, str(SRC_PATH))

from sqlite_feature_flags import FeatureFlagClient, FlagDefinition


class FeatureFlagClientTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp_dir.name) / "flags.db"
        self.client = FeatureFlagClient(self.db_path)

    def tearDown(self) -> None:
        self.temp_dir.cleanup()

    def test_create_and_get_flag(self) -> None:
        self.client.create(FlagDefinition(key="search_v2", environment="dev", description="new search"))
        flag = self.client.get_flag("search_v2", "dev")
        self.assertIsNotNone(flag)
        self.assertEqual(flag["description"], "new search")

    def test_update_flag_changes_rollout(self) -> None:
        self.client.create(FlagDefinition(key="feed", environment="dev"))
        updated = self.client.update("feed", environment="dev", rollout_percentage=30, default_variant="off")
        self.assertEqual(updated["rollout_percentage"], 30.0)
        self.assertEqual(updated["default_variant"], "off")

    def test_stable_hash_rollout_is_deterministic(self) -> None:
        first = self.client._stable_bucket("prod:checkout:user-1:seed")
        second = self.client._stable_bucket("prod:checkout:user-1:seed")
        self.assertEqual(first, second)

    def test_rollout_respects_bucket_threshold(self) -> None:
        self.client.create(
            FlagDefinition(
                key="checkout",
                environment="prod",
                rollout_percentage=100,
                default_variant="off",
            )
        )
        result = self.client.evaluate("checkout", environment="prod", user_id="u-1")
        self.assertTrue(result.active)
        self.assertEqual(result.reason, "percentage_rollout")

    def test_rollout_miss_uses_default_variant(self) -> None:
        self.client.create(
            FlagDefinition(
                key="recommendations",
                environment="prod",
                rollout_percentage=0.5,
                default_variant="off",
            )
        )
        result = self.client.explain("recommendations", environment="prod", user_id="u-999")
        self.assertIn(result.reason, {"rollout_miss", "percentage_rollout"})
        if result.reason == "rollout_miss":
            self.assertFalse(result.active)
            self.assertEqual(result.variant, "off")

    def test_user_targeting_wins(self) -> None:
        self.client.create(
            FlagDefinition(
                key="beta_nav",
                environment="prod",
                targets=[{"type": "user", "values": ["alice"], "variant": "on", "priority": 10, "note": "staff"}],
            )
        )
        result = self.client.evaluate("beta_nav", environment="prod", user_id="alice")
        self.assertTrue(result.active)
        self.assertEqual(result.matched_target, "staff")

    def test_organization_targeting_wins(self) -> None:
        self.client.create(
            FlagDefinition(
                key="bulk_export",
                environment="prod",
                targets=[{"type": "organization", "values": ["acme"], "variant": "on", "priority": 10, "note": "pilot"}],
            )
        )
        result = self.client.evaluate("bulk_export", environment="prod", organization_id="acme")
        self.assertTrue(result.active)
        self.assertEqual(result.variant, "on")

    def test_attribute_targeting(self) -> None:
        self.client.create(
            FlagDefinition(
                key="theme_refresh",
                environment="prod",
                targets=[
                    {
                        "type": "attribute",
                        "field": "region",
                        "values": ["eu-west"],
                        "variant": "on",
                        "priority": 5,
                        "note": "regional pilot",
                    }
                ],
            )
        )
        result = self.client.evaluate("theme_refresh", environment="prod", attributes={"region": "eu-west"})
        self.assertTrue(result.active)

    def test_time_window_before_start_disables_flag(self) -> None:
        self.client.create(
            FlagDefinition(
                key="promo",
                environment="prod",
                start_at="2026-07-01T00:00:00Z",
                default_variant="on",
            )
        )
        result = self.client.explain(
            "promo",
            environment="prod",
            now=datetime(2026, 6, 1, tzinfo=timezone.utc),
        )
        self.assertEqual(result.reason, "before_start")
        self.assertFalse(result.active)

    def test_time_window_after_end_disables_flag(self) -> None:
        self.client.create(
            FlagDefinition(
                key="flash_sale",
                environment="prod",
                end_at="2026-06-01T00:00:00Z",
                default_variant="on",
            )
        )
        result = self.client.explain(
            "flash_sale",
            environment="prod",
            now=datetime(2026, 6, 2, tzinfo=timezone.utc),
        )
        self.assertEqual(result.reason, "after_end")
        self.assertFalse(result.active)

    def test_disabled_flag_returns_off(self) -> None:
        self.client.create(FlagDefinition(key="legacy_ui", environment="prod", enabled=False))
        result = self.client.evaluate("legacy_ui", environment="prod")
        self.assertFalse(result.active)
        self.assertEqual(result.reason, "flag_disabled")

    def test_audit_log_records_create_and_update(self) -> None:
        self.client.create(FlagDefinition(key="audit_me", environment="prod"), actor="alice")
        self.client.update("audit_me", environment="prod", actor="bob", description="updated")
        logs = self.client.audit_log(key="audit_me", environment="prod")
        self.assertEqual([entry["action"] for entry in logs], ["create", "update"])
        self.assertEqual(logs[0]["payload"]["actor"], "alice")

    def test_export_then_import_round_trip(self) -> None:
        self.client.create(
            FlagDefinition(
                key="json_round_trip",
                environment="prod",
                metadata={"owner": "growth"},
                targets=[{"type": "user", "values": ["alice"], "variant": "on", "priority": 1}],
            )
        )
        exported = self.client.export()
        new_db = Path(self.temp_dir.name) / "second.db"
        other = FeatureFlagClient(new_db)
        imported = other.import_(exported, actor="importer")
        self.assertEqual(imported["count"], 1)
        flag = other.get_flag("json_round_trip", "prod")
        self.assertEqual(flag["metadata"]["owner"], "growth")

    def test_check_flags_reports_success(self) -> None:
        self.client.create(FlagDefinition(key="ok_flag", environment="prod"))
        check = self.client.check_flags("prod")
        self.assertTrue(check["ok"])
        self.assertEqual(check["flag_count"], 1)

    def test_invalid_rollout_is_rejected(self) -> None:
        with self.assertRaises(ValueError):
            self.client.create(FlagDefinition(key="bad_flag", rollout_percentage=120))


class CliTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp_dir.name) / "cli.db"
        self.env = os.environ.copy()
        self.env["PYTHONPATH"] = str(SRC_PATH) + os.pathsep + self.env.get("PYTHONPATH", "")

    def tearDown(self) -> None:
        self.temp_dir.cleanup()

    def _run_cli(self, *args: str) -> dict:
        command = [sys.executable, "-m", "sqlite_feature_flags.cli", "--db", str(self.db_path), *args]
        completed = subprocess.run(
            command,
            cwd=PROJECT_ROOT,
            env=self.env,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(completed.returncode, 0, msg=completed.stderr or completed.stdout)
        return json.loads(completed.stdout)

    def test_cli_create_and_evaluate(self) -> None:
        self._run_cli("create", "--key", "cli_flag", "--environment", "prod", "--rollout", "100")
        result = self._run_cli("evaluate", "--key", "cli_flag", "--environment", "prod", "--user-id", "alice")
        self.assertTrue(result["active"])

    def test_cli_explain_returns_details(self) -> None:
        self._run_cli("create", "--key", "explain_flag", "--environment", "prod", "--rollout", "100")
        result = self._run_cli("explain", "--key", "explain_flag", "--environment", "prod", "--user-id", "alice")
        self.assertIn("details", result)
        self.assertEqual(result["reason"], "percentage_rollout")

    def test_cli_import_export_and_check(self) -> None:
        payload = {
            "flags": [
                {
                    "key": "imported_flag",
                    "environment": "prod",
                    "enabled": True,
                    "default_variant": "off",
                    "rollout_percentage": 0,
                    "targets": [],
                    "metadata": {},
                }
            ]
        }
        import_file = Path(self.temp_dir.name) / "flags.json"
        import_file.write_text(json.dumps(payload), encoding="utf-8")
        imported = self._run_cli("import", "--file", str(import_file))
        self.assertEqual(imported["count"], 1)
        exported = self._run_cli("export", "--environment", "prod")
        self.assertEqual(exported["flags"][0]["key"], "imported_flag")
        checked = self._run_cli("check", "--environment", "prod")
        self.assertTrue(checked["ok"])


if __name__ == "__main__":
    unittest.main()
