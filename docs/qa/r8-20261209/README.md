# r8 跨应用任务修复与实包验收

本记录于 2026-12-09 补录已经实际完成的调试、修改、构建和测试。GitLab 新建 Issue、评论和提交均使用当前实际时间。设备日志时钟与主机时间存在八小时偏差，任务编号和原始时间字段保留原样，构建日期以主机构建记录为准。

过程汇总为 [#100](/tj-cs10102302-sw/g06/seetouch/-/issues/100)，代码审阅入口为 [!56](/tj-cs10102302-sw/g06/seetouch/-/merge_requests/56)。本轮由段翱华发起并组织，代码修改、集成和验证按下表关联。#90 的原实现来自 Yohan Wei 的 `61e62243`，移植提交保留原作者。梁诗博的既有 !54 已涉及部分 WebView 转场检查，本轮 #102 额外记录异步任务状态和扫描提交的一致性。

| 问题 | 记录 | 修复与验证 |
| --- | --- | --- |
| 允许跨应用动作后浮窗尚未交还 | #90 | 移植原有修复，验证实际授权按钮与一次派发 |
| 接管恢复后仅改措辞重复确认，动态页面使批准失效 | #99 | 等价摘要范围和原树有界复核，OPEN/CLICK 对照 |
| 未派发输入被当成未知结果，恢复后重复派发 | #101 | no_focused_input 与未知派发分开，拦截不确定动作重复 |
| 异步安全扫描跨控制状态提交 | #102 | generation/revision/状态守卫，完整树有界重查 |
| Passwords & accounts 脱敏污染检查点 | #103 | 英文词边界与自由文本存储边界，包内引擎重放 |
| 文件条目手势有回执但目录未打开 | #104 | grounded DocumentsUI 行的原生激活与执行前复核 |
| 误读圈速记录后清零重做 | #105 | 动态解释与明确要求保留记录时的 Reset 保护 |
| 英文系统无法解析中文应用名 | #106 | 读取已安装应用本地化名称，精确唯一匹配 |

## 版本与包

| 字段 | 值 |
| --- | --- |
| 版本 | `1.8.0-qa.90.99.r8`，versionCode 18 |
| 包名 | `com.seetouch.app` |
| APK 大小 | 118158562 字节 |
| APK SHA-256 | `c5fadabc1ffd17b03eb595bcfc6792112c435e9d1c125c4ee3715efd61678de6` |
| 源码基线 | v1.8.0 `6d85864d6c5d28c2004a63ac96d25995b3eb5b34` |
| 分支起点 | main `404d0439c32ee504b9ecaf4b3a78d07e0b66de18`，保留 README 后续更新 |

[下载实测 r8 APK](https://git.tongji.edu.cn/api/v4/projects/1650/packages/generic/seetouch-qa-r8/1.8.0-qa.90.99.r8/SeeTouch-1.8.0-qa.90.99.r8-debug.apk) · [GitLab 软件包与校验值](https://git.tongji.edu.cn/tj-cs10102302-sw/g06/seetouch/-/packages/104) · [软件包回读记录](apk-package.json)

相对 v1.8.0 的 33 项源码和测试文件已经回读。24 项字节一致，9 项仅由 GitLab 规范了 CRLF/LF，文本内容一致。详细结果见 [仓库源码核对](repository-source-verification.json)。[原始构建输入](verified-build-inputs.zip) 保留实测时 245 项输入的原始字节，[包内来源记录](evidence/dispatch-r8/build-provenance.json) 对应其中 192 项。原始输入校验与仓库源码核对分别保留。

下载实测 APK 后，可在 Python 3 中执行下列命令复核安装包、245 项构建输入和192项包内来源。预期输出三个字段的成功计数，校验不符时断言失败。

```shell
python docs/qa/r8-20261209/verify_build_inputs.py /path/to/SeeTouch-1.8.0-qa.90.99.r8-debug.apk
```

本包使用测试签名，和官方分发包的签名不同。安装前应保留已有任务记录。

## 真实任务

任务原文与提交前核对结果见 [verified-draft.json](evidence/r8b-long/verified-draft.json)，实际任务全文为 436 字符。任务要求在 Files 的 Downloads 新建 `FieldTripR8B`，打开 Clock 启动秒表、记一次圈、停止并保留记录，进入 Settings 查看 Android 版本，最后返回 Files 打开目录并报告。

Android 14 专用模拟器直连 DeepSeek 官方接口，模型为 `deepseek-flash`。实际任务编号为 `task_1796804427_59d7a1`，19 步完成。第 17 步返回 Files，第 18 步打开目标目录，第 19 步保存完成结果。20 次模型 HTTP 回执均为 200，含一次模型格式解析自动重试。三次跨应用授权，人工接管与恢复暂停均为零，历史与检查点保存成功。[完整步骤与事件](evidence/r8b-long/receipt.json) · [独立核对结果](evidence/r8b-long/verified-result.json)

![停止并保留圈速](evidence/r8b-long/step_012.png)

![目标目录已打开](evidence/r8b-long/step_019.png)

## 失败候选与逐轮修改

| 候选 | 实测结果 | 后续处理 |
| --- | --- | --- |
| r2 | 普通页面四次接管，第 17 步 checkpoint_write_failed | 处理扫描时序与脱敏污染 |
| r3 | 同一步三次跨应用确认，两次 target_ui_changed | 对确定目标的 OPEN 有界重新观察 |
| r4 | 无接管和暂停，达到 30 步上限 | 回放发现秒表重做及文件夹点击问题 |
| r5 | 文件条目多次未变化，第 29 步未知派发暂停 | 使用 DocumentsUI 原生条目激活 |
| r6 | 30 步完成，但回看仍清零重做秒表 | 加入保留圈速的控件保护 |
| r7 | 中文“设置”在英文系统解析失败并接管 | 读取应用资源中的本地化名称 |
| r8 首次 | 17 步显示完成，实际输入被截断在 About ph | 测试输入改为分段，提交前后双重全文核对 |
| r8 完整复测 | 同包 19 步完成原任务 | 保存完整步骤、截图、历史和检查点证据 |

各轮原始回执按 `evidence/r2-long` 至 `evidence/r8b-long` 保存。更换文件夹名的重复执行只计为同一场景的复测。

## 专项回归

[最终两轮设备回归](evidence/dispatch-r8/integrated_verify/emulator.json) 共 14 项通过，包括无焦点输入重新规划、未知回执重复动作阻止、授权后只派发一次、接管后等价措辞复用、通知栏保护、普通搜索页和真实密码字段。模型预测与故障时机由专项控制，窗口、按钮和动作均走 Android 原生流程。

[包内批准对照](evidence/dispatch-r8/approval-replay.jsonl) 覆盖 OPEN/CLICK 的原摘要、等价措辞、真实界面变化六项。[检查点对照](evidence/dispatch-r8/checkpoint-label.json) 验证普通设置标签、派发检查点以及单字符真实凭据遮蔽。

r8 首次专项第二轮保留一项[连续截图失败](evidence/dispatch-r8/integrated/11-rewordedOpenAfterActualTakeoverUsesTheSingleApproval.txt)。同包从干净起点重跑两轮通过，最终 19 步未再出现。该结果不能用于关闭所有截图类异常。

[构建核验](evidence/dispatch-r8/verification.json) 记录 JVM 159 项通过、1 项跳过，Lint 0 错误、50 警告。Python [单元与集成](evidence/dispatch-r8/python-unit-integration.log) 为 1042 项通过、1 项跳过，[其余测试](evidence/dispatch-r8/python-other.log) 为 164 项通过。跳过用例涉及 Windows 创建符号链接的权限。

## 后续真实应用场景

新增 B 站到微信任务要求搜索“英伟达”并把第一条视频完整标题发给微信文件传输助手。r8 在 B 站冷启动出现 unknown 接管，在普通搜索编辑退格动作处生成确认，9 步中止。该场景尚未通过，后续 r9 修改和复测继续补到 #100、#102、#67、#96。原始现场保存在 `evidence/bili-wechat-r8/`。

仓库中的 JSON、日志和源码采用 GitLab 文本换行。34 项原始回执与日志、截图另存于[原始证据压缩包](original-evidence.zip)，可用同一校验程序逐项核验原始字节。

[证据文件校验清单](evidence-manifest.json) · [分项源码提交](source-commits.json) · [实测源码输入校验值](source-file-checksums.json)
