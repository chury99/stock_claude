"""config 폴더의 설정값/비밀값 읽기.

    from settings import PROJECT_DIR, CONFIG_DIR, load_settings, load_secrets

JSON에는 주석을 쓸 수 없으므로 '_'로 시작하는 키에 설명을 적고, 읽을 때 그런 키는 제거한다.
"""
from __future__ import annotations

import json
from functools import cache
from pathlib import Path

PROJECT_DIR = Path(__file__).resolve().parent.parent
CONFIG_DIR = PROJECT_DIR / "config"


def resolve(p: str | Path) -> Path:
    """상대경로는 프로젝트 폴더 기준으로 변환."""
    path = Path(p).expanduser()
    return path if path.is_absolute() else PROJECT_DIR / path


def secret_path(name: str) -> Path:
    """secrets.json 의 paths.<name> 경로."""
    try:
        return resolve(load_secrets()["paths"][name])
    except KeyError as e:
        raise KeyError(f"config/secrets.json 의 paths.{name} 값이 없습니다.") from e


def _strip_comments(obj):
    if isinstance(obj, dict):
        return {k: _strip_comments(v) for k, v in obj.items() if not k.startswith("_")}
    if isinstance(obj, list):
        return [_strip_comments(v) for v in obj]
    return obj


def _load_json(path: Path) -> dict:
    with open(path, encoding="utf-8") as f:
        return _strip_comments(json.load(f))


@cache
def load_settings() -> dict:
    return _load_json(CONFIG_DIR / "settings.json")


@cache
def load_secrets() -> dict:
    path = CONFIG_DIR / "secrets.json"
    if not path.exists():
        raise FileNotFoundError(
            f"{path} 가 없습니다. config/secrets.example.json 을 복사해서 값을 채워주세요.")
    return _load_json(path)
