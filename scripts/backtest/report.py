"""백테스트 결과 통계."""
from __future__ import annotations

import numpy as np
import pandas as pd


def trade_stats(t: pd.DataFrame) -> dict:
    if len(t) == 0:
        return {"거래수": 0}
    r = t["수익률%"]
    win, loss = r[r > 0], r[r <= 0]
    return {
        "거래수": len(t),
        "승률%": len(win) / len(t) * 100,
        "평균수익률%": r.mean(),
        "중앙값%": r.median(),
        "평균이익%": win.mean() if len(win) else 0.0,
        "평균손실%": loss.mean() if len(loss) else 0.0,
        "손익비": (win.mean() / -loss.mean()) if len(win) and len(loss) and loss.mean() < 0 else np.nan,
        "Profit Factor": (win.sum() / -loss.sum()) if len(loss) and loss.sum() < 0 else np.nan,
        "평균보유봉수": t["보유봉수"].mean(),
    }


def portfolio(daily: pd.DataFrame) -> dict:
    """daily: 일자, 포트수익률 (그날 자금 전체 대비 수익률, 소수)."""
    if len(daily) == 0:
        return {}
    r = daily["포트수익률"].to_numpy()
    eq = np.cumprod(1 + r)
    peak = np.maximum.accumulate(eq)
    dd = eq / peak - 1
    years = (daily["일자"].iloc[-1] - daily["일자"].iloc[0]).days / 365.25
    return {
        "누적수익률%": (eq[-1] - 1) * 100,
        "연환산(CAGR)%": (eq[-1] ** (1 / years) - 1) * 100 if years > 0 and eq[-1] > 0 else np.nan,
        "MDD%": dd.min() * 100,
        "샤프(연)": r.mean() / r.std() * np.sqrt(250) if r.std() > 0 else np.nan,
        "거래일수": len(r),
        "매매발생일%": (r != 0).mean() * 100,
    }


def fmt(d: dict) -> str:
    out = []
    for k, v in d.items():
        if isinstance(v, (float, np.floating)):
            out.append(f"  {k:<14} {v:>10.2f}")
        else:
            out.append(f"  {k:<14} {v!s:>10}")
    return "\n".join(out)


def summarize(trades: pd.DataFrame, daily: pd.DataFrame, top_n: int) -> str:
    lines = ["[거래 통계]", fmt(trade_stats(trades))]
    lines += ["", f"[포트폴리오] 자금을 {top_n}칸으로 나눠 종목당 1칸씩 매수한다고 가정 (복리)",
              fmt(portfolio(daily))]

    lines += ["", "[매도사유별]"]
    if len(trades):
        g = trades.groupby("매도사유")["수익률%"].agg(["count", "mean"]).rename(
            columns={"count": "거래수", "mean": "평균%"})
        g["비중%"] = g["거래수"] / len(trades) * 100
        lines.append(g.round(2).to_string())

    lines += ["", "[연도별]"]
    if len(daily):
        dy = daily.assign(연도=daily["일자"].dt.year)
        ty = trades.assign(연도=pd.to_datetime(trades["일자"]).dt.year) if len(trades) else trades
        rows = []
        for y, g in dy.groupby("연도"):
            tt = ty[ty["연도"] == y] if len(trades) else ty
            rows.append({"연도": y, "수익률%": (np.prod(1 + g["포트수익률"]) - 1) * 100,
                         "MDD%": portfolio(g)["MDD%"], "거래수": len(tt),
                         "승률%": (tt["수익률%"] > 0).mean() * 100 if len(tt) else np.nan,
                         "평균%": tt["수익률%"].mean() if len(tt) else np.nan})
        lines.append(pd.DataFrame(rows).set_index("연도").round(2).to_string())

    lines += ["", "[단계별 통과]"]
    if len(daily):
        lines.append(f"  일평균 후보 {daily['후보'].mean():.1f}종목 → 박스권 {daily['박스'].mean():.1f}종목"
                     f" → 매수 {daily['매수'].mean():.2f}종목")
    return "\n".join(lines)
