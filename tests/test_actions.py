"""页面动作（actions）的解析、执行与配置接入测试。"""

import tempfile
import unittest
from pathlib import Path

import yaml

from crawler.actions import (
    ActionError,
    PageAction,
    actions_to_text,
    parse_action_line,
    parse_actions,
    run_actions,
)
from crawler.config import ConfigError, load_config


class ParseActionTest(unittest.TestCase):
    def test_click_with_modifiers(self):
        action = parse_action_line("click .load-more x3 wait 1.2")
        self.assertEqual(action.action, "click")
        self.assertEqual(action.selector, ".load-more")
        self.assertEqual(action.repeat, 3)
        self.assertAlmostEqual(action.wait, 1.2)

    def test_modifiers_in_any_order(self):
        action = parse_action_line("scroll bottom wait 0.8 x2")
        self.assertEqual(action.action, "scroll")
        self.assertEqual(action.value, "bottom")
        self.assertEqual(action.repeat, 2)
        self.assertAlmostEqual(action.wait, 0.8)

    def test_selector_with_spaces(self):
        action = parse_action_line('click "div.card > a.more" x2')
        self.assertEqual(action.selector, "div.card > a.more")
        self.assertEqual(action.repeat, 2)

    def test_type_keeps_text_spaces(self):
        action = parse_action_line('type "input[name=q]" hello world')
        self.assertEqual(action.action, "type")
        self.assertEqual(action.selector, "input[name=q]")
        self.assertEqual(action.value, "hello world")

    def test_press_and_wait(self):
        self.assertEqual(parse_action_line("press enter").value, "Enter")
        self.assertEqual(parse_action_line("press Esc").value, "Escape")
        wait = parse_action_line("wait 2.5")
        self.assertEqual(wait.action, "wait")
        self.assertEqual(wait.value, "2.5")

    def test_scroll_pixels(self):
        self.assertEqual(parse_action_line("scroll 600").value, "600")

    def test_waitfor_and_stable_scroll(self):
        waitfor = parse_action_line('waitfor ".item" timeout 5 wait 0.2')
        self.assertEqual(waitfor.action, "waitfor")
        self.assertEqual(waitfor.selector, ".item")
        self.assertEqual(waitfor.timeout, 5.0)

        stable = parse_action_line("scroll bottom stable x4 wait 0.3")
        self.assertEqual(stable.value, "bottom")
        self.assertTrue(stable.stable)
        self.assertEqual(stable.repeat, 4)
        self.assertEqual(
            parse_action_line(stable.to_text()).to_text(), stable.to_text()
        )

        with self.assertRaises(ActionError):
            parse_action_line("waitfor .x x3")

    def test_round_trip_text(self):
        lines = [
            "click .more x3 wait 1.2",
            "hover .menu",
            'type "input[name=q]" 爬虫 wait 0.2',
            "press Enter",
            "scroll bottom wait 0.5",
            "wait 0.8",
        ]
        for line in lines:
            parsed = parse_action_line(line)
            again = parse_action_line(parsed.to_text())
            self.assertEqual(again.to_text(), parsed.to_text())

    def test_bad_lines_raise(self):
        for line in (
            "dance .x",
            "click",
            "click .x x0",
            "press F13",
            "scroll sideways",
            "wait soon",
            'click "unclosed',
        ):
            with self.assertRaises(ActionError, msg=line):
                parse_action_line(line)

    def test_too_many_actions(self):
        with self.assertRaises(ActionError):
            parse_actions(["wait 0.1"] * 21)

    def test_multiline_string_and_comments(self):
        actions = parse_actions(
            """
            # 先展开再滚动
            click .more x2 wait 0.2

            scroll bottom
            """
        )
        self.assertEqual([item.action for item in actions], ["click", "scroll"])

    def test_mapping_form(self):
        actions = parse_actions(
            [
                {"action": "click", "selector": ".more", "repeat": 2, "wait": 0.3},
                {"action": "scroll", "value": "top"},
            ]
        )
        self.assertEqual(actions[0].repeat, 2)
        self.assertEqual(actions[1].value, "top")

    def test_mapping_errors(self):
        for raw in (
            [{"action": "jump"}],
            [{"action": "click"}],
            [{"action": "click", "selector": ".x", "speed": 1}],
            [{"action": "wait", "value": "soon"}],
        ):
            with self.assertRaises(ActionError, msg=raw):
                parse_actions(raw)


