# API Key 本地存储与诊断加固（#45）

对应 SRS：FR-ACC-03。采用议题允许的备份排除方案，保持既有配置接口与数据格式。

## 设计与实际行为

| 入口 | 处理 |
| --- | --- |
| Android 11（API 30）备份 | `backup_rules.xml` 排除 sharedpref 域的 `seetouch_settings.xml` |
| Android 12+ 云备份 | `data_extraction_rules.xml/cloud-backup` 排除同一文件 |
| Android 12+ 设备迁移 | `data_extraction_rules.xml/device-transfer` 排除同一文件 |
| 既有历史数据 | 三处均保留 `runs/`、`results/`、`history_settings.json` 排除 |
| doctor 凭据检查 | 只显示配置状态；不显示完整 key、前缀、长度或原始地址及模型 ID |

Manifest 继续引用两套规则，不全局关闭其他应用数据的备份。普通设置文件中包含 OpenAI 和豆包两套凭据，因此排除整个文件，防止切换服务后另一套凭据进入备份。doctor 同时识别 `VLM_API_KEY` 和 `DOUBAO_API_KEY`，不发模型请求；不读取、写出真实凭据来证明配置可用。原始服务配置也不回显，避免用户误把凭据放入 URL、查询参数或模型 ID 时泄漏。

没有修改 `AppSettings` 读写方式：已有配置不迁移，正常退出、进程重启及切换服务仍沿用原持久化数据。系统备份恢复或迁移到新设备时，该文件不会恢复，因此须重新配置服务。由于引导完成标记、部分偏好及最近指令也在同一文件，恢复后这些设置同样需要重新建立。

## 边界

- 普通 SharedPreferences 仍未做应用层静态加密；排除备份不能等同于加密存储。
- 规则约束后续系统备份/迁移，不承诺删除更新前的远端备份；也不阻止 root、调试权限或手工复制应用数据。
- 不改变 exported 诊断入口、模型适配器、已有日志脱敏机制或密钥输入框；这些是独立范围。
- doctor 的设备信息及其他检查错误仍需分享前检查，不据本次定向测试宣称所有日志均无敏感信息。

## 验证方案与复现

本项不需要真实模型 key，也不需要操作用户手机。

1. **规则回归**：从生产 `getSharedPreferences` 提取实际文件名，逐一检查旧版、云备份、设备迁移三条排除路径，同时检查 Manifest 引用和既有历史排除，防止后续改名遗漏。
2. **诊断回归**：使用合成 canary 验证主变量、备用变量、两者同时存在、空主变量、短 key、未配置，以及完整诊断成功/失败退出。捕获 stdout/stderr，检查完整值和前六位均未输出；将 canary 放入服务地址和模型 ID，检查旁路回显。
3. **兼容回归**：运行现有 `AppSettingsTest`，验证旧豆包配置、配置重载、OpenAI/豆包独立保存及切换。此为 JVM 内存偏好替身验证，不冒充 Android 进程重启实测。
4. **Android 打包**：构建 debug APK，检查打包后的 Manifest 引用和三条编译 XML 规则。实际云端备份/恢复未包含在单元测试中，结果需单独记录；如补测，使用独立模拟器和合成配置。

```bash
python -m pytest tests/unit/test_key_storage_hardening.py tests/unit/test_c_safety_regression.py -q
python -m ruff check scripts/doctor.py tests/unit/test_key_storage_hardening.py
# 使用项目支持的 JDK、SDK、Python 3.12 环境
cd android
./gradlew :app:testDebugUnitTest :app:assembleDebug
```

测试：`tests/unit/test_key_storage_hardening.py`；配置兼容：`android/app/src/test/java/com/seetouch/app/settings/AppSettingsTest.kt`。本地具体运行结果保存在工作区交付记录，不把历史全量测试数字视作本次新结果。

## 2026-11-04 本地结果

定向 Python 测试 55 项通过（本项新增 12 项、既有安全回归 43 项），Ruff 通过。AppSettings JVM 定向测试 7 项实际重新执行并通过；debug APK 构建通过，aapt2 核对最终 Manifest 资源引用及旧版/云备份/设备迁移三条编译 XML 排除均存在。未重跑 Python 全量、未执行设备测试或真实云端备份恢复，也未调用真实模型。
