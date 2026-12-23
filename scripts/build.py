"""Build client packages from one Skill source; never read local credentials."""
import argparse
import json
import os
from pathlib import Path
import re
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / "skills/wordtower"
WORKBUDDY = ROOT / "connectors/workbuddy"
DOUBAO = ROOT / "connectors/doubao"
MCP_URL = "https://api.wordtower.cn/api/agent/v1/mcp"
SKILL_FILES = (
    "SKILL.md", "config.json", "references/protocol.md",
    "references/importing.md", "references/reading.md", "references/reading-companion.md",
    "references/epub-selection.md", "references/readpilot.md", "references/statistics.md",
    "references/annotations.md", "scripts/request.py", "scripts/rss.py", "scripts/youtube_subscription.py", "scripts/bilibili_subscription.py", "scripts/xiaoyuzhou_subscription.py", "scripts/export.py",
    "scripts/epub_select.py", "scripts/readpilot_validate.py", "scripts/youtube_subtitles.py",
)
RELEASE_TARGETS = ("skill", "workbuddy")
TARGETS = (*RELEASE_TARGETS, "doubao")


def read(root, name):
    source = root / name
    if source.is_symlink() or not source.is_file() or root.resolve() not in source.resolve().parents:
        raise ValueError(f"Invalid package source: {name}")
    return source.read_bytes()


def version():
    match = re.search(r'^version: "([0-9]+\.[0-9]+\.[0-9]+)"$', read(SKILL, "SKILL.md").decode(), re.M)
    if not match:
        raise ValueError("Skill version is missing")
    return match.group(1)


def validate():
    manifest = json.loads(read(ROOT, ".claude-plugin/plugin.json"))
    catalog = json.loads(read(ROOT, ".claude-plugin/marketplace.json"))
    if manifest["name"] != "wordtower" or manifest["version"] != version():
        raise ValueError("Plugin and Skill versions must match")
    plugins = catalog["plugins"]
    if (catalog["name"] != "wordtower" or len(plugins) != 1
            or plugins[0]["name"] != manifest["name"] or plugins[0]["source"] != "./"):
        raise ValueError("Marketplace must reference the single root plugin")
    # The default skills/ folder is discovered once; do not list it a second time.
    if "skills" in manifest or "skills" in catalog["plugins"][0]:
        raise ValueError("Do not register the default Skill directory twice")
    for name in SKILL_FILES:
        read(SKILL, name)


def mcp_skill(package_version, connection_instructions):
    text = read(SKILL, "SKILL.md").decode()
    text = re.sub(r'^(\s*version:) "[^"]+"', lambda m: m[1] + ' "' + package_version + '"', text, flags=re.M)
    text = text.replace("以 /_list 实际开放能力为准。", "以本次 MCP 连接实际提供的工具与 schema 为准。")
    start = text.index("连接凭据从用户本地 WORDTOWER_API_KEY 获取；")
    end = text.index("用户明确要求导入 B 站视频", start)
    return (text[:start] + connection_instructions + "\n\n" + text[end:]).encode()


def workbuddy_entries():
    metadata = json.loads(read(WORKBUDDY, "connector-meta.json"))
    token = json.loads(read(WORKBUDDY, "token-schema.json"))
    config = json.loads(read(WORKBUDDY, "mcp.json"))
    server = config["mcpServers"]["wordtower"]
    if (metadata["auth_mode"] != "token" or token["fields"][0]["key"] != "WORDTOWER_API_KEY"
            or token["fields"][0]["type"] != "password" or server["url"] != MCP_URL
            or server["headers"]["Authorization"] != "Bearer ${WORDTOWER_API_KEY}"):
        raise ValueError("Invalid connector credential configuration")
    entries = {name: read(WORKBUDDY, name) for name in (
        "connector-meta.json", "mcp.json", "token-schema.json", "icon.png")}
    for name in SKILL_FILES:
        content = read(SKILL, name)
        if name == "SKILL.md":
            content = mcp_skill(metadata["version"],
                "通过已连接的词塔 MCP 工具执行业务操作，工具实际名称可能包含客户端命名空间。"
                "凭证由 WorkBuddy 连接表单管理；缺少或失效时引导到连接器填写词塔 API Key，"
                "不要让用户在对话中发送 Key。按调用协议转换共享文档中的 API 请求，"
                "不从本地进程读取连接表单凭证。")
        elif name == "references/protocol.md":
            content = read(WORKBUDDY, "protocol.md")
        elif name.startswith("references/"):
            content = ("本包通过 MCP 调用业务接口。本文中的 api_name 请求和联网脚本示例按"
                       "[MCP 调用协议](protocol.md)转换，字段含义与业务规则保持一致。\n\n").encode() + content
        entries["skills/wordtower/" + name] = content
    return metadata["version"], entries


