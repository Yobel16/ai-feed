import unittest
from feed import feed as f


class T(unittest.TestCase):
    def test_find_children_nested(self):
        r = {"successful": True, "data": {"data": {"children": [{"kind": "t3", "data": {"id": "a"}}]}}}
        self.assertEqual(len(f.find_children(r)), 1)
        self.assertIsNone(f.find_children({"x": 1}))
        r2 = {"children": ["t3_a"], "data": {"children": [{"data": {"id": "b"}}]}}
        self.assertEqual(f.find_children(r2)[0]["data"]["id"], "b")

    def test_norm_reddit(self):
        n = f.norm_reddit({"data": {"id": "abc", "subreddit": "ClaudeCode", "title": "T", "permalink": "/r/x/1", "score": 9, "is_self": True}})
        self.assertEqual((n["id"], n["src"], n["url"]), ("r_abc", "r/ClaudeCode", "https://www.reddit.com/r/x/1"))
        self.assertIsNone(f.norm_reddit({"data": {}}))

    def test_pick_threshold_and_saved(self):
        items = [{"id": "a", "title": "A", "url": "u", "src": "s"}, {"id": "b", "title": "B", "url": "u", "src": "s"}]
        r = [{"id": "a", "score": 8}, {"id": "b", "score": 3}, {"id": "zzz", "score": 9}]
        self.assertEqual([x["id"] for x in f.pick(items, r, set())], ["a"])
        self.assertEqual([x["id"] for x in f.pick(items, r, {"b"})], ["a", "b"])

    def test_messages_chunk_and_escape(self):
        big = [{"id": str(i), "title": "<T>" * 30, "url": "http://x/?a=1&b=2", "src": "s", "summary": "x" * 200, "category": "tip", "rscore": 9} for i in range(15)]
        msgs = f.build_messages([], big)
        self.assertTrue(all(len(m) <= 4096 for m in msgs))
        self.assertNotIn("<T>", "".join(msgs))
        self.assertEqual(f.build_messages([], []), ["Nothing above threshold today."])


if __name__ == "__main__":
    unittest.main()
