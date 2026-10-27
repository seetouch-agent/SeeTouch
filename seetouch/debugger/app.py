"""Flask + SocketIO 调试器服务。

启动后在浏览器中提供图形化调试界面:
  - 实时截图 + 动作标注
  - prompt / 模型输出 / 动作 / token 用量展示
  - 单步(Step)/ 连续(Run)/ 暂停(Pause)/ 停止(Stop)控制
  - 历史步骤回看
"""

from __future__ import annotations

import logging
import os
import webbrowser
from pathlib import Path

from flask import Flask, send_from_directory, request
from flask_socketio import SocketIO

from ..config import AppSettings, load_env
from ..core.event_bus import EventBus
from ..core.runner import Runner
from ..core.control import ExecutionControl
from ..device.android.controller import AndroidController
from ..logging_config import configure_logging
from ..reasoning.factory import DEFAULT_DEBUG_REASONER, create_reasoner
from ..safety.guard import Guard
from .debug_session import DebugSession, StepData, _image_to_b64
from .interaction import HumanInteraction


logger = logging.getLogger(__name__)

STATIC_DIR = Path(__file__).parent / "static"


def create_app(
    settings: AppSettings | None = None,
    reasoner_name: str = DEFAULT_DEBUG_REASONER,
) -> tuple[Flask, SocketIO]:
    """创建 Flask 应用和 SocketIO 实例。"""
    app = Flask(__name__, static_folder=str(STATIC_DIR), static_url_path="/static")
    app.config["SECRET_KEY"] = os.urandom(24).hex()
    socketio = SocketIO(app, async_mode="threading")

    # 延迟初始化的调试会话
    debug_session: DebugSession | None = None
    human: HumanInteraction | None = None
    owner: str | None = None

    def authorized():
        return owner is not None and request.sid == owner

    # ======================== HTTP 路由 ========================

    @app.route("/")
    def index():
        return send_from_directory(str(STATIC_DIR), "index.html")

    @app.route("/api/status")
    def status():
        # This unauthenticated endpoint exposes no task details.
        return {"state": "idle" if debug_session is None else debug_session.state}

    # ======================== SocketIO 事件 ========================

    @socketio.on("connect")
    def on_connect():
        logger.info("client connected")
        socketio.emit("status", {"state": "idle"}, to=request.sid)

    @socketio.on("disconnect")
    def on_disconnect():
        if authorized() and debug_session:
            if human:
                human.cancel()
            debug_session.do_stop()

    @socketio.on("interaction_reply")
    def on_interaction_reply(data):
        if human is None or not human.respond(request.sid, data if isinstance(data, dict) else {}):
            socketio.emit("error", {"message": "回复已失效或不属于当前交互"}, to=request.sid)

    @socketio.on("start")
    def on_start(data):
        nonlocal debug_session, human, owner

        if debug_session is not None and debug_session.worker_alive:
            socketio.emit("error", {"message": "当前任务尚未结束，请先停止并等待退出"}, to=request.sid)
            return

        data = data if isinstance(data, dict) else {}
        instruction = str(data.get("instruction", "")).strip()
        if not instruction:
            socketio.emit("error", {"message": "指令不能为空"}, to=request.sid)
            return

        try:
            max_steps = int(data.get("max_steps", 45))
            timeout = int(data.get("confirmation_timeout", 60))
            if not 1 <= max_steps <= 200 or not 30 <= timeout <= 300:
                raise ValueError()
        except (ValueError, TypeError):
            socketio.emit("error", {"message": "步数须为 1–200，确认时限须为 30–300 秒"}, to=request.sid)
            return
        serial = data.get("serial") or (settings.device_serial if settings else None)

        try:
            # 初始化设备和推理器
            device = AndroidController(serial=serial)
            reasoner = create_reasoner(reasoner_name)

            owner = request.sid
            session_owner = owner
            def emit(event, data):
                if event == "interaction" and data.get("screenshot_path"):
                    from PIL import Image
                    with Image.open(data["screenshot_path"]) as image:
                        data = {**data, "screenshot_b64": _image_to_b64(image)}
                socketio.emit(event, data, to=session_owner)
            control = ExecutionControl()
            human = HumanInteraction(control, lambda data: emit("interaction", data), owner,
                                     confirmation_timeout=timeout)
            guard = Guard(request_fn=human.request)

            # 创建事件总线(生命周期与任务绑定)
            event_bus = EventBus()

            runner = Runner(
                device=device,
                reasoner=reasoner,
                guard=guard,
                runs_dir=settings.runs_dir if settings else "runs",
                event_bus=event_bus,
                control=control,
                interaction=human.request,
            )

            debug_session = DebugSession(runner, event_bus=event_bus)

            # 设置回调
            def on_step_result(step_data: StepData):
                emit("step_result", step_data.to_dict())

            def on_task_finished(summary: dict):
                emit("task_finished", summary)

            def on_error(message: str):
                emit("error", {"message": message})

            def on_state_change(state: str):
                emit("status", {"state": state})

            def on_step_progress(data: dict):
                emit("step_progress", data)

            def on_log(data: dict):
                emit("log", data)

            debug_session.on_step_result = on_step_result
            debug_session.on_task_finished = on_task_finished
            debug_session.on_error = on_error
            debug_session.on_state_change = on_state_change
            debug_session.on_step_progress = on_step_progress
            debug_session.on_log = on_log

            debug_session.start_task(instruction, max_steps=max_steps)
            emit("status", {"state": debug_session.state})
            logger.info("debug task started")

        except Exception as exc:
            logger.error("start task failed: %s", type(exc).__name__)
            socketio.emit("error", {"message": f"启动失败: {type(exc).__name__}"}, to=request.sid)

    @socketio.on("step")
    def on_step():
        if not authorized():
            return
        if debug_session is None:
            socketio.emit("error", {"message": "没有活跃的任务,请先输入指令并启动"})
            return
        try:
            debug_session.do_step()
            socketio.emit("status", {"state": debug_session.state})
        except RuntimeError as exc:
            socketio.emit("error", {"message": str(exc)})

    @socketio.on("run")
    def on_run():
        if not authorized():
            return
        if debug_session is None:
            socketio.emit("error", {"message": "没有活跃的任务,请先输入指令并启动"})
            return
        try:
            debug_session.do_run()
            socketio.emit("status", {"state": debug_session.state})
        except RuntimeError as exc:
            socketio.emit("error", {"message": str(exc)})

    @socketio.on("pause")
    def on_pause():
        if not authorized():
            return
        if debug_session is None:
            return
        debug_session.do_pause()
        if human:
            human.cancel(stopped=False)
        socketio.emit("status", {"state": debug_session.state})

    @socketio.on("stop")
    def on_stop():
        if not authorized() or debug_session is None:
            return
        if human:
            human.cancel()
        debug_session.do_stop()
        socketio.emit("status", {"state": "paused"}, to=request.sid)

    @socketio.on("get_history")
    def on_get_history():
        if not authorized():
            return
        if debug_session is None:
            socketio.emit("history", {"steps": []})
            return
        socketio.emit("history", {
            "steps": [s.to_dict() for s in debug_session.step_history]
        }, to=request.sid)

    return app, socketio


def run_server(
    port: int = 5000,
    settings: AppSettings | None = None,
    reasoner_name: str = DEFAULT_DEBUG_REASONER,
) -> None:
    """启动调试器 Web 服务。"""
    load_env()
    if settings is None:
        settings = AppSettings.from_env()
    configure_logging(settings.log_level)

    app, socketio = create_app(settings, reasoner_name=reasoner_name)

    url = f"http://localhost:{port}"
    logger.info("SeeTouch Debugger starting at %s", url)
    print(f"\n  SeeTouch Debugger: {url}\n")

    # 尝试自动打开浏览器
    try:
        webbrowser.open(url)
    except Exception:
        pass

    socketio.run(app, host="127.0.0.1", port=port, debug=False, allow_unsafe_werkzeug=True)
