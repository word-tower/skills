# 在 WorkBuddy 连接词塔

词塔连接器使用 MCP 调用已授权的学习数据和操作，支持课程导入、阅读位置查询、生词、统计、笔记和个人讲解。需要 WorkBuddy 4.23.0 或更高版本。

## 安装和连接

连接器发布后，在 WorkBuddy 的连接器市场搜索「词塔」并安装。

1. 打开词塔 App 的「账户 → Skill 与 Token」，创建一个连接名称清晰的 API Key。
2. 首次测试可以只授权「课程、目录与阅读位置」。正文、生词、统计、导入、笔记写入及个人讲解按需要单独勾选。
3. 回到 WorkBuddy，打开词塔连接器并点击「连接」。
4. 在「词塔 API Key」密码输入框粘贴以 `wtk-` 开头的 Key，提交连接。
5. 对 AI 说「用词塔告诉我最近在读哪本书」。返回书名或明确提示暂无阅读记录，表示该查询成功。

Key 只填写连接表单。WorkBuddy 按连接器配置在本机保存凭证，调用时自动携带，权限由词塔服务端验证。请勿在对话中粘贴 Key。

## 订阅和待转录视频

连接器 0.1.5 支持订阅公开播客、YouTube 频道和播放列表，也可直接保存 B 站单视频。请启用「导入课程」权限，并确认当前 MCP 服务提供对应工具。订阅仅登记目录，B 站视频保存后需在词塔手机 App 或 PC Web 中转录。GitHub 上的安装包与连接器市场的审核进度各自独立。

## 可以试试

- 用词塔接着读，聊聊我停下来的这段。
- 导出我本周的学习统计和笔记。
- 把这篇英文文章导入词塔。
- 把刚才讨论的总结保存为这段的笔记。

## 权限调整与断开

在词塔「账户 → Skill 与 Token」调整该连接的权限，回到 WorkBuddy 刷新或重新连接。撤销 Key 后，后续请求将失效。Key 失效时创建新 Key，并在连接表单中更新。

如果工具列表里没有需要的功能，先检查该 Key 的授权和当前套餐可用范围。导入额度与剩余次数以服务端实时返回为准。EPUB 导入需要客户端能够读取并上传用户选择的文件。

## 在其他客户端使用

支持 Streamable HTTP 的客户端可连接同一地址，并在个人凭证配置中填写词塔 API Key。

```text
https://api.wordtower.cn/api/agent/v1/mcp
```

普通 Skill 也可以通过 `npx skills add word-tower/skills -g` 安装，按[词塔 Skill 教程](../../README.md)配置本地 Key。


## 包内本地能力

连接器包包含与普通 Skill 共用的 EPUB 选章、字幕读取、文件上传、导出和 ReadPilot 校验脚本，以及全部领域文档。业务调用通过 MCP，本地脚本完成文件准备和导出。使用这些本地能力需要客户端能够执行 Python 3 并访问用户选择的文件。

文档和脚本由打包程序从普通 Skill 目录读取。更新 `skills/wordtower/scripts/` 或共享领域文档后，重新生成连接器包即可同步；连接器专用的 MCP 调用说明在 protocol.md 维护，SKILL.md 从公共入口生成。两个包仍分别保留各自的调用入口与凭证配置方式。

单视频字幕获取使用包内 `youtube_subtitles.py`，需要 Python 3 和可访问 YouTube 的网络，不依赖 yt-dlp 或第三方 Skill。只获取视频自带字幕，不下载音视频或本地转录；访问受限或无字幕时需提供已有字幕文件。

## 生成连接器包

在仓库根目录运行 `python3 scripts/build.py --target workbuddy`，或用 `--all` 同时生成其他渠道产物。旧的 `python3 connectors/workbuddy/build.py --output /tmp/wordtower-workbuddy.zip` 仍可使用。产物默认在 dist/，生成后需自行上传审核；不包含用户 Key。详见[统一构建](../../docs/clients.md#构建与发布)。
