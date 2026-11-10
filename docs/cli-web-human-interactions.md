# CLI / Web 追问与人工接管（#27）

对应 FR-INT-03、FR-INT-04；敏感确认仍遵循既有安全规则。复用 Runner、ExecutionControl、PinnedInputs 和同一 HumanInteraction 通道。

## CLI 用法

命令保持 `python -m seetouch run "任务" --reasoner openai`，无需新增交互开关。

| 当前请求 | 终端行为 | 输入 |
| --- | --- | --- |
| ASK_USER | 显示问题、选项，等待期间无后续截图/推理/动作 | 自由回答或选项序号；空回答重输；`/cancel` 终止 |
| TAKE_OVER | 显示原因，请用户在手机操作，不在终端输入密码/验证码 | 完成后 `/continue`；空行不会继续；`/cancel` 终止 |
| CONFIRM | 显示描述、动作、目标参数和后果 | `/allow` 只允许本次；`/deny` 拒绝并终止；`/cancel` 终止 |

追问默认5分钟未答转暂停，保留原问题。晚到的有效回答仍关联该问题并继续；不是任务完成，也不是确认超时。敏感确认默认60秒超时拒绝，普通 `y`、空行和模型文本不会被当作明确批准。接管没有自动“成功”，必须用户明确继续；继续后沿用 Runner 的重新观察流程。

回答由 Runner 经隐私处理写入 PinnedInputs 和 `user_answer` 事件，进入后续模型输入。多轮问题不另建答案缓存。密码、验证码类问题沿用现有保护逻辑转人工接管，手机上的手动操作内容不采集或记入问答。

终端需支持真实交互：重定向/管道在需要确认或追问时安全终止，不接受管道内容作授权。EOF、输入流错误、交互中的 Ctrl+C 均停止任务。其他执行阶段的 Ctrl+C 走既有停止检查点，保存终止摘要并返回130。Windows可用 Ctrl+Z，Unix可用 Ctrl+D结束输入；Windows使用Unicode按键轮询，Unix使用TTY/select。开始新问题会清除旧的未提交输入，避免过期确认文字成为下一轮回答。

## Web 用法

继承 #22 的本机认证：启动调试器，经自动打开的认证页进入。ASK_USER卡显示问题、选项和自由回答；确认提交才发送。TAKE_OVER卡说明原因，点击“已手动完成，重新观察并继续”才恢复；可随时终止。已有语音按钮仅填写草稿，不自动提交。

回复均绑定任务owner连接和服务端request ID。其他连接、已停止任务、旧卡片及失效授权不能继续任务。等待接管期间停止后续自动截图、推理和设备动作，不以界面隐藏代替执行控制。断线会停止所属任务，重连不会自动续跑旧任务。

## 实现与兼容

- 共享通道移至 `seetouch/core/interaction.py`；旧 `debugger.interaction.HumanInteraction` 保留兼容导入，既有Web调用不变。
- `cli/interaction.py` 负责终端显示、可轮询输入和命令翻译。等待线程只等待共享条件，不读取stdin；每次请求结束都join清理，不遗留阻塞读取线程。
- `cli/main.py` 将同一 ConsoleInteraction.request 接入 Runner.interaction 与 Guard.request_fn，并共享ExecutionControl。
- 非交互终端仍可运行不需要人参与的任务；一旦需要人，停止而非自动同意。`/cancel` 是保留命令。
- #27 分支基于 #22；合并顺序先 #22，后 #27。#45 不构成本项依赖。

## 验证

```bash
python -m pytest tests/unit/test_cli_human_flow.py tests/unit/test_debugger_human_flow.py tests/unit/test_c_safety_regression.py -q
python -m pytest tests -q
python -m ruff check seetouch tests/unit/test_cli_human_flow.py tests/unit/test_debugger_human_flow.py
```

CLI用例使用真实Runner配合Mock终端、设备和模型，覆盖入口接线、回答进入后续输入、连续问题、空答案、等待无操作、接管明确继续、追问超时晚答、拒绝/超时、EOF/Ctrl+C/流错误、非TTY、凭据问题转接管及模型阶段中断后的终止落盘。Web回归经真实认证交换，检查问题/选项、主人回复后继续、接管等待及其他连接拒绝、取消后无后续预测。

此文不将Mock通过等同于真实模型/手机完成任务；没有因此变更整组真机验收计划。

### 2026-11-05 本地验证结果

Python全量603项通过、1项跳过（Windows符号链接权限），96.52秒。包含CLI交互13项、Web交互11项与安全回归43项。Ruff和diff检查通过；Windows真实TTY选项输入冒烟通过。真实设备、真实模型、浏览器视觉验收未执行。
