"""测试包。运行：python -m unittest discover -s tests -t . -v

退出前统一在主线程回收残留的 Tk 对象：部分界面测试会触发多线程（HTTP 服务、
工作线程），如果 Tk 变量留到解释器退出时才回收，可能被守护线程意外析构，
表现为 `Tcl_AsyncDelete: async handler deleted by the wrong thread` 硬崩溃。
"""

import atexit
import gc
import unittest


def _collect_after_each_test() -> None:
    """每个测试结束在主线程回收一次：界面测试的 Tk 控件/变量多有循环引用，
    留到后面的多线程测试里才被 GC，就会在错误线程析构 Tcl 对象。"""
    original = unittest.TestResult.stopTest

    def stop_test(self, test):  # noqa: N802 - 覆盖 unittest 的方法名
        original(self, test)
        gc.collect()

    unittest.TestResult.stopTest = stop_test


def _cleanup_tk() -> None:
    try:
        import tkinter as tk
    except Exception:  # noqa: BLE001 - 没装 Tk 的环境直接跳过
        return
    root = getattr(tk, "_default_root", None)
    if root is not None:
        try:
            root.destroy()
        except Exception:  # noqa: BLE001 - 已销毁或窗口不可用
            pass
    gc.collect()


_collect_after_each_test()
atexit.register(_cleanup_tk)
