# r19 源码核对说明

**当前候选存在已复现的身份合同失败，不可交付。** 构建／源哈希一致不代表产品通过；见 `identity-counterexample-summary.json` 和独立反例阶段。

这是相对 r18（源码提交 `afee0a45626684c2ee848e9a6875770d93ae83a0`）的累计临时版本。变更见 [source-change-manifest.json](source-change-manifest.json)，构建输入 249 项／App 来源 194 项与当前源码逐项匹配，原字节保存在 `r19-build-inputs.zip`。Native 标签生产者、Python 校验／runner 消费者及测试属于同一 #112 合同，建议集成提交；版本另列。

r18 的实际缺口已由后置同包 Native A/B/A 定位：默认 flags81 会省略 result_container、cover 等布局包装，r18 分类器却要求完整容器；同窗临时 flags83 恢复结构与三条 video 标签，恢复81又归零。它证明这处 Service／Bridge 结构机制，不等于重放原 step7 全树，也不证明 Python／完整场景。r19 选择适配默认 compact 树；配置未修改不构成未修好的依据，临时开 flag 不是必须采用的修复路线。

compact 树通过已知 B 站 search_nested_container 下的唯一可见列表识别结果；允许缺失 cover/video_layout 包装，但仍检查独立卡的标题、作者、播放量、时长／弹幕等正证，保留账号内嵌、直播、主外链与购物附件等边界。Service 同次遍历也按 compact 祖先范围取公开标签，并从受限的公开可点击详情头读取 spokenTitle；不是所有 APP 通用树恢复。

Python 支持并校验 detail 标签。runner 保留来源排名、对明确的原样记笔记任务核对搜索词与首项后记录目标点按，再取得唯一合格详情全文。列表展示题和详情全文可能不同，不能只比列表字符串；Notally 空标题防错使用已观察的详情全文。该机制仍是受控页面／动作顺序的关联，不宣称独立验证了任意视频 ID；真实新包必须再核角色／排名／详情／TYPE／冷开链。

r19 首轮 Python 1311 passed 回执执行期间 Python 自身仍改动，按中间版本证据保留，不能绑定最终冻结树。后续修改点重测及实际构建回执按独立范围补入；不复用 r18 只有 Kotlin 重叠的说法。#110 正文限制仍保留；#90 原修复继续归 Yohan Wei / `61e6224320f44f20ddaba5ebf5e5d074baf8b0e7`。

新实际反例：真实 Runner 在夹具中先点首项，详情头未出现时又点推荐视频；随后把另一视频详情全文挂到首项，TYPE 并 COMPLETE，未出 source_title_mismatch。反例前后四个关键源 SHA 与本次冻结树一致，pytest 通过表示坏行为断言成立。Native 元数据由夹具提供，无设备／网络／真实模型；不能冒称已在模拟器复现，但它已否定当前运行时身份保持合同。离线验收 helper 能识别中间换视频，不能因此称生产代码已阻止该路径。

该身份保持缺口独立跟踪 [#113](https://git.tongji.edu.cn/tj-cs10102302-sw/g06/seetouch/-/issues/113)，与 #112 的结果分类／排名分开；原件见 identity-counterexample/。

当前测试源 ZIP 保存 130 个文件，索引明确归档时点、范围和哪些字节匹配构建输入；归档不是新增一次测试。本轮源变更的已有 GitLab 回读提交为 `c3588c3f79c3d5a2e7621bed872b8cf101e3958a`。
