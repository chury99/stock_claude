"""박스권 돌파 백테스트 결과 → HTML 리포트 + 텔레그램 알림."""
from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

from backtest.report import portfolio, trade_stats
from strategies import box_breakout as bb
from html import escape

from backtest.trade_chart import legend_html, pick_examples, trade_svg
from html_report import REPORT_VERSION, Report
from html_report import report_link
from telegram_bot import escape_html, link_html, send_message


def box_rule(p: dict) -> str:
    b, e = p["box"], p["entry"]
    head = f"<b>박스권</b>: 직전 {b['lookback_days']}거래일 {e['bar_minutes']}분봉. "
    if b.get("method") == "pivot":
        return (head + f"피벗(좌우 {b['pivot_bars']}봉보다 높은 고점·낮은 저점)을 {b['zone_atr_mult']:g}×ATR 안에서 "
                f"묶어 구간으로 만들고, 터치 {b['min_touches']}회 이상·이후 종가로 깨지지 않은 구간 중 "
                f"현재가 바로 위 저항 구간·바로 아래 지지 구간 선택. 폭(저항 윗단÷지지 아랫단) "
                f"{b.get('min_width_pct', 0):g}~{b['max_width_pct']:g}%. "
                f"매수 기준선 = 저항 구간 윗단"
                + (". 현재가가 지지 구간 아래로 이탈해 있으면 그 지지 구간도 저항 후보(지지→저항)"
                   if b.get("flip_support") else ""))
    return (head + f"저항선 = 최고가, 폭 {b['max_width_pct']}% 이하, "
            f"저항선 ±{b['touch_tolerance_pct']}% 터치 {b['min_touches']}회 이상")


def strategy_rules(p: dict) -> list[str]:
    s, b, e, x, c = p["selection"], p["box"], p["entry"], p["exit"], p["cost"]
    atr = (f"3분봉 ATR({x['atr_period']})" if x.get("atr_source", "3min") == "3min"
           else f"일봉 ATR({s['atr_period']}, 전일 기준)")
    return [
        f"<b>종목 선정</b>: 전일까지 일봉 기준 ETF·ETN·스팩 등 종목명 제외 → 지표 계산 가능 → "
        f"종가 {s['min_price']:,}원 이상 → {s['value_period']}일 평균 거래대금 {s['min_avg_value'] / 100:,.0f}억 이상 → "
        f"{bb.pick_label(p)}",
        box_rule(p),
        f"<b>매수</b>: {e['bar_minutes']}분봉 완성 시 종가가 저항선 돌파 → 그 종가로 매수 "
        f"({e['start_time']}~{e['end_time']}, 종목당 하루 1회, 전일 대비 +{e['max_change_pct']:g}% 이상이면 제외)"
        + (". 장중 지지→저항: 당일 지지 구간 아래로 종가 마감한 뒤 지지 구간 윗단을 종가로 다시 넘어도 매수"
           if e.get("intraday_flip") else ""),
        f"<b>매도</b>: 매수 후 최고가 − {x['trail_atr_mult']:g}×{atr} 이하로 종가 마감 시 트레일 매도 / "
        f"매수가 −{x['stop_loss_pct']:g}% 이하 손절 / 그 외 15:30 종가 청산 (오버나잇 없음)",
        f"<b>비용</b>: 수수료 {c['commission_pct']}%×2, 거래세 {c['tax_pct']}%, 슬리피지 {c['slippage_pct']}%. "
        f"포트폴리오는 자금을 {p['portfolio']['slots']}칸으로 나눠 매수 1건당 1칸 사용(복리) 가정",
    ]


def _yearly(trades: pd.DataFrame, daily: pd.DataFrame) -> pd.DataFrame:
    dy = daily.assign(연도=daily["일자"].dt.year)
    ty = trades.assign(연도=pd.to_datetime(trades["일자"]).dt.year) if len(trades) else None
    rows = []
    for y, g in dy.groupby("연도"):
        tt = ty[ty["연도"] == y] if ty is not None else pd.DataFrame(columns=["수익률%"])
        rows.append({"연도": y, "수익률%": (np.prod(1 + g["포트수익률"]) - 1) * 100,
                     "MDD%": portfolio(g)["MDD%"], "거래수": len(tt),
                     "승률%": (tt["수익률%"] > 0).mean() * 100 if len(tt) else np.nan,
                     "거래당 평균%": tt["수익률%"].mean() if len(tt) else np.nan})
    return pd.DataFrame(rows).set_index("연도")


def summary_lines(v) -> str:
    """텔레그램 요약 3줄. v: 거래수, 거래일수, 승률%, 평균수익률%, 평균이익%, 평균손실%, 누적수익률%, MDD% 를 가진 dict/Series"""
    def g(k):
        x = v.get(k, np.nan)
        return 0.0 if x is None or (isinstance(x, float) and np.isnan(x)) else x
    n, days = int(g("거래수")), int(g("거래일수"))
    return (f"총거래 {n:,}건, 일평균 {n / days if days else 0:.2f}건, 승률 {g('승률%'):.1f}%\n"
            f"거래당 {g('평균수익률%'):+.2f}%, 수익 {g('평균이익%'):+.2f}%, 손실 {g('평균손실%'):+.2f}%\n"
            f"누적 {g('누적수익률%'):+.2f}%, MDD {g('MDD%'):.2f}%")


