"""Exportación offline de PDFs (con OCR) a Word (.docx) y Excel (.xlsx)."""

from __future__ import annotations

import os
import shutil
import tempfile
from pathlib import Path
from typing import Callable

import openpyxl
import pdfplumber
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter
from pdf2docx import Converter
from PySide6.QtCore import QThread, Signal

from ocr_engine import apply_ocr_to_existing_pdf
from pdf_ops import extract_pdf_text


def _temp_output_path(output_path: str) -> str:
    directory = os.path.dirname(output_path)
    base = os.path.basename(output_path)
    return os.path.join(directory, f".{base}.tmp{os.path.splitext(base)[1]}")


def _prepare_searchable_pdf_if_needed(
    pdf_path: str,
    tmp_dir: str,
    apply_ocr_if_needed: bool,
    on_progress: Callable[[str], None] | None = None,
) -> str:
    if not os.path.isfile(pdf_path):
        raise FileNotFoundError(f"No se encontró el archivo PDF: {pdf_path}")

    if not apply_ocr_if_needed:
        return pdf_path

    existing_text = extract_pdf_text(pdf_path).strip()
    if existing_text:
        return pdf_path

    if on_progress is not None:
        on_progress("Aplicando OCR offline antes de exportar...")

    work_pdf = os.path.join(tmp_dir, "ocr_source.pdf")
    shutil.copyfile(pdf_path, work_pdf)
    apply_ocr_to_existing_pdf(work_pdf)
    return work_pdf


def export_pdf_to_docx(
    pdf_path: str,
    output_docx_path: str,
    apply_ocr_if_needed: bool = True,
    on_progress: Callable[[str], None] | None = None,
) -> Path:
    """Convierte un PDF (aplicando OCR si no tiene texto) a un documento Word (.docx)."""
    dest_path = Path(output_docx_path)
    if dest_path.suffix.lower() != ".docx":
        dest_path = dest_path.with_suffix(".docx")
    dest_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_docx = _temp_output_path(str(dest_path))

    try:
        with tempfile.TemporaryDirectory(prefix="paperdock_docx_") as tmp_dir:
            source_pdf = _prepare_searchable_pdf_if_needed(
                pdf_path,
                tmp_dir,
                apply_ocr_if_needed=apply_ocr_if_needed,
                on_progress=on_progress,
            )
            if on_progress is not None:
                on_progress(f"Convirtiendo '{os.path.basename(pdf_path)}' a Word (.docx)...")

            converter = Converter(source_pdf)
            try:
                converter.convert(tmp_docx, start=0, end=None)
            finally:
                converter.close()

        os.replace(tmp_docx, dest_path)
        return dest_path
    except Exception:
        if os.path.exists(tmp_docx):
            try:
                os.remove(tmp_docx)
            except OSError:
                pass
        raise


def _clean_cell_value(cell: object) -> str:
    if cell is None:
        return ""
    return " ".join(str(cell).splitlines()).strip()


def _auto_fit_sheet_columns(ws) -> None:
    for col_cells in ws.columns:
        max_len = 0
        col_idx = col_cells[0].column
        for cell in col_cells:
            val = str(cell.value or "")
            if len(val) > max_len:
                max_len = len(val)
        ws.column_dimensions[get_column_letter(col_idx)].width = max(10, min(max_len + 3, 55))


