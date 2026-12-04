"""장중 지지→저항(entry.intraday_flip) 추가 전후 비교 — 새 로직으로 나빠진 거래를 전후 차트로.

    python -m analysis.intraday_flip_compare            # 최근 3개월
    python -m analysis.intraday_flip_compare --n 4      # 유형별 예시 개수

나빠진 거래 유형
  매수 시점 바뀜 : 기존에도 같은 날 매수했지만 새 로직이 더 일찍(지지 구간 회복 때) 사서 수익률이 낮아짐
  새로 매수·손실 : 기존엔 매수가 없었는데 새 로직이 매수해서 손실
"""
from __future__ import annotations

import argparse
from html import escape

import pandas as pd

from analysis.box_method_compare import _trade_text
from backtest.box_breakout_bt import add_period_args, resolve_period, run
from backtest.trade_chart import day_chart, legend_html
from html_report import Report, report_link
from strategies import box_breakout as bb
from telegram_bot import escape_html, link_html, send_message

CASES = {"old": ("기존 (돌파만)", {"entry.intraday_flip": False}),
         "new": ("장중 지지→저항 추가", {"entry.intraday_flip": True})}


def compare(start: str, end: str) -> dict:
    tr = {}
    for k, (_, ov) in CASES.items():
        t, _, _ = run(start, end, ov, save=False, verbose=False)
        tr[k] = t.assign(key=t["일자"].astype(str) + "_" + t["종목코드"]).set_index("key")
    a, b = tr["old"], tr["new"]
    both = a.index.intersection(b.index)
    d = (b.loc[both, "수익률%"] - a.loc[both, "수익률%"])
    changed = d[b.loc[both, "매수시각"] != a.loc[both, "매수시각"]]
    new_only = b.loc[b.index.difference(a.index)]
    return {"old": a, "new": b, "changed": changed, "new_only": new_only,
            "old_only": a.index.difference(b.index)}


def _row(name, s: pd.Series) -> dict:
    return {"유형": name, "거래수": len(s), "합계%p": s.sum(), "평균%p": s.mean() if len(s) else float("nan")}


