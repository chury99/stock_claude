"""HTML 리포트 생성 (외부 라이브러리 없이 파일 하나로 완결, 차트는 인라인 SVG).

    from html_report import Report
    r = Report("박스권 돌파 백테스트", subtitle="2020-02 ~ 2026-12")
    r.cards({"누적수익률": "-21.1%", ...})
    r.equity({"2×ATR": daily_df}, title="누적 수익률")
    r.table(df, title="연도별")
    path = r.save()            # YYYYMMDD_HHMM_저항돌파_v5.html (secrets.json paths.report_dir)
    path = r.save("트레일폭비교")  # YYYYMMDD_HHMM_저항돌파_v3_트레일폭비교.html (버전업 없는 리포트)

"""
from __future__ import annotations

import datetime as dt
import html
from pathlib import Path

import numpy as np
import pandas as pd

from settings import secret_path

# 리포트 양식 버전. 리포트 구성(섹션·차트)을 바꾸면 올리고 아래 이력에 한 줄 추가.
#   v1 (2026-12-04): 거래 예시 차트(3분봉 캔들, 저항선·지지선·매수·매도·트레일·손절선) 추가
#   v2 (2026-12-04): 트레일 선(고가−2ATR)을 매수~매도 전 구간에 표시하고 값·ATR 표기, 파일명에서 '백테스트' 제거
#   v3 (2026-12-04): 종목 선정을 TR%평균(14) ≥ 10% (개수 제한 없음)로 변경, 일별 대상·매매 종목 수 그래프, 파일명 yyyymmdd_hhmm_저항돌파_v3[_내용]
#   v4 (2026-12-04): 박스권을 피벗 기반 지지·저항 구간으로 판단, 차트에 구간 띠·피벗 표시
#   v5 (2026-12-04): 지지 이탈 시 지지 구간을 저항으로 보고 매수(지지→저항), 저항 종류별 성과 표, 박스 폭 최소 4%
REPORT_VERSION = "v5"
REPORT_PREFIX = "저항돌파"

PALETTE = ["#2563eb", "#dc2626", "#16a34a", "#d97706", "#7c3aed", "#0891b2", "#db2777", "#65a30d", "#475569",
           "#ea580c"]

CSS = """
:root{--bg:#f7f7f5;--panel:#fff;--text:#1f2328;--muted:#6b7280;--line:#e5e7eb;--grid:#eef0f2;
--pos:#c62828;--neg:#1565c0;--accent:#2563eb;--chip:#f1f5f9}
@media (prefers-color-scheme:dark){:root{--bg:#111315;--panel:#1a1d21;--text:#e6e8eb;--muted:#9aa3ad;
--line:#2c3137;--grid:#23272c;--pos:#ef5350;--neg:#64b5f6;--accent:#60a5fa;--chip:#23272c}}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--text);
font:14px/1.55 -apple-system,BlinkMacSystemFont,"Apple SD Gothic Neo","Malgun Gothic",sans-serif}
main{max-width:1100px;margin:0 auto;padding:28px 16px 60px}
h1{font-size:24px;margin:0 0 4px}
.sub{color:var(--muted);margin-bottom:22px}
h2{font-size:17px;margin:34px 0 10px}
.panel{background:var(--panel);border:1px solid var(--line);border-radius:10px;padding:16px;overflow-x:auto}
.cards{display:grid;grid-template-columns:repeat(auto-fill,minmax(150px,1fr));gap:10px}
.card{background:var(--panel);border:1px solid var(--line);border-radius:10px;padding:12px 14px}
.card .k{color:var(--muted);font-size:12px}
.card .v{font-size:22px;font-weight:650;font-variant-numeric:tabular-nums}
table{border-collapse:collapse;width:100%;font-variant-numeric:tabular-nums;font-size:13px}
th,td{padding:6px 10px;border-bottom:1px solid var(--line);text-align:right;white-space:nowrap}
th{color:var(--muted);font-weight:600;background:var(--panel);position:sticky;top:0}
td:first-child,th:first-child{text-align:left}
tr.hl td{background:var(--chip);font-weight:600}
.pos{color:var(--pos)}.neg{color:var(--neg)}
.note{background:var(--panel);border-left:3px solid var(--accent);padding:12px 16px;border-radius:6px}
.note li{margin:3px 0}
.legend{display:flex;flex-wrap:wrap;gap:6px 16px;margin-top:8px;font-size:12px;color:var(--muted)}
.legend i{display:inline-block;width:14px;height:3px;border-radius:2px;margin-right:6px;vertical-align:middle}
svg text{fill:var(--muted);font-size:17px}
details summary{cursor:pointer;color:var(--muted)}
.scroll{max-height:520px;overflow:auto}
code{background:var(--chip);padding:1px 5px;border-radius:4px}
.ver{display:inline-block;font-size:12px;font-weight:600;color:var(--accent);border:1px solid var(--accent);
border-radius:999px;padding:1px 8px;margin-left:8px;vertical-align:middle}
"""


