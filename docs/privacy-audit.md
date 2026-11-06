# 文档与隐私审计记录

原审计日期：2026-10-12；当时代码基线：`de755f7`。本记录不包含私人邮箱或凭据原文。

> 本文以下审计数量、分支和验证结果均为当时快照，本次未重做完整隐私或 Git 历史审计。2026-10-19 文档同步：OpenAI/Doubao API 失败已改为中止，Gemini 仍有误报缺口；许可证正文已按原 Apache-2.0 声明补齐。当前能力及待办见 [产品概览](../memory/product_overview.md) 与 [路线图](../memory/future_roadmap.md)。历史正文中的“缺少 LICENSE”等结论不再描述当前状态。

## 2026-11-04：#45 定向修订

当前备份 XML 已排除 `seetouch_settings.xml`（旧版、云备份和设备迁移三条通道），并保留 runs/results/history 排除；`scripts/doctor.py` 不再输出 key 前缀或原始服务配置。普通 SharedPreferences 尚未应用层加密，exported 入口等其他发现不在 #45 范围。本节仅更新这些项，下方为原审计快照，不代表重新完成全仓库审计。设计、验证方式及限制见 [API Key 加固说明](api-key-hardening.md)。

## 范围和方法

检查了 136 个受 Git 跟踪文件的当前内容、339 个本地可达历史 blob、Git 作者/提交者邮箱和当前远程分支/标签清单。文本规则包含常见凭据格式、私钥、邮箱、个人路径、身份标识、私网 IP 和电话号码候选；额外将本地 `.env` 中 1 项凭据与历史对象做精确匹配。

这不是完整安全认证：11 个二进制 blob 没有进行图像 OCR/二进制语义审计；未遍历运行截图、完整构建产物、远端已删除引用、fork、平台日志或服务商账号。没有验证凭据是否仍有效。工作区审计不等于所有 GitHub 历史副本均被清理。

## 个人信息与凭据

| 项目 | 证据与判断 | 本轮处理 |
|---|---|---|
| 作者署名 | 项目元数据包含维护者姓名，属于有意公开署名 | 按维护者要求保留 |
| 个人电脑路径 | 原 `memory/development_history.md` 与 `android/gradle.properties` 含仓库/SDK/用户目录信息 | 当前文件已替换为通用占位或说明；旧提交中仍存在 |
| 提交邮箱 | main 的作者/提交者记录含维护者非 noreply 邮箱 | 两个公开分支的作者和提交者已统一为维护者身份及 GitHub noreply；后续本地提交沿用该设置 |
| 本地 key 留存 | 当前 `.env` 中 VLM_API_KEY 的完整值与历史 `tmp1.md` 精确匹配 | 仅报告，不展示、不测试凭据，不删除本地文件/引用 |
| 匹配对象的传播范围 | 匹配 blob 仅由 4 个本地 `refs/cline/checkpoints/...` 引用可达；不在当前 origin 分支可达历史中，远程 heads/tags 清单也无这些 checkpoint | **不能据此认定 GitHub 已公开泄露**；避免推送全部本地引用或共享整个 `.git`，必要时撤销旧 key 后另行处理检查点 |
| 本地配置/产物 | `.env`、`android/local.properties`、本地 debug APK 被忽略 | 保持本地；忽略规则不能保护被强制加入或历史已跟踪的内容 |

常见格式扫描未检出真实凭据格式/私钥；该结果不能替代精确匹配发现。赋值候选经上下文核对为示例占位和配置键名。未发现当前跟踪文本中的手机号码、私人邮件正文或私网 IP 匹配；没有扫描并证明所有运行截图不含个人信息。

新增忽略规则覆盖 `.env.*`（保留 `.env.example`）、应用索引、常见签名/密钥文件和 Android IDE 配置。已经跟踪的 `.idea` 文件仍然受 Git 管理，本轮没有移除；工作区原有修改也未覆盖。

## 代码中的数据暴露面

以下来自源码检查，属于风险或缺口，不是已经发生攻击的证据。本轮以文档同步和审计为范围，未修改这些运行行为。

1. **Web 调试器缺少访问控制**：`seetouch/debugger/app.py` 监听 `0.0.0.0`、CORS 为 `*`，未实现认证；连接者可访问截图/日志并触发设备动作，Guard 自动同意。应加认证、限制监听/来源并实现确认交互。
2. **云端与本地任务数据**：模型收到截图、指令、摘要；Session 和调试器保留动作文本、prompt 和截图。没有自动脱敏，日志/trace/回放不宜直接公开。
3. **Android 凭据与备份**：`settings/AppSettings.kt` 使用普通 SharedPreferences；manifest 开启 backup，XML 未显式排除凭据和运行数据。建议设计凭据存储和备份排除策略。
4. **Android exported 入口**：manifest 中诊断和 helper Activity 公开导出，未附加限制调用者的自定义权限。它们不应被视作“只能通过 ADB 调用”；应用索引/logcat 可能暴露设备安装信息。
5. **诊断输出**：`scripts/doctor.py` 打印 key 前 6 位和设备信息；`diag.TaskRunActivity` 的命令行 key 用法会进入命令历史，日常使用应避免这种传参方式。

## 文档同步与验证

已同步 README、贡献指南、Android/Gemini 文档和项目记忆，修正入口模型差异、配置接入范围、构建版本、错误回退、真实脚本路径、记录文件名和未经证实的配额/性能表述。保留带版本边界的历史里程碑，删除不存在的英文 README/测试路径引用。

本轮运行：

- `python -m pytest tests -q`：88 passed。
- `python -m ruff check seetouch`：通过。
- `python -m ruff check seetouch tests scripts`：4 项既存测试文件问题，未在本轮文档修改中修复。
- CLI 顶层与 run 帮助入口可用；没有连接设备执行 doctor，也没有调用模型或构建 APK。

已发现的 API 错误误记 COMPLETE、安全确认缺口和 LICENSE 正文缺失列入 [路线图](../memory/future_roadmap.md)。维护者已授权统一公开历史署名、使用匿名邮箱并强推两个分支；执行范围和验证见下节。

## 公开历史署名与邮箱统一

维护者授权将全部公开提交的作者和提交者统一为 GitHub 账号 `YidaYang` 的显示名 `Yida Yang`，使用已通过 GitHub 公开用户 ID 核实的 noreply 地址。项目元数据中的原有作者署名保留。

- 范围：`main` 与 `devin/1788945182-openai-compatible-api` 两个公开分支，没有远程标签；不包含本地 Cline checkpoint。
- 共改写 43 个已有提交，统一作者/提交者信息，移除 25 条 Claude/Devin 的 `Co-Authored-By` 联合署名。
- 逐提交确认代码树、作者时间和提交者时间保持一致；历史提交编号均变化。本轮文档另作新提交。
- 2 个原签名块在改写后失效并移除，相应提交不再保留原来的 Verified 签名状态。
- 发布使用原子推送和两个分支各自的明确旧 tip 校验（`--force-with-lease`），避免覆盖期间新出现的远程提交。

隔离副本和改写映射留在被忽略的 `scratch/` 中供本地恢复核对，包含旧对象，不可整体公开。本次统一的是当前分支可达的提交身份；旧本机路径仍可能留在文件历史中，fork、缓存、PR 引用及他人克隆也不会因强推自动清除。没有清理本地 checkpoint 或测试/撤销其中的凭据。
