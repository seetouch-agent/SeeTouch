# E 模块交付与验收记录

本文件为当前开发候选的入口，取代以旧 1.4/1.5 构建数字判断本轮状态的做法；历史文件保留。
基线为 GitLab main `4255ee65e095b90e802385d7341854720df7101f`，版本为 1.6.0-rc.1 / 8。
本轮按用户授权完成 E 的非真机工程实现，不按 Issue 当前指派限制改动；不关闭、转派 Issue，不合并他人分支，不操作真实手机。

## 内容与入口

| 内容 | 实现与复现入口 | 验证边界 |
|---|---|---|
| 中断分类、10 秒断连宽限、三次可重试错误后暂停、未知派发防重放 | [恢复机制](member-e-recovery.md) | 故障注入/离线控制器；真机效果另验 |
| checkpoint、进程重启后新 epoch/子运行、历史、当前配置与人工恢复 | `seetouch/core/recovery.py`、`session.py`、`runner.py` | 不复用旧预测/批准；先观察当前屏幕 |
| Android 来电/锁屏/网络/低电量/无障碍安全暂停、恢复页、通知与几何兼容 | [Android 说明](member-e-android.md) | AOSP 模拟器与 JVM 分开；不能推定 OEM 兼容 |
| A10/B8/C7/D5 三十任务与 S01–S16 安全协议、独立 checker/reset | [评测说明](member-e-evaluation.md) | mock 与真实应用报告类型不同，人工待验不计成功 |
| 统计、JSON/CSV/HTML、P50/P95、tokens、flake、基线比较 | `python scripts/evaluate_suite.py --mode mock --repeat 3 --output artifacts/evaluation` | 同协议/同条件标识不一致时拒绝合并比较 |
| push/MR 自动测试、核心覆盖率、APK 编译与来源检查 | `.gitlab-ci.yml`、`.coveragerc`、`:app:coreCoverageCheck` | 本地通过不代表 GitLab 执行成功或门禁已开启 |
| 构建、外部签名、版本/来源/双 ABI/签名校验及包说明 | [发布候选](../release/README.md) | 本地 candidate、远端 tag/Release、正式发布分别核实 |

## 本地复现

主机 Python 3.12：

```sh
python -m pip install -r ci/requirements-test.txt
python -m pip install --no-deps -e .
python -m ruff check seetouch scripts tests/evaluation
python -m pytest tests android/app/src/test/python -q --basetemp=artifacts/pytest-tmp --cov --cov-config=.coveragerc --cov-report=term-missing --cov-report=xml
python scripts/evaluate_suite.py --mode mock --repeat 3 --output artifacts/evaluation
python e2e/run_e2e.py --mode mock --repeat 3 --results-dir artifacts/fixed8
```

在另一隔离虚拟环境安装 `ci/requirements-android-python-test.txt`，执行相同离线 suite，确认 openai 1.30 / pydantic 1 / httpx 0.27 的 APK 依赖环境兼容性。主机 Pillow 11 wheel 仅用于离线测试，Android 原生 wheel 仍由 Chaquopy 打包。
测试通常 2–4 分钟；首次依赖下载另计。`--basetemp` 必须是可清理的测试专用目录，勿指定已有重要文件目录。

Android 从 `android/` 执行（JDK 21、SDK 36.1、build-tools 36.0.0）：

```sh
sh gradlew --no-daemon :app:coreCoverageCheck :app:assembleDebug :app:assembleDebugAndroidTest :app:lintDebug
```

`coreCoverageCheck` 为明确业务类分母的 JVM 行覆盖率 ≥70%。源文件必须逐一归入 core 或 Android 生命周期层；未分类/缺失 class 会失败，`coverage-scope.tsv` 列出实际分类及分母。
Android/UI/桥生命周期的另一个报告不混入 JVM 比例。`assembleDebugAndroidTest` 仅编译测试包；必须另运行 instrumentation 才能报告模拟器测试通过。

## 验证记录的解释

原始 main 的离线基线为 568 passed / 1 skipped。最终现代 SDK 与 Android 固定 SDK 两套 suite 各 **773 passed / 1 skipped**，分别 174.66 / 156.44 秒；Python 核心 **5514/6221 statements = 88.64%**。150 份 Python 和 166 份配置在两套测试前后零漂移，冻结摘要为 `88866d5748b0ca261b0c8c6a71835f9bd239f4849cd056fbe132f20366fb91cd`。旧中间失败、旧快照保留，不能代替这轮最终证据。
Windows 跳过项为无法创建 symlink 的条件测试，保留原因；SDK deprecation warning 不等于功能失败。

