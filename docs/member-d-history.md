# D 模块：任务数据管理与历史回放

真机复测步骤见[历史回放与导出的真机复测](member-d-history-device-checks.md)。

本分支实现成员 D 的任务结果、历史、回放、评价、导出和删除。2026-10-28 根据用户“当前做原型，不必实现全部要求”的范围，修正截图保留与终止状态，补齐应用筛选、回放标注/自动播放、离线 HTML 和系统分享。多选/全部删除、完整审计实体、真实计费与全部容量指标仍暂缓。完整规格的接收核对见 [SRS v2 对照](member-d-srs-v2-review.md)，不能将本原型视为完整 SRS 验收版。

## 使用方法

1. 在主页右上角点“历史”，按任务指令或结果关键词、应用、状态、开始日期筛选。日期包含结束当天，空值表示不限；每页 20 条。应用信息来自真实执行记录；未记录应用的旧任务仍可在“全部”中看到。
2. 打开详情查看任务结果、失败原因、步数、耗时，以及控制和交互事件。
3. 在“步骤回放”点上一步、下一步，或播放/暂停，查看动作说明、执行结果和带点击/滑动标注的截图。同一步有模型重试截图时，默认显示该步执行记录引用的截图，也可切换查看其他尝试；过期或缺图会显示说明。自动播放仅切换已保存的步骤，离开页面或 App 退到后台会停止，不调用模型或操作设备。普通页显示中文事件摘要，不展示原始模型输出和参数 JSON。
4. 可保存、修改好评/差评和补充评价。评价与可选经验反馈分开处理：经验反馈失败不会把已保存的评价报成保存失败。
5. 点“导出 ZIP”，选择是否包含截图，再另存到系统文件选择器或通过系统分享发送。默认不包含截图。包内有 `replay.html`，解压后可在 PC 浏览器离线打开并逐步/自动回放；还包含 manifest、summary、trace、interactions JSON/JSONL。没有截图时仍能看文字和缺图说明。未关联已保存步骤的暂停、恢复、确认取消和终止等事件显示在“任务过程”中，尚未产生步骤就停止的任务也能查看这些记录。
6. 单条删除需要确认，会清除该任务结果、评价、步骤和截图，撤销对应结束通知并清理本机的该任务分享缓存。不会清空独立的记忆与经验库，也不会删除用户已另存到其他位置的文件。
7. “截图保留设置”默认 7 天，可设置 1～30 天；到期只清理截图，保留任务、步骤、事件和评价。可手动触发，界面会再次确认。执行中、暂停、等待回答、接管中以及结果尚在保存的任务受保护。

Android 用 JobScheduler 安排每日截图清理。系统可能因节电延后任务，打开或切回 App 时也会在后台检查。没有清理记录、距上次成功清理已满 24 小时，或保留天数发生变化时，会按当前设置清理。失败的自动清理可在下次打开 App 或调度时重试。手动清理可以随时执行。

过期按图片文件修改时间计算。旧版整条历史保留配置会迁移成仅截图策略：原 0 改为 7 天，1～30 保留，大于 30 改为 30 天。

## 模块边界

| 部分 | 位置 | 职责 |
|---|---|---|
| 运行记录接入 | `seetouch/core/session.py` | 保存新任务、步骤、模型摘要、截图索引、控制/交互事件、最终结果；记录保存失败状态 |
| 数据存储 | `seetouch/history/store.py` | SQLite 迁移、事务、查询、旧数据导入、评价、导出、可恢复删除和过期清理 |
| Android 桥 | `android/app/src/main/python/seetouchapp/history_entry.py` | 校验本机请求、保护当前任务、统一 JSON 返回和用户可读错误 |
| 客户端与模型 | `android/app/src/main/java/com/seetouch/app/history/` | 后台调用、解析、截图路径校验、系统清理任务及通知撤销 |
| 历史界面 | `android/app/src/main/java/com/seetouch/app/ui/HistoryScreen.kt` | 列表、筛选、详情、回放、评价、导出和删除交互 |

执行引擎、设备动作、敏感操作确认和异常恢复仍由原模块负责。D 模块只读取执行产生的数据，不据历史记录续跑或重新下发动作。显示“完成”沿用执行引擎的结果，不代表独立测试证明实际任务成功。

## 数据与兼容

数据库位于 App 私有目录 `files/runs/.history.sqlite3`，截图仍位于 `files/runs/<task_id>/`。PC 使用同一 HistoryStore，根目录由 runs_dir 参数决定。