class FakeBrowser:
    def __init__(self):
        self.calls = []
        self.found = True

    def evaluate(self, js):
        self.calls.append(js)
        return self.found

    def press_key(self, key):
        self.calls.append("press:" + key)


class RunActionsTest(unittest.TestCase):
    def test_runs_in_order_and_repeats(self):
        browser = FakeBrowser()
        actions = parse_actions(["click .more x3 wait 0", "press Enter wait 0"])
        warnings = run_actions(browser, actions, budget=20)
        self.assertEqual(warnings, [])
        self.assertEqual(len(browser.calls), 4)
        self.assertEqual(browser.calls[-1], "press:Enter")

    def test_missing_element_warns_and_skips_repeat(self):
        browser = FakeBrowser()
        browser.found = False
        actions = parse_actions(["click .gone x3 wait 0", "wait 0.1"])
        warnings = run_actions(browser, actions, budget=20)
        self.assertEqual(len(warnings), 1)
        self.assertIn("找不到元素", warnings[0])
        self.assertEqual(len(browser.calls), 1)

    def test_budget_stops_remaining_actions(self):
        browser = FakeBrowser()
        actions = parse_actions(["wait 0.3"] * 3)
        warnings = run_actions(browser, actions, budget=0.2)
        self.assertTrue(warnings)
        self.assertIn("预算", warnings[0])

    def test_empty_actions_do_nothing(self):
        self.assertEqual(run_actions(FakeBrowser(), []), [])


class WaitForAndStableTest(unittest.TestCase):
    def test_waitfor_polls_until_found(self):
        class Browser:
            def __init__(self):
                self.polls = 0
                self.calls = []

            def evaluate(self, js):
                self.calls.append(js)
                self.polls += 1
                return self.polls >= 3

            def press_key(self, key):
                pass

        browser = Browser()
        actions = parse_actions(["waitfor .item timeout 2 wait 0.01"])
        warnings = run_actions(browser, actions, budget=5)
        self.assertEqual(warnings, [])
        self.assertGreaterEqual(sum("querySelector" in js for js in browser.calls), 3)

    def test_scroll_stable_stops_when_height_fixed(self):
        class Browser:
            def __init__(self):
                self.heights = [100, 150, 150, 150]
                self.scrolls = 0

            def evaluate(self, js):
                if "scrollTo" in js:
                    self.scrolls += 1
                    return True
                if "scrollHeight" in js:
                    return self.heights.pop(0) if self.heights else 200
                return True

            def press_key(self, key):
                pass

        browser = Browser()
        actions = parse_actions(["scroll bottom stable x5 wait 0"])
        warnings = run_actions(browser, actions, budget=5)
        self.assertEqual(warnings, [])
        self.assertEqual(browser.scrolls, 2)


class ActionsConfigTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)

    def load(self, site):
        data = {"sites": {"demo": site}}
        path = self.root / "sites.yaml"
        path.write_text(
            yaml.safe_dump(data, allow_unicode=True, sort_keys=False), encoding="utf-8"
        )
        return load_config(path).get("demo")

    def base(self, **extra):
        site = {
            "start_urls": "https://example.com/list",
            "list": {"container": "div.item", "fields": {"title": "h2"}},
        }
        site.update(extra)
        return site

    def test_actions_parsed_when_render_enabled(self):
        site = self.load(
            self.base(render=True, actions=["click .more x2 wait 0.3"])
        )
        self.assertEqual(len(site.actions), 1)
        self.assertEqual(site.actions[0].selector, ".more")
        self.assertEqual(site.actions[0].repeat, 2)

    def test_detail_actions_parsed(self):
        site = self.load(
            self.base(
                render=True,
                list={
                    "container": "div.item",
                    "fields": {"title": "h2", "link": {"selector": "a", "attr": "href"}},
                },
                detail={"url_from": "link", "fields": {"body": "p"}},
                detail_actions=[{"action": "scroll", "value": "bottom"}],
            )
        )
        self.assertEqual(site.detail_actions[0].value, "bottom")

    def test_actions_without_render_rejected(self):
        with self.assertRaises(ConfigError) as ctx:
            self.load(self.base(actions=["scroll bottom"]))
        self.assertIn("render", str(ctx.exception))

    def test_detail_actions_without_detail_rejected(self):
        with self.assertRaises(ConfigError) as ctx:
            self.load(self.base(render=True, detail_actions=["scroll bottom"]))
        self.assertIn("detail", str(ctx.exception))

    def test_json_source_rejects_actions(self):
        with self.assertRaises(ConfigError) as ctx:
            self.load(
                {
                    "source": "json",
                    "start_urls": "https://example.com/api",
                    "list": {"container": "data.list", "fields": {"id": "id"}},
                    "render": True,
                    "actions": ["scroll bottom"],
                }
            )
        self.assertIn("JSON", str(ctx.exception))

    def test_bad_action_line_is_config_error(self):
        with self.assertRaises(ConfigError) as ctx:
            self.load(self.base(render=True, actions=["dance .x"]))
        self.assertIn("页面动作", str(ctx.exception))