def _notify(text: str, path: Path) -> None:
    """텔레그램: 요약 + 리포트 링크(파일 이름으로 표시). 파일 첨부는 하지 않는다."""
    send_message(f"{escape_html(text)}\n\n📄 {link_html(report_link(path), path.name)}", html=True)


# ----------------------------------------------------------------------------- 단일 백테스트

def backtest_report(trades: pd.DataFrame, daily: pd.DataFrame, p: dict, overrides: dict | None,
                    notify: bool = True) -> Path:
    period = f"{daily['일자'].min():%Y-%m-%d} ~ {daily['일자'].max():%Y-%m-%d}"
    ts, pf = trade_stats(trades), portfolio(daily)
    r = Report("박스권 돌파 전략 백테스트", subtitle=f"{period} · {len(daily):,}거래일"
               + (f" · 변경: {overrides}" if overrides else ""))
    r.cards({"누적 수익률%": pf["누적수익률%"], "연환산%": pf["연환산(CAGR)%"], "MDD%": pf["MDD%"],
             "샤프": pf["샤프(연)"], "거래 수": ts["거래수"], "승률%": ts.get("승률%", np.nan),
             "거래당 평균%": ts.get("평균수익률%", np.nan), "Profit Factor": ts.get("Profit Factor", np.nan),
             "일평균 대상 종목": f"{daily['후보'].mean():.1f}"},
            color_keys=("누적 수익률%", "연환산%", "거래당 평균%"))
    r.notes(strategy_rules(p), title="전략 규칙")
    r.equity({"포트폴리오": daily}, title="누적 수익률")
    daily_counts(r, daily, trades, p)
    r.table(_yearly(trades, daily), title="연도별", color_cols=("수익률%", "거래당 평균%"))
    if len(trades):
        g = trades.groupby("매도사유")["수익률%"].agg(["count", "mean"]).rename(
            columns={"count": "거래수", "mean": "평균%"})
        g["비중%"] = g["거래수"] / len(trades) * 100
        r.table(g, title="매도 사유별", color_cols=("평균%",))
        if "저항종류" in trades and trades["저항종류"].nunique() > 1:
            k = trades.groupby("저항종류")["수익률%"].agg(
                거래수="count", 평균="mean", 승률=lambda x: (x > 0).mean() * 100).rename(
                columns={"평균": "거래당%", "승률": "승률%"})
            k["비중%"] = k["거래수"] / len(trades) * 100
            r.table(k, title="저항 종류별 (피벗 고점 / 이탈한 지지 구간)", color_cols=("거래당%",))
        r.table(pd.DataFrame([ts]).T.rename(columns={0: "값"}), title="거래 통계")
        cols = ["일자", "종목명", "매수시각", "매수가", "저항선", *(["저항종류"] if "저항종류" in trades else []), "매도시각", "매도가", "매도사유", "보유봉수", "수익률%"]
        r.table(trades[cols].iloc[::-1], title=f"거래 내역 ({len(trades):,}건, 최근순)", index=False,
                color_cols=("수익률%",), scroll=True, collapsed="펼쳐 보기")
    if len(trades):
        trade_examples(r, trades, p)
    st = daily[["후보", "박스", "매수"]].mean()
    r.notes([f"일평균 후보 {st['후보']:.1f}종목 → 박스권 통과 {st['박스']:.1f}종목 → 매수 {st['매수']:.2f}종목"],
            title="단계별 통과")
    path = r.save()
    if notify:
        _notify(f"✅ 박스권 돌파 백테스트 완료 ({period})\n{summary_lines({**ts, **pf})}", path)
    return path


def max_holding(trades: pd.DataFrame) -> pd.Series:
    """일별 최대 동시 보유 종목 수. 매수시각~매도시각 동안 보유, 같은 시각이면 매도를 먼저 처리."""
    out = {}
    for day, g in trades.groupby("일자"):
        ev = sorted([(t, 1) for t in g["매수시각"]] + [(t, -1) for t in g["매도시각"]], key=lambda e: (e[0], e[1]))
        cur = peak = 0
        for _, x in ev:
            cur += x
            peak = max(peak, cur)
        out[pd.Timestamp(str(day))] = peak
    return pd.Series(out, dtype=int)


