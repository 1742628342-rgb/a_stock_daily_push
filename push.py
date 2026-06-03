"""PushPlus notification integration.

The token is read from PUSHPLUS_TOKEN. No token is hardcoded in this project.
Push failures are logged and do not delete or modify generated report files.
"""

from datetime import datetime, timedelta, timezone
from pathlib import Path
import os

import requests


PUSHPLUS_URL = "https://www.pushplus.plus/send"
PUSHPLUS_TOKEN_ENV = "PUSHPLUS_TOKEN"
PUSHPLUS_CHANNEL_ENV = "PUSHPLUS_CHANNEL"
PUSHPLUS_OPTION_ENV = "PUSHPLUS_OPTION"
PUSHPLUS_TARGET_EMAIL_ENV = "PUSHPLUS_TARGET_EMAIL"
DEFAULT_CHANNEL = "mail"
MAX_PUSHPLUS_CONTENT_BYTES = 18_000
CHINA_TZ = timezone(timedelta(hours=8), name="Asia/Shanghai")


def push_report(report_path: Path, title: str | None = None) -> bool:
    """Push a Markdown report file through PushPlus when a token is available."""
    try:
        content = report_path.read_text(encoding="utf-8")
    except Exception as exc:
        print(f"PushPlus skipped: failed to read report file {report_path}: {exc}")
        return False

    push_title = title or f"A股短线观察池报告 - {datetime.now(CHINA_TZ):%Y-%m-%d}"
    push_content = _prepare_push_content(content, report_path)
    return push_markdown(title=push_title, content=push_content)


def push_markdown(title: str, content: str) -> bool:
    """Send Markdown content through PushPlus using the Markdown template."""
    token = os.getenv(PUSHPLUS_TOKEN_ENV)
    if not token:
        print("PUSHPLUS_TOKEN is not set. Report generated locally; push skipped.")
        return False

    channel = os.getenv(PUSHPLUS_CHANNEL_ENV, DEFAULT_CHANNEL)
    option = os.getenv(PUSHPLUS_OPTION_ENV)
    if channel == "mail" and option and "@" in option:
        print("PUSHPLUS_OPTION looks like an email address; ignored for PushPlus mail channel.")
        option = None
    payload = {
        "token": token,
        "title": title,
        "content": content,
        "template": "markdown",
        "channel": channel,
    }
    if option:
        payload["option"] = option

    try:
        response = requests.post(PUSHPLUS_URL, json=payload, timeout=20)
        response.raise_for_status()
        result = response.json()
    except requests.RequestException as exc:
        print(f"PushPlus request failed: {exc}")
        return False
    except ValueError as exc:
        print(f"PushPlus returned non-JSON response: {exc}")
        return False

    if result.get("code") == 200:
        target_email = os.getenv(PUSHPLUS_TARGET_EMAIL_ENV)
        target_note = f" Target email should be bound as {target_email}." if target_email else ""
        print(f"PushPlus push succeeded via channel={channel}.{target_note}")
        return True

    print(f"PushPlus push failed: code={result.get('code')}, msg={result.get('msg')}, data={result.get('data')}")
    return False


def _prepare_push_content(content: str, report_path: Path) -> str:
    """Return full report content, or one compact email when PushPlus would reject it."""
    if _byte_len(content) <= MAX_PUSHPLUS_CONTENT_BYTES:
        return content

    summary = "\n\n".join(_extract_core_sections(content))
    summary += (
        "\n\n---\n"
        f"完整 Markdown 已保存：`{report_path}`\n\n"
        "报告较长，本邮件为单封精简版。"
    )
    return _trim_to_byte_limit(summary, MAX_PUSHPLUS_CONTENT_BYTES)


def _extract_core_sections(content: str) -> list[str]:
    """Extract compact sections for a single PushPlus email."""
    limits = {
        "# A股短线观察池日报": 8,
        "## 今日市场概览": 8,
        "## 强势板块": 8,
        "## 板块数据概览": 36,
        "## 今日候选股票": 12,
        "## 今日重点板块新闻": 28,
        "## 龙头公司新闻": 22,
        "## 新闻总结": 10,
        "## 今日结论": 5,
        "## 不买条件": 8,
        "## 风险提示": 10,
    }
    sections = _split_markdown_sections(content)
    extracted: list[str] = []

    for section in sections:
        header = _first_line(section)
        if header not in limits:
            continue
        lines = section.splitlines()
        extracted.append("\n".join(lines[: limits[header]]))

    return extracted if extracted else [content]


def _split_markdown_sections(content: str) -> list[str]:
    """Split Markdown by top-level and second-level report sections."""
    sections: list[str] = []
    current: list[str] = []

    for line in content.splitlines():
        is_section = line.startswith("# ") or line.startswith("## ")
        if is_section and current:
            sections.append("\n".join(current).strip())
            current = [line]
        else:
            current.append(line)

    if current:
        sections.append("\n".join(current).strip())
    return sections


def _first_line(section: str) -> str:
    """Return the first non-empty line of a Markdown section."""
    for line in section.splitlines():
        if line.strip():
            return line.strip()
    return ""


def _trim_to_byte_limit(content: str, byte_limit: int) -> str:
    """Trim UTF-8 text without splitting bytes."""
    note = "\n\n---\n已压缩为单封邮件，完整报告见本地 Markdown。"
    text = content
    while _byte_len(text + note) > byte_limit and len(text) > 500:
        text = text[:-500].rstrip()
    return text + note if _byte_len(text + note) <= byte_limit else text


def _byte_len(content: str) -> int:
    """Return UTF-8 byte length used for PushPlus size guarding."""
    return len(content.encode("utf-8"))
