"""거래 예시 차트 (3분봉 캔들 SVG).

직전 N일(박스 판단 구간) + 매매일의 3분봉에 저항선, 지지선, 매수·매도 지점, 트레일 선, 손절선을 표시한다.
"""
from __future__ import annotations

import html

import numpy as np
import pandas as pd

from chart_cache import load_daily, load_minute
from strategies import box_breakout as bb

UP, DOWN = "#e53935", "#1e88e5"          # 상승 빨강 / 하락 파랑
RES, SUP, TRAIL, STOP = "#f59e0b", "#94a3b8", "#16a34a", "#a855f7"


def _replay(code: str, day: str, p: dict) -> dict | None:
    """종목·매매일 하나를 원본 데이터로 다시 시뮬레이션해서 차트에 필요한 정보를 얻는다 (매수 없으면 trade=None)."""
    lbd, n = p["box"]["lookback_days"], p["entry"]["bar_minutes"]
    daily = load_daily(pd.Timestamp(day) - pd.Timedelta(days=120), day, codes=code, auto_update=False)
    ind = bb.daily_indicators(daily, p)
    dates = ind["일자"].dt.strftime("%Y%m%d").tolist()
    if day not in dates:
        return None
    i = dates.index(day)
    prev, today = ind.iloc[i - 1], ind.iloc[i]
    lb_days = dates[i - lbd:i]
    lb = load_minute(lb_days[0], lb_days[-1], codes=code, auto_update=False)
    td = load_minute(day, codes=code, auto_update=False)
    lbb, tdb = bb.to_nmin_bars(lb, n), bb.to_nmin_bars(td, n)
    box = bb.find_box(lbb, p)
    t = bb.simulate_day(code, lbb, tdb, float(prev["종가"]), float(today["종가"]), box, p,
                        daily_atr=float(prev["atr"]), detail=True)
    if len(lbb) == 0:
        return None
    return {"lb": lbb, "td": tdb, "trade": t, "box": box}


def trade_svg(trade: pd.Series, p: dict) -> str | None:
    out = day_chart(trade["종목코드"], str(trade["일자"]), p)
    return out["svg"] if out and out["trade"] else None


def day_chart(code: str, day: str, p: dict) -> dict | None:
    """종목·매매일 차트. 박스(구간)와, 매수가 있으면 매수·매도·트레일·손절선까지 그림.
    반환 {svg, box, trade(없으면 None)}"""
    r = _replay(code, day, p)
    if r is None:
        return None
    svg = _draw(r["lb"], r["td"], r["trade"], r["box"])
    return {"svg": svg, "box": r["box"], "trade": r["trade"]}


