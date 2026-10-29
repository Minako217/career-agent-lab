import json
from contextlib import closing
from pathlib import Path
import sqlite3
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch, MagicMock
from prepare_application import find_jobs, read_facts, application_context, execute
from es_writer import candidate_links, read_es_page, extract_questions, validate_answers, run_es_writer
from llm import request_once


def response(value): return SimpleNamespace(output_text=json.dumps(value,ensure_ascii=False),usage=None)


def question():
    return dict(text='志望理由を教えてください。',source_id='S1',evidence='志望理由を教えてください。',
                help='',field_type='textarea',options=[],required=True,min_length=None,max_length=100,
                unit='characters',limit_evidence='100文字以内',condition='なし',language='ja')


class SelectionTests(unittest.TestCase):
    def test_saved_profile_default_and_expired_availability(self):
        with tempfile.TemporaryDirectory() as t:
            p=Path(t)/'facts.json'
            p.write_text(json.dumps([{'id':'F1','text':'日常交流','confirmed':True},
                                    {'id':'F2','text':'过期实习安排','confirmed':True,'valid_until':'2000-01-01'}]))
            with patch('prepare_application.DEFAULT_FACTS',p):
                self.assertEqual([f['id'] for f in read_facts(None)],['F1'])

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
    def test_only_confirmed_facts(self):
        with tempfile.TemporaryDirectory() as t:
            p=Path(t)/'facts.json'; p.write_text(json.dumps([{'id':'F1','text':'真实经历','confirmed':True},{'id':'F2','text':'猜测','confirmed':False}]))
            self.assertEqual([f['id'] for f in read_facts(p)],['F1'])
    def test_links_never_invented(self):
        job=dict(url='https://platform.test/1',links=[{'url':'https://company.test','label':'官网'},{'url':'javascript:submit()'}])
        self.assertEqual([l['url'] for l in candidate_links(job)],['https://company.test'])


class EsTests(unittest.TestCase):
    def test_page_does_not_copy_input_values(self):
        html='<h1>Job</h1><label for="a">Question</label><textarea id="a" maxlength="100">PRIVATE ANSWER</textarea><input value="PRIVATE NAME"><input type="hidden" value="TOKEN">'
        page,_=read_es_page('https://example.test',lambda u:dict(html_bytes=html.encode(),metadata={'final_url':u}))
        self.assertNotIn('PRIVATE',json.dumps(page)); self.assertNotIn('TOKEN',json.dumps(page))
        self.assertEqual(page['fields'][0]['maxlength'],'100')
    def test_fabricated_question_rejected(self):
        with patch('es_writer.request_once',return_value=response({'questions':[question()]})):
            with self.assertRaises(ValueError): extract_questions([{'source_id':'S1','text':'ログインしてください'}],[],{},None,{})
    def test_length_overflow_is_recorded(self):
        q=dict(question(),question_id='Q1',max_length=2)
        a={'question_id':'Q1','answer':'長い文章','fact_ids':['F1'],'missing_facts':[]}
        self.assertIn('超过长度上限',validate_answers([a],[q],[{'id':'F1'}])[0]['issues'])
        a['fact_ids']=['NOT_REAL']
        with self.assertRaises(ValueError): validate_answers([a],[q],[{'id':'F1'}])
    def test_no_profile_stops_before_draft(self):
        app=dict(job={'title':'Role','company':'Company'},sources=[{'text':'志望理由を教えてください。100文字以内'}],links=[],facts=[],target_confirmed=True)
        with patch('es_writer.request_once',return_value=response({'questions':[question()]})) as call:
            result=run_es_writer({'application':app,'results':{}},None,{})
            self.assertIn('等待提供',result['status']); self.assertEqual(call.call_count,1)
    def test_uncertain_target_does_not_draft(self):
        app=dict(job={'title':'Role','company':'Company'},sources=[{'text':'志望理由を教えてください。100文字以内'}],links=[],facts=[{'id':'F1','text':'x'}])
        with patch('es_writer.request_once',return_value=response({'questions':[question()]})) as call:
            result=run_es_writer({'application':app,'results':{}},None,{})
            self.assertIn('等待确认',result['status']); self.assertEqual(call.call_count,1)
    def test_image_input_payload(self):
        with tempfile.TemporaryDirectory() as t:
            p=Path(t)/'screen.png'; p.write_bytes(b'image fixture')
            client=MagicMock(); client.responses.create.return_value=SimpleNamespace(status='completed',output_text='ok')
            request_once(client,{'model':'test'},'Read this',images=[p])
            payload=client.responses.create.call_args.kwargs['input'][0]['content']
            self.assertEqual(payload[1]['type'],'input_image')
            self.assertTrue(payload[1]['image_url'].startswith('data:image/png;base64,'))


