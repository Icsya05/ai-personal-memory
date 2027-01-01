from uuid import uuid4
from datetime import date, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from personal_memory.workspace import Library, OWNER


class PreferenceContextTests(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.lib = Library(Path(tmp.name) / 'test.sqlite')
        grant = self.lib.grant(dict(name='reader', role='reader', scope='selected'))
        self.reader = self.lib.authorize(grant['config']['env']['MEMORY_TOKEN'])

    def save(self, text, kind, topic, **kw):
        data = dict(text=text, kind=kind, topic=topic, subject='self', source_id=str(uuid4()),
                    occurred_on=date.today().isoformat(), readers=[self.reader['app']])
        return self.lib.create({**data, **kw}, OWNER)[1]

    def test_scoped_preferences_are_returned_with_relevant_evidence(self):
        anchor = self.save('二分查找每次排除一半候选范围', 'experience', '算法学习')
        style = self.save('我希望先讲动机和关键观察，再讲代码', 'preference', '算法学习',
                          fact_key='learning.explanation')
        self.save('我喜欢先给旅游景点照片', 'preference', '旅游', fact_key='travel.style')
        self.save('无权访问的私人偏好', 'preference', '算法学习', readers=[], fact_key='private.style')
        self.save('过期的临时偏好', 'preference', '算法学习',
                  occurred_on=(date.today()-timedelta(days=3)).isoformat(),
                  valid_until=(date.today()-timedelta(days=1)).isoformat(), fact_key='temporary.style')
        rows = self.lib.recall(self.reader, dict(query='二分查找', topic='算法学习', task='explain'))['evidence']
        self.assertIn(anchor['id'], [r['id'] for r in rows])
        self.assertIn(style['id'], [r['id'] for r in rows])
        self.assertEqual(2, len(rows))

    def test_no_unrelated_preferences_without_anchor(self):
        self.save('我希望先讲动机', 'preference', '算法学习', fact_key='learning.explanation')
        rows = self.lib.recall(self.reader, dict(query='火星地质', task='explain'))['evidence']
        self.assertFalse(rows)
