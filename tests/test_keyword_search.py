import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from contextlib import closing
from career.jobs.keyword_search import KeywordMatcher, load_groups
from career.jobs.browse_jobs import query_jobs


class KeywordTests(unittest.TestCase):
    def test_it_ai_job_vocabulary(self):
        pairs=[('Sler','システムインテグレーター'),('系统集成商','SIer'),
               ('数据分析','データアナリスト'),('数据分析师','data analytics'),
               ('IT','情報技術'),('IT工程','ITエンジニア'),('工程师','ソフトウェアエンジニア'),
               ('数据工程','データエンジニア'),('数据科学','data scientist'),
               ('AI工程师','AIエンジニア'),('机器学习工程师','ML engineer'),
               ('云工程师','クラウドエンジニア'),('基础设施','インフラ'),
               ('后端开发','バックエンドエンジニア'),('全栈','フルスタック'),
               ('嵌入式','組み込み'),('测试工程师','QA engineer'),('信息安全','情報セキュリティ'),
               ('数据仓库','DWH'),('自然语言处理','NLP'),('计算机视觉','computer vision'),
               ('强化学习','強化学習'),('多智能体','マルチエージェント'),('微调','fine-tuning'),
               ('提示词工程','プロンプト設計'),('检索增强生成','RAG'),
               ('亚马逊云','AWS'),('谷歌云','GCP'),('Kubernetes','K8s'),
               ('Python','パイソン'),('C#','シーシャープ'),('JavaScript','JS'),('软件即服务','SaaS')]
        for query,text in pairs:
            with self.subTest(query=query,text=text):
                self.assertIsNotNone(KeywordMatcher({'keyword':query}).match({'full_jd':text}))

    def test_dictionary_aliases_are_reachable(self):
        for group in load_groups():
            matcher=KeywordMatcher({'keyword':group[0]})
            for alias in group:
                with self.subTest(concept=group[0],alias=alias):
                    self.assertIsNotNone(matcher.match({'full_jd':alias}))

    def test_it_pronouns_and_distinct_roles(self):
        matcher=KeywordMatcher({'keyword':'IT'})
        for text in ['It is a great opportunity.','We build it together.','digital platform','IT企業','it engineer','itエンジニア','information technology']:
            with self.subTest(text=text):
                found=matcher.match({'full_jd':text})
                if text in ['It is a great opportunity.','We build it together.','digital platform']:
                    self.assertIsNone(found)
                else: self.assertIsNotNone(found)
        for query,text in [('数据分析','データエンジニア'),('数据工程','data scientist'),
                           ('产品经理','project manager'),('AI agent','generative AI'),('Java','JavaScript')]:
            with self.subTest(query=query,text=text):
                self.assertIsNone(KeywordMatcher({'keyword':query}).match({'full_jd':text}))

    def test_agent_languages_and_typography(self):
        matcher=KeywordMatcher({'content_keyword':'ai agent'})
        for text in ['AI AGENT','AI agents','ＡＩ　ＡＧＥＮＴ','AIエージェント',
                     'AI エージェント','ＡＩ　ｴｰｼﾞｪﾝﾄ','AI智能体','AI 智能体','人工智能体','AI-agent','AI\nagent']:
            with self.subTest(text=text):
                hits=matcher.match({'job_content':'开发：'+text+'。'})
                self.assertIsNotNone(hits)
                self.assertEqual(hits[0]['matched_text'],text)
                self.assertIn(text,hits[0]['excerpt'])
        self.assertIsNotNone(KeywordMatcher({'keyword':'AI智能体'}).match({'full_jd':'AI エージェントを開発'}))

    def test_related_but_not_equivalent_not_included(self):
        matcher=KeywordMatcher({'keyword':'AI agent'})
        for text in ['AI開発','生成AI','LLM','人材紹介エージェント','mail agent','AI agentic systems']:
            self.assertIsNone(matcher.match({'full_jd':text}),text)
        self.assertIsNone(KeywordMatcher({'keyword':'AI'}).match({'full_jd':'mail maintenance'}))
        self.assertIsNone(KeywordMatcher({'keyword':'Java'}).match({'full_jd':'JavaScript'}))

    def test_and_semantics_and_field_scope(self):
        matcher=KeywordMatcher({'content_keyword':['ai agent','Python']})
        self.assertIsNotNone(matcher.match({'job_content':'AI智能体使用 Python 开发'}))
        self.assertIsNone(matcher.match({'job_content':'AI智能体','requirements':'Python'}))
        self.assertIsNone(matcher.match({'job_content':None,'full_jd':'AI エージェント Python'}))
        self.assertIsNotNone(KeywordMatcher({'keyword':['ai agent','Python']}).match({'title':'AI智能体','requirements':'Python'}))
        # 关键词不能跨字段拼接为一个并不存在的短语。
        self.assertIsNone(KeywordMatcher({'keyword':'ai agent'}).match({'title':'AI','company':'agent'}))

    def test_literal_and_empty_input(self):
        matcher=KeywordMatcher({'keyword':'ai agent'},mode='literal')
        self.assertIsNotNone(matcher.match({'full_jd':'AI AGENT'}))
        self.assertIsNone(matcher.match({'full_jd':'AI エージェント'}))
        self.assertIsNone(matcher.match({'full_jd':'ＡＩ ＡＧＥＮＴ'}))
        with self.assertRaises(ValueError): KeywordMatcher({'keyword':'  '})

    def test_custom_dictionary_and_unknown_word(self):
        with tempfile.TemporaryDirectory() as t:
            path=Path(t)/'synonyms.json'
            path.write_text(json.dumps([['AI agent','自律型AIエージェント'],['自律型AIエージェント','测试别名']]))
            matcher=KeywordMatcher({'keyword':'ai agent'},synonyms_file=path)
            self.assertIsNotNone(matcher.match({'full_jd':'测试别名'}))
            path.write_text('{"wrong":"shape"}')
            with self.assertRaises(ValueError): KeywordMatcher({'keyword':'ai agent'},synonyms_file=path)
        self.assertIsNotNone(KeywordMatcher({'keyword':'Custom tool'}).match({'full_jd':'ＣＵＳＴＯＭ-tool'}))

    def test_database_filters_evidence_and_read_only(self):
        with tempfile.TemporaryDirectory() as t:
            path=Path(t)/'jobs.sqlite3'
            with closing(sqlite3.connect(path)) as db:
                db.execute('CREATE TABLE jobs(id INTEGER,url TEXT,job_content TEXT,location TEXT,"选考性质" TEXT,imported_at TEXT)')
                db.executemany('INSERT INTO jobs VALUES (?,?,?,?,?,?)',[
                    (1,'https://example.com/1','AI エージェントを Python で開発','東京','实习','2026-10-28T12:00:00+09:00'),
                    (2,'https://example.com/2','AI智能体使用 Python','大阪','实习','2026-10-28T12:00:00+09:00')])
                db.commit()
            before=path.read_bytes()
            result=query_jobs([path],filters={'location':'東京','选考性质':'实习','content_keyword':['ai agent','Python']})
            self.assertEqual(result['matched_count'],1)
            self.assertEqual(result['jobs'][0]['keyword_matches'][0]['matched_text'],'AI エージェント')
            self.assertIn('AI智能体',result['keyword_expansions'][0]['aliases'])
            self.assertEqual(query_jobs([path],filters={'keyword':'ai agent'},keyword_mode='literal')['matched_count'],0)
            self.assertEqual(path.read_bytes(),before)


if __name__=='__main__': unittest.main()
