"""캐시된 일봉/분봉 데이터 읽기.

사용 예)
    from chart_cache import load_daily, load_minute
    df = load_daily("20250101", "20251231", codes=["005930"])
    mf = load_minute("20261201", codes=["005930", "000660"], add_datetime=True)

호출 시 오늘 첫 실행이면 자동으로 캐시를 최신화한다 (auto_update=False로 끌 수 있음).
"""
from __future__ import annotations

import datetime as dt
from typing import Iterable

import pandas as pd
import pyarrow.dataset as ds

from .cache import cache_path, cached_keys, ensure_updated

DateLike = str | dt.date | dt.datetime | pd.Timestamp | None


def _ymd(d: DateLike, default: str) -> str:
    if d is None:
        return default
    return pd.Timestamp(d).strftime("%Y%m%d")


def _read(files: list, codes: Iterable[str] | None, columns: list[str] | None,
          start: pd.Timestamp, end: pd.Timestamp) -> pd.DataFrame:
    if not files:
        return pd.DataFrame()
    dset = ds.dataset([str(f) for f in files], format="parquet")
    flt = (ds.field("일자") >= start) & (ds.field("일자") <= end)
    if codes is not None:
        codes = [codes] if isinstance(codes, str) else list(codes)
        flt = flt & ds.field("종목코드").isin(codes)
    return dset.to_table(filter=flt, columns=columns).to_pandas()


def load_daily(start: DateLike = None, end: DateLike = None, codes: Iterable[str] | str | None = None,
               columns: list[str] | None = None, auto_update: bool = True) -> pd.DataFrame:
    """일봉 데이터. 종목코드, 일자 순으로 정렬해서 반환."""
    if auto_update:
        ensure_updated()
    s, e = _ymd(start, "19000101"), _ymd(end, "29991231")
    files = [cache_path(f"일봉/{ym}") for ym in cached_keys("일봉") if s[:6] <= ym <= e[:6]]
    df = _read(files, codes, columns, pd.Timestamp(s), pd.Timestamp(e))
    sort = [c for c in ("종목코드", "일자") if c in df.columns]
    return df.sort_values(sort).reset_index(drop=True) if sort and len(df) else df


def load_minute(start: DateLike, end: DateLike = None, codes: Iterable[str] | str | None = None,
                columns: list[str] | None = None, add_datetime: bool = False,
                auto_update: bool = True) -> pd.DataFrame:
    """분봉 데이터. end를 생략하면 start 하루치. add_datetime=True면 '일시' 컬럼 추가."""
    if auto_update:
        ensure_updated()
    s = _ymd(start, "19000101")
    e = _ymd(end, s) if end is not None else s
    files = [cache_path(f"분봉/{d}") for d in cached_keys("분봉") if s <= d <= e]
    df = _read(files, codes, columns, pd.Timestamp(s), pd.Timestamp(e))
    if len(df) == 0:
        return df
    sort = [c for c in ("종목코드", "일자", "시간") if c in df.columns]
    if sort:
        df = df.sort_values(sort).reset_index(drop=True)
    if add_datetime and {"일자", "시간"} <= set(df.columns):
        df.insert(0, "일시", df["일자"] + pd.to_timedelta(df["시간"]))
    return df


def trading_days(kind: str = "분봉", auto_update: bool = True) -> list[str]:
    """캐시에 있는 거래일 목록 (YYYYMMDD).

    kind='분봉' : 분봉 데이터가 있는 날짜 (파일 목록 기준, 빠름)
    kind='일봉' : 일봉 데이터에 있는 모든 날짜
    """
    if auto_update:
        ensure_updated()
    if kind == "분봉":
        return cached_keys("분봉")
    df = load_daily(columns=["일자"], auto_update=False)
    return sorted(df["일자"].dt.strftime("%Y%m%d").unique().tolist())