def doubao_config():
    plugin = json.loads(read(DOUBAO, "plugin.json"))
    config = json.loads(read(DOUBAO, "mcp.json"))
    auth = json.loads(read(DOUBAO, "com.doubao/auth/wordtower.json"))
    if (set(plugin) - {"name", "version", "description", "extensions"}
            or plugin["name"] != "wordtower"
            or not re.fullmatch(r"\d+\.\d+\.\d+", plugin["version"])
            or len(plugin.get("description", "")) > 1024):
        raise ValueError("Invalid Doubao Plugin manifest")
    display = plugin["extensions"]["com.doubao"]
    if set(config) != {"mcpServers"} or set(config["mcpServers"]) != {"wordtower"}:
        raise ValueError("Invalid Doubao service keys")
    if set(display["mcpServers"]) != set(config["mcpServers"]):
        raise ValueError("Doubao display and MCP service keys must match")
    server = config["mcpServers"]["wordtower"]
    if server != {"type": "streamable-http", "url": MCP_URL}:
        raise ValueError("Doubao remote MCP connection must use the official URL and static auth extension")
    for item in (display, display["mcpServers"]["wordtower"]):
        for field, limit in (("displayName", 128), ("displayDescription", 1024)):
            values = item[field]
            if (not isinstance(values, dict) or not values
                    or not any(isinstance(value, str) and value.strip() for value in values.values())
                    or any(not re.fullmatch(r"[a-z]{2}", key) or not isinstance(value, str) or len(value) > limit
                           for key, value in values.items())):
                raise ValueError("Invalid Doubao localized display fields")
        for field in ("icon", "chatIcon"):
            if field in item and item[field] != "./com.doubao/assets/icon.png":
                raise ValueError("Invalid Doubao icon reference")
    credentials = auth["credentials"]
    if (len(credentials) != 1 or set(auth) != {"credentials", "injections"}
            or credentials[0]["id"] != "apiKey" or credentials[0]["secret"] is not True
            or credentials[0].get("required") is not True
            or not credentials[0]["label"].strip()
            or len(credentials[0].get("description", "")) > 1024
            or auth["injections"] != [{"target": "header", "name": "Authorization", "value": "Bearer ${apiKey}"}]):
        raise ValueError("Invalid per-user Doubao static credential configuration")
    icon = read(DOUBAO, "com.doubao/assets/icon.png")
    import struct
    if (not icon.startswith(b"\x89PNG\r\n\x1a\n") or len(icon) > 500 * 1024
            or struct.unpack(">II", icon[16:24]) != (512, 512)):
        raise ValueError("Doubao icon must be a 512x512 PNG no larger than 500 KB")
    return plugin, config, auth, icon


