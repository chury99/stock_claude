"""박스권 돌파 전략 백테스트.

    python -m backtest.box_breakout_bt                              # 최근 3개월 (기본)
    python -m backtest.box_breakout_bt --all                        # 전체 기간
    python -m backtest.box_breakout_bt --start 20250101 --end 20251231
    python -m backtest.box_breakout_bt --set box.max_width_pct=8 --set exit.trail_atr_mult=3

결과: results/box_breakout/<실행시각>/ (trades.csv, daily.csv, summary.txt, params.json)
      + HTML 리포트(secrets.json paths.report_dir) + 텔레그램 알림 (--no-report 로 생략)
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import time
from concurrent.futures import ProcessPoolExecutor

import pandas as pd

from backtest.report import summarize
from chart_cache import load_daily, load_minute, trading_days
from settings import PROJECT_DIR
from strategies import box_breakout as bb

RESULTS_DIR = PROJECT_DIR / "results" / "box_breakout"


def run_day(task: dict) -> tuple[list[dict], dict]:
    """하루치 매매. task: day, lookback_days, cands[{code, name, prev_close, day_close}], p"""
    p, day = task["p"], task["day"]
    n = p["entry"]["bar_minutes"]
    codes = [c["code"] for c in task["cands"]]
    lb = load_minute(task["lookback_days"][0], task["lookback_days"][-1], codes=codes, auto_update=False)
    td = load_minute(day, codes=codes, auto_update=False)
    lb_g = dict(tuple(lb.groupby("종목코드"))) if len(lb) else {}
    td_g = dict(tuple(td.groupby("종목코드"))) if len(td) else {}

    trades, n_box = [], 0
    for c in task["cands"]:
        lbb = bb.to_nmin_bars(lb_g.get(c["code"], lb.iloc[:0]), n)
        # 직전 N일 모두 거래가 있어야 박스 판단
        if lbb["일자"].nunique() < len(task["lookback_days"]):
            continue
        box = bb.find_box(lbb, p)
        n_box += box.is_box
        tdb = bb.to_nmin_bars(td_g.get(c["code"], td.iloc[:0]), n)
        t = bb.simulate_day(c["code"], lbb, tdb, c["prev_close"], c["day_close"], box, p,
                            daily_atr=c["daily_atr"])
        if t:
            trades.append({"일자": day, "종목명": c["name"], **t})
    slots = p["portfolio"]["slots"]
    stat = {"일자": day, "후보": len(task["cands"]), "박스": n_box, "매수": len(trades),
            "포트수익률": sum(t["수익률%"] for t in trades) / 100 / slots}
    return trades, stat


def build_tasks(start: str, end: str, p: dict) -> list[dict]:
    lbd = p["box"]["lookback_days"]
    mdays = trading_days("분봉")
    s_dt = pd.Timestamp(start) - pd.Timedelta(days=120)  # 지표 계산용 여유
    daily = load_daily(s_dt, end, columns=["일자", "종목코드", "종목명", "고가", "저가", "종가", "거래대금(백만)"])
    ind = bb.daily_indicators(daily, p)
    ddays = sorted(ind["일자"].dt.strftime("%Y%m%d").unique())
    by_day = {k: g for k, g in ind.groupby(ind["일자"].dt.strftime("%Y%m%d"))}

    tasks = []
    mset = set(mdays)
    for i, day in enumerate(ddays):
        if not (start <= day <= end) or day not in mset or i == 0:
            continue
        prev = ddays[i - 1]
        # 직전 lookback일 = 일봉 거래일 기준 직전 N일, 분봉도 모두 있어야 함
        lb_days = ddays[max(0, i - lbd):i]
        if len(lb_days) < lbd or not all(d in mset for d in lb_days):
            continue
        cand = bb.select_candidates(by_day[prev], p)
        today = by_day[day].set_index("종목코드")["종가"]
        cands = [{"code": r.종목코드, "name": r.종목명, "prev_close": float(r.종가),
                  "day_close": float(today[r.종목코드]), "daily_atr": float(r.atr)}
                 for r in cand.itertuples() if r.종목코드 in today.index]
        tasks.append({"day": day, "lookback_days": lb_days, "cands": cands, "p": p})
    return tasks


def run(start: str = "20000101", end: str = "29991231", overrides: dict | None = None,
        workers: int = 6, save: bool = True, verbose: bool = True) -> tuple[pd.DataFrame, pd.DataFrame, str]:
    t0 = time.time()
    p = bb.load_params(overrides)
    tasks = build_tasks(start, end, p)
    if verbose:
        print(f"[백테스트] {tasks[0]['day']} ~ {tasks[-1]['day']}, {len(tasks)}거래일")

    all_trades, stats = [], []
    if workers > 1:
        with ProcessPoolExecutor(max_workers=workers) as ex:
            for k, (tr, st) in enumerate(ex.map(run_day, tasks, chunksize=8), 1):
                all_trades += tr
                stats.append(st)
                if verbose and k % 200 == 0:
                    print(f"  {k}/{len(tasks)} ({time.time() - t0:.0f}s)")
    else:
        for task in tasks:
            tr, st = run_day(task)
            all_trades += tr
            stats.append(st)

    trades = pd.DataFrame(all_trades)
    daily = pd.DataFrame(stats)
    daily["일자"] = pd.to_datetime(daily["일자"])
    summary = summarize(trades, daily, p["portfolio"]["slots"])
    head = (f"박스권 돌파 백테스트 {tasks[0]['day']} ~ {tasks[-1]['day']}\n"
            f"변경 파라미터: {overrides or '없음'}\n")
    summary = head + "\n" + summary

    if save:
        out = RESULTS_DIR / dt.datetime.now().strftime("%Y%m%d_%H%M%S")
        out.mkdir(parents=True, exist_ok=True)
        trades.to_csv(out / "trades.csv", index=False, encoding="utf-8-sig")
        daily.to_csv(out / "daily.csv", index=False, encoding="utf-8-sig")
        (out / "summary.txt").write_text(summary, encoding="utf-8")
        (out / "params.json").write_text(json.dumps(p, ensure_ascii=False, indent=2), encoding="utf-8")
        summary += f"\n\n결과 저장: {out}"
    if verbose:
        print(summary)
        print(f"\n소요 {time.time() - t0:.0f}s")
    return trades, daily, summary


DEFAULT_MONTHS = 3  # 기간을 지정하지 않으면 최근 3개월만 검증


def add_period_args(ap: argparse.ArgumentParser) -> None:
    ap.add_argument("--start", help=f"시작일 YYYYMMDD (생략 시 최근 {DEFAULT_MONTHS}개월)")
    ap.add_argument("--end", help="종료일 YYYYMMDD (생략 시 최신 데이터까지)")
    ap.add_argument("--all", action="store_true", help="전체 기간")


def resolve_period(a: argparse.Namespace) -> tuple[str, str]:
    if a.all:
        return "20000101", a.end or "29991231"
    end = a.end or trading_days("분봉")[-1]
    start = a.start or (pd.Timestamp(end) - pd.DateOffset(months=DEFAULT_MONTHS)
                        + pd.Timedelta(days=1)).strftime("%Y%m%d")
    return start, end


def main() -> None:
    ap = argparse.ArgumentParser(description="박스권 돌파 전략 백테스트")
    add_period_args(ap)
    ap.add_argument("--workers", type=int, default=6)
    ap.add_argument("--set", action="append", default=[], metavar="섹션.이름=값",
                    help="파라미터 덮어쓰기 (예: box.max_width_pct=8)")
    ap.add_argument("--no-save", action="store_true")
    ap.add_argument("--no-report", action="store_true", help="HTML 리포트·텔레그램 알림 생략")
    a = ap.parse_args()
    overrides = dict(s.split("=", 1) for s in a.set)
    start, end = resolve_period(a)
    trades, daily, _ = run(start, end, overrides, a.workers, save=not a.no_save)
    if not a.no_report:
        from backtest.box_breakout_html import backtest_report
        path = backtest_report(trades, daily, bb.load_params(overrides), overrides)
        print(f"리포트: {path}")


if __name__ == "__main__":
    main()
