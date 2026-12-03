"""명령줄 실행.

    python -m chart_cache            # 오늘 첫 실행이면 최신화 (이미 확인했으면 건너뜀)
    python -m chart_cache --force    # 오늘 확인했어도 다시 확인
    python -m chart_cache --status   # 캐시 현황 출력
"""
import argparse

from . import config
from .cache import cached_keys, load_manifest, update_cache


def status() -> None:
    m = load_manifest()
    print(f"캐시 폴더: {config.CACHE_DIR}")
    print(f"마지막 확인: {m.get('last_check')}")
    for kind in config.KINDS:
        keys = cached_keys(kind)
        rows = sum(v["rows"] for k, v in m["tables"].items() if k.startswith(kind + "/"))
        size = sum(p.stat().st_size for p in (config.CACHE_DIR / kind).rglob("*.parquet")) if keys else 0
        rng = f"{keys[0]} ~ {keys[-1]}" if keys else "-"
        print(f"  {kind}: {len(keys)}개 파일, {rng}, {rows:,}행, {size / 1e9:.2f}GB")


def main() -> None:
    p = argparse.ArgumentParser(description="차트 데이터 캐시 최신화")
    p.add_argument("--force", action="store_true", help="오늘 이미 확인했어도 다시 확인")
    p.add_argument("--workers", type=int, default=None, help="병렬 변환 프로세스 수")
    p.add_argument("--status", action="store_true", help="캐시 현황만 출력")
    a = p.parse_args()
    if not a.status:
        update_cache(force=a.force, workers=a.workers)
    status()


if __name__ == "__main__":
    main()
