# Member E：当前 bbf28825 Android / CI 工程门禁

当前产品源码为 `D:\02_Lessons\软件工程\work\seetouch-member-e-next\source-bbf28825`，基于 main `bbf288255a43298aac2f0c3a2c7a53fb68f7bfd9`，包含 !25/!27/!28 和总控完成的 E 三方移植及节点字段契约修复。184项应用输入规范SHA256为 `445a7d156b64f7e6f78db9f9b4ed7edadcfe978388a53327b2f87e94b8183e2f`，以 `evidence/integration/source-manifest-bbf28825.json` 为冻结清单；本方向不改总控验证JSON。

当前新包已完成本轮本地构建与严格核验；本轮记录只绑定当前184输入。旧源码 `../source/`、旧联接 `member-e-next-build` 和旧证据原样保留；[旧工程说明](../../source/docs/member-e-engineering-gates.md)仅供历史追溯。

## 当前实现与边界

- 当前上游 `TaskResultTest.kt` 已含 !28 语法修复，原样保留，不再把括号列为E新增差异。
- 延续逐文件覆盖分类：组内重复、跨组重叠、未分类新文件和不存在文件均失败。业务核心 LINE ≥70% 门槛保留；生命周期/UI/桥接另报，不能用核心比例替代。
- JVM-only前驱与当前设备合并报告分开保留。当前仅合并绑定bbf新app/test/probe的21份ec，旧2297数据未导入；详见本页当前设备覆盖结果。
- 不处理 #58 整体评测，不削减原GitLab full evaluation、fixed8或compat全集门禁；不启用Runner/项目全局门禁，不发布、合并或提交。

## 新映射与复现

新ASCII联接：`C:\Users\Weyne\.codex\visualizations\2026\11\12\01a1ceb0-0adf-7a52-8e03-983ad29b0a80\member-e-bbf28825-build` → 当前 `source-bbf28825`。旧 `member-e-next-build` 仍指向旧 `source`，不能用于当前构建。

工具链联接 `member-e-tools` 仍指向 `work/android-toolchain-20261027`，复用既有 JDK21.0.13、Gradle9.4.1、SDK36.1及Gradle缓存，没有安装全局组件。新包装器 `evidence/engineering/run-android-bbf-gates.ps1` 固定新源与新联接，每轮记录源码前后、命令、PID、时间和结果，拒绝覆盖已有run.json。

从当前源码目录运行，另选新的轮次名：

```powershell
& 'D:\02_Lessons\软件工程\work\seetouch-member-e-next\evidence\engineering\run-android-bbf-gates.ps1' `
  -Tasks @(':app:testDebugUnitTest', '--rerun', ':app:coreCoverageCheck', ':app:androidLifecycleCoverageReport', ':app:lintDebug', ':app:lintRelease', ':app:assembleDebug', ':app:assembleRelease', ':app:assembleDebugAndroidTest') `
  -RunName 'android-bbf-reproduction-01' -SignRelease
```

预检须确认新联接目标、184输入冻结摘要以及本轮没有设备ec。签名使用既有本地候选身份，DPAPI密码只在RAM/进程环境使用，不输出、不落盘、不新建身份。首次新目录约5–15分钟，热缓存较短。受限环境无法连接本地daemon时按同入口提升，不绕过实际拒绝。成功要求exit0、测试/分类/70%门槛/Lint/构建结果和严格载荷核验都成立；失败保留新轮日志，停止依赖该轮的交付，不降低标准。

## 当前 bbf 构建结果

本轮证据为 `evidence/engineering/android-bbf-final-01/`，构建4分11秒、161任务全部实际执行，包装器PID93156已返回exit0。源码前后及校验时184输入完全相同。

| 本轮项目 | 实际结果 |
|---|---|
| JVM真正重跑 | 107通过、1条件跳过、0失败/错误 |
| 跳过原因 | HistoryModelsTest：Windows宿主无创建symlink特权，原条件测试保留 |
| 核心LINE | 802/968=82.85%，70%门槛通过 |
| 分类 | core26+Android30=56个Kotlin源恰好一次，核心类型全部解析 |
| Android生命周期/UI/桥接前驱 | 6/3229=0.1858%，JVM-only、设备ec=0 |
| LintDebug / LintRelease | 各0错误、41警告，完整XML/HTML归档 |
| Debug / 本地候选签名Release / AndroidTest | 构建及本轮严格核验全部通过 |

当前包均在本轮新目录的 `candidate-*` 子目录：

| 包 | 字节 | SHA-256 |
|---|---:|---|
| `candidate-debug/SeeTouch-1.6.0-rc.1-debug.apk` | 117756142 | `140bbd13d08b2f414c8f517d492e5b1733296deb65319d882711fd4bd00c1326` |
| `candidate-release/SeeTouch-1.6.0-rc.1-release.apk` | 87977981 | `73dc3cca2e0f5fc8ccc2071814abba2a7f0c6ea6f6d7879d010d17373de3c2a8` |
| `candidate-androidTest/app-debug-androidTest.apk` | 1592973 | `3338a1961324891fbb5856fd0c0af3a40b1ac0ddc7416af7971488c0293fa5d5` |

