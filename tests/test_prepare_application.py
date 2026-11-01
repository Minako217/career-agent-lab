import json
from contextlib import closing
from pathlib import Path
import sqlite3
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from career.es import applications as apps
from career.analysis.prepare_application import find_jobs, application_context, execute


def response(value): return SimpleNamespace(output_text=json.dumps(value,ensure_ascii=False),usage=None)


DRAFT='## 岗位概况\n测试\n## 必需条件\n未提供\n## 加分条件\n未提供\n## 岗位解读\n测试\n## 截止时间\n截止时间待核实\n## 待核实问题\n暂无待核实问题'
JOB=dict(id=1,title='Fixture Role',company='Fixture Co',url='https://fixture.test/job',full_jd='测试JD',database='fixture.sqlite3',links=[])


def four_roles(calls, prompts=None):
    def request(client,config,prompt,**kwargs):
        if prompts is not None: prompts.append(prompt)
        if '你是 scout' in prompt:
            calls.append('scout'); return response({'deadline':None,'evidence':None})
        if '你是 research' in prompt:
            calls.append('research'); return response({'deadline_note':'截止时间待核实','requirements_analysis':'测试分析','questions':[]})
        if '你是 writer，负责根据资料' in prompt:
            calls.append('writer'); return response({'draft':DRAFT})
        if '你是 career' in prompt:
            calls.append('career'); return response({'approved':True,'issues':[]})
        raise AssertionError('unexpected prompt: '+prompt[:40])
    return request


class SelectionTests(unittest.TestCase):
    def test_ambiguous_titles_and_url_disambiguation(self):
        with tempfile.TemporaryDirectory() as t:
            p=Path(t)/'jobs.sqlite3'
            with closing(sqlite3.connect(p)) as db:
                db.execute('create table jobs (title text,url text,company text)')
                db.executemany('insert into jobs values (?,?,?)',[('Engineer','https://a.test/1','A'),('Engineer','https://a.test/2','B')])
                db.commit()
            self.assertEqual(len(find_jobs('Engineer',[p])),2)
            self.assertEqual(find_jobs('https://a.test/2#top',[p])[0]['company'],'B')
            self.assertEqual(find_jobs('missing',[p]),[])

    def test_application_context_has_no_profile(self):
        self.assertEqual(set(application_context(JOB)), {'job'})


class IntegrationTests(unittest.TestCase):
    def test_old_workflow_keeps_four_role_contract(self):
        from career.analysis.workflow import run_workflow_llm
        with patch('career.analysis.workflow.run_scout_llm',return_value={'deadline':None}) as scout, patch('career.analysis.workflow.run_research_llm',return_value={}), patch('career.analysis.workflow.run_writer_llm',return_value={'draft':'original'}) as writer, patch('career.analysis.workflow.run_career_llm',return_value={'approved':True,'report':'original'}):
            context=run_workflow_llm('Original JD',None,{})
            self.assertNotIn('application',context)
            self.assertEqual(list(context['results']),['scout','research','writer','career'])
            self.assertEqual(scout.call_count,1); self.assertEqual(writer.call_count,1)

    def test_four_roles_report_only_and_run_dir_recorded(self):
        calls, prompts = [], []
        with tempfile.TemporaryDirectory() as t, patch('career.analysis.agents.request_once',side_effect=four_roles(calls, prompts)):
            db=Path(t)/'jobs.sqlite3'
            context,state,report=execute(JOB,application_context(JOB),Path(t)/'runs',None,{'model':'fixture'},db)
            self.assertFalse(context.get('error'),context.get('error'))
            self.assertEqual(calls,['scout','research','writer','career'])
            self.assertTrue(report.exists())
            self.assertNotIn('es',context['results']['writer'])
            self.assertFalse((state.parent/'es_draft.txt').exists())
            record=context['application_record']
            self.assertEqual((record['status'],record['current_version']),('draft',None))  # 不生成 ES 版本
            self.assertEqual(apps.latest_run_dir(record['id'],db),str(state.parent))
            self.assertFalse(any('confirmed_profile_facts' in p for p in prompts))


if __name__=='__main__': unittest.main()
