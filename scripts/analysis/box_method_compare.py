"""박스권 찾는 방식 비교 (기존 최고가·최저가 vs 피벗 구간) — 같은 종목·같은 날을 두 방식 차트로 나란히.

    python -m analysis.box_method_compare            # 최근 3개월
    python -m analysis.box_method_compare --no-report

예시 고르는 법
  둘 다 매수   : 같은 종목·날 두 방식 모두 매수. 저항선 차이가 큰 것 2개
  피벗만 매수  : 기존은 박스 아님(대부분 폭 초과) → 피벗은 매수. 이익 1 · 손실 1
  기존만 매수  : 기존은 매수 → 피벗은 박스 아님 또는 다른 저항선이라 매수 안 함. 2개
"""
from __future__ import annotations

import argparse
from html import escape

import pandas as pd

from backtest.box_breakout_bt import add_period_args, resolve_period, run
from backtest.trade_chart import day_chart, legend_html
from html_report import Report, report_link
from strategies import box_breakout as bb
from telegram_bot import escape_html, link_html, send_message

METHODS = {"range": "기존 (최고가·최저가)", "pivot": "피벗 구간"}


def compare(start: str, end: str) -> dict:
    tr = {}
    for m in METHODS:
        t, _, _ = run(start, end, {"box.method": m}, save=False, verbose=False)
        tr[m] = t.assign(key=t["일자"].astype(str) + "_" + t["종목코드"])
    a, b = tr["range"].set_index("key"), tr["pivot"].set_index("key")
    both = a.index.intersection(b.index)
    return {"range": a, "pivot": b, "both": both,
            "range_only": a.index.difference(b.index), "pivot_only": b.index.difference(a.index)}


def pick(c: dict) -> list[tuple[str, str]]:
    a, b = c["range"], c["pivot"]
    out = []
    if len(c["both"]):
        diff = ((b.loc[c["both"], "저항선"] - a.loc[c["both"], "저항선"]).abs() / a.loc[c["both"], "저항선"])
        out += [(k, "둘 다 매수 · 저항선 다름") for k in diff.sort_values(ascending=False).index[:2]]
    po = b.loc[c["pivot_only"]]
    if len(po):
        out.append((po["수익률%"].idxmax(), "피벗만 매수 · 이익"))
        out.append((po["수익률%"].idxmin(), "피벗만 매수 · 손실"))
    ro = a.loc[c["range_only"]]
    if len(ro):
        mid = (ro["수익률%"] - ro["수익률%"].median()).abs().sort_values().index
        out += [(k, "기존만 매수") for k in mid[:2]]
    return out


def _trade_text(t: dict | None, box) -> str:
    if box is None:
        return "데이터 없음"
    bx = (f"저항 {box.resistance:,.0f}"
          + (f" (구간 {box.res_lo:,.0f}~{box.resistance:,.0f})" if box.res_lo == box.res_lo else "")
          + f" · 지지 {box.support:,.0f} · 폭 {box.width_pct:.1f}% · 터치 {box.touches}")
    if not box.is_box:
        return f'{bx} → <b>박스 아님 ({escape(box.reason)})</b>'
    if t is None:
        return f"{bx} → 박스지만 당일 돌파 없음"
    cls = "pos" if t["수익률%"] > 0 else "neg"
    return (f'{bx} → 매수 {t["매수시각"]} {t["매수가"]:,.0f} → 매도 {t["매도시각"]} {t["매도가"]:,.0f} '
            f'({escape(t["매도사유"])}) <b class="{cls}">{t["수익률%"]:+.2f}%</b>')


