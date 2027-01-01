import tempfile
import unittest
from datetime import date
from pathlib import Path
from personal_memory.workspace import Library
from personal_memory import retention_exchange as rx
from personal_memory.store import Problem

class RetentionExchange(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.a=Library(Path(temp.name)/'a.db')
        self.b=Library(Path(temp.name)/'b.db')
        self.task=self.a.dispatch('POST','/projects',dict(title='A',goal='Fixture'))
        self.mem=self.a.dispatch('POST','/memories',dict(topic='A',text='Synthetic',
            subject='self',kind='experience',occurred_on=date.today().isoformat()))
        self.a.dispatch('POST','/projects/entry',dict(task_id=self.task['id'],kind='link',
            ref_id=self.mem['id'],ref_version=1,occurred_on=date.today().isoformat()))
    def policy(self,mode):
        self.a.dispatch('POST','/projects/memory-retention',dict(memory_id=self.mem['id'],
            memory_version=1,retention=mode))
    def read(self,lib):
        with lib.connection() as db: return rx.read(db)
    def test_policy_roundtrip_and_late_memory(self):
        self.policy('task_only')
        state=self.read(self.a)
        with self.b.connection(write=True) as db:
            self.assertTrue(rx.commit(db,dict(stamp=self.read(self.b)['stamp'],rows=state['rows'])))
        self.assertEqual(self.read(self.b)['rows'],state['rows'])
        self.policy('durable')
        self.assertEqual(self.read(self.a)['rows'][0]['retention'],'durable')
    def test_backup_preserves_explicit_durable_reset(self):
        from personal_memory import backup
        self.policy('task_only');self.policy('durable')
        with self.a.connection() as db: clear=backup.snapshot(db)
        restored,_=backup.validate(self.a,clear)
        self.assertEqual(restored['retention_registers'][0]['retention'],'durable')
        with self.b.connection(write=True) as db: backup.apply_snapshot(self.b,db,restored)
        self.assertEqual(self.read(self.b)['rows'],self.read(self.a)['rows'])
    def test_task_status_controls_recall_and_projection_not_original(self):
        from personal_memory import index,cloud
        from personal_memory.workspace import OWNER
        self.policy('task_only')
        second=self.a.dispatch('POST','/projects',dict(title='B',goal='Fixture'))
        self.a.dispatch('POST','/projects/entry',dict(task_id=second['id'],kind='link',
            ref_id=self.mem['id'],ref_version=1,occurred_on=date.today().isoformat()))
        self.a.dispatch('PATCH','/projects',dict(self.task,status='done'))
        def visible():
            with self.a.connection() as db:
                where,args=index.scope(OWNER,date.today().isoformat(),None)
                return bool(db.execute(f'SELECT 1 FROM memories m WHERE m.id=:id AND {where}',
                    dict(args,id=self.mem['id'])).fetchone())
        self.assertTrue(visible())
        self.a.dispatch('PATCH','/projects',dict(second,status='done'))
        self.assertFalse(visible())
        with self.a.connection() as db:
            record=next(r for r in cloud.read(db)['records'] if r['id']==self.mem['id'])
        self.assertTrue(record['task_inactive'])
        self.assertEqual(self.a.get(self.mem['id'],OWNER)['text'],'Synthetic')
    def test_stale_and_invalid_do_not_overwrite(self):
        self.policy('task_only')
        state=self.read(self.a)
        with self.a.connection(write=True) as db:
            self.assertFalse(rx.commit(db,dict(stamp=-1,rows=[])))
        with self.assertRaises(Problem):
            with self.a.connection(write=True) as db:
                rx.commit(db,dict(stamp=state['stamp'],rows=[dict(state['rows'][0],retention='bad')]))
        self.assertEqual(self.read(self.a)['rows'],state['rows'])

if __name__=='__main__': unittest.main()
