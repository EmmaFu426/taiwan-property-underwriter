"""Excel export (Taiwan version) of one analysis: inputs, results, cash flow, sensitivity and the
comparable sales used, so the numbers can go into the user's own model or memo."""
from __future__ import annotations

import io
from datetime import date

import pandas as pd
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

HEAD = Font(bold=True, color="FFFFFF")
HEAD_FILL = PatternFill("solid", fgColor="1F3864")
TITLE = Font(bold=True, size=14)
NTD = '"NT$"#,##0;("NT$"#,##0);"-"'
PCT = '0.00%'


def _sheet(wb, title, df: pd.DataFrame, formats: dict[str, str] | None = None, widths: int = 16):
    ws = wb.create_sheet(title)
    for j, c in enumerate(df.columns, 1):
        cell = ws.cell(1, j, str(c))
        cell.font, cell.fill = HEAD, HEAD_FILL
        ws.column_dimensions[get_column_letter(j)].width = max(widths, len(str(c)) + 2)
    for i, row in enumerate(df.itertuples(index=False), 2):
        for j, v in enumerate(row, 1):
            if isinstance(v, pd.Timestamp):
                v = v.date()
            cell = ws.cell(i, j, None if (isinstance(v, float) and pd.isna(v)) else v)
            fmt = (formats or {}).get(df.columns[j - 1])
            if fmt:
                cell.number_format = fmt
    ws.freeze_panes = "A2"
    return ws


def build(address: str, mode: str, profile: str, inputs: dict, results: dict,
          cash_flow: pd.DataFrame, sensitivity: pd.DataFrame, comps: pd.DataFrame,
          notes: list[str]) -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = "Summary"
    ws["A1"], ws["A1"].font = f"Underwriting — {address}", TITLE
    ws["A2"] = f"{mode} · {profile} · exported {date.today().isoformat()} · annual periods; income tax on rent not included"
    r = 4
    for block, items in (("Inputs", inputs), ("Results", results)):
        ws.cell(r, 1, block).font = Font(bold=True)
        r += 1
        for k, (v, fmt) in items.items():
            ws.cell(r, 1, k)
            c = ws.cell(r, 2, v)
            if fmt:
                c.number_format = fmt
            r += 1
        r += 1
    ws.column_dimensions["A"].width = 42
    ws.column_dimensions["B"].width = 22

    _sheet(wb, "Cash flow", cash_flow,
           {c: NTD for c in cash_flow.columns if c not in ("Year", "Vacancy", "年度", "空置率")} | {"Vacancy": PCT, "空置率": PCT})
    sens = sensitivity.reset_index().rename(columns={"index": "Price"})
    _sheet(wb, "Sensitivity", sens, {c: PCT for c in sens.columns[1:]})
    if comps is not None and not comps.empty:
        _sheet(wb, "Comparable sales", comps,
               {c: NTD for c in comps.columns if "NT$" in c or "元" in c})
    ws = wb.create_sheet("Sources & limits")
    for i, n in enumerate(notes, 1):
        ws.cell(i, 1, n).alignment = Alignment(wrap_text=True)
    ws.column_dimensions["A"].width = 120

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
