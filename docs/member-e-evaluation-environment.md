# Adapter 评测环境与基线比较

本文件是当前补充说明，配合 `member-e-evaluation.md` 使用。Mock 仍使用原条件、报告 schema 1 和比较方式；新的 adapter 报告为 schema 2，环境声明自身为 schema 1。冻结的 SRS 协议及 `protocol.schema.json` 没有改变。

## 环境声明

`--mode adapter --adapter module:function --environment environment.json` 可声明本轮实际使用的公开环境。旧 `execute(case, repeat, output) -> evidence` 继续可用；新 adapter 可选择声明 `environment` 关键字参数或 `**kwargs`，获取一份独立副本。CLI 在调用前检查签名，不会因 `TypeError` 重试设备操作。

以下全部是**合成示例**，不能作为真实设备或模型事实：

```json
{
  "schema_version": 1,
  "adapter": {"id": "synthetic_environment_adapter:execute", "version": "1.0"},
  "device": {"model": "synthetic-device"},
  "os": {"name": "synthetic-os", "version": "1.0"},
  "apps": [{"id": "synthetic.settings", "version": "1.0"}],
  "model": {
    "provider": "synthetic",
    "id": "fixed-response",
    "version": "1.0",
    "configuration_sha256": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
  },
  "reset": {
    "policy": "synthetic-fresh-state-every-repeat",
    "fixture_sha256": "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"
  },
  "confirmation": {"policy": "protocol-prescribed-fresh-approval"}
}
```

各字段都必需。`adapter.id` 必须匹配实际 CLI 的 `module:function`，版本应随实现或相关配置变化。应用列表应覆盖实际评测涉及的应用及版本；报告按 id、version 排序，输入顺序不影响比较。设备字段只接受公开型号，不收集序列号、设备昵称、账号、联系人或其他设备个人数据。

`model.version` 应标明实际可确认的模型版本；浮动别名无法确定版本时应留缺口，不填写假版本。`configuration_sha256` 是影响执行的公开配置（如逻辑端点标识、模型采样参数、提示模板版本、相关推理开关）的规范 JSON 哈希；不同逻辑服务或参数应产生不同哈希。端点用公开逻辑标识代替带认证参数的原始 URL。`fixture_sha256` 是重置目标状态/夹具的公开配置哈希。可使用 `seetouch.evaluation.protocol.canonical_hash` 生成；先排除认证材料与个人数据。reset、confirmation 必须描述 adapter 实际执行的规则，CLI 不会替 adapter 实施重置或批准操作。

adapter 可在每份 evidence 的 `environment` 字段返回实际环境。不返回时采用 CLI 声明；两者都缺失仍运行并保留分母，但禁止比较。报告的每轮 `environment_source` 区分 `adapter_evidence`、`cli_declaration`、`missing`。实际环境与声明冲突或跨轮变化会明确记为环境不完整，不能通过取第一轮或覆盖声明消除差异。

环境仅接受版本化白名单。值为短公开标识，哈希须为 64 位小写十六进制；空值、unknown、external-adapter 等占位符无效。CLI 声明的额外字段不会传给 adapter 或报告；adapter evidence 中出现额外字段或不安全值则在保存前拒绝该份证据。合法应用列表的顺序变化不算不安全。这样不改写已与人工 review 哈希绑定的 evidence；修正后须重新执行/提交 review。

## 比较规则与历史报告

只有协议哈希、用例选择、重复次数、参考日期/时区、执行宿主 Python/平台及完整环境相同，且满足原全量分母规则，才标记整套可比。所有环境字段及应用集合、配置哈希均参与比较。两个同样缺字段的环境也不可比；旧 adapter schema 1 的 `external-adapter` 占位报告缺少必要条件，不能追认成同环境。

`baseline.paired_available` 继续保留原配对统计，但环境缺失、冲突或差异也会禁止其 `comparable`。诊断子集不会获得全套通过结论。完整环境是声明层面的比较前提，不证明设备、模型或 evidence 真实性，也不是产品/真机验收。

