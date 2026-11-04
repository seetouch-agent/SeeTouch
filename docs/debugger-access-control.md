# Web 调试器访问控制（#22）

对应议题 #22。复用现有 Runner、ExecutionControl、HumanInteraction 与确认卡，不新增任务状态机。以下是本地调试器的访问机制，不是远程多用户认证服务。

## 使用与生命周期

仍使用 `python -m seetouch debug --port 5000`，监听地址保持 `127.0.0.1`。启动时产生 256 位随机引导令牌，自动打开 `/auth#token=…`。令牌不打印到终端或应用日志，不写配置文件。浏览器先清除地址栏片段，再通过 POST JSON 交换会话；不使用 URL 查询参数或 localStorage/sessionStorage 保存凭据。

- 引导码有效 10 分钟，只能成功交换一次；并发交换只允许一个成功。错误尝试不消耗正确引导码。
- 浏览器会话使用 HttpOnly、SameSite=Strict 的 Flask 签名 cookie，并通过服务端有效期表检查，最长 8 小时。cookie 仅用于本地 HTTP，未将此服务改成公网 HTTPS 方案。
- 首页刷新和 Socket 重连可沿用有效 cookie。断线会停止所属任务；新连接不能恢复旧任务、批准旧确认或控制其他连接的任务。
- 会话过期时拒绝 HTTP/Socket 新操作；运行任务的定时器会停止等待中的执行，不依赖客户端继续发事件。服务重启后旧 cookie 与引导码失效。
- `/auth` 与 `/static/auth.js` 是不含任务数据的公共认证外壳；`/api/auth` 只处理认证交换。其他 HTTP 内容及 Engine.IO 握手无授权返回 401。非法 Origin 被拒绝；预检不返回业务数据。
- 如果系统未自动打开浏览器，请在具备本机浏览器的桌面环境重启服务。令牌不提供可复制的日志回显；同一服务实例不支持第二个浏览器重新领取令牌。

## Origin 与访问门

默认仅允许同源 Origin。额外来源可以配置为完整 scheme、host、port：

```powershell
$env:SEETOUCH_DEBUGGER_ORIGINS = 'http://localhost:5173,http://127.0.0.1:5173'
python -m seetouch debug --port 5000
```

禁止 `*`、`null`、含路径/凭据/查询串的配置。同源始终保留，白名单用于额外来源。白名单不替代会话鉴权；浏览器仍执行 SameSite cookie 策略，因此不承诺跨站页面凭白名单即可获得控制权。

三层检查分别覆盖 Flask HTTP、Engine.IO 传输握手和 Socket 事件。Socket connect 明确拒绝未授权连接，start/step/run/pause/stop/get_history/interaction_reply 每次重新检查授权。任务控制与回复继续绑定 owner SID，确认回复还绑定服务端 request ID，拒绝字符串 `"true"` 等隐式同意。任务回调、截图、历史与状态事件定向给 owner，不广播给其他连接。

## 确认卡与记录

确认卡显示动作、目标参数、描述/后果、当前截图及目标位置。用户明确拒绝时不会下发动作，Runner 原有流程终止为 `user_denied`，写入 trace 与 confirmation 交互事件。暂停、停止、断线、过期均不能转成同意。

议题中的“令牌与访问记录写入 interactions.jsonl”按凭据保护要求处理为：**只记录非凭据授权编号与授权结果，不记录可用令牌、cookie、完整请求体/头、URL、SID 或用户回复正文**。

- 服务级记录：`<runs_dir>/debugger-access/interactions.jsonl`，包含 bootstrap、HTTP、transport、Socket 访问结果和到期事件。
- 任务级记录：沿用 `Session.record_interaction`，增加 `debugger_authorization` 事件关联授权编号；既有确认、拒绝与 trace 不改格式。
- 授权编号本身不能作为凭据使用；服务器还要求签名 cookie 和有效会话。
- 服务级记录目录没有伪造 task/summary，不参与任务回放；后续若整合通用审计，由数据模块统一处理。审计路径不可写时不会成功交换授权或执行新控制操作。

## 验证与限制

```bash
python -m pytest tests/unit/test_debugger_access.py tests/unit/test_debugger_human_flow.py tests/unit/test_c_safety_regression.py -q
node --test tests/js/debugger-auth.test.cjs
python -m ruff check seetouch/debugger tests/unit/test_debugger_access.py tests/unit/test_debugger_human_flow.py
```

覆盖无凭据/错误/过期/重放凭据、并发交换、重启 cookie 失效、Origin 配置与预检、实际 Engine.IO polling 握手、Socket 身份与 owner、定时过期停止、目标/截图确认、拒绝落盘及合成凭据不出现在审计/日志。前端使用 Node VM DOM 替身验证清除片段后 POST、手输失败、网络失败等行为，不冒充浏览器实测。

未进行真实设备、真实模型或浏览器视觉验收。此实现不引入账号系统、远程 TLS、集中会话管理或生产级审计保留策略。API Key 的备份加固属于独立 #45 分支，不要求先合入才能使用本项。

### 2026-11-05 本地结果

Python全量587项通过、1项跳过（Windows符号链接创建权限）；随后新增的已鉴权单步用例随最终9项Web回归通过。访问测试17项通过，既有安全回归43项通过；Node认证逻辑DOM替身3项通过。JS语法、Ruff及diff检查通过。未执行浏览器、真机或真实模型验收。
