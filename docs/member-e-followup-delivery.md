# E 后续可靠性与工程验收

本轮从主线 `bbf288255a43298aac2f0c3a2c7a53fb68f7bfd9` 接续已合并的 E 模块，形成独立修复候选。原 E 交付说明保留其历史验证范围；当前行为和复现入口如下。

当前统计与 APK 摘要见[机器可读验收摘要](member-e-followup-validation.json)。新主线已合入 !25/!27/!28，本候选保留这些变更并重新验证：两套SDK各971通过、1项宿主符号链接条件跳过，现代覆盖84.06%；JVM107通过、1跳过，核心802/968＝82.85%；双variant Lint各0错误、41警告。三类APK严格校验及本地unsigned CI路径通过，模拟器恢复21/21，生命周期/UI/桥接717/3229＝22.21%。旧2297结果仅作历史，不计入本组合。

三次冷启动输入回读均完成，含ADB/UIAutomator开销的上界为9.625、8.500、8.547秒，P95上界9.517秒；PR-07均为inconclusive，8秒目标未确认，不能据此判定应用自身超时。设置、空输入和安装摘要核验通过，本轮专用模拟器已关闭并保留AVD。

| 改动 | 结果与说明 |
|---|---|
| 检查点写入失败保护 | 保存返回明确结果；必要写前记录失败时不调用设备。动作已发生后的保存失败保留原动作、步号和真实派发状态，停止新副作用。弹窗、应用重开、初始 HOME 和未知派发同样受保护。见[故障契约](member-e-checkpoint-durability.md)。 |
| 恢复边界 | 用户停止优先于重开次数上限；重试等待可中断；恢复策略拒绝非有限数。断点恢复重新观察和确认，不执行旧预测或旧批准。见[恢复验收矩阵](member-e-recovery-contracts.md)。 |
| 评测环境与可比性 | adapter 声明实际设备、OS、应用、模型、公开配置摘要及重置/确认条件；缺少、冲突或变化的条件都阻断整套与配对子集比较。兼容旧三参数 adapter 与 mock 条件，重裁决沿用原环境和证据。见[接口协议](member-e-evaluation-environment.md)。 |
| Android / CI | 补齐覆盖分类和重复/遗漏检查；补齐双平台 Android 门禁及新增合成测试。GitLab 原 full mock、fixed8 与兼容全集继续保留。见[工程门禁](member-e-engineering-gates.md)。 |
| 设备验收工具 | 专用模拟器恢复探针、跨进程核验、复位检查、覆盖文件采集与冷启动输入回读；保留逐次证据和排定分母。真机接续协议、性能定义及未知值规则见[设备验收](member-e-device-acceptance.md)。 |

`TaskResultTest.kt` 的括号修复已由 !28 合入新主线，本轮不重复提交。上游历史导出、分页、节点辅助与OPEN未安装反馈均保留；E的失败记录和历史恢复补齐两个节点布尔字段的传递。

## 独立验证

使用 Python 3.12，先在独立环境安装 `ci/requirements-test.txt`；Android SDK 兼容环境另用 `ci/requirements-android-python-test.txt`。在仓库根目录运行：

```shell
python -X utf8 -m ruff check seetouch scripts tests e2e/member_e_acceptance
python -X utf8 -m pytest tests/unit android/app/src/test/python tests/evaluation/test_environment_metadata.py e2e/member_e_acceptance/test_device_harness.py -q --timeout=180 --basetemp=artifacts/followup-tmp --junitxml=artifacts/followup-junit.xml
```

`basetemp` 必须选择新目录。现代 SDK 的覆盖验收使用现有 `.coveragerc` 完整分母和 70% 门槛，不将生命周期/UI/桥接覆盖算入纯业务核心覆盖。两套 SDK 的局部测试不能替代 GitLab 原有完整评测门禁。

已有 A01 重裁决测试在原始主线即可复现失败；本轮保留原测试与断言。#58/#59 整体评测问题不在本轮整改范围，不能将上述隔离检查写成全套评测通过。

## APK 与设备结果

最终 APK 要在 `seetouch/` 与 Android 应用输入稳定后重新构建，通过 `scripts/release_artifacts.py` 核对版本、签名、双 ABI、完整来源清单与实际 Python 字节码/资源。模拟器运行必须绑定已核验 app/test APK 的 SHA-256；构建期间输入变化的中间包不作为当前候选。

本轮设备范围是模拟器实测与可执行验收包。真实多品牌、真实模型任务的系统单步 P95 和长期无崩溃率没有实测结果，按设备协议接续；instrumentation 总时长和冷启动观测不能代替这些指标。当前账号不能管理 GitLab Runner 或开启项目成功流水线门禁，平台执行和门禁启用仍需 Maintainer。