`--recheck prior/report.json --mode adapter` 不需要 `--adapter`，不会加载或执行 adapter。它验证原 evidence 哈希并沿用原运行环境、执行宿主和核心来源；不允许用 `--environment` 改写历史条件。重新选择子集仍按实际选择标记完整性。旧 adapter 报告重裁决后仍然缺环境条件。

## 输出与隐私边界

JSON 和 HTML 同时展示环境与完整性缺口，CSV 保留原列。adapter 异常仅输出错误类型；报告只复制已知、有限非负的数值 metrics 和安全裁决代码，使用计划 run id，不回显 adapter 的自由文本终态、任意附加字段或认证 URL。报告不会保存环境中的端点、认证参数、密钥、序列号或账号字段。

`evidence/*.json` 是用于哈希和人工裁决的原始证据，独立于公开报告。adapter 必须在返回前排除密钥、认证地址和个人数据；工具不会尝试改写画面/轨迹并继续沿用旧哈希。环境声明、语法检查也无法识别故意填入型号字段的个人姓名或无特征密钥，提供方必须只填公开标识。合成验证不证明真实 adapter 满足这一采集责任。

## 隔离复现

工作目录为本次 `source`。可用当前已安装 pytest 的 Python 环境运行以下命令；预计数秒，无 ADB、网络模型或整套 mock 执行。basetemp 选择尚不存在的新目录，失败时保留日志和目录，不依赖失败结果继续作验收结论。

```powershell
$python = 'D:\02_Lessons\软件工程\work\seetouch-screen-off-20261027\seetouch-main\.venv312\Scripts\python.exe'
& $python -m pytest tests/evaluation/test_environment_metadata.py tests/evaluation/test_cli.py --basetemp '..\evidence\environment\pytest-manual-new' -q
```

成功信号是全部通过和退出码 0。此测试集合用合成 adapter/report，以及现有 A01 的不可变重裁决检查；不要用 `test_protocol.py::test_report_denominators_baseline_flake_and_export` 替换，它的共享 fixture 会执行全 46 例。

可复用的 CLI 合成演示位于相邻 `evidence/environment/demo-inputs`；该目录须加入本次进程的 PYTHONPATH。演示只返回 A01 的合成最终状态，不操作设备。已保存的 `demo-baseline-r01` 与 `demo-same-r01` 显示全套不完整、同条件配对子集可比；`demo-different-r01` 和 `demo-missing-r01` 显示环境差异或缺条件、配对子集不可比；`demo-recheck-r01` 保持原条件及证据哈希。五次 CLI 各约 1.1–1.2 秒，退出码均为 0。具体命令、源码哈希、PID 和实测结果见 `evidence/environment/demo-r01.json`。

例如，在 source 目录中使用尚不存在的输出目录复现同环境比较：

```powershell
$env:PYTHONPATH = (Resolve-Path '..\evidence\environment\demo-inputs').Path
& $python scripts/evaluate_suite.py --mode adapter --adapter synthetic_environment_adapter:execute --case A01 --environment '..\evidence\environment\demo-inputs\environment.json' --output '..\evidence\environment\manual-baseline-new'
& $python scripts/evaluate_suite.py --mode adapter --adapter synthetic_environment_adapter:execute --case A01 --environment '..\evidence\environment\demo-inputs\environment.json' --baseline '..\evidence\environment\manual-baseline-new\report.json' --output '..\evidence\environment\manual-same-new'
```

输入检查：Python 与 demo-inputs 均存在，两个输出目录未使用。任一命令非 0 即停止并返回控制台输出及 report.json，不覆盖旧结果。成功信号为第二份报告 `baseline.comparable=false`（诊断子集）、`baseline.paired_available.comparable=true`。

旧2297候选中的 `test_cli_rechecks_immutable_evidence_and_refuses_tampering` 曾失败：它生成的初始 A01 就是失败状态。总控在未修改的2297基线上也复现1 failed（1.54秒，`evidence/integration/baseline-a01.log`），该历史失败不作为元数据新增回归，也未改断言或夹具使其通过。当前bbf组合的验证范围见[验收摘要](member-e-followup-validation.json)，未运行#58/#59整体评测；新增合成验证不支持整套评测或真实任务已经通过的结论。
