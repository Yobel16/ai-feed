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


if __name__ == "__main__":
    unittest.main()
