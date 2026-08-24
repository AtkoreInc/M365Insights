"""One export implementation serves every report (ADR-0006).

All exports carry the same header block - report name, reporting period,
collection timestamp, generation timestamp - because an exported file will be
read outside the portal where no context is available.
"""
from __future__ import annotations

import csv
import io
from datetime import datetime, timezone
from typing import Any, Sequence

FORMATS = ("csv", "xlsx", "pdf")


def _header_block(payload: dict[str, Any]) -> list[tuple[str, str]]:
    definition = payload["definition"]
    freshness = payload.get("freshness")
    return [
        ("Report", definition.title),
        ("Reporting period", getattr(freshness, "reporting_period", None) or "n/a"),
        ("Data collected", getattr(freshness, "collected_utc", None) or "never"),
        ("Generated", datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")),
    ]


def _rows(payload: dict[str, Any]) -> tuple[Sequence, list[dict]]:
    return payload["definition"].columns, payload.get("rows", [])


def to_csv(payload: dict[str, Any]) -> bytes:
    columns, rows = _rows(payload)
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\n")
    for label, value in _header_block(payload):
        writer.writerow([label, value])
    writer.writerow([])
    writer.writerow([c.label for c in columns])
    for row in rows:
        writer.writerow([row.get(c.key, "") for c in columns])
    return buf.getvalue().encode("utf-8-sig")


def to_xlsx(payload: dict[str, Any]) -> bytes:
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    columns, rows = _rows(payload)
    wb = Workbook()
    ws = wb.active
    ws.title = "Report"

    bold = Font(bold=True)
    for idx, (label, value) in enumerate(_header_block(payload), start=1):
        ws.cell(row=idx, column=1, value=label).font = bold
        ws.cell(row=idx, column=2, value=value)

    header_row = len(_header_block(payload)) + 2
    fill = PatternFill("solid", fgColor="1F3864")
    for col_idx, column in enumerate(columns, start=1):
        cell = ws.cell(row=header_row, column=col_idx, value=column.label)
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = fill
        cell.alignment = Alignment(horizontal="center")

    for r_idx, row in enumerate(rows, start=header_row + 1):
        for c_idx, column in enumerate(columns, start=1):
            value = row.get(column.key)
            cell = ws.cell(row=r_idx, column=c_idx, value=value)
            if column.kind == "percent":
                cell.number_format = "0.0%"
            elif column.kind == "number":
                cell.number_format = "#,##0"

    for c_idx, column in enumerate(columns, start=1):
        width = max(len(column.label) + 4,
                    *(len(str(r.get(column.key, ""))) + 4 for r in rows[:200])) \
            if rows else len(column.label) + 4
        ws.column_dimensions[get_column_letter(c_idx)].width = min(48, width)

    ws.freeze_panes = ws.cell(row=header_row + 1, column=1)

    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def to_pdf(payload: dict[str, Any]) -> bytes:
    """Server-side render. Client-side generation cannot run unattended for
    scheduled distribution (ADR-0006)."""
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import landscape, letter
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.lib.units import inch
    from reportlab.platypus import (Paragraph, SimpleDocTemplate, Spacer, Table,
                                    TableStyle)

    columns, rows = _rows(payload)
    styles = getSampleStyleSheet()
    out = io.BytesIO()
    doc = SimpleDocTemplate(
        out, pagesize=landscape(letter),
        leftMargin=0.5 * inch, rightMargin=0.5 * inch,
        topMargin=0.5 * inch, bottomMargin=0.5 * inch,
        title=payload["definition"].title,
    )

    story = [Paragraph(payload["definition"].title, styles["Title"])]
    for label, value in _header_block(payload):
        story.append(Paragraph(f"<b>{label}:</b> {value}", styles["Normal"]))
    story.append(Spacer(1, 12))

    kpis = payload.get("kpis") or []
    if kpis:
        kpi_data = [[k["label"] for k in kpis], [str(k["value"]) for k in kpis]]
        kpi_table = Table(kpi_data)
        kpi_table.setStyle(TableStyle([
            ("FONTNAME", (0, 0), (-1, 0), "Helvetica"),
            ("FONTNAME", (0, 1), (-1, 1), "Helvetica-Bold"),
            ("FONTSIZE", (0, 1), (-1, 1), 16),
            ("TEXTCOLOR", (0, 0), (-1, 0), colors.grey),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 8),
        ]))
        story.extend([kpi_table, Spacer(1, 16)])

    if rows:
        data = [[c.label for c in columns]]
        for row in rows[:500]:
            data.append([str(row.get(c.key, "")) for c in columns])
        table = Table(data, repeatRows=1)
        table.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1F3864")),
            ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
            ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
            ("FONTSIZE", (0, 0), (-1, -1), 8),
            ("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#BFBFBF")),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1),
             [colors.white, colors.HexColor("#F2F2F2")]),
        ]))
        story.append(table)

    def _footer(canvas, document):
        canvas.saveState()
        canvas.setFont("Helvetica", 7)
        canvas.setFillColor(colors.grey)
        canvas.drawString(0.5 * inch, 0.3 * inch, payload["definition"].title)
        canvas.drawRightString(
            document.pagesize[0] - 0.5 * inch, 0.3 * inch, f"Page {document.page}"
        )
        canvas.restoreState()

    doc.build(story, onFirstPage=_footer, onLaterPages=_footer)
    return out.getvalue()


def export(payload: dict[str, Any], fmt: str) -> tuple[bytes, str, str]:
    """Returns (content, filename, mimetype)."""
    if fmt not in FORMATS:
        raise ValueError(f"Unsupported export format: {fmt}")
    definition = payload["definition"]
    period = getattr(payload.get("freshness"), "reporting_period", None) or "latest"
    stem = f"{definition.module}_{definition.key}_{period}"
    if fmt == "csv":
        return to_csv(payload), f"{stem}.csv", "text/csv"
    if fmt == "xlsx":
        return (to_xlsx(payload), f"{stem}.xlsx",
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    return to_pdf(payload), f"{stem}.pdf", "application/pdf"
