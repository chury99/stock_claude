"""SQLite 차트 DB(일봉/분봉) → Parquet 캐시 생성 및 최신화.

원본 구조
  {소스}/일봉/ohlcv_일봉_YYYY.db     : 월별 테이블 ohlcv_일봉_YYYYMM
  {소스}/분봉/ohlcv_분봉_YYYY_MM.db  : 일별 테이블 ohlcv_분봉_YYYYMMDD

캐시 구조 (원본 테이블 1개 = parquet 파일 1개)
  cache/일봉/YYYYMM.parquet
  cache/분봉/YYYY/YYYYMMDD.parquet
  cache/manifest.json  : 원본 파일 상태(mtime/size/테이블별 행수)와 캐시 상태 기록

최신화 방식
  1) 원본 DB 파일의 mtime/size가 바뀐 파일만 다시 열어서 테이블 목록과 행수를 확인
  2) 같은 테이블이 여러 소스에 있으면 우선순위가 높은(SOURCE_DIRS 앞쪽) 소스를 사용
  3) 캐시에 없거나, 소스/행수가 달라진 테이블만 다시 변환
  원본 폴더가 연결되어 있지 않으면 해당 폴더는 건너뛰고 기존 캐시는 유지한다.
"""
from __future__ import annotations

import datetime as dt
import fcntl
import json
import os
import re
import sqlite3
import time
import unicodedata
from concurrent.futures import ProcessPoolExecutor, as_completed
from concurrent.futures.process import BrokenProcessPool
from contextlib import closing, contextmanager
from pathlib import Path

import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq

from . import config

TABLE_RE = re.compile(r"^ohlcv_(일봉|분봉)_(\d{6}|\d{8})$")
DB_RE = re.compile(r"^ohlcv_(일봉|분봉)_[\d_]+\.db$")

PRICE_COLS = ["시가", "고가", "저가", "종가"]
SEQUENTIAL_MAX = 8  # 변환할 테이블이 이 개수 이하면 작업 프로세스 없이 바로 변환 (매일 증분 갱신은 보통 1~2개)


def _nfc(s: str) -> str:
    return unicodedata.normalize("NFC", s)


def cache_path(key: str) -> Path:
    """'일봉/202603' -> cache/일봉/202603.parquet, '분봉/20260310' -> cache/분봉/2026/20260310.parquet"""
    kind, ymd = key.split("/")
    if kind == "분봉":
        return config.CACHE_DIR / kind / ymd[:4] / f"{ymd}.parquet"
    return config.CACHE_DIR / kind / f"{ymd}.parquet"


# ----------------------------------------------------------------------------- manifest

def load_manifest() -> dict:
    if config.MANIFEST_PATH.exists():
        with open(config.MANIFEST_PATH, encoding="utf-8") as f:
            return json.load(f)
    return {"last_check": None, "sources": {}, "tables": {}}


