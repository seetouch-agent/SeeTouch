"""Terminal adapter for the same HumanInteraction channel used by the Web UI."""
from __future__ import annotations

import os
import queue
import sys
import threading
import time

from ..core.control import ExecutionControl
from ..core.interaction import HumanInteraction


class TerminalInput:
    """Poll real terminals without a blocking stdin thread or accepting piped approvals."""
    def __init__(self):
        self._buffer = ""

    def begin_request(self):
        if not sys.stdin.isatty():
            raise EOFError()
        self._buffer = ""
        if os.name == "nt":
            import msvcrt
            while msvcrt.kbhit():
                msvcrt.getwch()
        else:
            import termios
            termios.tcflush(sys.stdin, termios.TCIFLUSH)

    def read_line(self, timeout: float) -> str | None:
        if os.name != "nt":
            import select
            if not select.select([sys.stdin], [], [], timeout)[0]:
                return None
            line = sys.stdin.readline()
            if not line:
                raise EOFError()
            return line.rstrip("\r\n")
        import msvcrt
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if not msvcrt.kbhit():
                time.sleep(0.01)
                continue
            char = msvcrt.getwch()
            if char == "\x03":
                raise KeyboardInterrupt()
            if char in {"\x04", "\x1a"}:
                raise EOFError()
            if char in {"\x00", "\xe0"}:
                msvcrt.getwch()
            elif char in {"\r", "\n"}:
                print()
                line, self._buffer = self._buffer, ""
                return line
            elif char == "\b":
                if self._buffer:
                    self._buffer = self._buffer[:-1]
                    print("\b \b", end="", flush=True)
            elif char.isprintable() and len(self._buffer) < 8192:
                self._buffer += char
                print(char, end="", flush=True)
        return None


class ConsoleInteraction:
    def __init__(self, control: ExecutionControl, *, reader=None, output=print,
                 confirmation_timeout: float = 60, question_timeout: float = 300):
        self.control = control
        self.reader = reader if reader is not None else TerminalInput()
        self.output = output
        self._events: queue.Queue = queue.Queue()
        self.human = HumanInteraction(control, self._events.put, "terminal",
                                      confirmation_timeout=confirmation_timeout,
                                      question_timeout=question_timeout)

    def request(self, data: dict) -> dict:
        result, errors = [], []
        def wait_for_human():
            try:
                result.append(self.human.request(data))
            except BaseException as exc:
                errors.append(exc)
        # The helper only waits on the shared condition. stdin is read on the calling
        # thread, so timeout/cancel cannot leave a blocked reader stealing later input.
        worker = threading.Thread(target=wait_for_human, name="cli-human-wait")
        worker.start()
        pending = None
        try:
            while worker.is_alive():
                try:
                    event = self._events.get(timeout=0.02)
                except queue.Empty:
                    event = None
                if event and not event.get("closed"):
                    if event.get("timed_out"):
                        self.output("超过5分钟未答，任务已暂停；可继续回答或输入 /cancel 终止。")
                    elif pending is None:
                        pending = event
                        self.reader.begin_request()
                        self._show(pending)
                if pending is None:
                    continue
                line = self.reader.read_line(0.05)
                if line is None:
                    continue
                if not worker.is_alive():
                    break  # Never apply late input to a subsequent interaction.
                reply = self._reply(pending, line)
                if reply is not None:
                    if self.human.respond("terminal", {"id": pending["id"], **reply}):
                        worker.join()  # Do not consume the next question's input while closing.
                        break
                    self.output("回复已失效，未执行操作。")
        except (EOFError, KeyboardInterrupt, OSError):
            self.output("终端输入结束，任务已终止。")
            self.human.cancel()
        except BaseException:
            self.human.cancel()
            raise
        finally:
            if worker.is_alive():
                self.human.cancel()
            worker.join()
            while not self._events.empty():
                self._events.get_nowait()
        if errors:
            raise errors[0]
        return result[0] if result else {"status": "stopped", "approved": False}

    def _show(self, data):
        kind = data["type"]
        if kind == "ASK_USER":
            self.output("问题：" + str(data.get("question", "")))
            for i, option in enumerate(data.get("options") or [], 1):
                self.output(f"  {i}. {option}")
            self.output("输入回答或选项序号；/cancel 终止。等待期间不自动截图或操作。")
        elif kind == "TAKE_OVER":
            self.output("请在手机上手动完成：" + str(data.get("reason", "")))
            self.output("请勿在终端输入密码或验证码。完成后输入 /continue；/cancel 终止。")
        else:
            self.output("敏感操作：" + str(data.get("description", "")))
            self.output(f"动作：{data.get('action')}；目标：{data.get('parameters', {})}")
            self.output("后果：" + str(data.get("consequences", "可能改变应用数据")))
            self.output("明确输入 /allow 允许本次；/deny 拒绝；超时自动拒绝；/cancel 终止。")

    def _reply(self, data, line):
        line = line.strip()
        if line == "/cancel":
            self.human.cancel()
            return None
        kind = data["type"]
        if kind == "CONFIRM":
            if line in {"/allow", "/deny"}:
                return {"approved": line == "/allow"}
        elif kind == "TAKE_OVER":
            if line == "/continue":
                return {"resume": True}
        elif line and len(line) <= 8192:
            options = data.get("options") or []
            if line.isdecimal() and len(line) < 8 and 1 <= int(line) <= len(options):
                line = str(options[int(line) - 1])
            return {"answer": line}
        self.output("输入无效，请按提示重试；没有执行自动操作。")
        return None