def _draw(lb: pd.DataFrame, td: pd.DataFrame, t: dict | None, box) -> str:
    d = t["_detail"] if t else None
    bars = pd.concat([lb, td], ignore_index=True)
    nlb, N = len(lb), len(lb) + len(td)
    if d:
        ei = nlb + d["entry_i"]
        xi = nlb + d["exit_i"] if d["exit_i"] is not None else N - 1
        trail = np.r_[np.full(nlb, np.nan), d["trail"]]
    else:
        ei = xi = N
        trail = np.full(N, np.nan)

    W, H, L, R, T = 1000, 460, 12, 78, 30
    PH, VH, GAP = 330, 60, 14           # 가격 영역, 거래량 영역 높이
    pw = W - L - R
    tv = trail[ei + 1:xi + 1]
    tv = tv[~np.isnan(tv)]
    lo = min(bars["저가"].min(), d["stop_px"] if d else np.inf, tv.min() if len(tv) else np.inf)
    hi = max(bars["고가"].max(), box.resistance)
    pad = (hi - lo) * 0.05
    lo, hi = lo - pad, hi + pad
    vmax = bars["거래량"].max() or 1

    def X(k):
        return L + (k + 0.5) / N * pw

    def Y(v):
        return T + (hi - v) / (hi - lo) * PH

    def YV(v):
        return T + PH + GAP + VH - v / vmax * VH

    cw = max(pw / N * 0.7, 0.8)
    g = []
    # 가격 눈금
    step = _nice((hi - lo) / 5)
    v = np.ceil(lo / step) * step
    while v <= hi:
        g.append(f'<line x1="{L}" x2="{W - R}" y1="{Y(v):.1f}" y2="{Y(v):.1f}" stroke="var(--grid)"/>'
                 f'<text x="{W - R + 6}" y="{Y(v) + 5:.1f}">{v:,.0f}</text>')
        v += step
    # 박스 구간 음영 + 날짜 구분선
    g.append(f'<rect x="{L}" y="{Y(box.resistance):.1f}" width="{X(nlb - 1) + cw / 2 - L:.1f}" '
             f'height="{Y(box.support) - Y(box.resistance):.1f}" fill="{RES}" opacity="0.07"/>')
    days = bars["일자"].dt.strftime("%m/%d").to_numpy()
    for k in range(N):
        if k == 0 or days[k] != days[k - 1]:
            x0 = L + k / N * pw
            g.append(f'<line x1="{x0:.1f}" x2="{x0:.1f}" y1="{T - 4}" y2="{T + PH + GAP + VH}" stroke="var(--line)"/>'
                     f'<text x="{x0 + 4:.1f}" y="{T - 10}">{days[k]}{" (매매일)" if k == nlb else ""}</text>')
    # 캔들 + 거래량
    o, h, l, c, vol = (bars[k].to_numpy(float) for k in ["시가", "고가", "저가", "종가", "거래량"])
    for k in range(N):
        col = UP if c[k] >= o[k] else DOWN
        x = X(k)
        g.append(f'<line x1="{x:.1f}" x2="{x:.1f}" y1="{Y(h[k]):.1f}" y2="{Y(l[k]):.1f}" stroke="{col}"/>')
        y_top, y_bot = Y(max(o[k], c[k])), Y(min(o[k], c[k]))
        g.append(f'<rect x="{x - cw / 2:.1f}" y="{y_top:.1f}" width="{cw:.1f}" height="{max(y_bot - y_top, 0.8):.1f}" '
                 f'fill="{col}"/>')
        g.append(f'<rect x="{x - cw / 2:.1f}" y="{YV(vol[k]):.1f}" width="{cw:.1f}" '
                 f'height="{T + PH + GAP + VH - YV(vol[k]):.1f}" fill="{col}" opacity="0.45"/>')
    # 피벗 방식: 저항·지지 구간 띠와 구간을 만든 피벗 표시
    xe = X(nlb - 1) + cw / 2
    if not np.isnan(box.res_lo):
        g.append(f'<rect x="{L}" y="{Y(box.resistance):.1f}" width="{W - R - L}" '
                 f'height="{max(Y(box.res_lo) - Y(box.resistance), 1.5):.1f}" fill="{RES}" opacity="0.22"/>')
    if not np.isnan(box.sup_hi):
        g.append(f'<rect x="{L}" y="{Y(box.sup_hi):.1f}" width="{xe - L:.1f}" '
                 f'height="{max(Y(box.support) - Y(box.sup_hi), 1.5):.1f}" fill="{SUP}" opacity="0.30"/>')
    for k in box.res_pivots:   # 지지→저항이면 저점 피벗이므로 봉 아래에 표시
        cy = Y(l[k]) + 7 if box.flip else Y(h[k]) - 7
        g.append(f'<circle cx="{X(k):.1f}" cy="{cy:.1f}" r="3.5" fill="{RES}" stroke="var(--panel)"/>')
    for k in box.sup_pivots:
        g.append(f'<circle cx="{X(k):.1f}" cy="{Y(l[k]) + 7:.1f}" r="3.5" fill="{SUP}" stroke="var(--panel)"/>')
    # 저항선, 지지선
    g.append(f'<line x1="{L}" x2="{W - R}" y1="{Y(box.resistance):.1f}" y2="{Y(box.resistance):.1f}" '
             f'stroke="{RES}" stroke-width="1.6" stroke-dasharray="6 4"/>'
             f'<text x="{W - R + 6}" y="{Y(box.resistance) - 6:.1f}" style="fill:{RES}">'
             f'{"지지→저항" if box.flip else "저항"}</text>')
    g.append(f'<line x1="{L}" x2="{X(nlb - 1):.1f}" y1="{Y(box.support):.1f}" y2="{Y(box.support):.1f}" '
             f'stroke="{SUP}" stroke-width="1.2" stroke-dasharray="4 4"/>')
    if not d:
        return f'<svg viewBox="0 0 {W} {H}" width="100%" role="img" aria-label="거래 차트">' + "".join(g) + "</svg>"
    # 손절선, 트레일 선
    g.append(f'<line x1="{X(ei):.1f}" x2="{X(xi):.1f}" y1="{Y(d["stop_px"]):.1f}" y2="{Y(d["stop_px"]):.1f}" '
             f'stroke="{STOP}" stroke-width="1.4" stroke-dasharray="3 3"/>')
    # 트레일 선 = 매수 후 최고가 − mult×ATR. 매수 다음 봉부터 매도 봉까지 전부 그린다
    ks = [k for k in range(ei + 1, xi + 1) if not np.isnan(trail[k])]
    if ks:
        pts = " ".join(f"{X(k):.1f},{Y(trail[k]):.1f}" for k in ks)
        g.append(f'<polyline fill="none" stroke="{TRAIL}" stroke-width="2" points="{pts}"/>')
        k = ks[-1]
        atr_k = d["atr"][k - nlb]
        g.append(f'<text x="{X(k) + 8:.1f}" y="{Y(trail[k]) + 16:.1f}" style="fill:{TRAIL};font-weight:600">'
                 f'고가−{d["mult"]:g}ATR {trail[k]:,.0f} (ATR {atr_k:,.0f})</text>')
    # 매수/매도 표시
    by, sy = Y(t["매수가"]), Y(t["매도가"])
    g.append(f'<path d="M{X(ei):.1f},{by + 6:.1f} l-7,13 h14 z" fill="{UP}" stroke="var(--panel)"/>'
             f'<text x="{X(ei):.1f}" y="{by + 34:.1f}" text-anchor="middle" style="fill:var(--text);font-weight:600">'
             f'매수 {t["매수시각"]}</text>')
    g.append(f'<path d="M{X(xi):.1f},{sy - 6:.1f} l-7,-13 h14 z" fill="{DOWN}" stroke="var(--panel)"/>'
             f'<text x="{X(xi):.1f}" y="{sy - 26:.1f}" text-anchor="middle" style="fill:var(--text);font-weight:600">'
             f'매도 {t["매도시각"]}</text>')
    return (f'<svg viewBox="0 0 {W} {H}" width="100%" role="img" aria-label="거래 차트">' + "".join(g) + "</svg>")


