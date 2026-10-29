# 地点与日程预览（待审核）

原数据库及采集代码未修改。查看 preview.html 或 jobs_preview.sqlite3 的 jobs 表。

新增地点同义词：勤務地、勤務場所、勤務先住所、勤務先、就業場所、住所、開催場所、開催地、実施場所、会場、開催形式、開催方法、場所。本批次新增地点经过原文核对；不是已部署的通用采集规则。

【未提供】：当前来源无该项明确日期；【提取待核实】：有模糊期间、未明示年份或来源冲突。四个日期字段按活动/批次逐行保留，截止仅用平台日期。正文新增活动的报名日期不从其他批次推定。

原有分类、编号、JD及来源保持原样。原 status/missing_fields 是历史提取元数据，暂未重算。原 markdown_path 相对于原采集目录。

{
  "source_sha256": "c2e6c85a9dc605e620f76ea59d8f66a611b307ca0a1780325a53dbd7261ed3c2",
  "original_unchanged": true,
  "rows": 73,
  "locations_added": 26,
  "location_remaining_blank": 12,
  "body_event_counts": {
    "7": 5,
    "21": 24,
    "39": 12,
    "46": 6
  },
  "platform_deadlines_preserved": true,
  "only_requested_fields_changed": true
}