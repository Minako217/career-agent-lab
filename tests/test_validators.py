import unittest

from career.analysis.validators import validate_scout_evidence, validate_writer_content

JD = '''## 平台申请截止日期（优先保留）
28卒 本選考 | ソフトウエアエンジニア職〔批次1〕：2026年11月20日 23:59:59
28卒 本選考 | ソフトウエアエンジニア職〔批次2〕：2026年11月30日 23:59:59
'''


def scout(deadline, evidence):
    return validate_scout_evidence({'deadline': deadline, 'evidence': evidence}, JD)


class ScoutEvidenceTests(unittest.TestCase):
    def test_multi_batch_deadline_with_reformatted_lines(self):
        evidence = ('28卒 本選考 | ソフトウエアエンジニア職〔批次1〕：2026年11月20日 23:59:59；'
                    '28卒 本選考 | ソフトウエアエンジニア職〔批次2〕：2026年11月30日 23:59:59')
        scout('批次1：2026年11月20日 23:59:59 截止\n批次2：2026年11月30日 23:59:59 截止', evidence)
        scout('2026年11月20日 23:59:59', '〔批次1〕：2026年11月20日  23:59:59')

    def test_invented_date_or_evidence_is_rejected(self):
        with self.assertRaisesRegex(ValueError, '2026年12月31日'):
            scout('2026年12月31日 23:59:59', JD)
        with self.assertRaisesRegex(ValueError, '不在 JD 原文'):
            scout('2026年11月20日', '〔批次1〕：2026年11月20日 18:00')
        with self.assertRaisesRegex(ValueError, '同时'):
            scout('2026年11月20日', None)

    def test_heading_and_date_joined_with_a_colon(self):
        # 原文标题和日期分两行，模型引用时合成一行并加冒号：冒号不计，文字和日期仍须出自原文
        jd = '## 平台申请截止日期（优先保留）\n2026-12-10\n\n## 其他平台字段\n'
        for evidence in ('平台申请截止日期（优先保留）：2026-12-10', '平台申请截止日期（优先保留）: 2026-12-10'):
            validate_scout_evidence({'deadline': '2026-12-10', 'evidence': evidence}, jd)
        with self.assertRaisesRegex(ValueError, '不在 JD 原文'):
            validate_scout_evidence({'deadline': '2026-12-11', 'evidence': '平台申请截止日期（优先保留）：2026-12-11'}, jd)
        with self.assertRaisesRegex(ValueError, '不在 JD 原文'):
            validate_scout_evidence({'deadline': '2026-12-10', 'evidence': '本選考締切：2026-12-10'}, jd)

    def test_text_deadline_without_date(self):
        # 无具体日期时按整段文字核对
        validate_scout_evidence({'deadline': '随時', 'evidence': 'エントリーは随時受付'}, 'エントリーは随時受付')
        with self.assertRaises(ValueError):
            scout('随時', '28卒 本選考 | ソフトウエアエンジニア職')


class WriterDeadlineTests(unittest.TestCase):
    def context(self, deadline):
        return {'jd_text': JD, 'results': {'scout': {'deadline': deadline},
                                          'research': {'deadline_note': '截止时间已提供', 'questions': []}}}

    def test_dates_may_be_reformatted_but_not_dropped(self):
        deadline = '批次1：2026年11月20日 23:59:59\n批次2：2026年11月30日 23:59:59'
        draft = '## 截止时间\n截止时间已提供\n- 2026年11月20日 23:59:59（批次1）\n- 2026年11月30日 23:59:59（批次2）\n暂无待核实问题'
        validate_writer_content({'draft': draft}, self.context(deadline))
        with self.assertRaisesRegex(ValueError, '2026年11月30日'):
            validate_writer_content({'draft': draft.replace('2026年11月30日', '11月末')}, self.context(deadline))


if __name__ == '__main__':
    unittest.main()
