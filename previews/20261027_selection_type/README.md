# 选考性质预览（待审核）

只新增 title 后的选考性质列，原有73条记录及所有其他字段保持一致。原数据库和采集代码均未修改。

查看 preview.html 或使用 SQLite Viewer 打开 jobs_preview.sqlite3 的 jobs 表。selection_type_preview_evidence 表保存本轮分类依据。

多个类型以分号并列，实习内环节、后续本选考邀请、可能实施等保留限定说明。避免把实习经验要求、过往员工经历或仅介绍其他项目误判为本条募集。

等待用户确认后再应用。

{
  "source_sha256": "1acd56a4809a53df23848766a4e0d1d2bfbbe0ba943707e8a44857d1b3b85c1e",
  "original_unchanged": true,
  "rows": 73,
  "new_column": "选考性质",
  "after_column": "title",
  "all_existing_fields_unchanged": true,
  "multi_type_rows": 37,
  "integrity_check": "ok"
}