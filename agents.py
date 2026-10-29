"""真实角色层：组装提示词 → llm.request_once → 解析与业务校验 → 返回成果及用量；不写 context 或文件，异常由调度层处理。"""

from prompts import (
    build_scout_input,
    build_research_input,
    build_writer_input,
    build_career_input,
)
from llm import request_once, json_schema, usage_of
from scout_output import parse_scout_output, validate_scout_evidence
from research_output import parse_research_output, validate_research_consistency
from writer_output import (
    parse_writer_output,
    validate_writer_sections,
    validate_writer_content,
)
from career_output import parse_career_output, validate_career_decision

# 结构化输出约束模型只返回约定字段；业务校验（原文依据、一致性）仍由各 *_output 模块负责。
NULLABLE_TEXT = {"type": ["string", "null"]}
TEXT_LIST = {"type": "array", "items": {"type": "string"}}
SCOUT_SCHEMA = json_schema("scout_output", {"deadline": NULLABLE_TEXT, "evidence": NULLABLE_TEXT})
RESEARCH_SCHEMA = json_schema("research_output", {
    "deadline_note": {"type": "string"}, "requirements_analysis": {"type": "string"}, "questions": TEXT_LIST,
})
WRITER_SCHEMA = json_schema("writer_output", {"draft": {"type": "string"}})
CAREER_SCHEMA = json_schema("career_output", {"approved": {"type": "boolean"}, "issues": TEXT_LIST})

def run_scout_llm(context, client, config):
    """真实 scout：读取 context 原文，调用模型提取日期，检查 JSON 和原文依据，返回 llm 成果、输入长度及可获得的用量。"""
    jd_text = context["jd_text"]
    input_text = build_scout_input(jd_text)
    response = request_once(client, config, input_text, max_output_tokens=2048 if "application" in context else 128, schema=SCOUT_SCHEMA)
    result = parse_scout_output(response.output_text)
    result = validate_scout_evidence(result, jd_text)
    return {
        "mode": "llm",
        **result,
        "input_length": len(jd_text),
        "usage": usage_of(response),
    }

def run_research_llm(context, client, config):
    """真实 research：使用原文与 scout 业务字段调用模型，检查分析结构和截止提示一致性，返回分析、问题清单及用量。"""
    input_text = build_research_input(context)
    response = request_once(client, config, input_text, max_output_tokens=2048 if "application" in context else 1024, schema=RESEARCH_SCHEMA)
    result = parse_research_output(response.output_text)
    result = validate_research_consistency(result, context["results"]["scout"])
    return {
        "mode": "llm",
        **result,
        "usage": usage_of(response),
    }

def run_writer_llm(context, client, config):
    """真实 writer：使用原文及前序成果生成 draft，检查结构、六栏目和必需保留文字，返回草稿及用量；这些检查不保证全部事实正确。"""
    input_text = build_writer_input(context)
    # Writer 需要输出完整六栏目报告，为真实 JD 提供更充足的输出空间。
    response = request_once(client, config, input_text, max_output_tokens=3072, schema=WRITER_SCHEMA)
    result = parse_writer_output(response.output_text)
    result = validate_writer_sections(result)
    result = validate_writer_content(result, context)
    if "application" in context:
        from es_writer import run_es_writer
        try:
            result["es"] = run_es_writer(context, client, config)
        except Exception as error:
            result["es"] = {"status":"ES处理失败", "error":f"{type(error).__name__}: {error}",
                            "links":context["application"].get("links",[]), "questions":[], "answers":[]}
    return {
        "mode": "llm",
        **result,
        "usage": usage_of(response),
    }

def run_career_llm(context, client, config):
    """真实 career：对照资料审阅草稿，检查决定与问题清单一致；批准时直接采用 writer 草稿，否则 report 为 None，返回审阅成果及用量。"""
    input_text = build_career_input(context)
    response = request_once(client, config, input_text, max_output_tokens=2048 if "application" in context else 1024, schema=CAREER_SCHEMA)
    result = parse_career_output(response.output_text)
    result = validate_career_decision(result)
    es=context["results"]["writer"].get("es",{})
    hard_issues=[f"{a['question_id']}：{issue}" for a in es.get('answers',[]) for issue in a.get('issues',[]) if issue in ('超过长度上限','低于长度下限')]
    if hard_issues:
        result['approved']=False
        result['issues']=list(dict.fromkeys(result['issues']+hard_issues))
    report = context["results"]["writer"]["draft"] if result["approved"] else None
    return {
        "mode": "llm",
        **result,
        "report": report,
        "usage": usage_of(response),
    }
