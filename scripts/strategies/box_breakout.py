"""박스권 저항선 돌파 전략.

1) 전일까지의 일봉으로 오늘 변동성이 클 종목 선정
2) 직전 N거래일 3분봉으로 박스권 여부와 저항선 판단
3) 3분봉 완성 시점에 종가가 저항선을 돌파하면 매수
4) 매수 후 최고가 - k×ATR(3분봉) 이하로 종가 마감하면 매도 (트레일링)
5) 매수가 대비 -x% 이하로 종가 마감하면 손절
   장 마감까지 보유 중이면 종가(15:30 동시호가)에 청산

파라미터: config/strategy_box_breakout.json
"""
from __future__ import annotations

import copy
import json
import re
from dataclasses import dataclass

import numpy as np
import pandas as pd

from settings import CONFIG_DIR, _strip_comments

PARAMS_PATH = CONFIG_DIR / "strategy_box_breakout.json"

OPEN_MIN = 9 * 60          # 09:00
REGULAR_END_MIN = 15 * 60 + 20  # 15:20 (이후는 동시호가)


# ----------------------------------------------------------------------------- 파라미터

def load_params(overrides: dict | None = None) -> dict:
    """설정 파일 읽기. overrides={"box.max_width_pct": 8, ...} 형식으로 일부 값 변경."""
    with open(PARAMS_PATH, encoding="utf-8") as f:
        p = _strip_comments(json.load(f))
    p = copy.deepcopy(p)
    for key, val in (overrides or {}).items():
        sec, name = key.split(".", 1)
        if name not in p.get(sec, {}):
            raise KeyError(f"알 수 없는 파라미터: {key}")
        cur = p[sec][name]
        if isinstance(val, str):
            val = val.strip().strip("'\"") if isinstance(cur, str) else json.loads(val)  # 명령줄 "8", "true" 등
        p[sec][name] = val
    _validate(p)
    return p


CHOICES = {("selection", "metric"): ("trp_mean", "atr_pct", "range_pct"), ("exit", "atr_source"): ("3min", "daily")}


def _validate(p: dict) -> None:
    for (sec, name), ok in CHOICES.items():
        if p[sec][name] not in ok:
            raise ValueError(f"{sec}.{name} = {p[sec][name]!r} 는 잘못된 값입니다. 가능한 값: {ok}")


# ----------------------------------------------------------------------------- 1) 종목 선정

def daily_indicators(daily: pd.DataFrame, p: dict) -> pd.DataFrame:
    """일봉 전체에 선정용 지표 계산 (각 행 = 그날 장 마감 기준 값)."""
    s = p["selection"]
    d = daily.sort_values(["종목코드", "일자"]).copy()
    g = d.groupby("종목코드", sort=False)
    prev_close = g["종가"].shift(1)
    tr = np.maximum(d["고가"], prev_close.fillna(d["고가"])) - np.minimum(d["저가"], prev_close.fillna(d["저가"]))
    d["atr"] = tr.groupby(d["종목코드"]).transform(lambda x: x.rolling(s["atr_period"]).mean())
    d["atr_pct"] = d["atr"] / d["종가"] * 100
    d["range_pct"] = (d["고가"] - d["저가"]) / d["종가"] * 100
    # TR%평균: 날마다 TR ÷ 그날 전일종가 × 100 을 구해 atr_period일 평균 (주가 수준 변화에 덜 왜곡)
    trp = (np.maximum(d["고가"], prev_close) - np.minimum(d["저가"], prev_close)) / prev_close * 100
    d["trp_mean"] = trp.groupby(d["종목코드"]).transform(lambda x: x.rolling(s["atr_period"]).mean())
    d["avg_value"] = d.groupby("종목코드")["거래대금(백만)"].transform(
        lambda x: x.rolling(s["value_period"]).mean())
    return d


def universe_steps(d: pd.DataFrame, p: dict) -> list[tuple[str, pd.Series]]:
    """종목 선정 1단계 필터를 사람이 읽는 순서대로 반환. [(설명, 조건)]
    1) 종목명 제외(ETF·ETN·스팩 등) → 2) ATR 계산 가능 → 3) 가격 → 4) 거래대금"""
    s = p["selection"]
    kws = s["exclude_name_keywords"]
    name_ok = (~d["종목명"].str.contains("|".join(re.escape(k) for k in kws), regex=True, na=False)
               if kws else pd.Series(True, index=d.index))
    return [
        ("ETF·ETN·스팩 등 종목명 제외", name_ok),
        (f"{metric_label(p)} 계산 가능 ({s['atr_period']}거래일 이상 거래)", d[s["metric"]].notna()),
        (f"전일 종가 {s['min_price']:,}원 이상", d["종가"] >= s["min_price"]),
        (f"{s['value_period']}일 평균 거래대금 {s['min_avg_value'] / 100:,.0f}억 원 이상",
         d["avg_value"] >= s["min_avg_value"]),
    ]