完整 mock 协议 138 次：普通任务 84 pass / 6 pending（B04、B07 人工判定），安全 48/48 pass。原 main 同协议基线有 18 次安全失败，S16 无恢复能力标待验而非伪造运行；比较表只使用可公平配对的项。
这些数字验证执行器、checker、Guard 与故障合同，不支持真实应用成功率目标或真实模型时延结论。

旧 E2E 入口保留原六例，显式 mock 模式再加敏感拒绝与中断恢复两条失败路径：固定八例各三轮，24/24 合同通过、0/8 flake。预期失败项的业务完成数为 0，不混作任务成功。

Kotlin JVM 为 **90 passed / 1 skipped**，逐类型核对的纯逻辑业务核心 **725/903 行 = 80.29%**。Android 生命周期/UI/桥另有实际 instrumentation 覆盖报告，不把 JVM 比例扩展为全部 Android 代码覆盖率。最终 AOSP API34 模拟器默认 suite **17 passed / 3 opt-in skipped / 0 failed**；电话回调与跨进程死亡的两个主机协调验证已单独实跑通过。进程 seed 被有意强停是流程步骤，不计通过。720p、1080p、1440p 竖屏及 1440p 横屏各七项原生回归通过，不推定厂商真机或分屏/折叠屏验收。

原生确认门用同一严格 live-owner 测试做独立反事实验证：只删除最后 pending 检查的非交付包会真实派发并失败，恢复交付包后通过。初版 red/green 混入后台扫描取消确认的时序，保留作诊断；最终结论依赖修复后台扫描后、锁定同一任务与 pending 的对照结果。

## APK 候选与平台状态

Debug 与本地签名 Release 候选均通过 ZIP CRC、官方签名、版本、双 ABI、175 项源码输入、79 个实际 Python 模块字节码及九项运行资源完整校验：

| 候选 | SHA-256 |
|---|---|
| 1.6.0-rc.1 Debug | `5fc33c73ae836a438a94681484acf5ee38ca7ce1e721e4378c8e363aa10c2e46` |
| 1.6.0-rc.1 Release，本地候选签名 | `62299ff0a6d2e1f10696569fd0187133f3e8a38114b2a97441ebf636bfb4f17b` |

Release 候选 87,775,221 字节、非 debuggable，签名证书摘要 `25fca2ca20e5f8ed27c67e891f668b1fe6988555447d9b669513ef2d65154a74`。这是本地候选身份，未声称与既有稳定包签名相同，未发布正式 tag/Release；密钥不进入仓库。公共 1.4 下载与开发/RC 源码有意分开，#29 的关闭不等于本轮工具或功能已验收。

已成功执行 `assembleRelease`、`lintDebug`、`androidLifecycleCoverageReport`（3分5秒）。Lint 为 0 errors / 37 warnings；生命周期/UI/bridge 实际覆盖为 **987/3011 行 = 32.78%**，与业务核心 80.29% 分开报告。GitLab 远端提交、MR、真实流水线和门禁状态在对应操作实际完成后追加；本地通过不代替远端通过。

## 需求与 Issue 对应

| 追踪项 | 本轮处理 |
|---|---|
| #10、#11 | GitLab CI、两套 SDK、核心覆盖门、实际模拟器测试；平台成功门禁需有权限者配置 |
| #23 | 原六例加两失败路径、三轮逐例率/flake、稳定度表；另保留完整 SRS 30+16 协议 |
| #25 | PC ADB 明确断连才走十秒宽限；readiness 成功后读树断连也复核传输状态；未知派发立即暂停核对，不重放 |
| #32 | 无障碍失效与重连引导、恢复后仍显式继续；模型网络错误与 ADB 断连分类分开 |
| #50、#51 | 写前检查点、新 epoch/子运行、恢复上下文、真实进程强停/重启验证；不继承旧批准/预测 |
| #52 / FR-EXC-07 | 崩溃、ANR、明确加载/网络错误页最多重开一次，仍失败明确结束；敏感/unknown 门优先 |
| #29 | 保留有意发布节奏；新增构建、签名、来源与同版本候选复核能力，不重开或误关 Issue |
| #30 | 真实应用/真机指标保留待验，不用 mock 成功率替代 |

## 验收边界

真机调试、真实应用三十任务成功率、厂商来电/分屏/折叠屏验收不在本轮操作范围。现有模型服务配置由正常设置读取，不收集/上传密钥。
Developer 无法代表 Owner/Maintainer 配置项目门禁或提供他人评审；这些只阻塞对应最终平台/合入验收，不能作为停止独立工程工作的理由。
