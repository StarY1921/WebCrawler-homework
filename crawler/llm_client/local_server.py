"""本地模型进程管理：按需启动、退出停止。

边界刻意画得很窄：

* 只管理回环地址（127.0.0.1 / localhost / ::1）上的服务；
* 启动前先探活，已经有人开着的服务一律沿用，不接管、不停止；
* 只停止本进程自己拉起的子进程，手动用 Start.bat 开的服务不会被误杀；
* 启动命令和参数全部来自配置，不把模型路径 / 端口写死在代码里。
"""

from __future__ import annotations

import logging
import os
import subprocess
import threading
import time
from pathlib import Path
from typing import Any, Callable, Optional
from urllib.parse import urlsplit

import requests

from .client import LlmError
from .config import LlmConfig

logger = logging.getLogger("crawler.llm")

HealthCheck = Callable[[str, float], bool]
PopenFactory = Callable[..., Any]
TerminateFunc = Callable[[Any], None]

_manager_lock = threading.Lock()
_manager: Optional["LocalModelManager"] = None


def _is_loopback(base_url: str) -> bool:
    try:
        host = (urlsplit(str(base_url or "")).hostname or "").strip().lower()
    except ValueError:
        return False
    return host in ("127.0.0.1", "localhost", "::1")


def _models_url(base_url: str) -> str:
    value = str(base_url or "").strip().rstrip("/")
    if value.endswith("/chat/completions"):
        value = value[: -len("/chat/completions")]
    if not value.endswith("/v1"):
        value += "/v1"
    return value + "/models"


def _default_health(url: str, timeout: float) -> bool:
    try:
        response = requests.get(url, timeout=timeout)
        return response.status_code == 200
    except requests.exceptions.RequestException:
        return False


def _terminate_process(process: Any) -> None:
    """Windows 上按进程树结束；其他平台走 terminate。"""
    pid = getattr(process, "pid", None)
    if os.name == "nt" and pid:
        subprocess.run(
            ["taskkill", "/PID", str(pid), "/T", "/F"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
        )
        return
    process.terminate()


class LocalModelManager:
    """一个进程内共享的本地模型管理器。"""

    def __init__(
        self,
        config: LlmConfig,
        *,
        health_check: Optional[HealthCheck] = None,
        popen: Optional[PopenFactory] = None,
        terminate: Optional[TerminateFunc] = None,
        logger_: Optional[logging.Logger] = None,
    ) -> None:
        self.config = config
        self.logger = logger_ or logger
        self._health_check = health_check or _default_health
        self._popen = popen or subprocess.Popen
        self._terminate = terminate or _terminate_process
        self._lock = threading.RLock()
        self._process: Optional[Any] = None
        self._started_by_us = False

    @property
    def health_url(self) -> str:
        return _models_url(self.config.base_url)

    def is_healthy(self) -> bool:
        return bool(self._health_check(self.health_url, 2.0))

    def ensure_started(self) -> bool:
        """按需拉起服务；返回 False 表示没启动（非回环地址或未开 autostart）。"""
        with self._lock:
            if not _is_loopback(self.config.base_url):
                self.logger.info(
                    "LLM 地址不是回环地址，跳过本地模型自动启动：%s",
                    self.config.base_url,
                )
                return False
            if self._process is not None and self._process.poll() is None and self.is_healthy():
                return True
            if self.is_healthy():
                self._started_by_us = False
                self._process = None
                self.logger.info("本地模型已在运行，沿用现有进程")
                return True
            if not self.config.autostart:
                return False
            if not self.config.server_cmd:
                raise LlmError("LLM_AUTOSTART=1 但没有配置 LLM_SERVER_CMD")

            args = [self.config.server_cmd, *self.config.server_args]
            cwd = self.config.server_cwd or None
            if cwd is None:
                candidate = Path(self.config.server_cmd).expanduser()
                if candidate.parent != Path("."):
                    cwd = str(candidate.parent)
            self.logger.info("正在启动本地模型：%s", self.config.server_cmd)
            process = self._popen(
                args,
                cwd=cwd,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )

            deadline = time.monotonic() + self.config.server_start_timeout
            while time.monotonic() < deadline:
                if process.poll() is not None:
                    # 端口可能已被另一个服务占用；再确认一次，能连上就沿用
                    if self.is_healthy():
                        self._process = None
                        self._started_by_us = False
                        self.logger.info("本地模型已被其他进程占用，沿用现有服务")
                        return True
                    self._terminate(process)
                    raise LlmError(
                        f"本地模型进程提前退出（code={getattr(process, 'returncode', '?')}）"
                    )
                if self.is_healthy():
                    self._process = process
                    self._started_by_us = True
                    self.logger.info(
                        "本地模型已就绪（pid=%s）", getattr(process, "pid", "?")
                    )
                    return True
                time.sleep(0.3)

            self._terminate(process)
            raise LlmError(
                f"本地模型启动超时（{self.config.server_start_timeout:.0f} 秒）"
            )

    def stop(self) -> None:
        """只停止自己拉起的进程；外部服务一律不动。"""
        with self._lock:
            process = self._process
            self._process = None
            if process is None or not self._started_by_us:
                return
            self._started_by_us = False
            if process.poll() is not None:
                return
            self.logger.info("正在停止本地模型（pid=%s）", getattr(process, "pid", "?"))
            try:
                self._terminate(process)
            except Exception:  # noqa: BLE001 - 退出清理失败不影响结果
                self.logger.debug("停止本地模型失败", exc_info=True)
            try:
                process.wait(timeout=self.config.server_stop_timeout)
            except Exception:  # noqa: BLE001 - 超时再强杀
                try:
                    process.kill()
                except Exception:  # noqa: BLE001 - 已经退出
                    pass


def get_local_server(
    config: LlmConfig, *, logger_: Optional[logging.Logger] = None
) -> LocalModelManager:
    """进程内单例；配置变化时先停旧进程再换新。"""
    global _manager
    with _manager_lock:
        if _manager is None or _manager.config != config:
            if _manager is not None:
                _manager.stop()
            _manager = LocalModelManager(config, logger_=logger_)
        return _manager


def stop_local_server(*, force: bool = False) -> None:
    """停止本进程拉起的服务；``force`` 忽略 autostop 开关。"""
    global _manager
    with _manager_lock:
        manager = _manager
        if manager is None:
            return
        should_stop = force or manager.config.autostop
        if should_stop:
            _manager = None
    if should_stop:
        manager.stop()
