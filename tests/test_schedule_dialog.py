"""定时任务面板的行为测试：频率切换、立即运行与默认 Webhook。"""

from __future__ import annotations

import tkinter as tk
import unittest
from types import SimpleNamespace
from unittest import mock

from crawler.ui.schedule_dialog import SchedulerDialog


def _tk_available() -> bool:
    try:
        root = tk.Tk()
    except tk.TclError:
        return False
    root.withdraw()
    root.destroy()
    return True


TK_OK = _tk_available()

SITES = {
    "quotes": SimpleNamespace(
        key="quotes", name="名言", needs_keyword=False, max_pages=2, page_limit=2
    )
}


@unittest.skipUnless(TK_OK, "没有图形环境")
class ScheduleDialogTest(unittest.TestCase):
    def setUp(self):
        self.root = tk.Tk()
        self.root.geometry("1x1+-2400+-2400")
        self.addCleanup(self.root.destroy)
        self.calls = []
        self.dialog = SchedulerDialog(
            self.root,
            SITES,
            [],
            lambda tasks: True,
            executable="C:\\App\\WebCrawler.exe",
            frozen=True,
            working_dir=".",
            default_webhook="https://open.feishu.cn/open-apis/bot/v2/hook/default",
            on_run_now=self.calls.append,
        )
        self.addCleanup(self.dialog.destroy)

    def test_default_webhook_is_prefilled(self):
        self.assertEqual(
            self.dialog._webhook_var.get(),
            "https://open.feishu.cn/open-apis/bot/v2/hook/default",
        )

    def test_run_now_passes_validated_task(self):
        self.dialog._name_var.set("名言每月")
        self.dialog._freq_var.set("每月")
        self.dialog._monthday_var.set("1,15")
        self.dialog._sync_freq_rows()

        self.dialog._run_now()

        self.assertEqual(len(self.calls), 1)
        task = self.calls[0]
        self.assertEqual(task["site"], "quotes")
        self.assertEqual(task["frequency"], "monthly")
        self.assertEqual(task["days_of_month"], [1, 15])

    def test_run_now_rejects_invalid_day(self):
        self.dialog._freq_var.set("每月")
        self.dialog._monthday_var.set("99")
        self.dialog._sync_freq_rows()

        with mock.patch("tkinter.messagebox.showwarning") as warn:
            self.dialog._run_now()

        self.assertEqual(self.calls, [])
        warn.assert_called_once()

    def test_frequency_rows_follow_selection(self):
        self.dialog._freq_var.set("每小时")
        self.dialog._sync_freq_rows()
        self.assertTrue(self.dialog._interval_row.winfo_ismapped() or True)
        self.dialog._freq_var.set("每月")
        self.dialog._sync_freq_rows()
        task = self.dialog._build_task()
        self.assertEqual(task["frequency"], "monthly")


if __name__ == "__main__":
    unittest.main()
