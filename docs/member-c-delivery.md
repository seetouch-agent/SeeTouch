# SeeTouch 执行中交互与安全控制：本地交付说明

魏余昊｜成员 C｜2026-10-24

代码基线：`15873bf`。开发分支：`feature/c-interaction-safety`。依据接收的 SRS v2；本说明区分继承能力、新增修改和验证边界。当前为本地候选版本，尚未推送或经团队集成验收。

### 2026-10-26 复核补充

已补结构化凭据字段和跨字段回显的脱敏，先收集完整对象中的凭据再统一处理，保留普通数值指标和布尔字段。新增 3 项 Python、1 项 JVM 回归后，全量结果为 **Python 275 项通过、JVM 45 项通过**，安全子集 **63 项通过**，Debug APK 构建成功。下方 10 月 24 日结果保留为历史记录。

同日远程 main 已更新到 `3746873`（Harness v2 与 LONG_PRESS）。本地仍基于 `15873bf`，有 5 个重叠文件，其中 Runner 和 PC 设备控制器有文本冲突，尚未合并或宣称完成最新主线集成。适配时须检查最终校准目标、结构化观测和固定输入的安全与脱敏边界。

## 1 本次完成的修改

1. 敏感判断移到执行时目标。原指令不含“发送”“支付”等词，也会检查实际动作；使用目标节点、动作说明及必要的界面说明，记录判断来源。覆盖费用、发送发布、删除、安全设置、权限、安装卸载等类别。普通搜索、返回和浏览不因页面其他位置有支付按钮而一律被拦截。
2. 移除 Web 调试器自动批准。加入真实确认、追问和接管卡片；展示当前确认对应的截图、目标、后果与倒计时，默认聚焦拒绝。回复绑定连接与交互编号，一次消费；其他连接、过期回复和重复点击不能批准。断连终止；同意后发现节点上下文变化则重新观察，不执行旧动作。
3. 所有 Android 确认设置按默认 60 秒、范围 30～300 秒读取和校验；Web 入口同样校验范围。确认拒绝或超时不执行待确认动作。
4. Web 暂停、继续和终止接入已有 `ExecutionControl`，暂停期间保留晚到预测但不执行，继续重新观察。开始执行前终止也会产生终态记录。没有再建立一套执行引擎。
5. Android 回答与确认方法必须提供当前交互编号；保留原有通知、悬浮窗和 App 三入口、`ConfirmationGate` 及 `TaskControl`。自动设备入口拒绝操作 SeeTouch 自身或通知控制窗口；较慢的凭据节点扫描移出派发锁，避免阻塞暂停请求。
6. 指令包含显式凭据时，在首次截图和模型请求前要求接管；模型提出凭据 TYPE 时替换为接管。PC 设备适配器补充截图前的密码、验证码、登录、生物识别和人机验证节点检测。Android 节点输出不暴露密码字段文本。
7. 新增文本脱敏，覆盖任务指令、回答上下文、步骤、交互事件、总结、已有结果存储、最近指令、通知摘要以及工作线程 SDK 诊断日志。事件写入增加锁，避免控制线程与执行线程并发写坏 JSONL。继续复用现有存储，未另建数据库。
8. 增加回归测试、明确标记 Mock 的演示程序及浏览器检查脚本。Socket.IO 4.7.5 改为本地静态文件，附 MIT 许可；确认和回答不再依赖外部 CDN。

## 2 需求对应与继承边界

| 需求 | 已有实现与本次增量 | 验证方式 |
| --- | --- | --- |
| FR-INT-01 | 继承可拖动进度窗、最近 5 步和隐藏握手；本次保持其接口 | 原有 JVM 进度与悬浮门控测试；物理截图与拖动待真机 |
| FR-INT-02 | 继承 Android 控制轮次；修补 Web 中途暂停、停止前未执行的终态与本地控制事件 | Python 竞态、Socket 集成、JVM 派发与暂停测试 |
| FR-INT-03 | 继承 Android 选项、文字及语音草稿；新增 Web 问答、5 分钟无答暂停和过期实例处理 | 可注入短时限的 Mock 测试；浏览器选项回答；系统语音待真机 |
| FR-INT-04 | 继承 Android 自动及主动接管；补 PC 交互、节点检测与显式凭据指令处理 | 接管期间截图和模型计数、恢复重新观察；设备界面检测待真机 |
| FR-SEC-01/02 | 替换任务关键词前置条件，增加执行目标节点与来源记录 | 敏感类别正例、普通动作反例、偏离按钮中心的点击 |
| FR-SEC-03 | 真实用户确认、编号必填、连接隔离、逐次确认、超时范围、界面变化失效和自身窗口防操作 | Python、Socket、浏览器及 JVM 测试；跨 Android 三入口联测待真机 |
| FR-SEC-06 | 凭据 TYPE 转接管；上下文、写盘、通知与日志脱敏 | 文本与 JSON 结构验证、日志异常验证、Mock 输入拦截、JVM 存储边界 |
| IR-04/05 | 继承移动端卡片及通知；补浏览器卡片。通知仅显示脱敏指令摘要与状态，不放截图、问答或界面摘要 | 浏览器截图、默认焦点、通知 JVM 测试；通知时延待真机 |

