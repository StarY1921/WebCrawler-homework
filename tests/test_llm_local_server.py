"""本地模型进程管理测试：用假进程 / 假探活，不启动真实模型。"""

import unittest

from crawler.llm_client import LlmConfig, LlmError, LocalModelManager


class FakeProcess:
    def __init__(self, pid: int = 4321, returncode=None):
        self.pid = pid
        self.returncode = returncode
        self.waited = False
        self.killed = False

    def poll(self):
        return self.returncode

    def wait(self, timeout=None):
        self.waited = True
        if self.returncode is None:
            self.returncode = 0
        return self.returncode

    def kill(self):
        self.killed = True
        self.returncode = -9


class FakeHealth:
    """按顺序返回探活结果；最后一个值会一直重复。"""

    def __init__(self, values):
        self.values = list(values)
        self.calls = 0

    def __call__(self, url, timeout):
        self.calls += 1
        if not self.values:
            return False
        if len(self.values) == 1:
            return self.values[0]
        return self.values.pop(0)


def _config(**overrides) -> LlmConfig:
    values = dict(
        enabled=True,
        base_url="http://127.0.0.1:8080/v1",
        autostart=True,
        autostop=True,
        server_cmd="fake-server.exe",
        server_args=("-m", "model.gguf"),
        server_start_timeout=1.0,
        server_stop_timeout=1.0,
        cache="off",
    )
    values.update(overrides)
    return LlmConfig(**values)


def _manager(config, health, *, popen=None, terminate=None):
    return LocalModelManager(
        config,
        health_check=health,
        popen=popen or (lambda *args, **kwargs: FakeProcess()),
        terminate=terminate or (lambda process: setattr(process, "returncode", 0)),
    )


class LocalModelManagerTest(unittest.TestCase):
    def test_existing_server_is_not_owned(self):
        started = []
        manager = _manager(
            _config(),
            FakeHealth([True]),
            popen=lambda *args, **kwargs: started.append(args) or FakeProcess(),
        )
        self.assertTrue(manager.ensure_started())
        self.assertEqual(started, [])
        manager.stop()  # 外部服务，不应停止
        self.assertFalse(manager._started_by_us)

    def test_autostart_disabled_does_not_start(self):
        manager = _manager(
            _config(autostart=False),
            FakeHealth([False]),
            popen=lambda *args, **kwargs: (_ for _ in ()).throw(
                AssertionError("should not start")
            ),
        )
        self.assertFalse(manager.ensure_started())

    def test_starts_and_stops_own_process(self):
        process = FakeProcess()
        terminated = []
        manager = _manager(
            _config(),
            FakeHealth([False, True]),
            popen=lambda *args, **kwargs: process,
            terminate=lambda item: terminated.append(item) or setattr(item, "returncode", 0),
        )
        self.assertTrue(manager.ensure_started())
        self.assertTrue(manager._started_by_us)
        manager.stop()
        self.assertEqual(terminated, [process])
        self.assertFalse(manager._started_by_us)

    def test_process_exit_with_external_server_is_tolerated(self):
        process = FakeProcess(returncode=1)
        manager = _manager(
            _config(),
            FakeHealth([False, True]),
            popen=lambda *args, **kwargs: process,
        )
        self.assertTrue(manager.ensure_started())
        self.assertFalse(manager._started_by_us)
        manager.stop()
        self.assertEqual(process.returncode, 1)

    def test_start_timeout_terminates_process(self):
        process = FakeProcess()
        terminated = []
        manager = _manager(
            _config(server_start_timeout=0.05),
            FakeHealth([False]),
            popen=lambda *args, **kwargs: process,
            terminate=lambda item: terminated.append(item) or setattr(item, "returncode", 0),
        )
        with self.assertRaises(LlmError):
            manager.ensure_started()
        self.assertEqual(terminated, [process])

    def test_process_exit_is_reported(self):
        process = FakeProcess(returncode=2)
        manager = _manager(
            _config(),
            FakeHealth([False]),
            popen=lambda *args, **kwargs: process,
        )
        with self.assertRaises(LlmError):
            manager.ensure_started()

    def test_non_loopback_is_skipped(self):
        manager = _manager(
            _config(base_url="https://api.deepseek.com/v1"),
            FakeHealth([True]),
            popen=lambda *args, **kwargs: (_ for _ in ()).throw(
                AssertionError("should not start")
            ),
        )
        self.assertFalse(manager.ensure_started())


class LocalServerConfigTest(unittest.TestCase):
    def test_server_args_json(self):
        config = LlmConfig.from_env(
            environ={
                "LLM_AUTOSTART": "1",
                "LLM_SERVER_CMD": r"D:\ai\llama-server.exe",
                "LLM_SERVER_ARGS": '["-m","D:\\\\ai\\\\model.gguf","--port","8080"]',
            },
            dotenv_path="__missing__.env",
        )
        self.assertTrue(config.autostart)
        self.assertEqual(config.server_cmd, r"D:\ai\llama-server.exe")
        self.assertEqual(
            config.server_args,
            ("-m", r"D:\ai\model.gguf", "--port", "8080"),
        )

    def test_server_args_fallback_quotes(self):
        config = LlmConfig.from_env(
            environ={"LLM_SERVER_ARGS": '-m "D:\\ai\\my model.gguf" --port 8080'},
            dotenv_path="__missing__.env",
        )
        self.assertEqual(config.server_args, ("-m", r"D:\ai\my model.gguf", "--port", "8080"))

    def test_autostart_and_autostop_defaults(self):
        config = LlmConfig.from_env(environ={}, dotenv_path="__missing__.env")
        self.assertFalse(config.autostart)
        self.assertTrue(config.autostop)


if __name__ == "__main__":
    unittest.main()
