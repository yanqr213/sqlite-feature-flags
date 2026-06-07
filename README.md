# sqlite-feature-flags

`sqlite-feature-flags` 是一个轻量、零第三方依赖的 Python 小型库与 CLI，用 SQLite 为本地部署、单体应用、管理后台、内部工具提供可审计的 feature flags。它适合嵌入 FastAPI、Django、Flask、脚本任务和 CI 流程，不需要外部 SaaS 或 Redis。

## 中文说明

### 项目定位

这个项目解决的是“我需要 feature flags，但不想为了一个单体项目接入一整套远程平台”的问题。它提供：

- Flag 定义与更新
- 多环境支持
- 默认值与布尔/变体语义
- 百分比 rollout
- 用户、组织、属性定向
- 时间窗口控制
- `explain` 生效解释
- 审计日志
- JSON 导入与导出
- 稳定 JSON CLI 输出，方便 CI 校验

### 快速开始

```bash
python -m pip install sqlite-feature-flags
```

或在仓库内开发安装：

```bash
python -m pip install -e .
```

### Python 使用示例

```python
from sqlite_feature_flags import FeatureFlagClient, FlagDefinition

client = FeatureFlagClient("flags.db")

client.create(
    FlagDefinition(
        key="new_checkout",
        environment="prod",
        description="Enable the new checkout flow",
        default_variant="off",
        rollout_percentage=25,
        salt="checkout-v1",
        targets=[
            {"type": "organization", "values": ["acme"], "variant": "on", "priority": 10, "note": "pilot tenant"},
            {"type": "user", "values": ["alice"], "variant": "on", "priority": 20, "note": "internal QA"},
        ],
    ),
    actor="bootstrap",
)

result = client.evaluate(
    "new_checkout",
    environment="prod",
    user_id="alice",
    organization_id="acme",
)

print(result.active, result.variant, result.reason)
```

更完整的示例见 [examples/python_usage.py](./examples/python_usage.py)。

### CLI 快速开始

创建 flag：

```bash
sqlite-feature-flags --db ./flags.db create \
  --key new_checkout \
  --environment prod \
  --description "Enable the new checkout flow" \
  --default-variant off \
  --rollout 25 \
  --salt checkout-v1 \
  --targets "[{\"type\":\"organization\",\"values\":[\"acme\"],\"variant\":\"on\",\"priority\":10}]"
```

评估 flag：

```bash
sqlite-feature-flags --db ./flags.db evaluate \
  --key new_checkout \
  --environment prod \
  --user-id alice \
  --organization-id acme
```

解释命中原因：

```bash
sqlite-feature-flags --db ./flags.db explain \
  --key new_checkout \
  --environment prod \
  --user-id alice
```

导出与导入：

```bash
sqlite-feature-flags --db ./flags.db export --environment prod
sqlite-feature-flags --db ./flags.db import --file ./examples/flags.json
```

CI 校验：

```bash
sqlite-feature-flags --db ./flags.db check --environment prod
```

所有 CLI 输出均为稳定 JSON，方便 shell、CI 和脚本解析。

### API 概览

- `create(definition, actor="system")`
- `update(key, environment="default", actor="system", **changes)`
- `evaluate(key, environment="default", user_id=None, organization_id=None, now=None, attributes=None)`
- `explain(key, environment="default", user_id=None, organization_id=None, now=None, attributes=None)`
- `export(environment=None)`
- `import_(payload, actor="system")`
- `audit_log(key=None, environment=None)`
- `check_flags(environment="default")`

### 测试

```bash
python -m unittest discover -s tests -v
```

### 限制

- 当前存储层只依赖 SQLite，适合单机、本地环境和轻量部署，不是分布式强一致方案。
- 百分比 rollout 目前使用稳定哈希 + 0-100 bucket，适用于大多数内部业务场景。
- 时间窗口基于 ISO 8601 时间字符串，建议传入带时区的 UTC 时间。
- 目标定向目前支持 `user`、`organization` 和 `attribute` 三种类型。

## English

### Positioning

`sqlite-feature-flags` is a lightweight Python library and CLI for teams that want practical feature flags inside a local deployment or monolith without adopting an external hosted platform. It is designed for FastAPI, Django, Flask, cron jobs, admin tools, and CI pipelines.

Features included:

- Flag definition and updates
- Multi-environment support
- Default variants
- Percentage rollout
- User, organization, and attribute targeting
- Time windows
- `explain` output for debugging
- Audit logs
- JSON import/export
- Stable JSON CLI output for automation

### Quick Start

Install from source during development:

```bash
python -m pip install -e .
```

Basic usage:

```python
from sqlite_feature_flags import FeatureFlagClient, FlagDefinition

client = FeatureFlagClient("flags.db")
client.create(
    FlagDefinition(
        key="beta_dashboard",
        environment="staging",
        default_variant="off",
        rollout_percentage=50,
        salt="dashboard-v2",
    )
)

decision = client.explain("beta_dashboard", environment="staging", user_id="user-42")
print(decision.active, decision.variant, decision.reason)
```

### CLI

Create:

```bash
sqlite-feature-flags --db ./flags.db create --key beta_dashboard --environment staging --rollout 50
```

Evaluate:

```bash
sqlite-feature-flags --db ./flags.db evaluate --key beta_dashboard --environment staging --user-id user-42
```

Explain:

```bash
sqlite-feature-flags --db ./flags.db explain --key beta_dashboard --environment staging --user-id user-42
```

Import/export:

```bash
sqlite-feature-flags --db ./flags.db export
sqlite-feature-flags --db ./flags.db import --file ./examples/flags.json
```

Validation for CI:

```bash
sqlite-feature-flags --db ./flags.db check --environment staging
```

### API

Public methods:

- `create`
- `update`
- `evaluate`
- `explain`
- `export`
- `import_`

### Running Tests

```bash
python -m unittest discover -s tests -v
```

### Limitations

- This project is intentionally SQLite-only and best suited for local, embedded, or single-node usage.
- Percentage rollout uses deterministic hashing and is not meant to mimic vendor-specific bucketing semantics.
- Time windows expect ISO 8601 strings, ideally in UTC with timezone offsets.
- Targeting currently supports `user`, `organization`, and `attribute` rules.

## License

MIT

