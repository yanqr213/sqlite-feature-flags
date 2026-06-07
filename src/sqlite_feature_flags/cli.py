from __future__ import annotations

import argparse
import json
import sys
from dataclasses import asdict
from pathlib import Path

from .client import FeatureFlagClient
from .models import FlagDefinition


def _json_dumps(payload):
    return json.dumps(payload, ensure_ascii=False, sort_keys=True)


def _load_json_argument(value: str | None, default):
    if not value:
        return default
    return json.loads(value)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="sqlite-feature-flags")
    parser.add_argument("--db", required=True, help="Path to the SQLite database file.")
    subparsers = parser.add_subparsers(dest="command", required=True)

    create_cmd = subparsers.add_parser("create")
    create_cmd.add_argument("--key", required=True)
    create_cmd.add_argument("--environment", default="default")
    create_cmd.add_argument("--description", default="")
    create_cmd.add_argument("--default-variant", default="off")
    create_cmd.add_argument("--rollout", type=float, default=0.0)
    create_cmd.add_argument("--salt", default="")
    create_cmd.add_argument("--enabled", default="true")
    create_cmd.add_argument("--start-at")
    create_cmd.add_argument("--end-at")
    create_cmd.add_argument("--metadata")
    create_cmd.add_argument("--targets")
    create_cmd.add_argument("--actor", default="cli")

    update_cmd = subparsers.add_parser("update")
    update_cmd.add_argument("--key", required=True)
    update_cmd.add_argument("--environment", default="default")
    update_cmd.add_argument("--description")
    update_cmd.add_argument("--default-variant")
    update_cmd.add_argument("--rollout", type=float)
    update_cmd.add_argument("--salt")
    update_cmd.add_argument("--enabled")
    update_cmd.add_argument("--start-at")
    update_cmd.add_argument("--end-at")
    update_cmd.add_argument("--metadata")
    update_cmd.add_argument("--targets")
    update_cmd.add_argument("--actor", default="cli")

    evaluate_cmd = subparsers.add_parser("evaluate")
    evaluate_cmd.add_argument("--key", required=True)
    evaluate_cmd.add_argument("--environment", default="default")
    evaluate_cmd.add_argument("--user-id")
    evaluate_cmd.add_argument("--organization-id")
    evaluate_cmd.add_argument("--attributes")

    explain_cmd = subparsers.add_parser("explain")
    explain_cmd.add_argument("--key", required=True)
    explain_cmd.add_argument("--environment", default="default")
    explain_cmd.add_argument("--user-id")
    explain_cmd.add_argument("--organization-id")
    explain_cmd.add_argument("--attributes")

    export_cmd = subparsers.add_parser("export")
    export_cmd.add_argument("--environment")

    import_cmd = subparsers.add_parser("import")
    import_cmd.add_argument("--file", required=True)
    import_cmd.add_argument("--actor", default="cli")

    audit_cmd = subparsers.add_parser("audit")
    audit_cmd.add_argument("--key")
    audit_cmd.add_argument("--environment")

    check_cmd = subparsers.add_parser("check")
    check_cmd.add_argument("--environment", default="default")

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    client = FeatureFlagClient(args.db)

    try:
        if args.command == "create":
            payload = client.create_flag(
                FlagDefinition(
                    key=args.key,
                    environment=args.environment,
                    description=args.description,
                    default_variant=args.default_variant,
                    rollout_percentage=args.rollout,
                    salt=args.salt,
                    enabled=args.enabled.lower() != "false",
                    start_at=args.start_at,
                    end_at=args.end_at,
                    metadata=_load_json_argument(args.metadata, {}),
                    targets=_load_json_argument(args.targets, []),
                ),
                actor=args.actor,
            )
        elif args.command == "update":
            changes = {}
            for key in ["description", "default_variant", "salt", "start_at", "end_at"]:
                value = getattr(args, key)
                if value is not None:
                    changes[key] = value
            if args.rollout is not None:
                changes["rollout_percentage"] = args.rollout
            if args.enabled is not None:
                changes["enabled"] = args.enabled.lower() != "false"
            if args.metadata is not None:
                changes["metadata"] = _load_json_argument(args.metadata, {})
            if args.targets is not None:
                changes["targets"] = _load_json_argument(args.targets, [])
            payload = client.update_flag(args.key, args.environment, actor=args.actor, **changes)
        elif args.command == "evaluate":
            result = client.evaluate(
                args.key,
                environment=args.environment,
                user_id=args.user_id,
                organization_id=args.organization_id,
                attributes=_load_json_argument(args.attributes, {}),
            )
            payload = asdict(result)
        elif args.command == "explain":
            result = client.explain(
                args.key,
                environment=args.environment,
                user_id=args.user_id,
                organization_id=args.organization_id,
                attributes=_load_json_argument(args.attributes, {}),
            )
            payload = asdict(result)
        elif args.command == "export":
            payload = client.export_flags(environment=args.environment)
        elif args.command == "import":
            file_path = Path(args.file)
            payload = client.import_flags(json.loads(file_path.read_text(encoding="utf-8")), actor=args.actor)
        elif args.command == "audit":
            payload = {"audit": client.audit_log(key=args.key, environment=args.environment)}
        elif args.command == "check":
            payload = client.check_flags(environment=args.environment)
        else:
            parser.error(f"Unknown command: {args.command}")
            return 2
        print(_json_dumps(payload))
        return 0
    except Exception as exc:  # pragma: no cover
        error_payload = {"ok": False, "error": exc.__class__.__name__, "message": str(exc)}
        print(_json_dumps(error_payload))
        return 1


if __name__ == "__main__":
    sys.exit(main())
