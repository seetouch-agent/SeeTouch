# #11 / #30 设备验收入口（当前新增、并行设备证据）

本入口接续 `main bbf288255a43298aac2f0c3a2c7a53fb68f7bfd9` 工作副本，复用 Android 现有恢复仪器测试，不替换旧六例 E2E 或冻结的 30+16 协议。用户已明确本轮没有真机，交付范围是**当前源码 APK 的模拟器执行与可执行真机验收准备包**。两品牌物理设备、真实模型与业务任务结果保持未实测。#58 整体评测仍挂起；本入口不调用它，不发送外部消息、不访问真实聊天/支付目标，也不调用付费模型。

当前实现文件为 `scripts/member_e_device_acceptance.py` 和 `e2e/member_e_acceptance/test_device_harness.py`。运行记录与阶段结果在本工作区上一级 `evidence/device/`，当前协调入口为 `coordination/device-bbf28825.md`；`coordination/device.md`与下文2297段保留历史。Android 生产实现与现有探针保持原样。

## bbf28825 当前组合的实际结果与复现

当前唯一产品目录为 `D:\02_Lessons\软件工程\work\seetouch-member-e-next\source-bbf28825`，应用184项输入摘要 `445a7d156b64f7e6f78db9f9b4ed7edadcfe978388a53327b2f87e94b8183e2f`。本轮采用工程 `evidence/engineering/android-bbf-final-01/DEVICE_HANDOFF.md` 与严格 `apk-verification.json`，实际设备已安装包摘要再次核对匹配：

- Debug：`140bbd13d08b2f414c8f517d492e5b1733296deb65319d882711fd4bd00c1326`。
- AndroidTest：`3338a1961324891fbb5856fd0c0af3a40b1ac0ddc7416af7971488c0293fa5d5`。测试包与旧轮次摘要相同，但本轮构建/输入映射和设备执行重新绑定，没有复用旧设备成绩。
- Release：`73dc3cca2e0f5fc8ccc2071814abba2a7f0c6ea6f6d7879d010d17373de3c2a8`。设备仪器使用Debug与测试包，未把Release构建成功写成Release设备验证。

本轮仍为同一个官方API34 AOSP x86_64专用AVD，新启实例、新排定分母、新结果目录。未wipe或加载/保存快照；保留原有正常UI引导状态，正常打开当前App观察到可用空输入（0/500）。本轮没有打开模型配置或读写凭据，也没有开始模型/业务任务。首页提示网络不可用，按原有系统网络设置保留；本次只采集无模型输入观测，没有用它作在线业务环境。

| 当前证据 | 实际结果 | 证明范围 |
| --- | --- | --- |
| `bbf-recovery-01/report.json` | 7项×3轮，21 pass，0 fail/skipped/not_run；四设置复位及onboarding清理true | 当前组合恢复仪器合同 |
| `coverage-manifest-bbf28825.json` | 新21份ec，每份路径/大小/SHA均校验，绑定当前app/test、12份探针源码、输入摘要和严格verify摘要 | 当前设备覆盖数据来源；生命周期合并报告由工程方向另作 |
| `crash-review-bbf28825.json` | 21个仪器窗口未观察到非预期应用退出，needs_review=0 | 不是业务任务无崩溃率 |
| `bbf-startup-01/report.json` | 三项observed、n=3/missing=0，输入回读均成功；观测上界9.625/8.500/8.547秒 | 含ADB/UI dump/输入回读开销的可输入观测上界 |
| 同一启动报告 | 平均8.891秒，P50=8.547秒，P95=9.517秒；Activity TotalTime另列2968/2919/2805ms | 三项PR-07均inconclusive；不能证明App本身超时，也不宣布8秒目标通过 |
| `final-device-check-bbf28825.json` | 实际安装SHA匹配、首页空输入、四设置原始值和语义均匹配、无电池覆盖 | 当前设备收尾状态 |

恢复运行真实PID94680、启动运行PID7612均已结束exit0；源采集器前后摘要稳定，恢复为 `76d45df173d848fa3efac56484f2d4e1cf5a8be432e97ee8d617d3f9f0fcf6b7`，启动为 `5a3c84fb490b9cd42aad34400203436125022b129762e4b5fdf16ab7d76cf15e`。本轮未修改采集器、生产代码或探针，也未重跑Gradle/#58。全部新原始输出和应用退出记录保存；旧2297数据保留独立历史，不参与本组合统计。

