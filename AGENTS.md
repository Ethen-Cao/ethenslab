# 维护约定

先阅读 [知识库协作指南](kb-source/AGENTS.md) 与 [构建说明](builder/README.md)。正文和图片均需独立可读。修改已有主题时优先更新主文档。维护稳定链接、历史别名和原草稿边界。

按 [图表流程](builder/DIAGRAMS.md) 同步受管理插图。运行预览与正式检查，再构建两个目录。修改构建器后运行单元测试。不要手改生成的站点，不要将收件箱、迁移台账、未授权附件和工作草稿发布。除非用户明确要求，不要向远端提交或发布。

## 自研 Skill

- [tools/skills](tools/skills/) 是自研 Skill 的唯一维护目录。每个 Skill 使用独立的 `<name>/SKILL.md`，目录名与文档头的 `name` 一致。参考资料、脚本和模板使用相对路径。修改前先读相应 Skill，变更后运行其校验与示例。
- 全局入口为 `${CODEX_HOME:-~/.codex}/skills/<name>`，逐项软链接到本仓库。运行 `python3 tools/link-skills.py` 补建缺失链接，运行 `python3 tools/link-skills.py --check` 只读核对。已有目录、冲突链接先比对、备份和合并。保留 `.system`、插件及其他自有安装。
- Git 管理通用技能和可分发资源。内部图纸、源码索引及本机配置保存在相应 Skill 的 `.local/`，并提供不依赖本机资料的用法。检查原生图源的隐藏字段、示例和生成文件。Skill 不进入 Wiki 正文，但 `./wiki publish` 会提交仓库中所有未忽略的变更，发布前核对 Git 范围。
