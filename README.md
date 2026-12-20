# Codex Chat Logger · 会话日志

让 Codex 在每轮对话结束后，自动把你的提问和 AI 最终回复保存为本地 Markdown。

[下载 v0.1.0 安装包](https://github.com/Clouds-Na/codex-chat-logger/releases/download/v0.1.0/codex-chat-logger-v0.1.0.zip) · [查看发布说明](https://github.com/Clouds-Na/codex-chat-logger/releases/tag/v0.1.0) · [MIT 许可证](LICENSE)

假设你已经和 Codex 聊了 100 轮。安装后继续原会话，第 101 轮完成时，插件会把这 101 轮写到 `会话日志/梳理插件开发需求.md`。第 102 轮只追加新内容。其他未继续的会话保持原样。

- **一会话一文件**。用桌面端标题命名，改名后在下一轮同步。同名文件自动加序号。
- **保留原文**。保留代码块、表格与链接，过滤进度说明、工具调用与 Token 统计。
- **本地运行**。仅依赖 Python 标准库，无需 API 密钥、额外模型调用或常驻服务。

> 启用并信任后，所有能加载此插件的本地项目都可能写入明文历史。当前版本没有项目开关，也不会修改 Git 忽略规则。提交或分享项目之前请检查日志目录。首行 HTML 注释包含会话 ID。

## 安装

已在 Windows、Python 3.12 和支持插件 Hook 的 Codex 上验证。其他平台尚未验证。

**让 AI 协助安装**。将下方文字发给拥有本机终端访问权限的助手。

> 请帮我安装 https://github.com/Clouds-Na/codex-chat-logger 的最新正式版。先检查 Python、Codex CLI 和现有插件市场。下载 Release 中的插件 ZIP 到独立的长期目录并解压，按 README 注册本地市场、安装并核实版本。若已有同名市场，先核对路径，避免覆盖已有配置。最后告诉我如何审查和信任 Stop Hook。

**手动安装**。下载上方安装包并解压到长期保留的位置，进入包含本 README 的目录。无需另行下载 Source code。

确认目录中有 `.agents/plugins/marketplace.json`。打开 PowerShell，逐行运行以下命令。确保 Codex 的 PATH 能找到可信的 Python 3 解释器。

```powershell
python --version
codex plugin marketplace add . --json
codex plugin add chat-logger@local-chat-logs --json
```

等待每一步成功再执行下一步。安装助手应先核对插件名、市场名及安装来源。若同名市场指向别处，暂停并提示。无需 pip，无需手动修改全局 hooks.json。

在 Codex 的 Settings → Hooks 中审查会话日志的 Stop 命令和脚本，由使用者决定是否信任。更新脚本后可能需要再次审查。若当前聊天没有加载插件，重启 Codex 后再打开原会话。

## 验收

1. 在空白测试项目中发一条普通文字消息。收到最终回答后等待几秒，无需再发消息。确认只有当前会话的 Markdown，包含用户原文和一条 AI 最终回答。
2. 再问一次相同的问题，确认新一轮保留，旧轮次未重复。若是安装前已有历史的会话，首次应补全可识别的完整轮次。
3. 在桌面端改名并完成下一轮。原文件应改名并续写。同名文件使用数字后缀，不覆盖已有文件。
4. 重启后继续提问，检查轮次递增。若要停止记录，在插件管理中停用会话日志。停用不会删除已生成的 Markdown。

## 工作方式与限制

- 异步 Stop 通过标准输入接收会话 ID、轮次 ID、工作目录和源日志路径。标题从 CODEX_HOME 下的 session_index.jsonl 反向查找。未配置时使用用户目录下的 .codex。
- 等待目标轮次完成事件和可用标题，默认最多约 15 秒。超时保留未完成轮次，下次触发重试。异步提示可能延迟显示。
- 从 item_completed 的 UserMessage 读取用户文字。优先取完成事件的 last_agent_message，缺失时使用最后一条 final_answer。过滤进度和工具记录。保留原文中的代码块、标题和引用。
- 每个项目加写锁，进度存放于 PLUGIN_DATA/sync。记录源偏移、输出长度、末尾校验值和近期轮次 ID。程序在追加后退出时，下一次对比已写入的完整段落，只补缺少部分。检测到部分写入或尾部冲突时暂停，不自动截断。末尾校验无法发现所有早期手动编辑。
- 状态丢失后，通过首行标识和原始历史核对输出。请保留原始 JSONL 和文件首行。源日志截断、文件改动或相同标识副本冲突时请备份后检查。手动移动文件不会自动修复已有状态。
- 仅针对当前本地 JSONL 格式。用户中途追加消息的轮次及明确中止的轮次跳过。附件不复制，分支历史、旧版日志、远程会话未专门处理。日志格式变化可能影响读取。
- 项目以事件 cwd 为准，未推断 Git 根目录。没有常驻服务，没有额外模型调用。

## 源码目录与开发

| 路径 | 用途 |
| --- | --- |
| `.agents/plugins/marketplace.json` | 本地插件市场入口，插件路径相对项目根目录解析 |
| `plugins/chat-logger/plugin.json` | 插件清单与版本号 |
| `plugins/chat-logger/hooks/hooks.json` | 异步 Stop 事件配置 |
| `plugins/chat-logger/scripts/logger.py` | 对话提取、增量同步与文件管理 |
| `tests/` | 自动化测试 |

测试仅随源码提供。在源码根目录运行 `python -B -m unittest discover -s tests -v`。测试使用临时目录和合成记录，不会安装或信任插件。

本地插件市场只需注册一次。修改源码并通过测试后，更新插件清单中的版本号，重新执行 `codex plugin add chat-logger@local-chat-logs --json`，核对安装版本和 Hook 信任状态。日常开发无需生成 ZIP。
