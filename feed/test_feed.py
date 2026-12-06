import unittest
from feed import feed as f


def it(id, bucket, gem=False):
    return {"id": id, "title": id, "url": "u", "src": "s", "bucket": bucket, "gem": gem}


def rate(id, score):
    return {"id": id, "score": score, "category": "tip", "summary": "x"}


class T(unittest.TestCase):
    def test_find_children_nested(self):
        r = {"successful": True, "data": {"data": {"children": [{"kind": "t3", "data": {"id": "a"}}]}}}
        self.assertEqual(len(f.find_children(r)), 1)
        self.assertIsNone(f.find_children({"x": 1}))
        r2 = {"children": ["t3_a"], "data": {"children": [{"data": {"id": "b"}}]}}
        self.assertEqual(f.find_children(r2)[0]["data"]["id"], "b")

    def test_norm_reddit_bucket(self):
        n = f.norm_reddit({"data": {"id": "abc", "subreddit": "mcp", "title": "T", "permalink": "/r/x/1", "score": 9}})
        assert n is not None
        self.assertEqual((n["id"], n["src"], n["bucket"], n["gem"]), ("r_abc", "r/mcp", "auto", False))
        self.assertIsNone(f.norm_reddit({"data": {}}))

    def test_select_slots_no_lending(self):
        items = [it(f"c{i}", "claude") for i in range(9)] + [it("g1", "general"), it("a1", "auto")]
        ratings = [rate(f"c{i}", 9) for i in range(9)] + [rate("g1", 9), rate("a1", 5)]
        out = [x["id"] for x in f.select(items, ratings)]
        self.assertEqual(sum(1 for x in out if x.startswith("c")), 6)  # claude capped at 6
        self.assertIn("g1", out)
        self.assertNotIn("a1", out)  # below threshold, slot not lent to claude

    def test_select_gem_slot(self):
        items = [it("g1", "gem", True), it("g2", "gem", True), it("n1", "claude")]
        out = [x["id"] for x in f.select(items, [rate("g1", 8), rate("g2", 9), rate("n1", 8)])]
        self.assertEqual(out, ["n1", "g2"])  # one gem only, the best
        self.assertEqual(f.select(items, [rate("g1", 7)]), [])  # gem below 8 is dropped

    def test_comment_lines(self):
        resp = {"x": {"children": [{"kind": "t1", "data": {"body": "low", "score": 2}}, {"kind": "t1", "data": {"body": "high", "score": 50}},
                                   {"kind": "more", "data": {"count": 3}}]}}
        lines, top = f.comment_lines(resp)
        self.assertEqual((lines[0], top, len(lines)), ("[50] high", 50, 2))

    def test_messages_chunk_and_escape(self):
        big = [{**it(str(i), "claude"), "title": "<T>" * 30, "url": "http://x/?a=1&b=2", "summary": "x" * 200} for i in range(15)]
        msgs = f.build_messages(big)
        self.assertTrue(all(len(m) <= 4096 for m in msgs))
        self.assertNotIn("<T>", "".join(msgs))
        self.assertEqual(f.build_messages([]), ["Nothing above threshold today."])

    def test_once_per_day_guard(self):
        from datetime import datetime, timezone
        from unittest import mock
        now = datetime(2026, 12, 5, 23, 30, tzinfo=timezone.utc)  # 07:30 PHT 12-06
        self.assertEqual(f.today(now), "2026-12-06")
        p = lambda n, **kw: mock.patch.object(f, n, **kw)
        with p("load_state", return_value={"seen": [], "last_sent": "2026-12-06"}), p("fetch_reddit") as fr, p("send") as snd:
            f.main(now=now)  # same Manila day: return before fetching or sending
        fr.assert_not_called()
        snd.assert_not_called()
        with p("load_state", return_value={"seen": [], "last_sent": "2026-12-05"}), p("fetch_reddit", return_value=[]),                 p("fetch_hn", return_value=[]), p("fetch_releases", return_value=[]), p("fetch_gems", return_value=[]),                 p("send") as snd, p("save_state") as sv:
            f.main(now=now)  # previous day: guard must not block, and must stamp today
        snd.assert_called_once()
        self.assertEqual(sv.call_args[0][0]["last_sent"], "2026-12-06")


if __name__ == "__main__":
    unittest.main()