def legend_html(p: dict | None = None) -> str:
    if p is not None and p["box"].get("method") == "pivot":
        box_items = [(RES, "저항 구간 (띠) · 매수 기준 = 윗단 점선 · ● 피벗 고점 (지지→저항이면 이탈한 지지 구간의 저점)"),
                     (SUP, "지지 구간 (띠) · ● 피벗 저점")]
    else:
        box_items = [(RES, "저항선 (직전 2일 최고가)"), (SUP, "지지선")]
    items = [*box_items, (TRAIL, "트레일 선 = 매수 후 고가 − 2×ATR(3분봉 14)"), (STOP, "손절선 (−3%)"),
             (UP, "▲ 매수"), (DOWN, "▼ 매도")]
    return '<div class="legend">' + "".join(
        f'<span><i style="background:{c}"></i>{html.escape(s)}</span>' for c, s in items) + "</div>"


def pick_examples(trades: pd.DataFrame, n_extreme: int = 2) -> pd.DataFrame:
    """예시 거래 선택: 수익 상위·하위 n개 + 매도사유별 중간값에 가까운 거래 1개씩."""
    if len(trades) == 0:
        return trades
    idx = list(trades.nlargest(n_extreme, "수익률%").index) + list(trades.nsmallest(n_extreme, "수익률%").index)
    labels = {i: "큰 이익" for i in idx[:n_extreme]} | {i: "큰 손실" for i in idx[n_extreme:]}
    for reason, g in trades.groupby("매도사유"):
        med = g["수익률%"].median()
        i = (g["수익률%"] - med).abs().sort_values().index
        i = next((k for k in i if k not in labels), None)
        if i is not None:
            labels[i] = f"{reason} 대표"
    if "저항종류" in trades:   # 지지→저항 거래가 있으면 이익·손실 1건씩 추가
        fl = trades[(trades["저항종류"] == "지지→저항") & ~trades.index.isin(list(labels))]
        if len(fl):
            labels[fl["수익률%"].idxmax()] = "지지→저항 이익"
            if len(fl) > 1:
                labels[fl["수익률%"].idxmin()] = "지지→저항 손실"
    ex = trades.loc[list(labels)].copy()
    ex["예시"] = [labels[i] for i in ex.index]
    return ex


def _nice(raw: float) -> float:
    if raw <= 0:
        return 1.0
    e = 10 ** np.floor(np.log10(raw))
    for m in (1, 2, 2.5, 5, 10):
        if raw <= m * e:
            return m * e
    return 10 * e