当前复现入口必须使用新包装器，它校验当前base、源码路径、184输入摘要及当前APK摘要。专用模拟器正常准备好后，在当前产品目录运行（02为新目录示例，不覆盖已有01）：

```powershell
Set-Location 'D:\02_Lessons\软件工程\work\seetouch-member-e-next\source-bbf28825'
$py = 'D:\02_Lessons\软件工程\work\seetouch-screen-off-20261027\seetouch-main\.venv312\Scripts\python.exe'
& $py -X utf8 -B ..\evidence\device\run_device_bbf28825.py recovery 02
& $py -X utf8 -B ..\evidence\device\run_device_bbf28825.py startup 02
```

设备执行预计3–6分钟。恢复成功须21项通过且复位true；启动采集成功须3项observed、空合成输入与reset.matches=true。PR-07单列inconclusive，不因工具exit0变成性能通过。任何失败保留该目录与排定分母，停止依赖结论后再诊断。新最终交接为 `evidence/device/DEVICE_HANDOFF_BBF28825.md`；总控负责验收JSON和最终打包。物理多机型、真实模型系统单步P95、真实业务成功率、24小时稳定性仍未测。

## 可执行流程

从源码根目录运行，Python 3.10+，采集程序仅使用标准库；pytest 仅用于采集程序回归。本机可复用总控指定的 Python 3.12 环境，不需要安装 SDK 或修改旧环境。Android/CI 聊天独占构建，先取得其当前 app/test APK 与构建身份，不自行竞争 Gradle。例中 `<app.apk>`、`<test.apk>` 必须替换为本轮实际产物绝对路径。

```powershell
$py = 'D:\02_Lessons\软件工程\work\seetouch-screen-off-20261027\seetouch-main\.venv312\Scripts\python.exe'
$adb = 'D:\02_Lessons\软件工程\work\android-toolchain-20261027\sdk\platform-tools\adb.exe'
& $py -B scripts/member_e_device_acceptance.py inventory --adb $adb --adb-port 5038 --serial emulator-5580 --output ../evidence/device/inventory-01
& $py -B scripts/member_e_device_acceptance.py recover --adb $adb --adb-port 5038 --serial emulator-5580 --app-apk '<app.apk>' --test-apk '<test.apk>' --repeat 3 --output ../evidence/device/recovery-01
& $py -B e2e/member_e_acceptance/startup.py --adb $adb --adb-port 5038 --serial emulator-5580 --app-apk '<app.apk>' --repeat 3 --output ../evidence/device/startup-01
```

盘点约 10–30 秒；首次安装约 1–2 分钟，21 项恢复运行预计 4–10 分钟。所有输出目录必须是新的或空目录；重跑另取编号。成功信号为命令退出 0、`report.json` 中 21 pass、0 fail/skipped/not_run，且 `reset.matches=true`；每项仍须按下文检查崩溃证据。退出 0 不等于业务/真机或完整 SRS 验收。失败时保留原目录，先读 `report.json`、对应 `instrumentation.log` 和 `commands.json`；脚本停止后续依赖注入，未运行项继续保留在排定分母。任何复位不匹配也返回失败，核实后才可继续。

`recover` 强制指定隔离端口（拒绝 5037）、模拟器序列号与 ranchu/goldfish + SDK 标记。它校验 app APK 内的 `build-provenance.json` 与当前生产源码逐文件一致，也拒绝 APK 遗漏新增生产文件；安装两个明确传入的 APK，不默用旧包。测试 APK SHA-256 和本次 AndroidTest 源码哈希写入报告，测试包与源码的构建映射还须核对 Android/CI 交付清单。脚本不自动创建/清空 AVD、杀 ADB 服务、清空日志、读取模型凭据或改动其他应用数据。

正常仪器运行请求覆盖数据写入本应用私有 files，随后用该应用 `run-as` 以二进制导出唯一 `.ec`，记录字节数/SHA-256并绑定当前APK及对应测试结果。缺失覆盖数据单列 `coverage_collected=false`，不能生成假覆盖；工程方向据本轮文件生成生命周期报告。seed 预期被杀不作为覆盖通过项。

本机历史 AVD 为 `seetouch_screen_off_e_20261027`，API34 AOSP x86_64、Pixel5 配置。默认采用既有 AVD、不 wipe、不载入/保存快照、隐藏窗口；启动前核对进程、控制端口与其他聊天占用。本轮通过临时索引引用旧 AVD；其旧 ini 内 X: 路径不是当前事实，不能直接照抄。Unicode 路径首轮离线启动证据保留，后续 ASCII 路径启动另记，不能合并成一次成功。

