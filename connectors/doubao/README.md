# 豆包词塔 Plugin

词塔采用普通 Plugin：配套 Skill + 现有远程 MCP + 用户个人 API Key 输入配置。不需要先开发 OAuth 登录网页、应用插件前端或原生卡片。

本目录按豆包官方「插件开发规范」实现，不套用 `apps-plugin` 应用插件的 Manifest、登录回调或实体卡片协议。普通 Plugin 与带 Widget/Page 的应用插件是不同的能力组合。

## 官方依据

- [插件总览](https://open.doubao.com/document/plugin-docs-center/build/mcp-server-development/plugin-development-spec/plugin-development-specification-overview)：根目录 plugin.json、skills/ 和 mcp.json，豆包扩展放在 com.doubao 命名空间。
- [MCP Server](https://open.doubao.com/document/plugin-docs-center/build/mcp-server-development/plugin-development-spec/mcp-server-development)：远程服务使用 streamable-http 或 sse；明确支持 OAuth，以及 API Key/固定 Bearer Token 的静态凭据输入。
- [Skills](https://open.doubao.com/document/plugin-docs-center/build/mcp-server-development/plugin-development-spec/skill-development)：Skill 位于 skills/ 的直接子目录；name 与目录名相同。
- [展示信息](https://open.doubao.com/document/plugin-docs-center/build/mcp-server-development/plugin-development-spec/display-information)：Skill 展示字段放入 metadata 字符串映射；Plugin/MCP 使用多语言对象；图标为 512×512 PNG/JPG、最大 500 KB。
- [控制台提交插件](https://open.doubao.com/document/doubao-developer-guide/plugin-integration-guide)：上传 Plugin ZIP，选择发布范围、完成测试与审核。dbx 的完整前端工程流程不作为本普通 Plugin 的前置要求。

## 用户如何连接

1. 用户在豆包安装词塔 Plugin。
2. 在词塔 App「账户 → 词塔 Skill」创建个人连接，选择权限并复制 Key。
3. 首次连接时，在豆包为词塔服务提供的「词塔 API Key」凭据输入框填写 Key 本身，不加 Bearer 前缀。
4. 豆包按 `com.doubao/auth/wordtower.json` 收集并保存敏感凭据，发送 MCP 请求时注入 `Authorization: Bearer <用户输入的 Key>`。
5. 对豆包说「用词塔告诉我最近在读哪本书」，验证只读查询，再按需授予导入、正文、笔记和个人讲解权限。

Key 不进入聊天、插件包、工具参数或本地脚本。每个用户填写自己的 Key，不共享开发者凭据。Key 失效、撤销或权限变化时，在词塔管理连接，并按豆包界面更新配置或重新连接。

此用户流程依据官方静态凭据规范实现；具体提示出现的时机和界面仍需目标客户端实测。

## 生成 Plugin 包

```sh
python3 scripts/build.py --target doubao
```

生成 `dist/wordtower-doubao-0.1.0.zip`，ZIP 根目录直接包含：

```text
plugin.json
mcp.json
com.doubao/
  auth/wordtower.json
  assets/icon.png
skills/
  wordtower/
    SKILL.md
    references/
    scripts/
    assets/icon.png
```

- `plugin.json`：真实的官方根清单格式，包含与 MCP 服务键逐一匹配的展示信息。
- `mcp.json`：`type=streamable-http`，连接 `https://api.wordtower.cn/api/agent/v1/mcp`，不含认证头或实际凭据。
- `com.doubao/auth/wordtower.json`：声明必填、secret=true 的 apiKey，以及只向 Authorization Header 注入的模板。没有 OAuth 字段或长期密钥值。
- `skills/wordtower/SKILL.md`：只使用标准 name/description/metadata；展示名称和简介写入 metadata，不沿用 WorkBuddy 顶层展示字段。
- 两份图标均为 512×512，路径以 ./ 开头，各自限定在 Plugin/Skill 内。

本地校验覆盖服务键关联、静态鉴权模板、展示文案、图标、资源路径和 ZIP 大小限制。最终解析、命名可用性和审核仍以平台实际结果为准。

## 功能与边界

业务操作复用词塔现有 MCP 工具：阅读位置与历史、课程与生词、正文讨论、统计和笔记导出、文本/EPUB/YouTube 导入、个人 ReadPilot。授权、套餐、版本、原文锚点、幂等和额度仍由服务端负责。

豆包工作具备本地 Python 时，包内辅助脚本可用于 EPUB 选章保留封面、文件哈希、签名地址直传、JSON3 词时间解析、单视频自带字幕获取、JSON/CSV/Markdown 导出与讲解草稿校验。文件和网络权限需真实可用；失败时说明实际缺口。

request.py 仅启用 --prepare-only 或签名 EPUB 上传，export.py 仅启用 --bundle；普通联网网关模式在这个渠道包中被禁用，避免绕过连接器凭据管理。其他脚本和领域文档从公共 Skill 源码复用。

没有在本次工作中部署新 MCP 服务、改动后端认证或加入 OAuth。现有 SDK 支持官方发布指南推荐的 MCP 2025-06-18 等版本；新文档还展示了 2026-07-28 的 resultType，需要在目标客户端验证实际协议协商。不能把本地 JSON/ZIP 校验当成 MCP 真机兼容性结论。

## 测试与发布

用 evaluation.md 的用例执行真实豆包验收，包括凭据输入/更新/撤销、只读权限、A/B 账号隔离、工具发现、导入与幂等恢复、文件交付。评测计划尚不是已通过的评测报告。

公开上架与企业专属使用相同包结构，首次创建草稿时确认范围；公开上架按官方要求完成资质和平台审核，企业专属按企业管理员流程处理。选择「插件」上传本 ZIP，不把它当独立 Skill ZIP，也不把它当 dbx 应用插件云构建产物。

豆包构建目前显式启用，默认 --all 与 GitHub Release 仍只生成/发布通用 Skill、WorkBuddy 两个包，待真实验收后再决定是否加入自动发布。当前未执行平台上传、真实授权、线上课程写入或提交审核。
