# AI Merge 文件迁移记录（2026-07-25）

## 结果

- 源目录：`D:\Java\723\知识库`
- 目标目录：`D:\Java\723\代码合并`
- 一次性迁移脚本移动 90 个文件；随后单独移动 AI Merge playbook 1 个，共移动 91 个源文件。
- 目标中另行创建 README、Makefile、Python 项目元数据、Git ignore、项目 AGENTS 与轻量知识库骨架。
- 为保留原 `team_kb` 对 `ai_merge_bundle` 的兼容导入，旧包路径已改为指向目标包的目录 junction；旧目录中仅有的 42 个 `.pyc` 被移到 `知识库/.migration-cache/`，未删除。

## 已迁移范围

- `ai_merge_bundle/**/*.py`：11 个源文件。
- `ai_merge_platform/**/*.py`：31 个源文件。
- `tests/**/*.py`：27 个文件，其中 25 个测试模块和 2 个 package initializer。
- AI Merge 专属 contracts、decisions、plans、research 与 `docs/ai-merge-bundle.md`：21 个文件。
- `docs/ai-kb/task-playbooks/ai-merge-bundle.md`：1 个文件。

## 明确排除

- `team_kb/`、`config/`、`data/team-kb-index/` 和 `test_team_kb_*.py`：属于团队知识库试点。
- `archives/`：约 571 MB，包含业务仓库与其他项目快照；不是平台运行依赖。
- `__pycache__/`、`*.pyc`、临时缓存和验证输出。
- 原 `知识库/README.md` 与混合 AI/Team KB 知识条目；目标 README 和知识库已按 AI Merge 边界重建。

## 历史引用

迁移文档中出现的 `知识库/...` 路径多为历史执行证据或当时文件所有权记录，不批量改写。新项目的当前入口统一使用目标根相对路径。业务快照仍保留在原 `知识库/archives/target/KeepJoyTod-web`，其状态必须在后续任务中重新验证。

## 回滚

本次使用逐文件 `Move-Item`，没有删除源目录或缓存。若需回滚，应根据本记录和 `tools/migration/Move-AiMergeProject.ps1` 的精确范围逐文件移回；不得递归覆盖源 `知识库`。

回滚前还必须先移除两个旧路径 junction，再把 `.migration-cache` 中的缓存目录按需恢复；缓存也可在后续验证中重新生成，不应覆盖源码。
