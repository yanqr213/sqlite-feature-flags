from __future__ import annotations

import hashlib
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .models import EvaluationResult, ExplainResult, FlagDefinition
from .storage import connect, dump_json, load_json


def _parse_time(value: str | None) -> datetime | None:
    if not value:
        return None
    normalized = value.replace("Z", "+00:00")
    parsed = datetime.fromisoformat(normalized)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


class FeatureFlagClient:
    def __init__(self, db_path: str | Path):
        self.db_path = str(db_path)
        with closing(connect(self.db_path)) as connection:
            connection.commit()

    def create_flag(self, definition: FlagDefinition, actor: str = "system") -> dict[str, Any]:
        self._validate_definition(definition)
        payload = self._definition_to_record(definition)
        with closing(connect(self.db_path)) as connection:
            connection.execute(
                """
                INSERT INTO flags (
                    key, environment, enabled, description, flag_type, default_variant,
                    rollout_percentage, salt, start_at, end_at, metadata_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    payload["key"],
                    payload["environment"],
                    payload["enabled"],
                    payload["description"],
                    payload["flag_type"],
                    payload["default_variant"],
                    payload["rollout_percentage"],
                    payload["salt"],
                    payload["start_at"],
                    payload["end_at"],
                    payload["metadata_json"],
                ),
            )
            self._replace_targets(connection, definition)
            self._append_audit(connection, definition.key, definition.environment, "create", {"actor": actor, "flag": self._definition_to_export(definition)})
            connection.commit()
        return self.get_flag(definition.key, definition.environment)

    def update_flag(self, key: str, environment: str = "default", actor: str = "system", **changes: Any) -> dict[str, Any]:
        current = self.get_flag(key, environment)
        if not current:
            raise KeyError(f"Flag '{key}' not found in environment '{environment}'.")
        merged = {
            "key": current["key"],
            "environment": current["environment"],
            "enabled": changes.get("enabled", current["enabled"]),
            "description": changes.get("description", current["description"]),
            "flag_type": changes.get("flag_type", current["flag_type"]),
            "default_variant": changes.get("default_variant", current["default_variant"]),
            "rollout_percentage": changes.get("rollout_percentage", current["rollout_percentage"]),
            "salt": changes.get("salt", current["salt"]),
            "start_at": changes.get("start_at", current["start_at"]),
            "end_at": changes.get("end_at", current["end_at"]),
            "metadata": changes.get("metadata", current["metadata"]),
            "targets": changes.get("targets", current["targets"]),
        }
        definition = FlagDefinition(**merged)
        self._validate_definition(definition)
        with closing(connect(self.db_path)) as connection:
            connection.execute(
                """
                UPDATE flags
                SET enabled = ?, description = ?, flag_type = ?, default_variant = ?,
                    rollout_percentage = ?, salt = ?, start_at = ?, end_at = ?,
                    metadata_json = ?, updated_at = CURRENT_TIMESTAMP
                WHERE key = ? AND environment = ?
                """,
                (
                    1 if definition.enabled else 0,
                    definition.description,
                    definition.flag_type,
                    definition.default_variant,
                    float(definition.rollout_percentage),
                    definition.salt,
                    definition.start_at,
                    definition.end_at,
                    dump_json(definition.metadata),
                    key,
                    environment,
                ),
            )
            self._replace_targets(connection, definition)
            self._append_audit(connection, key, environment, "update", {"actor": actor, "changes": changes})
            connection.commit()
        return self.get_flag(key, environment)

    def get_flag(self, key: str, environment: str = "default") -> dict[str, Any] | None:
        with closing(connect(self.db_path)) as connection:
            row = connection.execute(
                "SELECT * FROM flags WHERE key = ? AND environment = ?",
                (key, environment),
            ).fetchone()
            if row is None:
                return None
            targets = connection.execute(
                """
                SELECT target_type, operator, values_json, variant, priority, note
                     , field_name
                FROM targets
                WHERE flag_key = ? AND environment = ?
                ORDER BY priority ASC, id ASC
                """,
                (key, environment),
            ).fetchall()
        return {
            "key": row["key"],
            "environment": row["environment"],
            "enabled": bool(row["enabled"]),
            "description": row["description"],
            "flag_type": row["flag_type"],
            "default_variant": row["default_variant"],
            "rollout_percentage": float(row["rollout_percentage"]),
            "salt": row["salt"],
            "start_at": row["start_at"],
            "end_at": row["end_at"],
            "metadata": load_json(row["metadata_json"], {}),
            "targets": [
                {
                    "type": item["target_type"],
                    "field": item["field_name"] or None,
                    "operator": item["operator"],
                    "values": load_json(item["values_json"], []),
                    "variant": item["variant"],
                    "priority": item["priority"],
                    "note": item["note"],
                }
                for item in targets
            ],
        }

    def evaluate(
        self,
        key: str,
        *,
        environment: str = "default",
        user_id: str | None = None,
        organization_id: str | None = None,
        now: datetime | None = None,
        attributes: dict[str, Any] | None = None,
    ) -> EvaluationResult:
        explanation = self.explain(
            key,
            environment=environment,
            user_id=user_id,
            organization_id=organization_id,
            now=now,
            attributes=attributes,
        )
        return EvaluationResult(
            key=explanation.key,
            environment=explanation.environment,
            active=explanation.active,
            variant=explanation.variant,
            reason=explanation.reason,
            matched_target=explanation.matched_target,
        )

    def explain(
        self,
        key: str,
        *,
        environment: str = "default",
        user_id: str | None = None,
        organization_id: str | None = None,
        now: datetime | None = None,
        attributes: dict[str, Any] | None = None,
    ) -> ExplainResult:
        flag = self.get_flag(key, environment)
        if not flag:
            raise KeyError(f"Flag '{key}' not found in environment '{environment}'.")
        current_time = (now or _utc_now()).astimezone(timezone.utc)
        attributes = attributes or {}
        details: dict[str, Any] = {
            "timestamp": current_time.isoformat(),
            "rule_checks": [],
            "rollout": None,
        }
        if not flag["enabled"]:
            return ExplainResult(key, environment, False, "off", "flag_disabled", None, details)
        start_at = _parse_time(flag["start_at"])
        end_at = _parse_time(flag["end_at"])
        if start_at and current_time < start_at:
            details["rule_checks"].append({"type": "time_window", "result": "before_start", "start_at": flag["start_at"]})
            return ExplainResult(key, environment, False, "off", "before_start", None, details)
        if end_at and current_time > end_at:
            details["rule_checks"].append({"type": "time_window", "result": "after_end", "end_at": flag["end_at"]})
            return ExplainResult(key, environment, False, "off", "after_end", None, details)
        matched_target = self._match_target(flag["targets"], user_id, organization_id, attributes, details)
        if matched_target:
            return ExplainResult(key, environment, True, matched_target["variant"], "target_match", matched_target["note"] or matched_target["type"], details)
        if flag["rollout_percentage"] <= 0:
            return ExplainResult(
                key,
                environment,
                flag["default_variant"] != "off",
                flag["default_variant"],
                "default_variant",
                None,
                details,
            )
        bucket_input = self._bucket_identity(key, environment, user_id, organization_id, flag["salt"])
        bucket = self._stable_bucket(bucket_input)
        within_rollout = bucket < float(flag["rollout_percentage"])
        details["rollout"] = {
            "bucket": bucket,
            "percentage": float(flag["rollout_percentage"]),
            "identity": bucket_input,
        }
        return ExplainResult(
            key,
            environment,
            within_rollout,
            "on" if within_rollout else flag["default_variant"],
            "percentage_rollout" if within_rollout else "rollout_miss",
            None,
            details,
        )

    def export_flags(self, environment: str | None = None) -> dict[str, Any]:
        with closing(connect(self.db_path)) as connection:
            if environment:
                rows = connection.execute(
                    "SELECT key, environment FROM flags WHERE environment = ? ORDER BY environment, key",
                    (environment,),
                ).fetchall()
            else:
                rows = connection.execute(
                    "SELECT key, environment FROM flags ORDER BY environment, key"
                ).fetchall()
        flags = [self.get_flag(row["key"], row["environment"]) for row in rows]
        return {"flags": [flag for flag in flags if flag is not None]}

    def import_flags(self, payload: dict[str, Any], actor: str = "system") -> dict[str, Any]:
        imported = []
        for item in payload.get("flags", []):
            definition = FlagDefinition(
                key=item["key"],
                enabled=bool(item.get("enabled", True)),
                description=item.get("description", ""),
                flag_type=item.get("flag_type", "boolean"),
                default_variant=item.get("default_variant", "off"),
                environment=item.get("environment", "default"),
                rollout_percentage=float(item.get("rollout_percentage", 0.0)),
                salt=item.get("salt", ""),
                start_at=item.get("start_at"),
                end_at=item.get("end_at"),
                metadata=item.get("metadata", {}),
                targets=item.get("targets", []),
            )
            existing = self.get_flag(definition.key, definition.environment)
            if existing:
                export_payload = self._definition_to_export(definition)
                export_payload.pop("key", None)
                export_payload.pop("environment", None)
                imported.append(self.update_flag(definition.key, definition.environment, actor=actor, **export_payload))
            else:
                imported.append(self.create_flag(definition, actor=actor))
        return {"imported": imported, "count": len(imported)}

    def create(self, definition: FlagDefinition, actor: str = "system") -> dict[str, Any]:
        return self.create_flag(definition, actor=actor)

    def update(self, key: str, environment: str = "default", actor: str = "system", **changes: Any) -> dict[str, Any]:
        return self.update_flag(key, environment=environment, actor=actor, **changes)

    def export(self, environment: str | None = None) -> dict[str, Any]:
        return self.export_flags(environment=environment)

    def import_(self, payload: dict[str, Any], actor: str = "system") -> dict[str, Any]:
        return self.import_flags(payload, actor=actor)

    def audit_log(self, key: str | None = None, environment: str | None = None) -> list[dict[str, Any]]:
        query = "SELECT * FROM audit_logs"
        clauses = []
        params: list[Any] = []
        if key:
            clauses.append("flag_key = ?")
            params.append(key)
        if environment:
            clauses.append("environment = ?")
            params.append(environment)
        if clauses:
            query += " WHERE " + " AND ".join(clauses)
        query += " ORDER BY id ASC"
        with closing(connect(self.db_path)) as connection:
            rows = connection.execute(query, params).fetchall()
        return [
            {
                "id": row["id"],
                "flag_key": row["flag_key"],
                "environment": row["environment"],
                "action": row["action"],
                "payload": load_json(row["payload_json"], {}),
                "created_at": row["created_at"],
            }
            for row in rows
        ]

    def check_flags(self, environment: str = "default") -> dict[str, Any]:
        exported = self.export_flags(environment)
        errors = []
        for flag in exported["flags"]:
            if not flag["key"]:
                errors.append({"flag": flag["key"], "error": "empty_key"})
            if not 0 <= flag["rollout_percentage"] <= 100:
                errors.append({"flag": flag["key"], "error": "invalid_rollout"})
        return {
            "ok": not errors,
            "environment": environment,
            "flag_count": len(exported["flags"]),
            "errors": errors,
        }

    @staticmethod
    def _stable_bucket(value: str) -> float:
        digest = hashlib.sha256(value.encode("utf-8")).hexdigest()
        bucket = int(digest[:8], 16) / 0xFFFFFFFF * 100
        return round(bucket, 4)

    @staticmethod
    def _bucket_identity(key: str, environment: str, user_id: str | None, organization_id: str | None, salt: str) -> str:
        identity = user_id or organization_id or "anonymous"
        return f"{environment}:{key}:{identity}:{salt}"

    @staticmethod
    def _definition_to_record(definition: FlagDefinition) -> dict[str, Any]:
            return {
            "key": definition.key,
            "environment": definition.environment,
            "enabled": 1 if definition.enabled else 0,
            "description": definition.description,
            "flag_type": definition.flag_type,
            "default_variant": definition.default_variant,
            "rollout_percentage": float(definition.rollout_percentage),
            "salt": definition.salt,
            "start_at": definition.start_at,
            "end_at": definition.end_at,
            "metadata_json": dump_json(definition.metadata),
        }

    @staticmethod
    def _definition_to_export(definition: FlagDefinition) -> dict[str, Any]:
        return {
            "key": definition.key,
            "enabled": definition.enabled,
            "description": definition.description,
            "flag_type": definition.flag_type,
            "default_variant": definition.default_variant,
            "environment": definition.environment,
            "rollout_percentage": float(definition.rollout_percentage),
            "salt": definition.salt,
            "start_at": definition.start_at,
            "end_at": definition.end_at,
            "metadata": definition.metadata,
            "targets": definition.targets,
        }

    def _replace_targets(self, connection, definition: FlagDefinition) -> None:
        connection.execute(
            "DELETE FROM targets WHERE flag_key = ? AND environment = ?",
            (definition.key, definition.environment),
        )
        for target in sorted(definition.targets, key=lambda item: item.get("priority", 100)):
            connection.execute(
                """
                INSERT INTO targets (
                    flag_key, environment, target_type, field_name, operator, values_json, variant, priority, note
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    definition.key,
                    definition.environment,
                    target["type"],
                    target.get("field") or "",
                    target.get("operator", "in"),
                    dump_json(target.get("values", [])),
                    target.get("variant", "on"),
                    int(target.get("priority", 100)),
                    target.get("note", ""),
                ),
            )

    def _append_audit(self, connection, key: str, environment: str, action: str, payload: dict[str, Any]) -> None:
        connection.execute(
            """
            INSERT INTO audit_logs (flag_key, environment, action, payload_json)
            VALUES (?, ?, ?, ?)
            """,
            (key, environment, action, dump_json(payload)),
        )

    @staticmethod
    def _match_target(
        targets: list[dict[str, Any]],
        user_id: str | None,
        organization_id: str | None,
        attributes: dict[str, Any],
        details: dict[str, Any],
    ) -> dict[str, Any] | None:
        for target in targets:
            target_type = target["type"]
            candidate = None
            if target_type == "user":
                candidate = user_id
            elif target_type == "organization":
                candidate = organization_id
            elif target_type == "attribute":
                field_name = target.get("field")
                candidate = attributes.get(field_name)
            values = target.get("values", [])
            operator = target.get("operator", "in")
            matched = False
            if operator == "in":
                matched = candidate in values
            elif operator == "not_in":
                matched = candidate is not None and candidate not in values
            details["rule_checks"].append(
                {
                    "type": "target",
                    "target_type": target_type,
                    "operator": operator,
                    "candidate": candidate,
                    "matched": matched,
                    "note": target.get("note", ""),
                }
            )
            if matched:
                return target
        return None

    @staticmethod
    def _validate_definition(definition: FlagDefinition) -> None:
        if not definition.key:
            raise ValueError("Flag key must not be empty.")
        if not 0 <= float(definition.rollout_percentage) <= 100:
            raise ValueError("Rollout percentage must be between 0 and 100.")
        for target in definition.targets:
            if target.get("type") == "attribute" and not target.get("field"):
                raise ValueError("Attribute targets require a field value.")


setattr(FeatureFlagClient, "import", FeatureFlagClient.import_)
