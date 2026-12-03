"""명령줄 실행.

    python -m telegram_bot --find-chat-id     # 봇에게 메시지를 보낸 대화방의 chat_id 확인
    python -m telegram_bot --test             # 테스트 메시지 전송
    python -m telegram_bot "보낼 메시지"        # 임의 메시지 전송
"""
import argparse
import logging
import sys

from . import TelegramConfigError, find_chat_ids, send_message


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    p = argparse.ArgumentParser(description="텔레그램 봇 알림")
    p.add_argument("text", nargs="?", help="보낼 메시지")
    p.add_argument("--find-chat-id", action="store_true", help="chat_id 확인")
    p.add_argument("--test", action="store_true", help="테스트 메시지 전송")
    a = p.parse_args()

    try:
        if a.find_chat_id:
            chats = find_chat_ids()
            if not chats:
                print("받은 메시지가 없습니다. 텔레그램에서 봇에게 아무 메시지나 보낸 뒤 다시 실행하세요.")
            for c in chats:
                print(f"봇 @{c['bot']} ← chat_id={c['chat_id']}  ({c['type']}, {c['name']}"
                      f"{', @' + c['username'] if c['username'] else ''})")
            return
        text = "✅ stock_claude 텔레그램 연결 테스트" if a.test or not a.text else a.text
        ok = send_message(text)
        print("전송 성공" if ok else "전송 실패 (위 경고 메시지 확인)")
        sys.exit(0 if ok else 1)
    except TelegramConfigError as e:
        print(f"[설정 필요] {e}")
        sys.exit(2)


if __name__ == "__main__":
    main()
