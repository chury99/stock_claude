"""차트 캐시 경로 설정.

원본 폴더: config/secrets.json 의 paths.chart_source_dir
캐시 설정: config/settings.json 의 "chart_cache" 항목
"""
from pathlib import Path

from settings import load_settings, resolve, secret_path

_cfg = load_settings()["chart_cache"]

# 원본 데이터 폴더 (매일 새 데이터가 쌓이는 곳)
# 과거 데이터(spTraderV2 백업)는 이미 캐시로 변환해 두었으므로 더 이상 읽지 않는다.
# 원본에서 사라진 날짜도 캐시에는 그대로 남는다.
SOURCE_DIRS: list[Path] = [secret_path("chart_source_dir")]

CACHE_DIR = resolve(_cfg.get("cache_dir", "cache"))
MANIFEST_PATH = CACHE_DIR / "manifest.json"
LOCK_PATH = CACHE_DIR / ".lock"

KINDS = ("일봉", "분봉")

MAX_WORKERS = int(_cfg.get("max_workers", 6))