def universe_mask(d: pd.DataFrame, p: dict) -> pd.Series:
    m = pd.Series(True, index=d.index)
    for _, cond in universe_steps(d, p):
        m &= cond
    return m


def selection_funnel(ind_prev_day: pd.DataFrame, p: dict) -> list[tuple[str, int]]:
    """단계별 남은 종목 수. [(단계 설명, 남은 수)] — 리포트/README 예시용"""
    m = pd.Series(True, index=ind_prev_day.index)
    out = [("전일 일봉 전체", len(ind_prev_day))]
    for name, cond in universe_steps(ind_prev_day, p):
        m &= cond
        out.append((name, int(m.sum())))
    sel = select_candidates(ind_prev_day, p)
    out.append((pick_label(p), len(sel)))
    return out


def metric_label(p: dict) -> str:
    s = p["selection"]
    return {"trp_mean": f"TR%평균({s['atr_period']})", "atr_pct": f"ATR%({s['atr_period']})",
            "range_pct": "전일 변동폭%"}[s["metric"]]


def pick_label(p: dict) -> str:
    """마지막 선정 단계 설명. 예: 'TR%평균(14) 10% 이상 선정', 'ATR%(14) 상위 20종목 선정'"""
    s = p["selection"]
    parts = []
    if s.get("min_metric") is not None:
        parts.append(f"{s['min_metric']:g}% 이상")
    if s.get("top_n"):
        parts.append(f"상위 {s['top_n']}종목")
    return f"{metric_label(p)} {' 중 '.join(parts) or '전체'} 선정"


def select_candidates(ind_prev_day: pd.DataFrame, p: dict) -> pd.DataFrame:
    """전일 지표(ind_prev_day: 전일 하루치 행)로 오늘 매매 후보 선정."""
    s = p["selection"]
    d = ind_prev_day[universe_mask(ind_prev_day, p)]
    if s.get("min_metric") is not None:
        d = d[d[s["metric"]] >= s["min_metric"]]
    d = d.sort_values(s["metric"], ascending=False)
    return d.head(s["top_n"]) if s.get("top_n") else d


# ----------------------------------------------------------------------------- 분봉 → N분봉