def daily_counts(r: Report, daily: pd.DataFrame, trades: pd.DataFrame, p: dict) -> None:
    """일별 대상 종목 수 (선정 → 박스권 → 매수) + 최대 동시 보유."""
    d = daily.sort_values("일자").copy()
    d["보유"] = d["일자"].map(max_holding(trades) if len(trades) else {}).fillna(0).astype(int)
    slots = p["portfolio"]["slots"]
    st = d[["후보", "박스", "매수"]]
    r.bars({f"{x:%m/%d}": v for x, v in zip(d["일자"], d["후보"])}, unit="",
           title=f"일별 대상 종목 수 (평균 {st['후보'].mean():.1f} · 최소 {st['후보'].min()} · 최대 {st['후보'].max()})",
           ref=(st["후보"].mean(), "평균"))
    r.bars({f"{x:%m/%d}": v for x, v in zip(d["일자"], d["매수"])}, unit="",
           title=f"일별 매매 종목 수 (평균 {st['매수'].mean():.2f} · 최소 {st['매수'].min()} · 최대 {st['매수'].max()} · "
                 f"매매 없는 날 {(st['매수'] == 0).sum()}일)",
           ref=(st["매수"].mean(), "평균"))
    h = d["보유"]
    r.bars({f"{x:%m/%d}": v for x, v in zip(d["일자"], h)}, unit="",
           title=f"일별 최대 동시 보유 종목 수 (평균 {h.mean():.2f} · 최대 {h.max()} · "
                 f"슬롯 {slots}개 초과한 날 {(h > slots).sum()}일)",
           highlight=tuple(f"{x:%m/%d}" for x, v in zip(d["일자"], h) if v > slots),
           ref=(slots, f"슬롯 {slots}"))
    t = pd.DataFrame({"일자": d["일자"].dt.strftime("%Y-%m-%d"), "대상 종목": d["후보"],
                      "박스권": d["박스"], "매수": d["매수"], "최대 동시 보유": h,
                      "당일 수익률%": d["포트수익률"] * 100})
    r.table(t.iloc[::-1], title="일별 종목 수 상세 (최근순)", index=False, color_cols=("당일 수익률%",),
            scroll=True, collapsed="펼쳐 보기")


def trade_examples(r: Report, trades: pd.DataFrame, p: dict) -> None:
    """거래 예시 차트 섹션: 큰 이익·큰 손실·매도사유별 대표 거래."""
    ex = pick_examples(trades)
    r.h2(f"거래 예시 ({len(ex)}건)")
    r.html('<div class="sub">3분봉. 왼쪽은 박스권을 판단한 직전 거래일, 오른쪽 끝이 매매일. '
           '음영은 박스 구간, 막대는 거래량</div>')
    for _, t in ex.iterrows():
        svg = trade_svg(t, p)
        if svg is None:
            continue
        ret = t["수익률%"]
        cls = "pos" if ret > 0 else "neg"
        head = (f'<div style="display:flex;flex-wrap:wrap;gap:4px 14px;align-items:baseline;margin-bottom:6px">'
                f'<b style="font-size:15px">{escape(str(t["종목명"]))}</b>'
                f'<span class="sub" style="margin:0">{t["종목코드"]} · {str(t["일자"])[:4]}-{str(t["일자"])[4:6]}-'
                f'{str(t["일자"])[6:]}</span>'
                f'<span class="ver" style="margin:0">{escape(t["예시"])}</span>'
                f'<span>매수 {t["매수시각"]} {t["매수가"]:,.0f} → 매도 {t["매도시각"]} {t["매도가"]:,.0f} '
                f'({escape(t["매도사유"])})</span>'
                f'<b class="{cls}">{ret:+.2f}%</b></div>')
        r.html(f'<div class="panel" style="margin-bottom:12px">{head}{svg}{legend_html(p)}</div>')


# ----------------------------------------------------------------------------- 파라미터 비교

def sweep_report(table: pd.DataFrame, curves: dict[str, pd.DataFrame], p_base: dict, title: str,
                 notes: list[str] | None = None, notify: bool = True) -> Path:
    """table: 조합별 지표 (index=조합 이름), curves: {조합: daily}"""
    any_daily = next(iter(curves.values()))
    period = f"{any_daily['일자'].min():%Y-%m-%d} ~ {any_daily['일자'].max():%Y-%m-%d}"
    best = table["누적수익률%"].idxmax()
    r = Report(f"박스권 돌파 · {title}", subtitle=f"{period} · {len(table)}개 조합 비교")
    r.cards({"최고 조합": best, "최고 누적%": table.loc[best, "누적수익률%"],
             "그 조합 거래당%": table.loc[best, "평균수익률%"], "그 조합 MDD%": table.loc[best, "MDD%"]},
            color_keys=("최고 누적%", "그 조합 거래당%"))
    if notes:
        r.notes(notes, title="요약")
    r.equity(curves, title="조합별 누적 수익률")
    r.table(table, title="조합별 지표", color_cols=("평균수익률%", "누적수익률%", "연환산(CAGR)%"),
            highlight_rows=(best,))
    r.notes(strategy_rules(p_base), title="공통 전략 규칙 (조합별로 바뀐 값 제외)")
    path = r.save(title)
    if notify:
        blocks = [f"▶ {k}\n{summary_lines(v)}" for k, v in table.iterrows()]
        _notify(f"✅ 박스권 돌파 {title} 완료 ({period})\n\n" + "\n\n".join(blocks), path)
    return path
