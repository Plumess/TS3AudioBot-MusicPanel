import json
import threading
import unittest
from contextlib import nullcontext
from unittest.mock import Mock

from musicpanel_gateway.bot import SocketBot, queue_value, yun_queue_page
from musicpanel_gateway.gateway import Gateway, Rejected
from musicpanel_protocol import BotError


REVISION = "a" * 32
PREVIEW = "1: A\n2: B\n3: C\n"


def cloud_page(offset=0, count=8):
    return {"mode": 1, "total": count, "offset": offset, "revision": REVISION,
            "titles": [f"Track {index + 1}" for index in range(offset, min(offset + 6, count))],
            "ids": [f"{index:032x}" for index in range(offset, min(offset + 6, count))]}


class QueueTest(unittest.TestCase):
    def test_legacy_uses_actual_total_in_every_mode(self):
        for index, mode in enumerate(("顺序播放", "当顺序循环", "随机播放", "随机循环")):
            for position in (0, 5, 12):
                with self.subTest(mode=mode, position=position):
                    text = f"当前播放模式：{mode}\r\n播放列表 [URL=x]Songs[/URL] [{position}/8]\r\n{PREVIEW}"
                    self.assertEqual((index, ["A", "B", "C"], 8), queue_value("yun", text))

    def test_unavailable_count_is_distinct_from_empty(self):
        self.assertIsNone(queue_value("yun", PREVIEW)[2])
        self.assertEqual(0, queue_value("yun", "播放列表为空")[2])

    def test_bili_keeps_source_total_and_preview(self):
        value = json.dumps({"mode": "seq", "titles": ["A", "B", "C"], "remaining": 8})
        self.assertEqual((0, ["A", "B", "C"], 8), queue_value("bili", value))

    def test_page_validation(self):
        self.assertEqual(cloud_page(6), yun_queue_page(json.dumps(cloud_page(6)), 6))
        self.assertEqual([], yun_queue_page(json.dumps(cloud_page(count=0)), 0)["titles"])
        for fields in ({"total": 3}, {"offset": 7}, {"revision": None}, {"titles": ["A"]}, {"mode": True},
                       {"ids": ["a" * 32] * 2}, {"ids": ["not-an-id", "b" * 32]}):
            with self.subTest(fields=fields), self.assertRaises(ValueError):
                yun_queue_page(json.dumps({**cloud_page(6), **fields}), 6)

    def test_state_pages_only_when_requested_and_falls_back(self):
        bot = SocketBot({"socket": "/private/panel.sock"}, "a" * 64)
        bot.song = Mock(return_value={"source": "yun", "volume": 50})
        bot.command = Mock(side_effect=lambda name, *_: (
            json.dumps(cloud_page()) if name == "yun.panelqueue" else f"播放列表 [12/8]\n{PREVIEW}"))
        self.assertNotIn("queue", bot.state(False))
        bot.command.assert_not_called()
        state = bot.state(True)
        self.assertEqual((1, cloud_page()["titles"], 8), state["queue"])
        self.assertEqual(REVISION, state["queue_revision"])
        self.assertEqual(cloud_page()["ids"], state["queue_ids"])
        bot.command.side_effect = [BotError("unsupported"), f"播放列表 [12/8]\n{PREVIEW}"]
        self.assertEqual((-1, ["A", "B", "C"], 8), bot.state(True)["queue"])

    def test_read_only_paging_same_channel_and_matching_revision(self):
        gateway = Gateway.__new__(Gateway)
        gateway.grants = Mock()
        gateway.grants.verify.return_value = ("uid", False, "7")
        gateway.bot = Mock()
        gateway.bot.caller.return_value = nullcontext()
        gateway.bot.shared_channel.return_value = "7"
        gateway.bot.song.return_value = {"source": "yun"}
        gateway.bot.queue_page.return_value = cloud_page(6)
        gateway.bot_lock = threading.Lock()
        body = {"offset": 6, "revision": REVISION}
        self.assertEqual(cloud_page(6), gateway.dispatch("queue", "token", body))
        with self.assertRaises(Rejected) as stale:
            gateway.dispatch("queue", "token", {**body, "revision": "b" * 32})
        self.assertEqual((409, "queue_changed"), (stale.exception.status, stale.exception.code))
        with self.assertRaises(Rejected) as invalid:
            gateway.dispatch("queue", "token", {**body, "offset": 5})
        self.assertEqual(400, invalid.exception.status)
        gateway.bot.shared_channel.return_value = "8"
        with self.assertRaises(Rejected) as denied:
            gateway.dispatch("queue", "token", body)
        self.assertEqual(403, denied.exception.status)

    def test_edits_require_control_and_a_current_entry(self):
        gateway = Gateway.__new__(Gateway)
        gateway.grants = Mock()
        gateway.bot = Mock()
        gateway.bot.caller.return_value = nullcontext()
        gateway.bot.shared_channel.return_value = "7"
        gateway.bot.song.return_value = {"source": "yun"}
        gateway.bot_lock = threading.Lock()
        body = {"action": "remove", "revision": REVISION, "entry": "c" * 32}
        gateway.grants.verify.return_value = ("uid", False, "7")
        with self.assertRaises(Rejected) as denied:
            gateway.dispatch("queue-edit", "token", body)
        self.assertEqual((403, "read_only"), (denied.exception.status, denied.exception.code))
        gateway.bot.command.assert_not_called()

        gateway.grants.verify.return_value = ("uid", True, "7")
        with self.assertRaises(Rejected) as malformed:
            gateway.dispatch("queue-edit", "token", {**body, "entry": "3"})
        self.assertEqual(400, malformed.exception.status)
        gateway.bot.command.assert_not_called()

        gateway.bot.command.return_value = "queue_changed"
        with self.assertRaises(Rejected) as stale:
            gateway.dispatch("queue-edit", "token", body)
        self.assertEqual((409, "queue_changed"), (stale.exception.status, stale.exception.code))
        gateway.bot.command.assert_called_once_with("yun.paneledit", "remove", REVISION, "c" * 32)
        gateway.bot.command.return_value = "ok"
        self.assertEqual({"ok": True}, gateway.dispatch("queue-edit", "token", {**body, "action": "next"}))

        gateway.bot.command.reset_mock()
        gateway.bot.shared_channel.return_value = "8"
        with self.assertRaises(Rejected) as moved:
            gateway.dispatch("queue-edit", "token", body)
        self.assertEqual((403, "different_channel"), (moved.exception.status, moved.exception.code))
        gateway.bot.command.assert_not_called()


if __name__ == "__main__":
    unittest.main()