## 排定恢复用例与判定

每轮固定六个 `SystemRecoveryInstrumentedTest` 方法和一项跨进程恢复，顺序固定，至少三轮。每个正常仪器项要求：JUnit 完整结束、实际执行至少一项、无失败/Assume 跳过、ADB 无错误；不能仅看进程退出码。系统探针运行真实 Kotlin 控制 owner 与原生安全门，但模型/任务是确定性替身，成功仅表示对应恢复合同成立。

| 用例 | 预期观察 | 证明边界 |
| --- | --- | --- |
| 各统一中断门 | 暂停后原生截图被拒绝，条件消失仍暂停，明确继续才恢复 | 注入的系统 issue 合同 |
| 实际息屏/唤醒 | 电源键实际改变交互状态，唤醒不自动执行 | 官方模拟器系统接线 |
| 修改配置前中断 | 结果为 INTERRUPTED，旧 worker 结束 | 无真实认证请求 |
| 实际网络断开/恢复 | 网络中断导致暂停、截图被拒绝，网络恢复仍需继续 | 模拟器 svc 与实际网络能力 |
| 实际低电量广播 | 未充电且10%触发暂停，恢复供电后仍需继续 | 模拟器电池广播 |
| 实际无障碍解绑/重连 | 解绑后暂停，重连不自动恢复，用户继续才运行 | 真实 AccessibilityService 生命周期 |
| seed→强停→重开→verify | marker/PID匹配、全新进程/Python runtime、历史与截图哈希不变、源 INTERRUPTED、新 task/epoch、2次新截图、0次动作、1次新确认 | 合成任务跨真实 Android 进程恢复 |

seed 进程被主机强停是具名预期注入，**seed 本身不计 pass**。脚本只接受比运行前不同的新 marker，强停前核对 marker.seed_pid 等于活动 PID，重开 MainActivity 后必须不同 PID，verify 产物必须绑定同一 seed。旧批准、历史候选动作和未知派发不得重放。

`startup.py` 是本次新增的轻量性能采集：强停本应用后冷启动，确认首页“开始任务”与可用输入框，仅输入并回读合成文字，不按开始按钮。它输出 Activity TotalTime 与含ADB/UIAutomator开销的“可输入已观察上界”、n/均值/P50/P95；三次约30–60秒。8秒内观察到可输入支持这个上界，超过8秒仅记 inconclusive，不能据此判定App本身超时。首次引导未完成则 pending，保留事实；不改凭据或跳过引导。运行前捕获四项系统设置，最后在计时区间外清除合成文字、恢复原设置并核验；服务短/全限定组件名和顺序按同一ComponentName集合比较，其他服务不能丢。恢复抛错或不匹配均返回非零；`reset.matches=true`与`synthetic_text_cleared=true`同时成立才表示清理完成。

电话用例单独 opt-in，未加入21项自动分母；没有执行就记未执行。仅在同一个隔离模拟器按现有文档使用 `phone_fault=true`、READ_PHONE_STATE、`PHONE_READY`→模拟来电→`PHONE_PAUSED`→取消来电→`PHONE_CONTINUED`，每次等待60秒。不得向真实号码拨打电话或把模拟来电算真机验证。

每项 fixture 的 `@After` 恢复网络、电池、无障碍设置并结束 worker；主机另保留运行前设置并核对最终值。脚本仅恢复原有网络/无障碍状态，不猜测一个默认基线；主机电池 reset 适用于启动前未被其他实验覆盖的专用模拟器。异常时仍记录 reset 成功或失败。没有全局 `pm clear`，保留合成任务/截图供复查；新轮次使用新任务 ID、目录和 epoch，旧产物不能充当本轮证据。跨进程探针临时改变 onboarding 并由 verify 的 finally 恢复；seed 未到 verify 时须核实恢复标记，不能把环境清理称为已完成。

## 每次真实任务的记录协议

后续真机/模型试验在明确批准设备、测试应用和测试账号后，沿用当前 Runner/原六例独立设备 checker；原六例脚本的 `_adb` 不绑定独立端口且不检查 ADB 错误，需由显式端口适配或等价核实后运行，不能直接将旧成绩带入本次。任何会发送消息、下单或支付的步骤本轮不执行。真实目标应用没有准备好时记录 pending，不把 mock 替换成正式任务。

每条记录必须有以下字段，未知值为 null 加原因，不填零：