def doubao_entries():
    plugin, config, auth, icon = doubao_config()
    display = plugin["extensions"]["com.doubao"]
    intro = ("业务请求仅通过本 Plugin 的词塔 MCP 工具执行，工具实际名称可能含客户端命名空间。"
             "首次连接时在豆包为词塔服务显示的凭据输入框填写个人 API Key，豆包负责保存并注入请求头。"
             "缺少连接或 Key 失效时回到该凭据配置更新；不要求 OAuth 登录网页，不索要聊天 Key，不配置本地凭据。"
             "豆包工作可使用本地 Python 执行本包脚本；先读调用协议，request.py 仅使用 --prepare-only 或签名上传，"
             "export.py 仅使用 --bundle；工具请求不走网关。")
    body = mcp_skill(plugin["version"], intro).decode().split("---", 2)[2].lstrip("\n")
    description = "词塔英语学习助手。当用户要求查询词塔阅读位置、生词、学习统计，讨论已读内容、写回笔记、保存个人讲解或导入学习材料时使用。"
    metadata = {"display_name": display["displayName"]["zh"],
                "display_description": display["displayDescription"]["zh"],
                "icon": "./assets/icon.png", "version": plugin["version"]}
    entry = ("---\nname: wordtower\ndescription: " + json.dumps(description, ensure_ascii=False) + "\nmetadata:\n"
             + "".join("  " + key + ": " + json.dumps(value, ensure_ascii=False) + "\n" for key, value in metadata.items())
             + "---\n\n" + body)
    entries = {"plugin.json": read(DOUBAO, "plugin.json"), "mcp.json": read(DOUBAO, "mcp.json"),
               "com.doubao/auth/wordtower.json": read(DOUBAO, "com.doubao/auth/wordtower.json"),
               "com.doubao/assets/icon.png": icon,
               "skills/wordtower/SKILL.md": entry.encode(), "skills/wordtower/assets/icon.png": icon}
    for name in SKILL_FILES:
        if name in {"SKILL.md", "config.json"}:
            continue
        data = read(SKILL, name)
        if name == "references/protocol.md":
            data = read(DOUBAO, "protocol.md")
        elif name.startswith("references/"):
            data = ("本包通过豆包词塔 Plugin 的 MCP 工具执行业务操作。本文中 api_name 与联网脚本示例按"
                    "[调用协议](protocol.md)转换；只用本地离线模式准备文件，不直接调用网关。\n\n").encode() + data
        elif name in {"scripts/rss.py", "scripts/youtube_subscription.py", "scripts/bilibili_subscription.py", "scripts/xiaoyuzhou_subscription.py"}:
            code = data.decode()
            marker = "    args = parser.parse_args()\n"
            if code.count(marker) != 1:
                raise ValueError("Review subscription preparation guard")
            data = code.replace(marker, marker +
                "    if not args.prepare_only:\n"
                "        parser.error('Use --prepare-only and the connected MCP tools')\n", 1).encode()
        elif name in {"scripts/request.py", "scripts/export.py"}:
            code = data.decode()
            marker = "    args = parser.parse_args()\n"
            if code.count(marker) != 1:
                raise ValueError("Shared helper entry changed; review Doubao mode guard")
            guard = ("    if not (args.prepare_only or args.upload_response):\n"
                     "        parser.error('Use --prepare-only or signed EPUB upload; business calls use MCP')\n"
                     if name == "scripts/request.py" else
                     "    if not args.bundle:\n"
                     "        parser.error('Use --bundle with data already collected through MCP')\n")
            data = code.replace(marker, marker + guard, 1).encode()
            if name == "scripts/request.py":
                data = data.replace(
                    b"Request failed. Check WORDTOWER_API_KEY, API configuration, file encoding and connection; preserve the original idempotency key.",
                    b"Local file preparation or signed upload failed. Check files, hash and network; business calls use the connected MCP tools.")
        entries["skills/wordtower/" + name] = data
    if (len(entries) > 1024 or sum(map(len, entries.values())) > 16 * 1024 * 1024
            or any(len(value) > 2 * 1024 * 1024 for value in entries.values())):
        raise ValueError("Doubao Plugin package exceeds the documented size limits")
    return plugin["version"], entries


def package_entries(target):
    validate()
    if target == "workbuddy":
        return workbuddy_entries()
    if target == "doubao":
        return doubao_entries()
    if target not in TARGETS:
        raise ValueError("Unknown target")
    entries = {"wordtower/" + name: read(SKILL, name) for name in SKILL_FILES}
    return version(), entries


def build(target, output):
    package_version, entries = package_entries(target)
    output = Path(output)
    if output.suffix != ".zip":
        raise ValueError("Output must be a ZIP")
    if any(output.resolve().is_relative_to(root.resolve()) for root in (SKILL, WORKBUDDY, DOUBAO)):
        raise ValueError("Output must not overwrite package sources")
    output.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=output.name + ".", suffix=".tmp", dir=output.parent)
    os.close(fd)
    try:
        with zipfile.ZipFile(temporary, "w", zipfile.ZIP_DEFLATED) as archive:
            for name, content in sorted(entries.items()):
                info = zipfile.ZipInfo(name, date_time=(2026, 11, 15, 0, 0, 0))
                info.compress_type = zipfile.ZIP_DEFLATED
                info.external_attr = 0o100644 << 16
                archive.writestr(info, content)
        if target == "doubao" and Path(temporary).stat().st_size > 16 * 1024 * 1024:
            raise ValueError("Doubao ZIP exceeds 16 MB")
        os.replace(temporary, output)
    finally:
        Path(temporary).unlink(missing_ok=True)
    return package_version


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--target", choices=TARGETS)
    mode.add_argument("--all", action="store_true", help="Build release targets: skill and workbuddy; doubao is opt-in pending platform validation")
    mode.add_argument("--check", action="store_true")
    parser.add_argument("--output", type=Path, help="ZIP path for a single target")
    parser.add_argument("--output-dir", type=Path, default=ROOT / "dist")
    args = parser.parse_args()
    if args.output and not args.target:
        parser.error("--output requires --target")
    if args.check:
        for target in TARGETS:
            package_entries(target)
        print("Package sources and metadata are valid")
        return
    for target in RELEASE_TARGETS if args.all else (args.target,):
        package_version, _ = package_entries(target)
        name = f"wordtower-{package_version}.zip" if target == "skill" else f"wordtower-{target}-{package_version}.zip"
        output = args.output or args.output_dir / name
        build(target, output)
        print(f"Built {target}: {output}")


if __name__ == "__main__":
    main()
