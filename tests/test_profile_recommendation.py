from copy import deepcopy
from datetime import date
import json
from pathlib import Path
import tempfile
import unittest
from career.core.profile_manager import audit, apply_proposal, initialize, digest, write_json, load_profile, writer_facts, validate_proposal, extract_document
from career.jobs.recommend_jobs import recommend, prefilter, validate_evaluations


def profile():
    return {'version':1,'facts':[{'id':'F1','text':'Python项目开发','confirmed':True}], 'sources':[],
            'preferences':{'graduation_month':'2027-09','desired_entry_month':'2028-04','recruitment_types':['实习','本选考'],
            'primary_roles':['Python后端'],'preferred_location':'东京','relocation':'必要时可以','excluded_roles':['咨询'],
            'japanese_communication':'日常交流','english_communication':'日常交流','full_time_experience':False,
            'visa_support_needed':'不确定','internship_availability':{'start_month':'2026-11','end_month':'2026-12','days_per_week':3}}}


def job(i=1):
    return {'url':f'https://example.test/{i}','title':f'Pythonエンジニア（募集{i}）','company':'测试公司','职种':'开发','target_year':'28卒',
            'full_jd':'Python開発経験歓迎','database':'fixture','选考性质':'本选考','schedules':[{'entryEnd':'2026-12-01'}]}


def evaluation(j,score=20):
    return {'url':j['url'],'eligibility':'conditional','scores':{'fit':score,'barrier':10,'prep':10,'dev':10,'place':10},
            'matches':[{'reason':'有Python项目经历','fact_ids':['F1'],'job_quote':'Python開発経験歓迎'}],
            'gaps':[],'uncertainties':['签证支持待核实']}


class ProfileTests(unittest.TestCase):
    def test_legacy_migration_and_default_writer(self):
        from career.core.profile_manager import load_profile, writer_facts
        with tempfile.TemporaryDirectory() as t:
            root=Path(t); p=profile()
            write_json(root/'agent_facts.json',p['facts']); write_json(root/'matching_preferences.json',p['preferences'])
            migrated=initialize(root)
            self.assertEqual(migrated['facts'],p['facts'])
            # ES 起草（es_review）使用的事实：迁移后的档案 + 当前偏好
            self.assertTrue(any(f['id']=='PROFILE_excluded_roles' for f in writer_facts(load_profile(root))))
    def test_apply_replace_is_persistent_and_stale_preview_rejected(self):
        with tempfile.TemporaryDirectory() as t:
            root=Path(t); p=profile(); write_json(root/'profile_store.json',p)
            pending={'base_hash':digest(p),'source_name':'用户更新','source_hash':'fixture','source_text':'地点改为大阪','created_at':'2026-10-28',
                     'changes':{'facts':[],'preferences':{'preferred_location':'大阪'},'preference_evidence':{'preferred_location':'地点改为大阪'}}}
            apply_proposal(pending,root)
            self.assertEqual(load_profile(root)['preferences']['preferred_location'],'大阪')
            self.assertTrue(list((root/'history').glob('*.json')))
            with self.assertRaises(ValueError): apply_proposal(pending,root)
    def test_fabricated_import_evidence_rejected(self):
        changes={'facts':[{'text':'Python','evidence':'not supplied','replace_ids':[]}],'preferences':{}}
        with self.assertRaises(ValueError): validate_proposal(changes,'actual input',profile())
    def test_expiry_and_unknown_visa(self):
        p=profile(); check=audit(p,date(2027,1,1))
        self.assertFalse(check['missing'])
        self.assertTrue(any('过期' in v for v in check['pending']))
        facts=writer_facts(p,date(2027,1,1))
        self.assertFalse(any(f['id']=='PROFILE_internship_availability' for f in facts))
    def test_plain_text_import(self):
        with tempfile.TemporaryDirectory() as t:
            p=Path(t)/'info.txt'; p.write_text('每周三天',encoding='utf-8')
            self.assertEqual(extract_document(p),'每周三天')