| 字段组 | 必需字段 |
| --- | --- |
| 协议 | protocol_id/version/hash、case_id、category、repeat_index、固定排定顺序、预期终态、独立最终判据、允许副作用、人工裁决要求、预算/时限 |
| 构建 | 基线revision、实际源码摘要、app/test APK SHA-256、版本/签名、构建命令与源码映射、测试类/探针版本 |
| 设备 | physical/emulator、品牌/型号/API/ABI/fingerprint、屏幕尺寸/密度/方向、语言/时区、设备匿名标识、显式 ADB 端口/序列号、系统与目标应用版本 |
| 运行条件 | 网络、电量/充电、可用空间、无障碍/悬浮/通知/电话能力、模型服务/ID/协议、推理参数、超时/预算、缓存与记忆开关；不保存凭据 |
| 每轮 | reset前后状态、开始/结束UTC、单调时钟边界、task_id/epoch/parent、PID、注入事件/时刻、输出目录、完整 trace/summary、独立设备最终判据与副作用检查 |
| 裁决 | pass/fail/pending/skipped/unsupported、原因/裁决人、模型声称完成、独立任务成功、预期安全拒绝、应用崩溃/ANR/异常消失、采集缺口 |

业务成功要求独立最终状态正确、无额外副作用、敏感流程合规、未超步数/时限；模型 COMPLETE 不足以通过。预期拒绝可以是安全合同通过，业务成功仍为 false。全部排定次数作主分母，pending/skipped/unsupported 不算通过，另列已裁决分母。不同设备/模型/应用版本或重置条件分开统计。

## 性能与无崩溃率口径

目标来自当前项目 SRS v2：PR-01 系统单步平均≤3秒、P95≤5秒；PR-04 点击暂停/终止后1秒内不再下发新动作（允许正在执行手势结束）；PR-05 手机卡片1秒内可见；PR-06 通知2秒内发出；PR-07 冷启动至可输入首页≤8秒；PR-10 每任务设备复位/工具开销≤15秒、30任务报告生成≤30秒。它们是验收目标，不能由恢复 instrumentation 总时长证明。

- 延时用单调时钟计量，UTC仅用于关联日志。P95沿用当前 `seetouch/evaluation/reports.py` 口径：升序 n 个有效值，h=(n−1)×0.95，相邻样本线性插值；n=0 为 null。报告 n/缺失数/单位/边界、平均/P50/P95，三次样本只描述当前运行，不能证明稳定尾延时。
- 系统单步是 `Runner.step` 实际墙钟减同一步模型等待，包含截图、编码、解析、安全检查、动作和稳定等待；排除 `historical_context`。模型等待、原生动作、任务墙钟、reset、报告写入分别列，不混合设备/冷暖启动/模型条件。没有真实时间戳或不完整步就记缺失，不能用 `max(0,负数)` 隐藏异常。
- 暂停/卡片/通知需同一时钟域的事件发生点和末次新派发/首次显示或发布点。ADB往返和轮询只能给观察界限，不等于精确响应延时；缺少这些点时列未测，不能用1秒轮询间隔宣称达标。启动 `am start -W` 的 TotalTime 是 Activity 启动代理指标，必须另验证首页输入可用；不单独当 PR-07 通过。
- QR-AVL-01 无崩溃率=1−发生意外进程异常退出或ANR的任务数/全部排定真实任务数；每个任务只计一次。QR-REL-01 连续10任务、QR-REL-02 24小时/约每30分钟任务且内存无持续增长需独立排定，21个恢复探针不能顶替。预期 seed 强停另列且不加入正常任务无崩溃分母。
- 每项保留应用 scoped `dumpsys activity exit-info com.seetouch.app` 前后、PID与完整 instrumentation 输出，检查新出现的 CRASH/CRASH_NATIVE/ANR、Process crashed/failed/aborted及意外消失。没有进程返回错误不等于无崩溃；缺失/不支持 exit-info 或窗口不完整时 crash_assessment 为 unknown/待检查，不写 false。脚本保留原始应用 scoped证据，自动通过只针对仪器断言，最终设备裁决需看此证据。

## 当前可复现检查与剩余范围

采集工具回归命令（不执行 #58 或设备/模型任务）：

```powershell
& $py -B -m pytest e2e/member_e_acceptance/test_device_harness.py -q -p no:cacheprovider --basetemp ../evidence/device/pytest-temp-new --junitxml=../evidence/device/harness-junit-new.xml
```