def to_nmin_bars(minute: pd.DataFrame, n: int) -> pd.DataFrame:
    """1분봉(한 종목, 여러 날 가능) → n분봉. 정규장(09:00~15:20)만 사용.

    반환 컬럼: 일자, bar(봉 시작 분), done_min(봉 완성 시각, 분), 시가, 고가, 저가, 종가, 거래량
    거래가 없어 1분봉이 없는 구간은 봉이 생기지 않는다.
    """
    if len(minute) == 0:
        return pd.DataFrame(columns=["일자", "bar", "done_min", "시가", "고가", "저가", "종가", "거래량"])
    t = minute["시간"].str.slice(0, 2).astype(int) * 60 + minute["시간"].str.slice(3, 5).astype(int)
    m = minute.assign(_min=t)
    m = m[(m["_min"] >= OPEN_MIN) & (m["_min"] < REGULAR_END_MIN)]
    m = m.assign(bar=OPEN_MIN + (m["_min"] - OPEN_MIN) // n * n).sort_values(["일자", "_min"])
    b = m.groupby(["일자", "bar"], sort=True).agg(
        시가=("시가", "first"), 고가=("고가", "max"), 저가=("저가", "min"),
        종가=("종가", "last"), 거래량=("거래량", "sum")).reset_index()
    b["done_min"] = np.minimum(b["bar"] + n, REGULAR_END_MIN)
    return b


def atr_series(bars: pd.DataFrame, period: int) -> np.ndarray:
    """ATR = 최근 period개 봉 TR의 단순이동평균 (연속된 봉 기준, 날짜 경계도 그대로 이어서 계산).
    TR = max(고가, 직전 봉 종가) - min(저가, 직전 봉 종가)"""
    h, l, c = bars["고가"].to_numpy(float), bars["저가"].to_numpy(float), bars["종가"].to_numpy(float)
    pc = np.r_[c[0], c[:-1]]
    tr = np.maximum(h, pc) - np.minimum(l, pc)
    return pd.Series(tr).rolling(period, min_periods=period).mean().to_numpy()


# ----------------------------------------------------------------------------- 2) 박스권

@dataclass
class Box:
    is_box: bool
    resistance: float
    support: float
    width_pct: float
    touches: int


def find_box(lookback: pd.DataFrame, p: dict) -> Box:
    """직전 N일 n분봉으로 박스권 판단. 저항선 = 최고가, 지지선 = 최저가."""
    b = p["box"]
    if len(lookback) == 0:
        return Box(False, np.nan, np.nan, np.nan, 0)
    highs = lookback["고가"].to_numpy(float)
    res, sup = highs.max(), lookback["저가"].min()
    width = (res - sup) / sup * 100
    near = np.flatnonzero(highs >= res * (1 - b["touch_tolerance_pct"] / 100))
    touches, last = 0, -10**9
    for i in near:  # 연속된 봉은 한 번의 터치로 본다
        if i - last >= b["touch_gap_bars"]:
            touches += 1
        last = i
    ok = width <= b["max_width_pct"] and touches >= b["min_touches"]
    return Box(bool(ok), float(res), float(sup), float(width), touches)


# ----------------------------------------------------------------------------- 3)~5) 하루 시뮬레이션

def _hhmm_to_min(s: str) -> int:
    h, m = s.split(":")
    return int(h) * 60 + int(m)


def simulate_day(code: str, lookback_bars: pd.DataFrame, today_bars: pd.DataFrame,
                 prev_close: float, day_close: float, box: Box, p: dict,
                 daily_atr: float = np.nan, detail: bool = False) -> dict | None:
    """한 종목 하루 매매. 매수가 없으면 None. daily_atr: 전일 기준 일봉 ATR (exit.atr_source='daily'일 때 사용)
    detail=True면 차트용 정보(_detail: 매수/매도 봉 위치, 봉별 트레일 선, 손절선)를 함께 반환."""
    e, x, c = p["entry"], p["exit"], p["cost"]
    if not box.is_box or len(today_bars) == 0:
        return None

    bars = pd.concat([lookback_bars, today_bars], ignore_index=True)
    if x.get("atr_source", "3min") == "daily":
        atr = np.full(len(today_bars), float(daily_atr))
    else:
        atr = atr_series(bars, x["atr_period"])[len(lookback_bars):]
    h_ = today_bars["고가"].to_numpy(float)
    cl = today_bars["종가"].to_numpy(float)
    done = today_bars["done_min"].to_numpy()
    start, end = _hhmm_to_min(e["start_time"]), _hhmm_to_min(e["end_time"])
    R = box.resistance

    # 매수: 직전 봉 종가 <= 저항선 < 이번 봉 종가 (첫 봉의 직전 = 전일 종가)
    entry_i = None
    for i in range(len(cl)):
        if not (start <= done[i] <= end):
            continue
        pc = prev_close if i == 0 else cl[i - 1]
        if pc <= R < cl[i] and (cl[i] / prev_close - 1) * 100 < e["max_change_pct"]:
            entry_i = i
            break
    if entry_i is None:
        return None

    slip = c["slippage_pct"] / 100
    entry_px = cl[entry_i]
    stop_px = entry_px * (1 - x["stop_loss_pct"] / 100)
    high = entry_px
    trail = np.full(len(cl), np.nan)
    exit_i, exit_px, reason = None, None, None
    for i in range(entry_i + 1, len(cl)):
        high = max(high, h_[i])
        if not np.isnan(atr[i]):
            trail[i] = high - x["trail_atr_mult"] * atr[i]
        if cl[i] <= stop_px:
            exit_i, exit_px, reason = i, cl[i], "손절"
            break
        if not np.isnan(atr[i]) and cl[i] <= high - x["trail_atr_mult"] * atr[i]:
            exit_i, exit_px, reason = i, cl[i], "트레일"
            break
    if exit_i is None:
        exit_px, reason = day_close, "장마감"

    buy = entry_px * (1 + slip) * (1 + c["commission_pct"] / 100)
    sell = exit_px * (1 - slip) * (1 - (c["commission_pct"] + c["tax_pct"]) / 100)

    def _t(m):  # 분 → "HH:MM"
        return f"{m // 60:02d}:{m % 60:02d}"

    out = {
        "종목코드": code,
        "매수시각": _t(int(done[entry_i])),
        "매수가": entry_px,
        "저항선": R,
        "박스폭%": round(box.width_pct, 2),
        "터치": box.touches,
        "ATR(매수시)": round(float(atr[entry_i]), 2) if not np.isnan(atr[entry_i]) else np.nan,
        "매도시각": _t(int(done[exit_i])) if exit_i is not None else "15:30",
        "매도가": exit_px,
        "매도사유": reason,
        "최고가": high,
        "보유봉수": (exit_i if exit_i is not None else len(cl)) - entry_i,
        "수익률%": (sell / buy - 1) * 100,
    }
    if detail:
        out["_detail"] = {"entry_i": entry_i, "exit_i": exit_i, "trail": trail, "stop_px": stop_px,
                          "support": box.support, "atr": atr, "mult": x["trail_atr_mult"]}
    return out