def report(c: dict, start: str, end: str, notify: bool = True):
    a, b = c["range"], c["pivot"]
    period = f"{start[:4]}-{start[4:6]}-{start[6:]} ~ {end[:4]}-{end[4:6]}-{end[6:]}"
    r = Report("박스권 찾는 방식 비교 · 매매 예시", subtitle=f"{period} · 같은 종목·같은 날을 두 방식으로")
    r.cards({"기존 매수": f"{len(a):,}", "피벗 매수": f"{len(b):,}", "둘 다 매수": f"{len(c['both']):,}",
             "피벗만 매수": f"{len(c['pivot_only']):,}", "기존만 매수": f"{len(c['range_only']):,}"})
    grp = pd.DataFrame({
        "거래수": [len(c["both"]), len(c["pivot_only"]), len(c["range_only"])],
        "기존 거래당%": [a.loc[c["both"], "수익률%"].mean(), float("nan"), a.loc[c["range_only"], "수익률%"].mean()],
        "피벗 거래당%": [b.loc[c["both"], "수익률%"].mean(), b.loc[c["pivot_only"], "수익률%"].mean(), float("nan")],
        "피벗 승률%": [(b.loc[c["both"], "수익률%"] > 0).mean() * 100,
                    (b.loc[c["pivot_only"], "수익률%"] > 0).mean() * 100, float("nan")],
    }, index=["둘 다 매수", "피벗만 매수", "기존만 매수"])
    r.table(grp, title="겹침별 성과", color_cols=("기존 거래당%", "피벗 거래당%"))
    r.notes([
        "<b>기존</b>: 직전 2일 3분봉 최고가 = 저항선, 최저가 = 지지선. 최고가 ±1% 안 고가 2회 이상 + 폭 10% 이하",
        "<b>피벗</b>: 좌우 3봉보다 높은 고점·낮은 저점(●)을 1×ATR 안에서 묶어 구간(띠)으로. 터치 2회 이상, "
        "이후 종가로 안 깨진 구간 중 현재가 바로 위 저항·바로 아래 지지. 매수 기준 = 저항 구간 윗단",
        "기존은 2일 전체 범위를 보니 큰 추세가 있으면 폭 초과로 탈락하고, 피벗은 최근 횡보 구간만 잡아 박스가 훨씬 많음",
    ], title="두 방식")
    p = {m: bb.load_params({"box.method": m}) for m in METHODS}
    examples = pick(c)
    r.h2(f"매매 예시 ({len(examples)}건)")
    r.html('<div class="sub">3분봉. 위 = 기존 방식, 아래 = 피벗 방식. 왼쪽 2일이 박스 판단 구간, 오른쪽 끝이 매매일</div>')
    for key, label in examples:
        day, code = key.split("_")
        row = (b if key in b.index else a).loc[key]
        head = (f'<div style="display:flex;flex-wrap:wrap;gap:4px 14px;align-items:baseline;margin-bottom:6px">'
                f'<b style="font-size:15px">{escape(str(row["종목명"]))}</b>'
                f'<span class="sub" style="margin:0">{code} · {day[:4]}-{day[4:6]}-{day[6:]}</span>'
                f'<span class="ver" style="margin:0">{escape(label)}</span></div>')
        parts = [head]
        for m, name in METHODS.items():
            ch = day_chart(code, day, p[m])
            text = _trade_text(ch["trade"] if ch else None, ch["box"] if ch else None)
            parts.append(f'<div style="margin:10px 0 2px"><b>{name}</b> · {text}</div>')
            if ch:
                parts.append(ch["svg"])
        parts.append(legend_html(p["pivot"]))
        r.html(f'<div class="panel" style="margin-bottom:14px">{"".join(parts)}</div>')
    path = r.save("박스권방식예시비교")
    if notify:
        text = (f"✅ 박스권 찾는 방식 비교 · 매매 예시 ({period})\n"
                f"기존 매수 {len(a):,}건, 피벗 매수 {len(b):,}건, 겹침 {len(c['both']):,}건\n"
                f"피벗만 {len(c['pivot_only']):,}건 거래당 {b.loc[c['pivot_only'], '수익률%'].mean():+.2f}%, "
                f"기존만 {len(c['range_only']):,}건 거래당 {a.loc[c['range_only'], '수익률%'].mean():+.2f}%")
        send_message(f"{escape_html(text)}\n\n📄 {link_html(report_link(path), path.name)}", html=True)
    return path


def main() -> None:
    ap = argparse.ArgumentParser()
    add_period_args(ap)
    ap.add_argument("--no-report", action="store_true")
    a = ap.parse_args()
    start, end = resolve_period(a)
    c = compare(start, end)
    print(f"기존 {len(c['range'])}, 피벗 {len(c['pivot'])}, 둘 다 {len(c['both'])}, "
          f"피벗만 {len(c['pivot_only'])}, 기존만 {len(c['range_only'])}")
    for k, lab in pick(c):
        print(" ", lab, k)
    if not a.no_report:
        print("리포트:", report(c, start, end))


if __name__ == "__main__":
    main()