class IntegrationTests(unittest.TestCase):
    def test_old_workflow_keeps_four_role_contract(self):
        from main import run_workflow_llm
        with patch('main.run_scout_llm',return_value={'deadline':None}) as scout, patch('main.run_research_llm',return_value={}), patch('main.run_writer_llm',return_value={'draft':'original'}) as writer, patch('main.run_career_llm',return_value={'approved':True,'report':'original'}):
            context=run_workflow_llm('Original JD',None,{})
            self.assertNotIn('application',context)
            self.assertEqual(list(context['results']),['scout','research','writer','career'])
            self.assertEqual(scout.call_count,1); self.assertEqual(writer.call_count,1)

    def test_career_cannot_approve_known_overflow(self):
        from agents import run_career_llm
        context={'jd_text':'JD','application':{'job':{}},'results':{
            'scout':{'deadline':None,'evidence':None},
            'research':{'deadline_note':'截止时间待核实','requirements_analysis':'x','questions':[]},
            'writer':{'draft':'report','es':{'answers':[{'question_id':'Q1','issues':['超过长度上限']}]}}}}
        with patch('agents.request_once',return_value=response({'approved':True,'issues':[]})):
            result=run_career_llm(context,None,{})
        self.assertFalse(result['approved']); self.assertIsNone(result['report'])
        self.assertIn('Q1：超过长度上限',result['issues'])

    def test_four_roles_with_es_and_saved_text(self):
        # 明确的合成测试资料；不调用网络、不把它作为用户经历。
        draft='## 岗位概况\n测试\n## 必需条件\n未提供\n## 加分条件\n未提供\n## 岗位解读\n测试\n## 截止时间\n截止时间待核实\n## 待核实问题\n暂无待核实问题'
        job=dict(id=1,title='Fixture Role',company='Fixture Co',url='https://fixture.test/job',full_jd='测试JD',database='fixture.sqlite3',links=[])
        app=application_context(job)
        app.update(sources=[{'text':'志望理由を教えてください。100文字以内'}],target_confirmed=True,facts=[{'id':'F1','text':'合成测试事实：Python学習'}])
        calls=[]
        def request(client,config,prompt,**kwargs):
            if '你是 scout' in prompt:
                calls.append('scout'); return response({'deadline':None,'evidence':None})
            if '你是 research' in prompt:
                calls.append('research'); return response({'deadline_note':'截止时间待核实','requirements_analysis':'测试分析','questions':[]})
            if '你是 writer，负责根据资料' in prompt:
                calls.append('writer'); return response({'draft':draft})
            if '读取当前岗位的真实 ES' in prompt: return response({'questions':[question()]})
            if '按真实ES题目逐题' in prompt:
                import re
                qid=re.search(r'"question_id": "(Q[0-9a-f]+)"',prompt).group(1)
                return response({'answers':[dict(question_id=qid,answer='Pythonを学習しています。',fact_ids=['F1'],missing_facts=[])]})
            if '你是 career' in prompt:
                calls.append('career'); self.assertIn('confirmed_profile_facts',prompt)
                return response({'approved':True,'issues':[]})
            raise AssertionError('unexpected prompt')
        with tempfile.TemporaryDirectory() as t, patch('agents.request_once',side_effect=request), patch('es_writer.request_once',side_effect=request):
            context,state,report=execute(job,app,Path(t),None,{'model':'fixture'})
            self.assertFalse(context.get('error'),context.get('error'))
            self.assertEqual(calls,['scout','research','writer','career'])
            self.assertTrue(report.exists())
            self.assertIn('Pythonを学習', (state.parent/'es_draft.txt').read_text())
            self.assertTrue((state.parent/'es_questions.json').exists())


if __name__=='__main__': unittest.main()