| 表 | 主要内容 |
|---|---|
| `tasks` | 任务编号、指令、状态、开始/结束时间、结果、失败原因、模型与用量、检索文本 |
| `steps` | 按任务和步号保存动作、参数、屏幕/动作摘要、执行结果、耗时和模型用量 |
| `events` | 按事件 ID 去重，保留时间和稳定顺序，保存暂停、回答、确认、模型重试等事件 |
| `screenshots` | 任务、步号、尝试编号、截图路径和过期标记；图片不作为数据库 BLOB 存储 |
| `feedback` | 每条任务的当前评价、补充文字和更新时间 |
| `legacy_sources` / `import_warnings` | 增量导入指纹和异常提示 |
| `deletion_journal` | 删除阶段及待恢复的文件移动计划 |

数据库通过 `PRAGMA user_version` 迁移，当前版本为 3，为截图增加 `expired_at`，升级保留原记录。每次操作使用独立连接、外键和事务；进程内锁协调回调、查询及清理。数据库索引覆盖状态和开始时间，查询分页限制返回条数。

兼容来源包括 `trace.jsonl`、`interactions.jsonl`、`summary.json`、重试截图，以及原 Android 的 `results/<task_id>.json` 和评价 JSON。首次打开历史自动导入，随后按文件指纹增量同步；重复同步不重复插入事件。文本原文件保留到用户主动删除；截图可以按保留天数清理。

坏行、缺图或不安全引用会显示警告，能读取的部分继续导入。秒和旧结果中的毫秒时间戳统一为秒。进程退出后遗留的非终态任务在下次历史初始化时标为中断；仍活动的任务不会被误标。仅浏览历史不做任务恢复。

存储异常和任务结果分别表示：RunResult / TaskResult 新增 `history_status`、`history_error`，保存不完整时提示。SQLite 暂时不可写时仍尽量保留原 JSON 轨迹，历史页刷新可再次导入；两份数据均未成功写入的内容不能凭空恢复。

## 接口

Android 调用 `seetouchapp.history_entry.handle(files_dir, cache_dir, request_json)`，路径来自 Context，用户不能传入任意存储目标。

| action | 参数 | 返回 data |
|---|---|---|
| `list` | `query`, `app`, `status`, `started_after`, `started_before`, `offset`, `limit` | `tasks`（含 apps）, `total`, `offset`, `limit`, `warnings` |
| `detail` | `task_id` | `task`, `steps`, `events`, `screenshots`, `warnings` |
| `feedback` | `task_id`, `positive`, `comment` | 更新后的评价 |
| `delete` | `task_id` | `deleted_task_ids`, `warnings` |
| `export` | `task_id`, `include_screenshots` | 缓存 ZIP 的 `path`, `warnings` |
| `settings_get` | 无 | `settings_version=2`, `retention_policy=screenshots_only`, `retention_days` |
| `settings_set` | `days`，1～30 | 更新后的截图保留设置 |
| `cleanup` | 无 | `deleted_screenshots`, `cleaned_task_ids`, `skipped_task_ids`, `warnings`；不删除任务 |
| `sync` | 无 | 导入结果和警告 |

时间筛选使用 Unix 秒。客户端同时传入 `protected_task_ids`，包括当前执行任务和排队保存结果的任务。成功返回 `{"ok":true,"data":...}`；失败返回 `{"ok":false,"error":...}`。若删除已提交而残留文件清理失败，错误响应仍携带已删除编号，客户端清掉旧通知并提示继续清理，不宣称回滚成功。

Python 侧可直接使用 `HistoryStore` 的 `list_tasks`、`get_detail`、`save_feedback`、`export_task`、`delete_task`、`cleanup_expired` 和 `sync_legacy`。仅使用标准库 sqlite3，不引入新的数据库依赖。

## 删除与隐私

删除先校验任务及文件范围，把相关文件移入应用自己的隔离目录，提交数据库删除后再移除隔离文件。失败或进程中断时按持久化日志恢复或完成清理，不删除范围以外的路径；不跟随任务目录和截图中的符号链接或 Windows junction。

Kotlin 结果文件保存和历史删除共用锁，正在排队保存的任务也受保护，避免删除后被迟到写入重新创建。SQLite 故障、磁盘或系统异常仍可能产生待清理残留，界面会提示，后续打开存储时再次处理。