def export_pdf_to_xlsx(
    pdf_path: str,
    output_xlsx_path: str,
    apply_ocr_if_needed: bool = True,
    on_progress: Callable[[str], None] | None = None,
) -> tuple[Path, int]:
    """Extrae tablas de un PDF (con OCR si es necesario) a un libro Excel (.xlsx)."""
    dest_path = Path(output_xlsx_path)
    if dest_path.suffix.lower() != ".xlsx":
        dest_path = dest_path.with_suffix(".xlsx")
    dest_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_xlsx = _temp_output_path(str(dest_path))

    header_font = Font(bold=True, color="0F172A")
    header_fill = PatternFill(start_color="E2E8F0", end_color="E2E8F0", fill_type="solid")

    try:
        with tempfile.TemporaryDirectory(prefix="paperdock_xlsx_") as tmp_dir:
            source_pdf = _prepare_searchable_pdf_if_needed(
                pdf_path,
                tmp_dir,
                apply_ocr_if_needed=apply_ocr_if_needed,
                on_progress=on_progress,
            )
            if on_progress is not None:
                on_progress(f"Extrayendo tablas de '{os.path.basename(pdf_path)}' a Excel (.xlsx)...")

            pages_tables: list[tuple[int, list[list[list[str]]]]] = []
            pages_text_lines: list[tuple[int, list[str]]] = []

            with pdfplumber.open(source_pdf) as pdf:
                for page_num, page in enumerate(pdf.pages, start=1):
                    tables = page.extract_tables() or []
                    cleaned_tables: list[list[list[str]]] = []
                    for tbl in tables:
                        rows = [[_clean_cell_value(c) for c in row] for row in tbl if any(_clean_cell_value(c) for c in row)]
                        if rows:
                            cleaned_tables.append(rows)
                    pages_tables.append((page_num, cleaned_tables))

                    text = page.extract_text() or ""
                    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
                    pages_text_lines.append((page_num, lines))

                total_tables = sum(len(tbls) for _, tbls in pages_tables)
                if total_tables == 0:
                    fallback_tables: list[tuple[int, list[list[list[str]]]]] = []
                    for page_num, page in enumerate(pdf.pages, start=1):
                        tables = (
                            page.extract_tables(
                                table_settings={
                                    "vertical_strategy": "text",
                                    "horizontal_strategy": "text",
                                }
                            )
                            or []
                        )
                        cleaned_tables = []
                        for tbl in tables:
                            rows = [
                                [_clean_cell_value(c) for c in row]
                                for row in tbl
                                if any(_clean_cell_value(c) for c in row)
                            ]
                            if rows:
                                cleaned_tables.append(rows)
                        fallback_tables.append((page_num, cleaned_tables))
                    if sum(len(tbls) for _, tbls in fallback_tables) > 0:
                        pages_tables = fallback_tables
                        total_tables = sum(len(tbls) for _, tbls in pages_tables)

            wb = openpyxl.Workbook()
            default_ws = wb.active
            created_sheets = 0

            if total_tables > 0:
                for page_num, tables in pages_tables:
                    if not tables:
                        continue
                    ws = default_ws if created_sheets == 0 else wb.create_sheet()
                    ws.title = f"Página {page_num}"[:31]
                    created_sheets += 1

                    row_cursor = 1
                    for tbl_idx, table_rows in enumerate(tables, start=1):
                        if len(tables) > 1:
                            label_cell = ws.cell(row=row_cursor, column=1, value=f"Tabla {tbl_idx}")
                            label_cell.font = header_font
                            row_cursor += 1

                        for r_offset, row_vals in enumerate(table_rows):
                            for c_idx, val in enumerate(row_vals, start=1):
                                cell = ws.cell(row=row_cursor, column=c_idx, value=val)
                                if r_offset == 0:
                                    cell.font = header_font
                                    cell.fill = header_fill
                            row_cursor += 1
                        row_cursor += 1

                    _auto_fit_sheet_columns(ws)
            else:
                ws = default_ws
                ws.title = "Contenido OCR"
                created_sheets = 1
                ws.cell(row=1, column=1, value="Página").font = header_font
                ws.cell(row=1, column=2, value="Texto extraído").font = header_font
                ws.cell(row=1, column=1).fill = header_fill
                ws.cell(row=1, column=2).fill = header_fill
                row_cursor = 2
                for page_num, lines in pages_text_lines:
                    for line in lines:
                        ws.cell(row=row_cursor, column=1, value=page_num)
                        ws.cell(row=row_cursor, column=2, value=line)
                        row_cursor += 1
                _auto_fit_sheet_columns(ws)

            wb.save(tmp_xlsx)

        os.replace(tmp_xlsx, dest_path)
        return dest_path, total_tables
    except Exception:
        if os.path.exists(tmp_xlsx):
            try:
                os.remove(tmp_xlsx)
            except OSError:
                pass
        raise


class OfficeExportWorker(QThread):
    """QThread para exportar PDFs a Word (.docx) o Excel (.xlsx) sin bloquear la UI."""

    progress_updated = Signal(str)
    export_finished = Signal(str, str, int)  # (formato, ruta_salida, tablas_detectadas)
    error_occurred = Signal(str)

    def __init__(
        self,
        pdf_path: str,
        output_path: str,
        export_format: str,
        apply_ocr_if_needed: bool = True,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self._pdf_path = pdf_path
        self._output_path = output_path
        self._export_format = export_format.strip().lower()
        self._apply_ocr = apply_ocr_if_needed

    def run(self) -> None:
        try:
            if self._export_format == "docx":
                out = export_pdf_to_docx(
                    self._pdf_path,
                    self._output_path,
                    apply_ocr_if_needed=self._apply_ocr,
                    on_progress=self.progress_updated.emit,
                )
                self.export_finished.emit("docx", str(out), 0)
            elif self._export_format == "xlsx":
                out, table_count = export_pdf_to_xlsx(
                    self._pdf_path,
                    self._output_path,
                    apply_ocr_if_needed=self._apply_ocr,
                    on_progress=self.progress_updated.emit,
                )
                self.export_finished.emit("xlsx", str(out), table_count)
            else:
                raise ValueError(f"Formato no soportado: {self._export_format}")
        except Exception as exc:
            self.error_occurred.emit(f"No se pudo exportar a {self._export_format.upper()}: {exc}")