class RecommendationTests(unittest.TestCase):
    def test_consulting_role_not_entire_company(self):
        p=profile()['preferences']; j=job(); j['company']='咨询公司'
        self.assertFalse(prefilter(j,p,date(2026,10,28))[0])
        j['职种']='咨询'
        self.assertTrue(prefilter(j,p,date(2026,10,28))[0])
    def test_mixed_deadlines_keep_open_batch(self):
        j=job(); j['schedules']=[{'entryEnd':'2026-09-01'},{'entryEnd':'2026-12-01'}]
        self.assertFalse(prefilter(j,profile()['preferences'],date(2026,10,28))[0])
        j['schedules']=[{'entryEnd':'2026-09-01'}]
        self.assertTrue(prefilter(j,profile()['preferences'],date(2026,10,28))[0])
    def test_recommend_five_from_whole_database(self):
        jobs=[job(i) for i in range(8)]
        result=recommend(jobs,profile(),date(2026,10,28),lambda batch,p,d:[evaluation(j,int(j['url'].split('/')[-1])+20) for j in batch],5)
        self.assertEqual(result['evaluated_count'],8)
        self.assertEqual(len(result['recommendations']),5)
        self.assertEqual(result['recommendations'][0]['url'],'https://example.test/7')
    def test_max_evaluate_keeps_newest_and_dedupes_first(self):
        jobs=[dict(job(i),filter_time=f'2026-11-0{i+1}T09:00:00+09:00') for i in range(4)]
        jobs.append(dict(job(3),url='https://other.test/3',platform='マイナビ2028'))  # 同企业同岗位：只评估一次
        seen=[]
        def evaluator(batch,p,d):
            seen.extend(j['url'] for j in batch); return [evaluation(j) for j in batch]
        r=recommend(jobs,profile(),date(2026,10,28),evaluator,max_evaluate=2)
        self.assertEqual(len(seen),2); self.assertEqual(r['capped_count'],2); self.assertEqual(r['merged_duplicates'],1)
        self.assertIn('https://example.test/2',seen)
    def test_not_enough_jobs_not_padded(self):
        r=recommend([job()],profile(),date(2026,10,28),lambda batch,p,d:[evaluation(j) for j in batch])
        self.assertEqual(len(r['recommendations']),1)
    def test_failed_batch_retries_individually(self):
        calls=[]
        def evaluator(batch,p,d):
            calls.append(len(batch))
            if len(batch)>1: raise ValueError('invalid batch JSON')
            return [evaluation(batch[0])]
        r=recommend([job(i) for i in range(3)],profile(),date(2026,10,28),evaluator)
        self.assertEqual(calls,[3,1,1,1])
        self.assertTrue(r['complete']); self.assertEqual(r['evaluated_count'],3)
    def test_missing_or_fabricated_evidence_not_ranked(self):
        e=evaluation(job()); e['matches'][0]['job_quote']='invented'
        with self.assertRaises(ValueError): validate_evaluations([e],[job()],profile()['facts'])
        r=recommend([job()],profile(),date(2026,10,28),lambda batch,p,d:[e])
        self.assertFalse(r['complete']); self.assertEqual(len(r['recommendations']),0)
    def test_es_highlights_only_for_relevance(self):
        import json
        from types import SimpleNamespace
        from career.jobs.recommend_jobs import evaluate, clean_highlights, current_facts
        j=job(); out=evaluation(j)
        out['es_highlights']=[{'point':'Python推荐系统经验→可直接参与贵社AI功能开发','fact_ids':['F1']},
                              {'point':'x'*51,'fact_ids':['F1']},{'point':'没有依据','fact_ids':['F999']},
                              {'point':'只有偏好','fact_ids':['PREF']}]
        class Client:
            def request(self, prompt, **options):
                self.prompt, self.schema = prompt, options['schema']
                return SimpleNamespace(output_text=json.dumps({'evaluations':[json.loads(json.dumps(out))]}))
        client=Client()
        [r]=evaluate([j],profile(),date(2026,10,28),client,{'provider':'codex'},highlights=True)
        self.assertEqual([h['point'] for h in r['es_highlights']],['Python推荐系统经验→可直接参与贵社AI功能开发'])
        self.assertIn('es_highlights',client.prompt); self.assertIn('es_highlights',json.dumps(client.schema))
        plain=dict(out); plain.pop('es_highlights')
        out.clear(); out.update(plain)
        [r]=evaluate([j],profile(),date(2026,10,28),client,{'provider':'codex'})
        self.assertNotIn('es_highlights',client.prompt); self.assertNotIn('es_highlights',r)
        facts=current_facts(profile(),date(2026,10,28))
        self.assertEqual(len(clean_highlights([{'point':f'重点{i}','fact_ids':['F1']} for i in range(5)],facts)),3)
        self.assertEqual(clean_highlights(None,facts),[])
    def test_unknown_fact_ids_dropped_not_fatal(self):
        j=job(); e=evaluation(j)
        e['matches']=[{'reason':'有Python项目经历','fact_ids':['F1','F999'],'job_quote':'Python開発経験歓迎'},
                      {'reason':'地点符合希望','fact_ids':['PREF'],'job_quote':'Python開発経験歓迎'},
                      {'reason':'编造的依据','fact_ids':['F999'],'job_quote':'Python開発経験歓迎'}]
        result=validate_evaluations([e],[j],profile()['facts'])[0]
        self.assertEqual([m['fact_ids'] for m in result['matches']],[['F1'],['PREF']])
        e=evaluation(j); e['matches'][0]['fact_ids']=['F999']
        with self.assertRaises(ValueError): validate_evaluations([e],[j],profile()['facts'])
    def test_evidence_allows_formatting_whitespace_only(self):
        j=job(); j['full_jd']='Python\n開発経験歓迎'
        self.assertEqual(len(validate_evaluations([evaluation(j)],[j],profile()['facts'])),1)
    def test_expired_internship_preference_blocks_intern_only(self):
        j=job(); j['选考性质']='实习'; j['schedules']=[]
        self.assertTrue(prefilter(j,profile()['preferences'],date(2027,1,1))[0])


if __name__=='__main__': unittest.main()