本次主要入口：`seetouch/safety/guard.py`、`privacy.py`，`core/runner.py`、`control.py`、`session.py`，`debugger/interaction.py` 和调试页面；Android 增量集中在 `task/CredentialPrivacy.kt`、`TaskController.kt`、设置、通知及设备派发屏障。

## 3 公共接口的最小变化

- 组长 / B：`Guard.needs_confirmation(task, out, *, ui_context="")` 增加可选当前节点上下文。已有 `Runner` 负责传入。`RiskAssessment` 给出 required/source/reason；用户批准与风险判定仍分开。
- A / C：Android `submitAnswer(answer, id)`、`respondToConfirmation(approved, id)` 的编号不再可省略；现有全部调用点已经传入编号。设置范围统一为 30～300 秒。
- B：增加可选 `AndroidController.takeover_reason()`，沿用 Runner 已有检测钩子。自动截图、手势和输入入口增加自身窗口保护；HOME / BACK 保持既有导航用途。
- D：保持现有 JSON 字段和文件布局，在既有写入边界脱敏；增加 `risk_source`、`risk_reason`、`confirmation_invalidated`、`credential_instruction_blocked` 等事件信息。控制记录仍使用 UTC Unix 时间。
- E：新增 Python / JVM 测试和浏览器检查脚本；没有修改共享 CI、数据库、设备动作枚举或模型供应商协议。

涉及 A、B、D 的这些最小差异须在合入前一同审阅。本说明不代表其他负责人已确认接口。

## 4 如何运行

在仓库根目录建立虚拟环境并安装 `.[dev,debugger]`；Windows 使用 UTF-8 模式运行现有中文日志测试：

```powershell
$env:PYTHONUTF8 = '1'
.venv\Scripts\python.exe -m pytest tests -q
.venv\Scripts\python.exe -m ruff check seetouch
git diff --check
```

界面与安全控制的 Mock 演示：

```powershell
.venv\Scripts\python.exe -m scripts.demo_member_c --port 5056
```

打开 `http://127.0.0.1:5056/`，输入任意普通演示指令并点击 Run，依次回答追问、完成手动接管、选择允许或拒绝。该程序使用固定 Mock 动作验证交互，**不作为真实模型、真实手机或业务成功的证据**。正式入口仍为原有 `seetouch debug`，需要实际设备及模型配置。

浏览器检查使用 Playwright：

```powershell
# NODE_PATH 指向本机已有 Playwright 包；也可自行安装该开发依赖。
$env:MEMBER_C_BROWSER_CHANNEL = 'msedge' # 未设置时使用 Playwright Chromium
node scripts/check_member_c_ui.cjs <仓库外证据目录>
```

Android 继续使用原有 Gradle 工程，需要 JDK 21、SDK 36.1、Build Tools 36.0.0 和 Python 3.12。Windows 的中文路径可能使 Gradle 测试工作进程找不到已编译类；本机采用临时 SUBST 盘符指向同一检出后构建，结束移除映射，未复制代码或修改项目路径约定。

## 5 验证与交付限制

2026-10-24 的测试计数、三轮安全回归、构建记录、APK 哈希和浏览器截图集中在个人工作区的本轮验证报告。它们基于该日工作树；不把基线提交的旧报告当作本轮结果。

实际结果：Python 全套 **272 项通过**；安全 / 交互子集三轮各 **60 项通过**；JVM **44 项通过，0 失败 / 错误**；浏览器 Mock 流程通过；最终 Debug APK 构建成功。新增部分为 46 个展开后的 Python 测试实例与 5 个 JVM 测试，其余属于继承回归。Ruff、JS 语法与 diff 空白检查通过。

本地 APK SHA256：`b8b7ae1252cf839c1abba09d2667b33fecd1f20ab4cc0198382a536cfe4816e9`。提供队友核查时，可一并附本轮 JUnit XML、浏览器结果与源码增量清单；本机完整路径不作为公共构建配置。

- Python 与 JVM 单测、Socket 集成、浏览器交互检查和 Debug APK 构建可在本地重复运行。
- 尚未执行真实手机上的系统语音、旋转、后台通知、悬浮组件遮挡、锁屏 / 来电，以及 PR-04/05/06 的实际时延验收；这些需要与 A、B、E 联合完成。
- 敏感判断使用节点标签和动作说明，仍需补测自绘控件、模糊目标及节点缺失的应用。文本脱敏不是任意字符串的秘密识别器，也不修改图片像素；图像凭据保护依赖截图前接管。新代码不会清理历史版本已保存的数据。
- 原有模型密钥存储、诊断 Activity 及其他组员负责的黑名单、异常恢复、历史导出和发布 CI 不在本轮改动范围。本次不宣称 SRS 全系统已验收。
- 未创建 GitLab Issue、提交、MR 或远程推送；个人贡献以本地增量和验证证据列示，继承功能另列。
