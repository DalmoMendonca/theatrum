import unittest
from theatrum import parse_script, plan, batches, extract_html, timestamp
class EngineTest(unittest.TestCase):
    def test_source(self):
        html="<h4>TRIFLES</h4><h2>TRIFLES</h2><p>A: Hello.</p><p>B: (whispers) Yes.</p><h2>THE OUTSIDE</h2><p>A: No.</p>"
        self.assertEqual(extract_html(html,"TRIFLES","THE OUTSIDE"),"A: Hello.\nB: (whispers) Yes.")
    def test_dialogue(self):
        r=parse_script("SCENE: room\nA: (quietly) Hello.\nMore.\n(They leave.)\nB: Yes.\n(CURTAIN)",{"A":{},"B":{}})
        self.assertEqual([x["text"] for x in r],["Hello. More.","Yes."])
        self.assertIn("(They leave.)",r[1]["directions"])
    def test_batch(self):
        r=[{"text":"word "*500,"speaker":"A","shot":1}]
        b=batches(r)
        self.assertTrue(all(sum(len(x["text"]) for x in group)<=1800 for group in b))
        self.assertEqual(" ".join(x["text"] for g in b for x in g).split(),r[0]["text"].split())
    def test_clock(self):
        self.assertEqual(timestamp(3661.234),"01:01:01,234")
if __name__=="__main__":unittest.main()
