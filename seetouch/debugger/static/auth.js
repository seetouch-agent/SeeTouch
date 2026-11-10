/* The bootstrap secret never goes into the query string, storage or console. */
const bootstrapToken = new URLSearchParams(location.hash.slice(1)).get("token");
history.replaceState(null, "", location.pathname);
const tokenInput = document.getElementById("accessToken");
const authStatus = document.getElementById("authStatus");
async function authenticate(token) {
    tokenInput.value = "";
    try {
        const response = await fetch("/api/auth", {
            method: "POST", credentials: "same-origin",
            headers: {"Content-Type": "application/json"}, body: JSON.stringify({token})
        });
        authStatus.textContent = response.ok ? "已验证，正在进入…" : "令牌无效、已过期或已使用，请重新启动服务。";
        if (response.ok) location.replace("/");
    } catch (_) { authStatus.textContent = "连接失败，请检查本地服务。"; }
}
document.getElementById("authForm").addEventListener("submit", event => {
    event.preventDefault();
    authenticate(tokenInput.value);
});
if (bootstrapToken) authenticate(bootstrapToken);
