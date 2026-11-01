# 模型后端：默认 Codex，API 手动可选

普通运行默认使用 Codex CLI 的 ChatGPT 登录额度。无需 OPENAI_API_KEY；保留在 .env 的 API Key 本身不会触发 API 模式。

```bash
# 默认 Codex：推荐岗位
.venv/bin/python -m career recommend --count 5 --allow-profile-transfer
# 明确使用 API（需要 OPENAI_API_KEY，按 API 计费）
.venv/bin/python -m career recommend --provider api --count 5 --allow-profile-transfer
# 四角色与 ES 草稿
.venv/bin/python -m career analyze "岗位标题或链接" --run --provider codex
# 导入资料（先生成预览）
.venv/bin/python -m career profile import --file "简历.pdf" --allow-profile-transfer
```

日期、地点、选考性质、关键词和排序参数均可继续组合。旧的 `--allow-profile-api-transfer` 仍作为 `--allow-profile-transfer` 的兼容别名；两者均授权本次向 OpenAI 所选后端发送资料，Codex 不是离线模型。

`python -m career report` 也支持 `--provider`。所有通过 `career/core/llm.py` 的入口均可用环境变量 `CAREER_LLM_PROVIDER=api` 手动选择 API；命令行选项优先。没有选择时为 codex。

首次使用运行 `codex login`，选择 ChatGPT 登录；`codex login status` 应显示 `Logged in using ChatGPT`。API Key 登录将被 Codex 后端拒绝。额度、登录、网络错误不会自动切换 API；岗位推荐遇到 Codex 执行错误会停止后续请求并保存已完成的部分结果。

可选配置：
- `CAREER_CODEX_BIN`：codex 可执行文件路径，默认从 PATH 查找；找不到时自动查找 /Applications 或 ~/Applications 中 ChatGPT.app 自带的 CLI。显式指定的路径无效时会报错。
- `CAREER_CODEX_MODEL`：明确指定账号可用的 Codex 模型；未设置时使用 CLI 内置默认模型。API 的 `CAREER_MODEL` 不会强行用于 Codex。
- `CAREER_CODEX_REASONING_EFFORT`：可选 Codex 推理强度，须受该模型支持。
- `CAREER_CODEX_TIMEOUT`：单次请求超时秒数，默认 600。

适配器在临时目录、只读沙箱中运行，忽略用户 CLI 配置，避免继承自定义 API 提供商；使用标准输入传提示词，临时输出在读取后删除。临时会话不继承当前聊天。CLI 仍需能够访问自身登录状态并联网。

结构化结果通过 JSON Schema 请求，并继续执行原有事实与引用校验。CLI 没有与 Responses API 完全相同的输出 token 限制；不要把旧的 max_output_tokens 当作 Codex 费用上限。用量字段不是剩余额度。

联网搜索只接受工具事件提供的来源，不会把模型自行写出的 URL 当作搜索证据。某些 CLI 版本不提供完整来源，因此 ES 自动入口定位可能返回待核实；此时可提供 `--es-url`、页面文字或截图。

官方参考：https://learn.chatgpt.com/docs/non-interactive-mode
