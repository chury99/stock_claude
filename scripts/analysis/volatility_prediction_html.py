"""변동성 예측력 검증 → HTML 리포트 + 텔레그램 알림."""
from __future__ import annotations

from pathlib import Path

import pandas as pd

from html_report import Report, report_link
from telegram_bot import escape_html, link_html, send_message


def report(r: dict, p: dict, notify: bool = True) -> Path:
    s = p["selection"]
    n = r["n"]
    period = f"{r['period'][0]:%Y-%m-%d} ~ {r['period'][1]:%Y-%m-%d}"
    sp = r["spearman_tr"]
    dec = r["deciles"]
    top = r["top"]
    comp = r["compare"]
    best = comp["실제 상위10% 적중률%"].idxmax()
    ratio = dec["실제 평균%"].iloc[-1] / dec["실제 평균%"].iloc[0]

    rep = Report("종목 선정 기준 · 변동성 예측력 검증",
                 subtitle=f"{period} · {r['days']}거래일 · 하루 평균 {r['avg_univ']:.0f}종목")
    rep.cards({"순위상관 평균": f"{sp.mean():.2f}", "상관 양수인 날": f"{(sp > 0).mean() * 100:.0f}%",
               f"상위{n} 실제 TR%": f"{top['선정 종목 실제 평균%']:.1f}%",
               "전체 중앙값 TR%": f"{top['전체 중앙값%']:.1f}%",
               "10분위 ÷ 1분위": f"{ratio:.1f}배",
               "실제 상위10% 적중률": f"{top['실제 상위10% 적중률%']:.0f}%"})

    rep.notes([
        f"<b>대상</b>: 매일 선정 1단계(종목명 제외 → ATR 계산 가능 → 종가 {s['min_price']:,}원 이상 → "
        f"{s['value_period']}일 평균 거래대금 {s['min_avg_value'] / 100:,.0f}억 이상)를 통과한 종목 <b>전체</b> "
        f"(상위 {n}개로 자르지 않음)",
        "<b>예측</b>: 전일 장마감 기준 ATR%(14) = 14일 TR 평균 ÷ 전일 종가",
        "<b>실제</b>: 당일 TR% = (max(고가, 전일종가) − min(저가, 전일종가)) ÷ 전일종가, 갭 포함",
        "<b>순위상관</b>: 날마다 예측 순위와 실제 순위의 스피어만 상관 (1 = 완전 일치, 0 = 무관)",
    ], title="검증 방법")

    rep.bars({str(i + 1): v for i, v in enumerate(dec["실제 평균%"])},
             title="ATR% 10분위별 당일 실제 TR% (1 = ATR% 최하위, 10 = 최상위)",
             highlight=("10",), ref=(top["전체 평균%"], "전체 평균"))
    rep.table(dec, title="10분위 상세", digits=2)

    rep.table(pd.DataFrame([top]).T.rename(columns={0: "값"}),
              title=f"현재 기준으로 고른 상위 {n}종목 (매일 평균)")
    rep.notes([
        f"<b>실제 상위{n} 적중률</b>: 고른 {n}종목 중 그날 실제 TR% 상위 {n}위 안에 든 비율",
        "<b>실제 상위10% 적중률</b>: 고른 종목 중 그날 실제 TR% 상위 10% 안에 든 비율 (무작위로 고르면 10%)",
        "<b>실제로는 중앙값 아래</b>: 고른 종목 중 그날 오히려 변동성이 중간 이하였던 비율 (무작위면 50%)",
    ])

    rep.table(comp, title="다른 예측 지표와 비교", digits=2, highlight_rows=(comp.index[0],))
    rep.notes([
        "<b>TR% 평균(14)</b>: 날마다 TR을 그날 주가 대비 %로 바꾼 뒤 14일 평균. "
        "주가가 크게 오르내린 종목에서 원 단위 ATR이 부풀려지는 문제가 없음",
        "<b>ATR%(5)</b>: 최근 5일만 평균 / <b>전일 TR%</b>: 전일 하루 값",
        f"적중률 기준 가장 좋은 지표: <b>{best}</b>",
    ])
    rep.table(r["monthly"], title="월별 순위상관 (ATR%(14) vs 당일 TR%)", digits=3)

    path = rep.save("변동성예측력")
    if notify:
        text = (f"✅ 종목 선정 기준 변동성 예측력 검증 ({period})\n"
                f"대상 하루 평균 {r['avg_univ']:.0f}종목, 순위상관 {sp.mean():.2f} (양수인 날 {(sp > 0).mean():.0%})\n"
                f"상위{n} 실제 TR% {top['선정 종목 실제 평균%']:.1f}% vs 전체 중앙값 {top['전체 중앙값%']:.1f}%, "
                f"10분위÷1분위 {ratio:.1f}배\n"
                f"적중률 최고 지표: {best} ({comp.loc[best, '실제 상위10% 적중률%']:.0f}%, "
                f"현재 {comp.iloc[0]['실제 상위10% 적중률%']:.0f}%)")
        send_message(f"{escape_html(text)}\n\n📄 {link_html(report_link(path), path.name)}", html=True)
    return path
