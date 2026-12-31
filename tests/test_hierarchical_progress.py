"""Two-level milestones: real SQLite, evidence, ownership and v1-compatible body."""
import unittest
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
from personal_memory.workspace import Library
from personal_memory import projects,task_cloud
from personal_memory.store import Problem

class HierarchicalProgress(unittest.TestCase):
    def setUp(self):
        self.tmp=TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.lib=Library(Path(self.tmp.name)/'fixture.db')
        self.task=self.lib.dispatch('POST','/projects',dict(title='Fixture',goal='Practice'))['id']
        self.other=self.lib.dispatch('POST','/projects',dict(title='Other',goal='Other'))['id']
        self.day=date.today().isoformat()
    def call(self,verb,path,**data):
        return self.lib.dispatch(verb,'/projects/'+path,dict(task_id=self.task,**data))
    def add(self,title,**kw):
        return self.call('POST','entry',kind='milestone',title=title,body='Criteria',
            occurred_on=self.day,milestone_state='active',**kw)['id']
    def edit(self,id,version,state,body):
        return self.call('PATCH','entry',id=id,version=version,kind='milestone',title='Stage',
            body=body,occurred_on=self.day,milestone_state=state)
    def test_nested_progress_and_guards(self):
        root=self.add('Stage'); child=self.add('Step',parent_id=root)
        page=self.call('POST','milestone-page',offset=0)
        self.assertEqual(page['progress']['total'],1)
        self.assertEqual(page['milestones'][0]['children_progress']['total'],1)
        self.assertEqual(self.call('POST','stage-children',parent_id=root)['milestones'][0]['id'],child)
        with self.assertRaises(Problem):self.add('Nested',parent_id=child)
        with self.assertRaises(Problem):
            self.lib.dispatch('POST','/projects/entry',dict(task_id=self.other,kind='milestone',
                title='Wrong task',body='Criteria',occurred_on=self.day,parent_id=root,milestone_state='active'))
        with self.assertRaises(Problem):self.edit(root,1,'done','Criteria\n\n【完成依据】\nVerified')
        with self.assertRaises(Problem):self.call('DELETE','entry',id=root,version=1)
        self.edit(child,1,'done','Criteria\n\n【完成依据】\nVerified child')
        self.edit(root,1,'done','Criteria\n\n【完成依据】\nVerified root')
        page=self.call('POST','milestone-page')
        self.assertEqual(page['progress']['percent'],100)
        self.assertEqual(page['milestones'][0]['children_progress']['percent'],100)
        with self.assertRaises(Problem):self.edit(child,2,'active','Criteria')
        with self.assertRaises(Problem):self.add('New step',parent_id=root)
        self.edit(root,2,'active','Criteria')
        self.edit(child,2,'active','Criteria')
        self.assertEqual(self.call('POST','milestone-page')['progress']['percent'],0)
        with self.lib.connection() as db:
            state=task_cloud.read(db)
            headers,entries=task_cloud.parse(state['rows'])
        self.assertEqual(projects.stage_parts(entries[child]['body'])[0],root)
    def test_pagination_and_legacy_roots(self):
        root=self.add('Stage')
        for n in range(12):self.add('Step '+str(n),parent_id=root)
        self.add('Legacy root')
        page=self.call('POST','milestone-page')
        self.assertEqual(page['progress']['total'],2)
        first=self.call('POST','stage-children',parent_id=root)
        second=self.call('POST','stage-children',parent_id=root,offset=first['next_offset'])
        self.assertEqual(len(first['milestones'])+len(second['milestones']),12)
        self.assertIsNone(second['next_offset'])

if __name__=='__main__':unittest.main()
