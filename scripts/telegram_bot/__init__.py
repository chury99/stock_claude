"""텔레그램 봇 알림.

    from telegram_bot import send_message, send_photo, send_document
    send_message("매수 체결: 005930 10주 @ 71,000")
    send_photo("chart.png", caption="005930 일봉")

설정
  config/secrets.json  : telegram.bot_token, telegram.chat_id
  config/settings.json : telegram.enabled (false면 전송하지 않음), telegram.timeout

전송에 실패해도 예외를 던지지 않고 False를 반환한다 (알림 때문에 매매 프로그램이 멈추지 않도록).
"""
from __future__ import annotations

import logging
import time
from pathlib import Path

import requests

from settings import load_secrets, load_settings

log = logging.getLogger(__name__)

API = "https://api.telegram.org/bot{token}/{method}"
MAX_LEN = 4096  # 텔레그램 메시지 최대 길이


class TelegramConfigError(RuntimeError):
    pass


def _conf() -> tuple[str, str, int, bool]:
    s = load_settings().get("telegram", {})
    try:
        t = load_secrets().get("telegram", {})
    except FileNotFoundError as e:
        raise TelegramConfigError(str(e)) from e
    token, chat_id = t.get("bot_token", ""), str(t.get("chat_id", ""))
    if not token:
        raise TelegramConfigError("config/secrets.json 의 telegram.bot_token 이 비어 있습니다.")
    return token, chat_id, int(s.get("timeout", 10)), bool(s.get("enabled", True))


def _call(method: str, data: dict | None = None, files: dict | None = None,
          token: str | None = None, timeout: int | None = None) -> dict:
    """텔레그램 API 호출. 실패하면 예외."""
    if token is None:
        token, _, timeout, _ = _conf()
    url = API.format(token=token, method=method)
    for attempt in range(3):
        r = requests.post(url, data=data, files=files, timeout=timeout or 10)
        if r.status_code == 429:  # 너무 자주 보냄 → 지정된 시간만큼 기다렸다 재시도
            wait = r.json().get("parameters", {}).get("retry_after", 1)
            time.sleep(min(wait, 30))
            continue
        body = r.json()
        if not body.get("ok"):
            raise RuntimeError(f"Telegram {method} 실패: {body.get('description')}")
        return body["result"]
    raise RuntimeError(f"Telegram {method} 실패: 요청 제한(429) 반복")


def _send(method: str, data: dict, files: dict | None = None) -> bool:
    try:
        token, chat_id, timeout, enabled = _conf()
        if not enabled:
            return False
        if not chat_id:
            raise TelegramConfigError("config/secrets.json 의 telegram.chat_id 가 비어 있습니다.")
        _call(method, {"chat_id": chat_id, **data}, files, token=token, timeout=timeout)
        return True
    except Exception as e:  # noqa: BLE001
        log.warning("텔레그램 전송 실패: %s", e)
        return False


def send_message(text: str, silent: bool = False, html: bool = False) -> bool:
    """텍스트 전송. 4096자를 넘으면 나눠서 보냄. silent=True면 알림음 없이.
    html=True면 <b>, <a href="...">이름</a> 등 텔레그램 HTML 태그 사용 (본문의 <, >, &는 escape_html로 처리)."""
    text = str(text) or "(빈 메시지)"
    extra = {"parse_mode": "HTML", "disable_web_page_preview": True} if html else {}
    ok = True
    for i in range(0, len(text), MAX_LEN):
        ok &= _send("sendMessage", {"text": text[i:i + MAX_LEN], "disable_notification": silent, **extra})
    return ok


def escape_html(text: str) -> str:
    """send_message(html=True)에 넣을 일반 텍스트의 특수문자 처리."""
    return str(text).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def link_html(url: str, label: str) -> str:
    """텔레그램 HTML 링크 (주소 대신 label이 보임)."""
    return f'<a href="{escape_html(url)}">{escape_html(label)}</a>'


def send_photo(path: str | Path, caption: str = "", silent: bool = False) -> bool:
    """이미지 전송 (차트 캡처 등)."""
    with open(path, "rb") as f:
        return _send("sendPhoto", {"caption": caption[:1024], "disable_notification": silent},
                     files={"photo": f})


def send_document(path: str | Path, caption: str = "", silent: bool = False) -> bool:
    """파일 전송 (CSV, 로그 등)."""
    with open(path, "rb") as f:
        return _send("sendDocument", {"caption": caption[:1024], "disable_notification": silent},
                     files={"document": f})


def find_chat_ids() -> list[dict]:
    """봇에게 최근 메시지를 보낸 대화방 목록. chat_id 확인용."""
    token, _, timeout, _ = _conf()
    me = _call("getMe", token=token, timeout=timeout)
    updates = _call("getUpdates", token=token, timeout=timeout)
    chats = {}
    for u in updates:
        msg = u.get("message") or u.get("channel_post") or u.get("my_chat_member") or {}
        c = msg.get("chat")
        if c:
            name = c.get("title") or " ".join(filter(None, [c.get("first_name"), c.get("last_name")]))
            chats[c["id"]] = {"chat_id": c["id"], "type": c.get("type"), "name": name,
                              "username": c.get("username")}
    return [{"bot": me.get("username"), **v} for v in chats.values()]


__all__ = ["send_message", "escape_html", "link_html", "send_photo", "send_document", "find_chat_ids", "TelegramConfigError"]
