# 更新日志

带链接的版本可在 GitHub Releases 下载安装包，也可用同名 Git 标签回溯源码。标为「开发记录」的版本没有独立标签，改动随下一次公开测试版发布。

## v1.1.0 测试系列

- **[v1.1.0-beta.9](https://github.com/Clouds-Na/codex-chat-logger/releases/tag/v1.1.0-beta.9) · 独立导出**　三种方式统一从当前会话的本机 JSONL 生成临时副本，不修改项目日志、截图或同步进度。仅在截图无法恢复时询问是否继续。导出完成后显示实际轮数和截图统计。
- **开发记录 v1.1.0-beta.8 · 阅读偏好**　可设置每页 5、10 或 20 条、默认首页或末页、正序或倒序。新增恢复默认设置和关于页。
- **开发记录 v1.1.0-beta.7 · 自动记录设置**　新增全局默认开关、项目独立设置和删除日志后自动重建选项。关闭后保留已有日志，再次开启后下次同步补录。
- **开发记录 v1.1.0-beta.6 · 三种导出方式**　新增 ZIP、复制图文文件和纯 Markdown。此阶段依赖项目日志，可按提示补回项目缺图。
- **[v1.1.0-beta.5](https://github.com/Clouds-Na/codex-chat-logger/releases/tag/v1.1.0-beta.5) · 手动生成与重建**　无需发送消息即可从本机历史生成日志。替换旧日志前备份，重建后继续增量同步。
- **开发记录 v1.1.0-beta.4 · 当前会话搜索**　按关键词、角色和是否含图筛选，定位上下文后可返回结果。
- **[v1.1.0-beta.3](https://github.com/Clouds-Na/codex-chat-logger/releases/tag/v1.1.0-beta.3) · 截图预览**　按需加载截图，在侧栏内放大、拖动和切换同轮图片。
- **开发记录 v1.1.0-beta.2 · Markdown 阅读**　支持离线渲染表格、列表、数学公式和代码高亮。
- **[v1.1.0-beta.1](https://github.com/Clouds-Na/codex-chat-logger/releases/tag/v1.1.0-beta.1) · 拾页侧栏**　新增晴空与星河主题、当前会话摘要、分页与折叠阅读。

## 稳定版与早期版本

- **[v1.0.0](https://github.com/Clouds-Na/codex-chat-logger/releases/tag/v1.0.0) · 首个稳定版**　支持用户补充消息、截图归档、主动中断与恢复、标题变更时同步重命名。
- **[v0.1.0](https://github.com/Clouds-Na/codex-chat-logger/releases/tag/v0.1.0) · 初始版本**　首次触发时为当前会话补录历史，后续按轮增量写入 Markdown。
