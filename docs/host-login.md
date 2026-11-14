# 登录即用（托管账号）

> 版本：1.7.0 起。相关代码：`android/.../ui/HostLoginActivity.kt`、`android/.../settings/HostAccount.kt`。

## 用户路径

1. 安装 APK（Android 11+），允许安装来源与无障碍权限。
2. 在引导页点「使用 Gradence 账号登录（推荐）」。
3. 应用内打开 Casdoor 登录页；没有账号可直接注册。
4. 回调 `seetouch://oauth` 后自动换取 token，写入：
   - `base_url = https://relay.gradence.com.cn/v1`
   - `model_id = deepseek-flash`
   - `api_key = <access_token>`
5. 直接输入任务即可执行，无需填写 API Key；额度在 `/account/usage` 查询。

## 鉴权与配额

| 项 | 值 |
|---|---|
| OAuth 应用 | `seetouch`（client_id `fd793a54a9f20e1de081`） |
| 授权方式 | Authorization Code + PKCE（S256），不内置 client_secret |
| 回调 | `seetouch://oauth`（E2E 另注册 `https://id.gradence.com.cn/cb`） |
| scope | `openid profile model:invoke` |
| 额度套餐 | **Lite：300,000 token/月，并发 4** |
| 计量 | relay 上报 OpenMeter，control plane 聚合成月用量 |

control plane 按 JWT 的 `aud` 分流：`fd793a…` 走 Lite，其余走 Free（1,000,000）。新账号首次调用自动开通 personal seat，无需人工。

## 隐私

登录后的截图与指令会经过 `relay.gradence.com.cn` 转发到模型服务；登录页与 README 均已写明。拒绝托管时可退回自填 API Key 模式（原有能力保留）。

## 验证

```bash
# 需要 playwright + chromium
python e2e/host_login_e2e.py --username <账号> --password <密码>
```

脚本会走完「登录 → PKCE → token → 额度 → 视觉请求 → 额度扣减」，输出 `charged` 字段。2026-11-14 实测新账号：239 token，套餐 Lite / 300,000。
