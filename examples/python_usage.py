from sqlite_feature_flags import FeatureFlagClient, FlagDefinition


def main() -> None:
    client = FeatureFlagClient("example-flags.db")
    client.create(
        FlagDefinition(
            key="new_checkout",
            environment="prod",
            description="Enable the new checkout flow",
            default_variant="off",
            rollout_percentage=20,
            salt="checkout-v1",
            targets=[
                {"type": "organization", "values": ["acme"], "variant": "on", "priority": 10, "note": "pilot tenant"},
                {"type": "user", "values": ["alice"], "variant": "on", "priority": 20, "note": "internal QA"},
            ],
        ),
        actor="example",
    )

    print(client.explain("new_checkout", environment="prod", user_id="alice", organization_id="acme"))


if __name__ == "__main__":
    main()