Debug/Release均为1.6.0-rc.1/code8，含arm64-v8a/x86_64；Release非debuggable。两包逐项验证184项来源、实际84份Python模块递归字节码、11份运行资源、CRC、manifest和官方apksigner结果。完整source_inputs在各候选manifest.json，综合结果在apk-verification.json。Debug/test证书为ef313e446f4213a21c8ff70aa3fbe0d4b00ed05bf77a3bf06e7e1ac1bb428d4e；Release是既有本地候选证书25fca2ca20e5f8ed27c67e891f668b1fe6988555447d9b669513ef2d65154a74。

AndroidTest本轮compile/package真实执行，SHA与历史相同；当前测试源码集合、runner、target、同Debug证书和DEX声明类的核验收据独立保留。没有使用旧源构建产物或旧成绩。

新生命周期JVM-only前驱XML：`android-bbf-final-01/reports/jacoco/androidLifecycleCoverageReport/androidLifecycleCoverageReport.xml`；HTML为其同目录`html/index.html`。核心XML另在`reports/jacoco/coreCoverageReport/coreCoverageReport.xml`。本轮21份新设备数据已汇总为下节独立报告，JVM-only前驱仍保留；旧2297合并值719/3132仅属历史。

三包绝对路径/完整SHA与后续设备边界见同轮DEVICE_HANDOFF.md；post-verification.json记录两轮零漂移和当前184输入摘要。没有改上游测试、生产源、Gradle或门槛，只更新本说明及工程证据/交接。

## 严格来源与 CI unsigned 验证

新核验器为 `evidence/engineering/verify-apks-bbf.py`，对当前成功构建收据、184冻结清单、实际递归Python字节码/资源、manifest版本、双ABI、ZIP CRC和官方apksigner结果逐项核对，另校验AndroidTest的目标/runner/同Debug证书及探针源码集合。候选只保存到本轮新目录；旧2297候选不复用。

GitLab当前内联unsigned checker将原样提取到新 `bbf` 轮次实际执行，检查精确来源/实际载荷/CRC/版本/双ABI/非debuggable。宿主CI release本来就不消费发布身份，unsigned必须明确 `signature_verified=false`；签名候选另存，两者不混淆。此本地验证不等于真实GitLab/GitHub流水线通过。


当前unsigned入口已完成：`evidence/engineering/android-bbf-ci-unsigned-final-01/` 构建15秒、60任务（9执行/51UP-TO-DATE），PID36296返回exit0。`run-unsigned-ci-check-bbf.py` 原样提取当前GitLab内联Python并实际运行exit0，精确来源/84模块/11资源/CRC/版本/双ABI/非debuggable均通过；`signature_verified=false`。独立保存的unsigned APK为`candidate-unsigned/SeeTouch-1.6.0-rc.1-unsigned-ci-release.apk`，87969789字节，SHA256 `4e0affc3132d14135311d9b35aefa7cf5fdf6baafc796d94335a1f6816b14b47`。命令、内联代码与配置摘要、实际子进程PID及结果在unsigned-ci-verification-run.json；没有将其写成真实平台CI通过。

## 当前 bbf 设备覆盖合并结果

新目录 `evidence/engineering/android-bbf-device-coverage-final-01/` 只使用 `coverage-manifest-bbf28825.json` 的bbf-recovery-01成功21ec，加本轮既有1份JVMexec。base/source、184输入、app/test、strict verification、12份probe和每份ec原件/副本大小/SHA均已核对。实际Gradle executionData恰好22份；159份类文件与全部执行数据在报告前后摘要一致，无class/data不匹配警告，源184输入和三APK未漂移。

| 范围 | 覆盖行 / 总行 | LINE |
|---|---:|---:|
| 业务核心（JVM） | 802 / 968 | 82.85% |
| Android生命周期/UI/桥接（当前21ec＋JVM） | 717 / 3229 | 22.21% |
| 其中DeviceBridge.kt | 21 / 53 | 39.62% |

XML：`reports/jacoco/androidLifecycleCoverageReport/androidLifecycleCoverageReport.xml`，SHA256 `0fa6019a973a8918e214a4ad7c107d0c0a53946771c370135912882f30aafb5f`；HTML：同目录`html/index.html`，SHA256 `7852b2b242ec0c1189dcce706c968ac5415265f2faa2b40846222111aa9bca78`。实际输入/类文件清单为`gradle-actual-report-inputs.json`（SHA256 `e62a35b762e2724a34ae03d8eae8868f9e5cd4f868ecf0122c9ef62ffa1f83f5`），预检与最终核验为`resume-preflight.json`、`final-verification.json`，上述相对路径以新合并目录为起点。

仅现有分类/报告执行，19秒，2executed/33UP-TO-DATE；JVM/编译UP-TO-DATE，无APK/设备/CI重跑，包装器PID82032已exit0。JVM-only前驱6/3229的XML/HTML仍保存在android-bbf-final-01，不覆盖；核心802/968与Android分母3229分开，不改70%标准。

本结果是API34模拟器合成恢复探针覆盖，不能代替完整业务/物理设备或性能验收。设备冷启动9.625/8.500/8.547秒是含采集开销的观测上界，P95上界9.5172秒、PR-07均inconclusive；本方向不把它写成性能通过。总控验证JSON及其他总入口由总控维护，本方向只更新本页与工程交接。