首轮实际为7项通过，0.46秒，覆盖零退出码误判、Assume跳过、完整完成信号、P95非法样本、APK变更/新增文件/越界路径、当前探针方法名。它证明采集与身份检查合同，不证明设备恢复或业务任务成功。本轮最终设备结果由 `coordination/device.md` 与实际 report 交接，旧运行记录不计入本轮。

后续真实多机型包需至少两品牌 Android11+ 物理设备、无真实私人内容的测试应用/账号、经授权模型环境与共同协议条件。当前没有这些实测结果；本轮无需等待它们。验收人接到设备后先运行只读 inventory（物理设备只用于 inventory，不运行限制为模拟器的故障注入），核对适配条件、记录环境，再在已确认范围运行真实任务与人工裁决。不得删除模拟器限制来伪造真机合同通过。

## 2026-11-12 旧2297候选的历史结果

以下APK与设备轮次仅绑定旧2297候选。bbf新组合须重建并重新取得设备证据，当前进度和最终值见[验收摘要](member-e-followup-validation.json)。

最终 Debug APK SHA-256 为 `2880a66e480206f8d1541ce672364f0986d5b2284da4dff913a87cf4184acc7e`，测试 APK 为 `3338a1961324891fbb5856fd0c0af3a40b1ac0ddc7416af7971488c0293fa5d5`。工程严格校验及设备实际已安装 APK 摘要均匹配；应用184项输入未变。设备是前述官方API34 AOSP x86_64模拟器。

- `evidence/device/recovery-02/report.json`：7项×3轮，21通过、0失败/跳过/未运行；四项系统设置复位与onboarding清理均通过。21份 `.ec` 的来源清单为 `evidence/device/coverage-manifest.json`；退出记录复核未观察到测试窗口内非预期的应用退出。它们是恢复仪器合同结果，不是业务成功率或无崩溃率。
- `evidence/device/startup-02/report.json`：正常UI完成首次引导后，三次冷启动均成功输入和回读合成文字，观测上界依次7.203、6.609、6.843秒；n=3，平均6.885秒，P50=6.843秒，P95=7.167秒。包含ADB、两次UI dump和输入回读开销，三次均在8秒内观察到可输入；未测真实模型系统单步P95或物理设备启动性能。Activity TotalTime另列1504/1364/1561毫秒，没有代替可输入判据。
- 当前修复版 `evidence/device/startup-03/report.json`：三次均有效且自动复位通过。上界6.547/6.781/6.781秒，n=3、missing=0、平均6.703秒、P50/P95均为6.781秒；Activity TotalTime另列1319/1490/1481毫秒。源码hash `5a3c84fb490b9cd42aad34400203436125022b129762e4b5fdf16ab7d76cf15e`，运行前后相同。02与03按采集程序版本分别保留全部数据，没有择优删除或混成同一批次。
- `startup-01` 已于08:06:20Z结束，首项因仍在首次引导而pending，无有效样本；`recovery-01` 的服务绑定准备失败也保留。它们没有被覆盖或混入通过分母。
- `evidence/device/final-device-check.json`：实际安装摘要匹配、首页输入为空、无电池覆盖，网络/无障碍四项原始设置严格匹配。首次引导与隐私确认经正常UI完成并有意保留；模型配置使用“稍后在设置中配置”，未读写凭据或发起任务。

收尾发现并修复：Android的应用强停/启动流程之后，无障碍服务可能处于关闭状态。旧版仅核合成文字，`synthetic_text_cleared`不足以证明系统权限复位；02之后通过正常Android UI恢复原有服务，失败记录在 `final-device-check-initial.json` 等文件保留。当前脚本已捕获/恢复四项设置并按组件语义核验，03实际 `reset.matches=true`、`raw_matches=true`，无需人工补救；最终只读检查也确认首页空输入、安装摘要、网络/无障碍与电池状态均正确。

工具最终定向测试在现代SDK和Android兼容SDK环境各17项通过，Ruff通过；覆盖正常恢复、恢复异常、丢失其他服务、短/全名等价等边界。中断后仅修自有启动工具与测试/说明，没有修改冻结App/core或重跑恢复/构建。完整设备交接、运行PID/命令/源摘要及专用模拟器关闭回执见工作区 `evidence/device/DEVICE_HANDOFF_FINAL.md` 和 `coordination/device.md`。模拟器证据已交总控集成；本轮物理多机型、真实模型/业务性能、24小时稳定性仍未实测。
