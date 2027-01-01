from datetime import date, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from uuid import uuid4
from personal_memory.workspace import Library, OWNER


class TaskPreferenceVisibility(TestCase):
    def test_task_only_preference_must_not_permanently_archive_regular_preference(self):
        self.preference_cycle(False)

    def test_explicit_permanent_correction_never_revives_prior_value(self):
        self.preference_cycle(True)

    def preference_cycle(self,explicit):
        with TemporaryDirectory() as tmp:
            lib=Library(Path(tmp)/'fixture.db')
            def save(text,days,**kw):
                return lib.create(dict(source_id=uuid4().hex,topic='饮品',text=text,
                    subject="self",kind="preference",fact_key="drink.coffee",**kw,
                    occurred_on=str(date.today()-timedelta(days=days))),OWNER)[1]
            durable=save('平时喜欢咖啡',3)
            temporary=save('本周暂时不喝咖啡',1,**(dict(replaces=dict(id=durable["id"],version=1)) if explicit else {}))
            task=lib.dispatch('POST','/projects',dict(title='临时安排',goal='测试'))
            lib.dispatch('POST','/projects/entry',dict(task_id=task['id'],kind='link',
                ref_id=temporary['id'],ref_version=temporary['version'],occurred_on=str(date.today())))
            lib.dispatch('POST','/projects/memory-retention',dict(memory_id=temporary['id'],
                memory_version=temporary['version'],retention='task_only'))
            self.assertEqual([r['id'] for r in lib.recall(OWNER,dict(query='饮品'))['evidence']],[temporary['id']])
            lib.dispatch('PATCH','/projects',dict(task,status='done'))
            rows=lib.recall(OWNER,dict(query='饮品'))['evidence']
            self.assertEqual({r['id'] for r in rows},set() if explicit else {durable['id']})

    def test_inactive_task_goal_does_not_hide_durable_goal(self):
        with TemporaryDirectory() as tmp:
            lib=Library(Path(tmp)/'fixture.db')
            def save(text, days):
                return lib.create(dict(source_id=uuid4().hex, topic='目标规划', text=text,
                    subject='self',kind='goal',fact_key='profile.target',
                    occurred_on=str(date.today()-timedelta(days=days))),OWNER)[1]
            durable=save('长期目标甲',3)
            temporary=save('临时目标乙',1)
            with lib.connection(write=True) as db:
                db.execute('INSERT INTO memory_task_only VALUES (?,0)',(temporary['id'],))
            def current():
                return {r['id'] for r in lib.recall(OWNER,dict(query='目标规划'))['evidence']}
            self.assertEqual(current(),{temporary['id']})
            with lib.connection(write=True) as db:
                db.execute('UPDATE memory_task_only SET inactive=1 WHERE memory_id=?',(temporary['id'],))
            self.assertEqual(current(),{durable['id']})
            with lib.connection(write=True) as db:
                db.execute('UPDATE memory_task_only SET inactive=0 WHERE memory_id=?',(temporary['id'],))
            self.assertEqual(current(),{temporary['id']})