def save_manifest(m: dict) -> None:
    config.CACHE_DIR.mkdir(parents=True, exist_ok=True)
    tmp = config.MANIFEST_PATH.with_suffix(".json.tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(m, f, ensure_ascii=False, indent=1)
    os.replace(tmp, config.MANIFEST_PATH)


@contextmanager
def _lock():
    config.CACHE_DIR.mkdir(parents=True, exist_ok=True)
    with open(config.LOCK_PATH, "w") as f:
        fcntl.flock(f, fcntl.LOCK_EX)  # 다른 프로세스가 갱신 중이면 끝날 때까지 대기
        try:
            yield
        finally:
            fcntl.flock(f, fcntl.LOCK_UN)


# ----------------------------------------------------------------------------- 원본 스캔

def _connect(db: Path) -> sqlite3.Connection:
    # 수집 프로그램이 쓰는 중일 수 있으므로 읽기 전용으로 연다
    return sqlite3.connect(f"file:{db}?mode=ro", uri=True, timeout=60)


def _list_db_files(src: Path, kind: str) -> list[Path]:
    d = src / kind
    if not d.is_dir():
        return []
    return sorted(d / n for n in os.listdir(d) if DB_RE.match(_nfc(n)))


def _scan_db(db: Path) -> dict[str, dict]:
    """DB 안의 차트 테이블과 행수. {key: {"table": 원래이름, "rows": n}}"""
    out = {}
    if db.stat().st_size == 0:
        return out
    with closing(_connect(db)) as con:
        names = [r[0] for r in con.execute("select name from sqlite_master where type='table'")]
        for name in names:
            mt = TABLE_RE.match(_nfc(name))
            if not mt:
                continue
            rows = con.execute(f'select count(*) from "{name}"').fetchone()[0]
            out[f"{mt.group(1)}/{mt.group(2)}"] = {"table": name, "rows": rows}
    return out


def _scan_sources(m: dict, log) -> dict[str, dict]:
    """모든 소스를 스캔해서 테이블별로 사용할 소스를 결정. {key: {"db", "table", "rows"}}"""
    desired: dict[str, dict] = {}
    for src in config.SOURCE_DIRS:  # 우선순위 순서
        if not src.is_dir():
            log(f"[건너뜀] 원본 폴더 없음: {src}")
            continue
        for kind in config.KINDS:
            for db in _list_db_files(src, kind):
                st = db.stat()
                rec = m["sources"].get(str(db))
                if not rec or rec["mtime"] != st.st_mtime or rec["size"] != st.st_size:
                    log(f"[스캔] {db.parent.parent.name}/{kind}/{db.name}")
                    rec = {"mtime": st.st_mtime, "size": st.st_size, "tables": _scan_db(db)}
                    m["sources"][str(db)] = rec
                for key, t in rec["tables"].items():
                    if t["rows"] > 0 and key not in desired:
                        desired[key] = {"db": str(db), "table": t["table"], "rows": t["rows"]}
    return desired


# ----------------------------------------------------------------------------- 변환

def _convert(key: str, db: str, table: str) -> tuple[str, int]:
    """원본 테이블 하나를 parquet 파일 하나로 변환 (워커 프로세스에서 실행)."""
    kind = key.split("/")[0]
    with closing(_connect(Path(db))) as con:
        df = pd.read_sql(f'select * from "{table}"', con)

    df["일자"] = pd.to_datetime(df["일자"], format="%Y%m%d")
    df["종목코드"] = df["종목코드"].astype(str)
    df["종목명"] = df["종목명"].astype(str)
    for c in PRICE_COLS:
        df[c] = df[c].astype("int32")
    df["거래량"] = df["거래량"].astype("int64")

    if kind == "분봉":
        df["시간"] = df["시간"].astype(str)
        keys = ["종목코드", "일자", "시간"]
    else:
        df["거래대금(백만)"] = df["거래대금(백만)"].astype("int64")
        keys = ["종목코드", "일자"]
    df = df.drop_duplicates(subset=keys, keep="last").sort_values(keys).reset_index(drop=True)

    out = cache_path(key)
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_suffix(".parquet.tmp")
    table_pa = pa.Table.from_pandas(df, preserve_index=False)
    pq.write_table(table_pa, tmp, compression="zstd", row_group_size=100_000)
    os.replace(tmp, out)
    return key, len(df)


# ----------------------------------------------------------------------------- 공개 함수

def update_cache(force: bool = False, workers: int | None = None, verbose: bool = True) -> dict:
    """캐시 최신화.

    force=False : 오늘 이미 확인했으면 아무것도 하지 않음 (날마다 첫 실행 때만 확인)
    force=True  : 오늘 확인 여부와 관계없이 원본 변경 여부를 다시 확인
    반환값: {"checked": bool, "converted": int, "failed": [...]}
    """
    log = print if verbose else (lambda *a, **k: None)
    today = dt.date.today().isoformat()

    with _lock():
        m = load_manifest()
        if not force and m.get("last_check") == today:
            return {"checked": False, "converted": 0, "failed": []}

        t0 = time.time()
        log(f"[캐시] 원본 데이터 변경 확인 중... ({config.CACHE_DIR})")
        desired = _scan_sources(m, log)
        save_manifest(m)  # 스캔 결과는 먼저 저장 (중단돼도 재스캔 불필요)

        todo = []
        for key, d in sorted(desired.items()):
            cur = m["tables"].get(key)
            if (cur is None or cur["db"] != d["db"] or cur["table"] != d["table"]
                    or cur["src_rows"] != d["rows"] or not cache_path(key).exists()):
                todo.append((key, d))

        failed = []
        if todo:
            log(f"[캐시] 변환 대상 테이블 {len(todo)}개")
            done = 0

            def _record(k, d, rows):
                nonlocal done
                m["tables"][k] = {"db": d["db"], "table": d["table"], "src_rows": d["rows"], "rows": rows}
                done += 1
                if done % 20 == 0 or done == len(todo):
                    save_manifest(m)
                    log(f"[캐시] {done}/{len(todo)} 완료 ({time.time() - t0:.0f}s)")

            remaining = list(todo)
            if len(todo) > SEQUENTIAL_MAX:
                # 병렬 변환. 실행 환경 때문에 작업 프로세스를 못 띄우면(대화형/표준입력 실행 등) 순차로 전환
                n_workers = workers or config.MAX_WORKERS
                try:
                    with ProcessPoolExecutor(max_workers=n_workers) as ex:
                        futs = {ex.submit(_convert, k, d["db"], d["table"]): (k, d) for k, d in todo}
                        for fut in as_completed(futs):
                            k, d = futs[fut]
                            try:
                                _, rows = fut.result()
                            except BrokenProcessPool:
                                raise
                            except Exception as e:  # noqa: BLE001
                                failed.append(k)
                                log(f"[실패] {k}: {e!r}")
                                continue
                            _record(k, d, rows)
                    remaining = []
                except BrokenProcessPool:
                    log("[캐시] 병렬 처리 불가 → 순차 변환으로 전환")
                    remaining = [(k, d) for k, d in todo if k not in m["tables"]
                                 or m["tables"][k]["src_rows"] != d["rows"]]
                    failed = [k for k in failed if k not in dict(remaining)]
            for k, d in remaining:
                try:
                    _, rows = _convert(k, d["db"], d["table"])
                except Exception as e:  # noqa: BLE001
                    failed.append(k)
                    log(f"[실패] {k}: {e!r}")
                    continue
                _record(k, d, rows)

        if not failed:
            m["last_check"] = today  # 실패가 있으면 다음 실행 때 다시 시도
        save_manifest(m)
        log(f"[캐시] 확인 완료: 변환 {len(todo) - len(failed)}개, 실패 {len(failed)}개, {time.time() - t0:.0f}s")
        return {"checked": True, "converted": len(todo) - len(failed), "failed": failed}


def ensure_updated(verbose: bool = True) -> None:
    """오늘 첫 실행이면 캐시를 최신화. 데이터 로딩 함수에서 자동 호출된다."""
    m = load_manifest() if config.MANIFEST_PATH.exists() else {}
    if m.get("last_check") != dt.date.today().isoformat():
        update_cache(verbose=verbose)


def cached_keys(kind: str) -> list[str]:
    """캐시에 있는 테이블 키의 날짜부분 목록 (일봉: YYYYMM, 분봉: YYYYMMDD), 오름차순."""
    m = load_manifest()
    return sorted(k.split("/")[1] for k in m["tables"] if k.startswith(kind + "/"))