def report(c: dict, start: str, end: str, n: int = 4, notify: bool = True):
    a, b, ch, no = c["old"], c["new"], c["changed"], c["new_only"]
    period = f"{start[:4]}-{start[4:6]}-{start[6:]} ~ {end[:4]}-{end[4:6]}-{end[6:]}"
    worse, better = ch[ch < 0], ch[ch > 0]
    no_loss, no_win = no[no["수익률%"] <= 0]["수익률%"], no[no["수익률%"] > 0]["수익률%"]

    r = Report("장중 지지→저항 추가 전후 · 나빠진 매매", subtitle=f"{period} · 같은 종목·같은 날을 두 로직으로")
    r.cards({"기존 거래당%": round(a["수익률%"].mean(), 2), "새 로직 거래당%": round(b["수익률%"].mean(), 2),
             "매수 시점 바뀜": f"{len(ch):,}", "그중 나빠짐": f"{len(worse):,}",
             "새로 매수": f"{len(no):,}", "그중 손실": f"{len(no_loss):,}"},
            color_keys=("기존 거래당%", "새 로직 거래당%"))
    tbl = pd.DataFrame([
        _row("매수 시점 바뀜 · 나빠짐", worse), _row("매수 시점 바뀜 · 좋아짐", better),
        _row("새로 매수 · 손실", no_loss), _row("새로 매수 · 이익", no_win),
    ]).set_index("유형")
    r.table(tbl, title="바뀐 거래 (수익률 차이 = 새 로직 − 기존, 새로 매수는 그 거래 수익률)",
            color_cols=("합계%p", "평균%p"))
    r.notes([
        "<b>기존</b>: 3분봉 종가가 저항 구간 윗단을 돌파하면 매수",
        "<b>장중 지지→저항</b>: 당일 종가가 지지 구간 아랫단 밑으로 내려간 뒤 지지 구간 윗단을 종가로 다시 넘어도 매수",
        "종목당 하루 1회라 새 로직이 먼저 사면 그날 저항 돌파 매수는 없음",
        f"<b>합계</b>: 나빠진 쪽 {worse.sum() + no_loss.sum():+.1f}%p, 좋아진 쪽 {better.sum() + no_win.sum():+.1f}%p "
        f"(거래별 수익률 단순 합)",
    ], title="보는 법")

    ex = [(k, "매수 시점 바뀜 · 나빠짐", ch[k]) for k in worse.sort_values().index[:n]]
    ex += [(k, "새로 매수 · 손실", no.loc[k, "수익률%"]) for k in no_loss.sort_values().index[:n]]
    p = {k: bb.load_params(ov) for k, (_, ov) in CASES.items()}
    r.h2(f"나빠진 매매 예시 ({len(ex)}건)")
    r.html('<div class="sub">3분봉. 위 = 기존 (변경 전), 아래 = 장중 지지→저항 추가 (변경 후). '
           '왼쪽 2일이 박스 판단 구간, 오른쪽 끝이 매매일. 시각은 봉 완성 시각</div>')
    for key, label, v in ex:
        day, code = key.split("_")
        row = b.loc[key]
        head = (f'<div style="display:flex;flex-wrap:wrap;gap:4px 14px;align-items:baseline;margin-bottom:6px">'
                f'<b style="font-size:15px">{escape(str(row["종목명"]))}</b>'
                f'<span class="sub" style="margin:0">{code} · {day[:4]}-{day[4:6]}-{day[6:]}</span>'
                f'<span class="ver" style="margin:0">{escape(label)}</span>'
                f'<b class="neg">{v:+.2f}%{"p" if "바뀜" in label else ""}</b></div>')
        parts = [head]
        for k, (name, _) in CASES.items():
            cd = day_chart(code, day, p[k])
            text = _trade_text(cd["trade"] if cd else None, cd["box"] if cd else None)
            parts.append(f'<div style="margin:10px 0 2px"><b>{name}</b> · {text}</div>')
            if cd:
                parts.append(cd["svg"])
        parts.append(legend_html(p["new"]))
        r.html(f'<div class="panel" style="margin-bottom:14px">{"".join(parts)}</div>')

    lst = pd.DataFrame({
        "일자": [k.split("_")[0] for k in worse.index], "종목명": b.loc[worse.index, "종목명"].values,
        "기존 매수": a.loc[worse.index, "매수시각"].values, "기존%": a.loc[worse.index, "수익률%"].values,
        "새 매수": b.loc[worse.index, "매수시각"].values, "새%": b.loc[worse.index, "수익률%"].values,
        "차이%p": worse.values}).sort_values("차이%p")
    r.table(lst, title=f"매수 시점 바뀜 · 나빠짐 전체 ({len(lst)}건)", index=False,
            color_cols=("기존%", "새%", "차이%p"), scroll=True, collapsed="펼쳐 보기")
    nl = no.loc[no_loss.index, ["일자", "종목명", "매수시각", "매수가", "저항선", "매도시각", "매도사유", "수익률%"]]
    r.table(nl.sort_values("수익률%"), title=f"새로 매수 · 손실 전체 ({len(nl)}건)", index=False,
            color_cols=("수익률%",), scroll=True, collapsed="펼쳐 보기")

    path = r.save("장중지지저항나빠진매매")
    if notify:
        text = (f"✅ 장중 지지→저항 추가 전후 · 나빠진 매매 ({period})\n"
                f"거래당 기존 {a['수익률%'].mean():+.2f}% → 새 로직 {b['수익률%'].mean():+.2f}%\n"
                f"매수 시점 바뀜 {len(ch)}건 중 나빠짐 {len(worse)}건 (합계 {worse.sum():+.1f}%p), "
                f"좋아짐 {len(better)}건 ({better.sum():+.1f}%p)\n"
                f"새로 매수 {len(no)}건 중 손실 {len(no_loss)}건 (합계 {no_loss.sum():+.1f}%), "
                f"이익 {len(no_win)}건 ({no_win.sum():+.1f}%)")
        send_message(f"{escape_html(text)}\n\n📄 {link_html(report_link(path), path.name)}", html=True)
    return path


def main() -> None:
    ap = argparse.ArgumentParser()
    add_period_args(ap)
    ap.add_argument("--n", type=int, default=4)
    ap.add_argument("--no-report", action="store_true")
    a = ap.parse_args()
    start, end = resolve_period(a)
    c = compare(start, end)
    ch, no = c["changed"], c["new_only"]
    print(f"기존 {len(c['old'])}, 새 {len(c['new'])}, 매수 시점 바뀜 {len(ch)} (나빠짐 {(ch < 0).sum()}, "
          f"합계 {ch[ch < 0].sum():+.1f} / 좋아짐 {(ch > 0).sum()}, 합계 {ch[ch > 0].sum():+.1f}), "
          f"새로 매수 {len(no)} (손실 {(no['수익률%'] <= 0).sum()}, 합계 {no['수익률%'].sum():+.1f}), "
          f"기존만 {len(c['old_only'])}")
    if not a.no_report:
        print("리포트:", report(c, start, end, a.n))


if __name__ == "__main__":
    main()