导出包包含 `manifest.json`、`summary.json`、`trace.jsonl`、`interactions.jsonl` 和 `replay.html`，可选择加入截图。HTML 不引用外网脚本或资源，内容按数据处理并做转义。默认剔除完整提示词、模型原始输出、推理内容、UI 上下文和本机存储根路径，并复用现有文本凭据过滤。图片不会自动打码；勾选截图前需自行检查。指令、结果和动作参数也可能包含业务信息，文本过滤不能保证消除所有隐私内容。

另存 ZIP 完成或写入失败后删除该次临时 ZIP。分享 ZIP 暂留在 App 专用缓存以供接收方读取，下次导出时清理超过 24 小时的完成 ZIP；FileProvider 只开放该缓存子目录，使用临时 URI 读取授权。删除历史时也删除对应分享缓存。历史目录、旧结果目录和保留设置排除在 Android 云备份及设备迁移之外；用户主动另存的 ZIP 不随 App 内删除而清除。

## 验证与交付边界

自动化用例覆盖真实 Session 到 SQLite 的记录、重启读取、旧轨迹导入、重复事件、分页过滤、评价、缺图、默认无截图导出、路径限制、删除回滚与恢复、活动保护、过期清理、并发写入及存储故障不改变执行结果。Android JVM 用例覆盖历史 JSON 解析、路径校验和存储健康状态的结果序列化。

本轮原型修订验证（2026-10-28，分支 `feat/member-d-history`）：

- Python 3.11.15 全量测试：508 passed、1 skipped，耗时 93.61 秒；另有 2 条原有 Google SDK 弃用/支持期提示。测试使用临时工作目录，禁用 dotenv 和真实网络，不读取个人模型凭据。
- Android JVM：61 passed、1 skipped，0 failures / errors；`testDebugUnitTest`、`assembleDebug` 和 `lintDebug` 成功，Lint 为 0 errors / 31 warnings。
- 两项跳过均与本机没有创建符号链接的权限有关，普通路径、模拟重定向和缓存目录边界用例已运行。
- 500 条记录的应用/状态/时间过滤和分页、旧配置迁移、只删过期截图并保留文本与评价、活动保护、旧拒绝状态、导出解压再导入等回归通过。
- 带图与纯文字 HTML 用独立 Chrome 临时配置在 `file://` 下验证：外网不可用时，图片、标注、上下步、自动播放及缺图提示正常；恶意脚本字符仅按文字展示，没有执行。使用的是合成样本，不是手机真实运行结果。
- 修改涉及的 Python 代码 Ruff 检查通过；`git diff --check` 通过。构建后 157 个源码/配置快照无漂移；68 个包内 Python 模块逐一与最终源码编译结果匹配，包含回放、历史、桥和双 ABI SQLite 支持。
- Debug APK 为 `android/app/build/outputs/apk/debug/app-debug.apk`，71,332,665 字节，ZIP 与 v2 签名校验通过。编译后的分享 Provider 不导出，仅开放 `history-exports/` 专用缓存并使用临时 URI 读授权。SHA-256：`b2d222f79f667c568b1d6a526766d01ed6e18dddf23b8af6d161df79657f5c31`。

离线测试与 APK 构建不能替代真机检查；尚未调用真实模型或连接手机。真机联调建议按以下顺序进行：

1. 完成一个短任务，打开历史；退出并重新打开 App，确认结果、步骤、截图和评价仍在。
2. 测试终止、等待回答和人工接管记录；运行中的任务不能被清理，历史回放不能产生手机动作。
3. 分别另存、分享无截图和带截图的 ZIP，核对文件选择器、分享接收方、离线回放与截图；取消操作也应正常返回。
4. 删除一条已结束任务，核对列表、旧通知和评价；其他任务不受影响。
5. 使用测试记录验证保留天数和后台清理；留意系统调度并不保证即时执行。

以上为 2026-10-28 的原型交付记录。当时暂缓：手动多选/全部删除、完整审计/名单/设置实体、真实计费、强制 200 KB 图片与 1 GB 容量指标、低空间提示、全量字符串资源化和完整 SRS 的多机长稳验收。

交付状态更正：该原型已通过 MR !7 合入主线（提交 `d688802`，合并提交 `1a8791d`），并非仍未提交或推送。2026-11-05 的主线回归和人工待测项见 [D 模块主线集成回归](member-d-mainline-validation.md)。旧日期的测试结果不代表后续主线已完成真机验收；既有原稿 SRS 未被改写。
