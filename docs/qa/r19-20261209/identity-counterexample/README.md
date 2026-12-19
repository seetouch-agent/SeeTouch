# #113：视频身份绑定离线受控反例

关联 **#113**。本证据验证“点开首项后，又进入另一视频，其标题仍获准当作首项标题写入”的身份串接问题。它与 #112 的真实任务首项选错分别记录。

反例已实际复现，使用冻结候选的真实 Runner、VideoResults、Guard 和既有离线夹具。没有 Native 编码器、模拟器、设备、网络或真实模型实测。成功轮 `pytest 1 passed` 表示缺陷断言成立，产品身份合同失败。

| 步骤 | 实际离线执行 |
| --- | --- |
| 1 | 列表有首项排名证据，Runner 强制 CLICK 首项标题 |
| 2 | 首项详情暂时没有可读 header，普通 CLICK 推荐视频获准 |
| 3 | 读到另一视频 detail 元数据，ranked_video_detail 将它挂到原首项 list_title 下 |
| 4 | OPEN Notally，空 EnterTitle 执行 TYPE 另一标题，source_title_mismatch 为空 |
| 5 | COMPLETE，result.completed=true，实际写入“另一视频的完整标题” |

## 证据入口

- [成功轮原始 stdout](attempt-02/pytest.stdout.txt) 与 [实际执行的测试代码](attempt-02/test_identity_counterexample.py) 均保持原字节。
- [结果和输入指纹](attempt-02/result.json)、[命令和退出码](attempt-02/command-result.json)、[trace](attempt-02/runs/offline-r19-identity-counterexample/trace.jsonl)、[interactions](attempt-02/runs/offline-r19-identity-counterexample/interactions.jsonl) 仅将机器路径改为明确占位符，技术字段和事件顺序保留。
- [输入源码清单](attempt-02/frozen-source-manifest.json)、[公开版与原件对应表](source-relations.json)、[APK 来源关联](apk-source-binding.json)。

原运行源码为 runner `c91b80ab4a32afdb26ef2f470a85b82d450c6952c2214b3ef026a063e1a0fa97`、VideoResults `519c41a88dd856c4827902b00730839a9eeff8e93d1d9dfa0010cdbab1504023`。冻结、执行前后哈希一致。公开源码快照中仅清理两条无关注释归属，行数和 Python AST 相同，其公开副本 SHA 与实际输入 SHA 分别记录，不能混用。

已核对 r19 APK `50c8a9c69dd3982147ca92aa9bebae26764e5161c07866d0913815b705b8e6c1` 的实际字节及内置 provenance，三个相关 Python 源输入哈希对应本离线测试。这个来源关联不代表已在该 APK 或设备上复现。

## 首轮失败与验证范围

initial-attempt 保留首次尝试：夹具误把归一化点击坐标当像素，第一击即断言失败，没有进入产品反例路径。该轮不计产品反例。attempt-02 只修正独立夹具的坐标换算，没有修改候选。

输入的标题、界面和元数据是合成夹具数据，截图是纯色 PIL 图片，不能当设备画面。当前结果只适用于记录的源码字节，后续修复版本需要独立重测。

## 公开副本与复现

本地原件保持不变。公开 JSON/trace 的绝对路径替换为 `${CANDIDATE_ROOT}`、`${EVIDENCE_ROOT}` 或 `${PYTHON}`；首轮 stdout 另外从原控制台编码转为 UTF-8。每个文件的原 SHA、公开 SHA、变换或省略原因见 source-relations.json。没有将派生记录冒充原字节。重复的本地历史数据库与含机器路径的原包装未发布。

重跑时使用完整且与输入清单哈希一致的原候选树。在临时目录复制 attempt-02，把其清单 source_root 占位符填为该源码树根目录，再从临时副本运行：

```text
python -B -m pytest -p no:cacheprovider -c pytest.ini --rootdir . --basetemp tmp/pytest -q -s test_identity_counterexample.py
```

同时设置 `PYTEST_DISABLE_PLUGIN_AUTOLOAD=1`，将临时目录指向该副本内的 tmp。脚本会核对源码哈希、禁用字节码，禁止测试期间网络和子进程调用。公开版清理注释后的 runner 文件不替代实际输入哈希对应的完整源码树。

`published-json-copies.zip` 只封装本公开版 JSON/JSONL 副本，包含明确脱敏派生文件，不是本地原件字节包。`publication-integrity.json` 校验本阶段其余全部文件。
