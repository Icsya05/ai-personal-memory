import unittest
from personal_memory.retrieval import search


class RankingTest(unittest.TestCase):
    def test_concise_and_equivalent_evidence(self):
        for query, topic, text, noise in [
            ("如何两两比较报价", "采购", "逐对比较不同供货商", "如何整理报价并比较"),
            ("森林步道徒步", "森林", "我爱森林", "森林步道徒步"),
        ]:
            rows = [dict(id=str(i), kind="experience", subject="self", topic=t, text=b)
                    for i,(t,b) in enumerate([("杂记",noise+"其他"*450),(topic,text)])]
            result = search(rows,dict(query=query,strategy="hybrid"),vector_scores={"0":0.89,"1":0.89})
            self.assertEqual("1",result[0]["id"])
