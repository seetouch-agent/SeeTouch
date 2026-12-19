/* Human decisions are bound to a single server-issued request ID. */
let humanRequest = null;
let humanTimer = null;
const humanDialog = document.getElementById("humanDialog");
const humanActions = document.getElementById("humanActions");
function humanReply(values) {
    if (!humanRequest) return;
    socket.emit("interaction_reply", { id: humanRequest.id, ...values });
    humanActions.querySelectorAll("button").forEach(button => { button.disabled = true; });
}
function humanButton(label, action, id) {
    const button = document.createElement("button");
    button.textContent = label;
    button.id = id;
    button.type = "button";
    button.addEventListener("click", action);
    humanActions.append(button);
    return button;
}
function closeHuman() {
    clearInterval(humanTimer);
    humanRequest = null;
    if (humanDialog.open) humanDialog.close();
}
socket.on("disconnect", closeHuman);
humanDialog.addEventListener("cancel", event => {
    event.preventDefault();
    if (humanRequest?.type === "CONFIRM") humanReply({ approved: false });
});
socket.on("interaction", data => {
    if (data.closed) { closeHuman(); return; }
    const sameRequest = humanRequest?.id === data.id;
    humanRequest = data;
    const confirm = data.type === "CONFIRM";
    const question = data.type === "ASK_USER";
    $("humanTitle").textContent = confirm ? "敏感操作待确认" : question ? "需要你的回答" : "请手动操作";
    $("humanDescription").textContent = data.description || data.question || data.reason || "";
    $("humanTarget").textContent = confirm ? `动作：${data.action || "—"}；目标：${JSON.stringify(data.parameters || {})}` : "";
    $("humanConsequence").textContent = confirm ?
        `${data.consequences || "此操作可能改变应用中的数据"}。本次同意仅适用于当前操作。` :
        "等待期间不会开始新的自动截图、模型请求或设备操作。";
    $("humanAnswerLabel").hidden = !question;
    if (!sameRequest) $("humanAnswer").value = "";
    const options = $("humanOptions");
    options.replaceChildren();
    if (question) (data.options || []).forEach(option => {
        const button = document.createElement("button");
        button.textContent = String(option);
        button.addEventListener("click", () => { $("humanAnswer").value = String(option); });
        options.append(button);
    });
    const preview = $("humanScreenshot");
    preview.hidden = !confirm;
    if (confirm) {
        const image = new Image();
        image.onload = () => {
            if (humanRequest?.id !== data.id) return;
            preview.width = image.width; preview.height = image.height;
            const ctx = preview.getContext("2d");
            ctx.drawImage(image, 0, 0);
            const point = data.parameters?.point;
            if (Array.isArray(point) && point.length === 2) {
                ctx.strokeStyle = "#ff5c5c"; ctx.lineWidth = 4;
                ctx.beginPath(); ctx.arc(point[0] / 1000 * preview.width,
                    point[1] / 1000 * preview.height, 18, 0, 2 * Math.PI); ctx.stroke();
            }
        };
        image.src = "data:image/jpeg;base64," + data.screenshot_b64;
    }
    humanActions.replaceChildren();
    let first;
    if (confirm) {
        first = humanButton("拒绝并终止", () => humanReply({ approved: false }), "humanReject");
        humanButton("仅允许这一次", () => humanReply({ approved: true }), "humanAllow");
        humanButton("暂停任务", () => socket.emit("pause"), "humanPause");
    } else if (question) {
        first = humanButton("提交回答", () => {
            const answer = $("humanAnswer").value.trim();
            if (answer) humanReply({ answer });
        }, "humanSubmit");
        const Speech = window.SpeechRecognition || window.webkitSpeechRecognition;
        const voice = humanButton("语音填写草稿", () => {
            if (!Speech) return;
            const recognition = new Speech();
            const requestId = data.id;
            recognition.lang = "zh-CN";
            recognition.onresult = event => {
                if (humanRequest?.id === requestId) $("humanAnswer").value = event.results[0][0].transcript;
            };
            recognition.onerror = () => {
                if (humanRequest?.id === requestId) $("humanCountdown").textContent = "语音识别不可用，请输入文字回答。";
            };
            recognition.start();
        }, "humanVoice");
        voice.disabled = !Speech;
        voice.title = "语音只填入草稿，提交前可修改；浏览器可能使用系统语音服务";
    } else {
        first = humanButton("已手动完成，重新观察并继续", () => humanReply({ resume: true }), "humanResume");
    }
    humanButton("终止任务", () => socket.emit("stop"), "humanStop");
    clearInterval(humanTimer);
    const deadline = performance.now() + data.timeout_seconds * 1000;
    function tick() {
        const seconds = Math.max(0, Math.ceil((deadline - performance.now()) / 1000));
        $("humanCountdown").textContent = confirm ? `${seconds} 秒后自动拒绝` : question ?
            (data.timed_out || seconds === 0 ? "超过 5 分钟未回复，任务已暂停；仍可回答或终止。" : `${seconds} 秒未回复后暂停`) :
            "接管没有自动恢复时限，完成后请明确继续。";
        if (confirm && seconds === 0) $("humanAllow").disabled = true;
    }
    tick(); humanTimer = setInterval(tick, 1000);
    if (!humanDialog.open) humanDialog.showModal();
    first.focus();
});