def _esc(x) -> str:
    return html.escape(str(x))


def _num(v, digits=2, signed=False) -> str:
    if v is None or (isinstance(v, float) and np.isnan(v)):
        return "-"
    if isinstance(v, (int, np.integer)):
        return f"{v:,}"
    if isinstance(v, (float, np.floating)):
        return f"{v:+,.{digits}f}" if signed else f"{v:,.{digits}f}"
    return _esc(v)


def _cls(v) -> str:
    if isinstance(v, (int, float, np.integer, np.floating)) and not (isinstance(v, float) and np.isnan(v)):
        return "pos" if v > 0 else "neg" if v < 0 else ""
    return ""


class Report:
    def __init__(self, title: str, subtitle: str = ""):
        self.title, self.subtitle = title, subtitle
        self.parts: list[str] = []

    # ------------------------------------------------------------------ 구성 요소
    def h2(self, text: str):
        self.parts.append(f"<h2>{_esc(text)}</h2>")

    def html(self, raw: str):
        self.parts.append(raw)

    def notes(self, items: list[str], title: str | None = None):
        """요점 목록. 항목에는 <b>, <code> 정도의 HTML 사용 가능."""
        if title:
            self.h2(title)
        self.parts.append('<div class="note"><ul>' + "".join(f"<li>{i}</li>" for i in items) + "</ul></div>")

    def cards(self, items: dict, title: str | None = None, color_keys: tuple = ()):
        if title:
            self.h2(title)
        out = []
        for k, v in items.items():
            cls = _cls(v) if k in color_keys else ""
            val = v if isinstance(v, str) else _num(v)
            out.append(f'<div class="card"><div class="k">{_esc(k)}</div><div class="v {cls}">{val}</div></div>')
        self.parts.append('<div class="cards">' + "".join(out) + "</div>")

    def table(self, df: pd.DataFrame, title: str | None = None, color_cols: tuple = (), digits: int = 2,
              highlight_rows: tuple = (), index: bool = True, scroll: bool = False, collapsed: str | None = None):
        if title:
            self.h2(title)
        d = df.rename_axis(df.index.name or "").reset_index() if index else df
        head = "".join(f"<th>{_esc(c)}</th>" for c in d.columns)
        rows = []
        for i, r in enumerate(d.itertuples(index=False)):
            tds = []
            for c, v in zip(d.columns, r):
                cls = _cls(v) if c in color_cols else ""
                tds.append(f'<td class="{cls}">{_num(v, digits)}</td>')
            hl = ' class="hl"' if (df.index[i] if index else i) in highlight_rows else ""
            rows.append(f"<tr{hl}>" + "".join(tds) + "</tr>")
        t = f"<table><thead><tr>{head}</tr></thead><tbody>{''.join(rows)}</tbody></table>"
        body = f'<div class="panel{" scroll" if scroll else ""}">{t}</div>'
        if collapsed:
            body = f"<details><summary>{_esc(collapsed)}</summary>{body}</details>"
        self.parts.append(body)

    def equity(self, curves: dict[str, pd.DataFrame], title: str | None = None, height: int = 320):
        """누적 수익률(%) 선 그래프. curves: {이름: DataFrame(일자, 포트수익률)}"""
        if title:
            self.h2(title)
        series = {}
        for name, d in curves.items():
            d = d.sort_values("일자")
            series[name] = (pd.to_datetime(d["일자"]).to_numpy(),
                            (np.cumprod(1 + d["포트수익률"].to_numpy()) - 1) * 100)
        if not series:
            return
        W, H, L, R, T, B = 1000, height, 70, 16, 14, 34
        t0 = min(s[0][0] for s in series.values()).astype("datetime64[D]").astype(int)
        t1 = max(s[0][-1] for s in series.values()).astype("datetime64[D]").astype(int)
        ymin = min(0.0, min(s[1].min() for s in series.values()))
        ymax = max(0.0, max(s[1].max() for s in series.values()))
        pad = (ymax - ymin) * 0.06 or 1
        ymin, ymax = ymin - pad, ymax + pad

        def X(t):
            return L + (t - t0) / max(t1 - t0, 1) * (W - L - R)

        def Y(v):
            return T + (ymax - v) / (ymax - ymin) * (H - T - B)

        g = []
        step = _nice_step((ymax - ymin) / 5)
        v = np.ceil(ymin / step) * step
        while v <= ymax:
            g.append(f'<line x1="{L}" x2="{W - R}" y1="{Y(v):.1f}" y2="{Y(v):.1f}" stroke="var(--grid)"/>'
                     f'<text x="{L - 6}" y="{Y(v) + 4:.1f}" text-anchor="end">{v:g}%</text>')
            v += step
        g.append(f'<line x1="{L}" x2="{W - R}" y1="{Y(0):.1f}" y2="{Y(0):.1f}" stroke="var(--muted)" '
                 f'stroke-dasharray="3 3"/>')
        y0 = pd.Timestamp(t0, unit="D").year
        y1 = pd.Timestamp(t1, unit="D").year
        for y in range(y0 + 1, y1 + 1):
            t = np.datetime64(f"{y}-01-01").astype("datetime64[D]").astype(int)
            g.append(f'<line x1="{X(t):.1f}" x2="{X(t):.1f}" y1="{T}" y2="{H - B}" stroke="var(--grid)"/>'
                     f'<text x="{X(t):.1f}" y="{H - 10}" text-anchor="middle">{y}</text>')
        lines, legend = [], []
        for i, (name, (ts, ys)) in enumerate(series.items()):
            col = PALETTE[i % len(PALETTE)]
            tt = ts.astype("datetime64[D]").astype(int)
            idx = np.unique(np.linspace(0, len(tt) - 1, min(len(tt), 900)).astype(int))
            pts = " ".join(f"{X(tt[j]):.1f},{Y(ys[j]):.1f}" for j in idx)
            lines.append(f'<polyline fill="none" stroke="{col}" stroke-width="1.6" points="{pts}">'
                         f'<title>{_esc(name)}: {ys[-1]:+.1f}%</title></polyline>')
            legend.append(f'<span><i style="background:{col}"></i>{_esc(name)} ({ys[-1]:+.1f}%)</span>')
        svg = (f'<svg viewBox="0 0 {W} {H}" width="100%" role="img" aria-label="누적 수익률">'
               + "".join(g) + "".join(lines) + "</svg>")
        self.parts.append(f'<div class="panel">{svg}<div class="legend">{"".join(legend)}</div></div>')

    def bars(self, values: dict[str, float], title: str | None = None, unit: str = "%",
             highlight: tuple = (), ref: tuple[float, str] | None = None, height: int = 300):
        """세로 막대그래프. values: {라벨: 값}, highlight: 강조할 라벨, ref: (값, 이름) 기준 점선"""
        if title:
            self.h2(title)
        labels, vals = list(values), np.array(list(values.values()), float)
        W, H, L, R, T, B = 1000, height, 60, 16, 26, 40
        vmax = max(vals.max(), ref[0] if ref else 0) * 1.12 or 1
        step = _nice_step(vmax / 5)
        n = len(vals)
        bw = (W - L - R) / n
        show_vals = n <= 20                        # 막대가 많으면 값 글자는 생략 (마우스를 올리면 표시)
        every = max(1, int(np.ceil(n / 15)))       # x축 라벨은 최대 15개 정도만

        def Y(v):
            return T + (vmax - v) / vmax * (H - T - B)

        g = []
        v = 0.0
        while v <= vmax:
            g.append(f'<line x1="{L}" x2="{W - R}" y1="{Y(v):.1f}" y2="{Y(v):.1f}" stroke="var(--grid)"/>'
                     f'<text x="{L - 6}" y="{Y(v) + 5:.1f}" text-anchor="end">{v:g}{unit}</text>')
            v += step
        for i, (lab, val) in enumerate(zip(labels, vals)):
            x = L + i * bw + bw * 0.15
            col = "var(--pos)" if lab in highlight else "var(--accent)"
            g.append(f'<rect x="{x:.1f}" y="{Y(val):.1f}" width="{bw * 0.7:.1f}" height="{Y(0) - Y(val):.1f}" '
                     f'fill="{col}" rx="3"><title>{_esc(lab)}: {val:.2f}{unit}</title></rect>')
            if show_vals:
                g.append(f'<text x="{x + bw * 0.35:.1f}" y="{Y(val) - 6:.1f}" text-anchor="middle" '
                         f'style="fill:var(--text)">{val:.1f}</text>')
            if i % every == 0 or i == n - 1 and (n - 1) % every >= every / 2:
                g.append(f'<text x="{x + bw * 0.35:.1f}" y="{H - 14}" text-anchor="middle">{_esc(lab)}</text>')
        if ref:
            g.append(f'<line x1="{L}" x2="{W - R}" y1="{Y(ref[0]):.1f}" y2="{Y(ref[0]):.1f}" stroke="var(--muted)" '
                     f'stroke-dasharray="5 4"/><text x="{W - R}" y="{Y(ref[0]) - 6:.1f}" text-anchor="end">'
                     f'{_esc(ref[1])} {ref[0]:.1f}{unit}</text>')
        self.parts.append(f'<div class="panel"><svg viewBox="0 0 {W} {H}" width="100%" role="img">'
                          + "".join(g) + "</svg></div>")

    # ------------------------------------------------------------------ 저장
    def render(self) -> str:
        now = dt.datetime.now().strftime("%Y-%m-%d %H:%M")
        return (f'<!DOCTYPE html><html lang="ko"><head><meta charset="utf-8">'
                f'<meta name="viewport" content="width=device-width,initial-scale=1">'
                f"<title>{_esc(self.title)}</title><style>{CSS}</style></head><body><main>"
                f"<h1>{_esc(self.title)}<span class=\"ver\">리포트 {REPORT_VERSION}</span></h1>"
                f"<div class=\"sub\">{_esc(self.subtitle)} · 생성 {now}</div>"
                + "".join(self.parts) + "</main></body></html>")

    def save(self, content: str | None = None, folder: Path | None = None) -> Path:
        """report_dir/YYYYMMDD_HHMM_저항돌파_<버전>[_<내용>].html 로 저장하고 경로 반환.

        content 없음 = 버전업과 함께 만드는 기본 리포트, content 있음 = 버전업 없이 만드는 리포트(비교·분석 등).
        """
        folder = folder or secret_path("report_dir")
        folder.mkdir(parents=True, exist_ok=True)
        name = f"{dt.datetime.now():%Y%m%d_%H%M}_{REPORT_PREFIX}_{REPORT_VERSION}"
        if content:
            name += "_" + content.replace(" ", "")
        path = folder / f"{name}.html"
        path.write_text(self.render(), encoding="utf-8")
        return path


def report_link(path: Path) -> str:
    """리포트 파일의 웹 주소 (secrets.json paths.report_url 기준)."""
    from urllib.parse import quote
    from settings import load_secrets
    base = load_secrets()["paths"]["report_url"].rstrip("/")
    return quote(f"{base}/{path.name}", safe=":/")


def _nice_step(raw: float) -> float:
    if raw <= 0:
        return 1.0
    e = 10 ** np.floor(np.log10(raw))
    for m in (1, 2, 2.5, 5, 10):
        if raw <= m * e:
            return m * e
    return 10 * e