class EditorActionsTest(unittest.TestCase):
    def test_form_values_write_actions_and_enable_render(self):
        from crawler.ui.editor import form_values_from_site, site_dict_from_form

        values = {
            "key": "demo",
            "name": "演示",
            "source": "html",
            "start_urls": "https://example.com/list",
            "container": "div.item",
            "containers": "",
            "list_fields": [
                {"name": "title", "selector": "h2", "attr": "text"},
            ],
            "next_selector": "",
            "next_attr": "href",
            "detail_url_from": "",
            "detail_fields": [],
            "unique_by": "",
            "max_pages": "1",
            "delay": "1.0",
            "jitter": "0.3",
            "timeout": "20",
            "retries": "2",
            "respect_robots": True,
            "output": "data/demo",
            "encoding": "",
            "render": False,
            "wait_selector": "",
            "render_wait": "0",
            "actions": "click .more x2 wait 0.4\nscroll bottom",
            "detail_actions": "",
        }
        site = site_dict_from_form(values)
        self.assertTrue(site["render"])
        self.assertEqual(site["actions"], ["click .more x2 wait 0.4", "scroll bottom"])

        form = form_values_from_site("demo", site)
        self.assertIn("click .more x2 wait 0.4", form["actions"])
        self.assertIn("scroll bottom", form["actions"])
        self.assertEqual(form["detail_actions"], "")

    def test_mapping_actions_render_as_lines(self):
        from crawler.ui.editor import form_values_from_site

        form = form_values_from_site(
            "demo",
            {
                "start_urls": ["https://example.com/list"],
                "list": {"container": "div.item", "fields": {"t": "h2"}},
                "render": True,
                "actions": [{"action": "click", "selector": ".more", "repeat": 2}],
            },
        )
        self.assertEqual(form["actions"], "click .more x2 wait 0.5")

    def test_clearing_actions_drops_key(self):
        from crawler.ui.editor import site_dict_from_form

        values = {
            "key": "demo",
            "name": "演示",
            "source": "html",
            "start_urls": "https://example.com/list",
            "container": "div.item",
            "containers": "",
            "list_fields": [{"name": "title", "selector": "h2", "attr": "text"}],
            "next_selector": "",
            "next_attr": "href",
            "detail_url_from": "",
            "detail_fields": [],
            "unique_by": "",
            "max_pages": "1",
            "delay": "1.0",
            "jitter": "0.3",
            "timeout": "20",
            "retries": "2",
            "respect_robots": True,
            "output": "data/demo",
            "encoding": "",
            "render": True,
            "wait_selector": "",
            "render_wait": "0",
            "actions": "",
            "detail_actions": "",
        }
        base = {
            "start_urls": ["https://example.com/list"],
            "list": {"container": "div.item", "fields": {"t": "h2"}},
            "render": True,
            "actions": ["scroll bottom"],
        }
        site = site_dict_from_form(values, base)
        self.assertNotIn("actions", site)


class ActionTextTest(unittest.TestCase):
    def test_actions_to_text(self):
        actions = [
            PageAction(action="click", selector=".more", repeat=2),
            PageAction(action="wait", value="1.5", wait=0.0),
        ]
        self.assertEqual(
            actions_to_text(actions), "click .more x2 wait 0.5\nwait 1.5"
        )


if __name__ == "__main__":
    unittest.main()
