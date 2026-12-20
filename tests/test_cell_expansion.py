"""Regressões sintéticas para expansão em células, bordas preenchidas/compostas e quebra sem espaços."""
import os
import sys
import tempfile
import tkinter as tk
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import pymupdf

import editor_pdf
import pdf_core as core


def _draw_cell_borders(page, kind, x0=50.0, y0=120.0, x1=450.0, y1=160.0):
    """Desenha bordas de célula usando diferentes representações vetoriais de PDF."""
    if kind == "closed_rect":
        page.draw_rect((x0, y0, x1, y1), color=(0, 0, 0), width=0.8)
    elif kind == "stroked_segments":
        page.draw_line((x0, y0), (x1, y0), color=(0, 0, 0), width=1.0)
        page.draw_line((x0, y1), (x1, y1), color=(0, 0, 0), width=1.0)
        page.draw_line((x0, y0), (x0, y1), color=(0, 0, 0), width=1.0)
        page.draw_line((x1, y0), (x1, y1), color=(0, 0, 0), width=1.0)
    elif kind == "thin_filled_strips":
        # Faixas finas preenchidas sem stroke, incluindo fundo claro e borda inferior compartilhada.
        page.draw_rect((x0 + 0.5, y0 + 0.5, x1 - 0.5, y1 - 0.5), color=None, fill=(0.95, 0.95, 0.95))
        t = 0.4
        mid = (x0 + x1) / 2
        # Topo
        page.draw_rect((x0, y0, x1, y0 + t), color=None, fill=(0, 0, 0))
        # Laterais com junções
        page.draw_rect((x0 - t, y0, x0, y0 + 2.0), color=None, fill=(0, 0, 0))
        page.draw_rect((x0 - t, y0 + 2.0, x0, y1), color=None, fill=(0, 0, 0))
        page.draw_rect((x1, y0, x1 + t, y0 + 2.0), color=None, fill=(0, 0, 0))
        page.draw_rect((x1, y0 + 2.0, x1 + t, y1), color=None, fill=(0, 0, 0))
        # Base compartilhada em 3 segmentos + divisória das células abaixo
        page.draw_rect((x0, y1, mid, y1 + t), color=None, fill=(0, 0, 0))
        page.draw_rect((mid, y1, mid + t, y1 + t), color=None, fill=(0, 0, 0))
        page.draw_rect((mid + t, y1, x1, y1 + t), color=None, fill=(0, 0, 0))
        page.draw_rect((mid, y1 + t, mid + t, y1 + 35.0), color=None, fill=(0, 0, 0))
    elif kind == "compound_path":
        # Um único caminho composto desenhando grade 2x2 inteira.
        shape = page.new_shape()
        shape.draw_rect(pymupdf.Rect(x0, y0, x1, y1 + 40.0))
        shape.draw_line((x0, y1), (x1, y1))
        shape.draw_line(((x0 + x1) / 2, y1), ((x0 + x1) / 2, y1 + 40.0))
        shape.finish(color=(0, 0, 0), width=0.8)
        shape.commit()
    else:
        raise ValueError(f"Tipo desconhecido: {kind}")


class CellExpansionTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()

    def tearDown(self):
        self.tmp.cleanup()

    def _make_cell_pdf(self, name, kind="thin_filled_strips", x0=50.0, y0=120.0, x1=450.0, y1=160.0,
                       label="Referência: valor inicial", fontsize=9.0, color=(0, 0, 0),
                       subset=False, extra=None):
        path = os.path.join(self.tmp.name, name)
        with pymupdf.open() as doc:
            page = doc.new_page(width=612, height=792)
            _draw_cell_borders(page, kind, x0=x0, y0=y0, x1=x1, y1=y1)
            fontname = "helv"
            if subset:
                fontname = "Fixture"
                page.insert_font(fontname=fontname, fontbuffer=pymupdf.Font("cjk").buffer)
            page.insert_text((x0 + 5.5, y0 + 11.0), label, fontsize=fontsize, fontname=fontname, color=color)
            page.insert_text((x0 + 5.5, y1 + 14.0), "Vizinho inferior intacto", fontsize=9.0, fontname="helv")
            if extra:
                extra(page)
            if subset:
                doc.subset_fonts()
            doc.save(path)
        return core.PdfDocument(path)

    def _find(self, page, needle):
        return next(r for r in core.text_runs(page) if needle in r.text)

    def test_wide_short_cell_wraps_with_spaces_and_without_spaces_across_border_types(self):
        for kind in ("closed_rect", "stroked_segments", "thin_filled_strips", "compound_path"):
            with self.subTest(kind=kind, mode="with_spaces"):
                pdf = self._make_cell_pdf(f"{kind}_spaces.pdf", kind=kind, color=(0.04, 0.24, 0.57))
                try:
                    page = pdf.page(0)
                    run = self._find(page, "Referência:")
                    drawings_before = len(page.get_drawings())
                    long_phrase = (
                        "Referência: Esta célula larga e baixa deve quebrar automaticamente entre palavras "
                        "sem ultrapassar a borda direita e sem reduzir o tamanho da fonte original."
                    )
                    res = pdf.replace_text(0, run, long_phrase)
                    self.assertFalse(res.shrunk)
                    page = pdf.page(0)
                    rows = sorted(
                        [r for r in core.text_runs(page) if 120.0 <= r.origin[1] <= 160.0],
                        key=lambda r: r.origin[1],
                    )
                    self.assertGreaterEqual(len(rows), 2)
                    self.assertLessEqual(len(rows), 3)
                    for row in rows:
                        self.assertAlmostEqual(row.size, 9.0, delta=0.15)
                        self.assertEqual(row.color, run.color)
                        self.assertGreaterEqual(row.bbox[0], 50.0)
                        self.assertLessEqual(row.bbox[2], 450.0 - 1.5)
                        self.assertLessEqual(row.bbox[3], 160.0 - 1.0)
                    self.assertEqual(
                        " ".join(page.get_text(clip=pymupdf.Rect(51, 121, 449, 159)).split()),
                        " ".join(long_phrase.split()),
                    )
                    self.assertIn("Vizinho inferior intacto", page.get_text())
                    self.assertEqual(drawings_before, len(page.get_drawings()))
                finally:
                    pdf.close()

            with self.subTest(kind=kind, mode="without_spaces"):
                pdf = self._make_cell_pdf(f"{kind}_nospaces.pdf", kind=kind)
                try:
                    page = pdf.page(0)
                    run = self._find(page, "Referência:")
                    seq = "Referência: " + "s" * 140
                    res = pdf.replace_text(0, run, seq)
                    self.assertFalse(res.shrunk)
                    page = pdf.page(0)
                    rows = sorted(
                        [r for r in core.text_runs(page) if 120.0 <= r.origin[1] <= 160.0],
                        key=lambda r: r.origin[1],
                    )
                    self.assertGreaterEqual(len(rows), 2)
                    for row in rows:
                        self.assertAlmostEqual(row.size, 9.0, delta=0.15)
                        self.assertLessEqual(row.bbox[2], 450.0 - 1.5)
                        self.assertLessEqual(row.bbox[3], 160.0 - 1.0)
                    extracted = page.get_text(clip=pymupdf.Rect(51, 121, 449, 159))
                    self.assertNotIn("-", extracted)
                    self.assertEqual("".join(extracted.split()), "".join(seq.split()))
                finally:
                    pdf.close()

    def test_unicode_clusters_not_split_destructively(self):
        # Verifica agrupamento de marcas combinantes e preservação de acentos Unicode.
        clusters = core._split_clusters("cafe\u0301ação")
        self.assertEqual(clusters, ["c", "a", "f", "e\u0301", "a", "ç", "ã", "o"])

        pdf = self._make_cell_pdf("unicode_seq.pdf", kind="thin_filled_strips")
        try:
            run = self._find(pdf.page(0), "Referência:")
            seq = "Referência: " + ("áçõé" * 30)
            res = pdf.replace_text(0, run, seq)
            self.assertFalse(res.shrunk)
            extracted = pdf.page(0).get_text(clip=pymupdf.Rect(51, 121, 449, 159))
            self.assertEqual("".join(extracted.split()), "".join(seq.split()))
        finally:
            pdf.close()

    def test_narrow_cell_neighbors_insufficient_height_and_positive_control(self):
        # Caso negativo 1: célula estreita e baixa sem espaço vertical para 2 linhas.
        pdf_tight = self._make_cell_pdf("estreita_baixa.pdf", kind="thin_filled_strips", x0=50, y0=120, x1=150, y1=136)
        try:
            run = self._find(pdf_tight.page(0), "Referência:")
            before_bytes = pdf_tight.doc.tobytes(no_new_id=True)
            before_pix = pdf_tight.page(0).get_pixmap().samples
            with self.assertRaisesRegex(ValueError, "não cabe"):
                pdf_tight.replace_text(0, run, "Referência: " + "w" * 50)
            self.assertFalse(pdf_tight.modified)
            self.assertFalse(pdf_tight.can_undo)
            self.assertEqual(before_bytes, pdf_tight.doc.tobytes(no_new_id=True))
            self.assertEqual(before_pix, pdf_tight.page(0).get_pixmap().samples)
        finally:
            pdf_tight.close()

        # Caso negativo 2: vizinho à direita reduz largura e força overflow vertical.
        def add_right_neighbor(page):
            page.insert_text((170, 131), "Coluna direita", fontsize=9.0, fontname="helv")

        pdf_neighbor = self._make_cell_pdf(
            "vizinho_direita.pdf",
            kind="closed_rect",
            x0=50, y0=120, x1=450, y1=145,
            extra=add_right_neighbor,
        )
        try:
            run = self._find(pdf_neighbor.page(0), "Referência:")
            before_pix = pdf_neighbor.page(0).get_pixmap().samples
            with self.assertRaises(ValueError):
                pdf_neighbor.replace_text(0, run, "Referência: texto longo que precisa de três linhas")
            self.assertFalse(pdf_neighbor.modified)
            self.assertEqual(before_pix, pdf_neighbor.page(0).get_pixmap().samples)
        finally:
            pdf_neighbor.close()

        # Caso positivo de controle: célula sem colisão aceita expansão em 2 linhas.
        pdf_ok = self._make_cell_pdf("controle_positivo.pdf", kind="thin_filled_strips", x0=50, y0=120, x1=260, y1=158)
        try:
            run = self._find(pdf_ok.page(0), "Referência:")
            res = pdf_ok.replace_text(0, run, "Referência: expansão válida dentro dos limites da célula.")
            self.assertFalse(res.shrunk)
            rows = [r for r in core.text_runs(pdf_ok.page(0)) if 120.0 <= r.origin[1] <= 158.0]
            self.assertGreaterEqual(len(rows), 2)
            self.assertTrue(all(r.bbox[2] <= 260.0 - 1.5 for r in rows))
        finally:
            pdf_ok.close()

    def test_reedit_undo_save_reopen_and_subset_font(self):
        with mock.patch.object(core, "_system_font", return_value=None):
            pdf = self._make_cell_pdf("subset_cell.pdf", kind="thin_filled_strips", subset=True)
            try:
                run = self._find(pdf.page(0), "Referência:")
                text1 = "Referência: " + "a" * 130
                pdf.replace_text(0, run, text1)
                first_line = sorted(
                    [r for r in core.text_runs(pdf.page(0)) if 120.0 <= r.origin[1] <= 160.0],
                    key=lambda r: r.origin[1],
                )[0]
                pdf.replace_text(0, first_line, "Referência: linha 1 ajustada")
                self.assertIn("linha 1 ajustada", pdf.page(0).get_text())
                pdf.undo()
                self.assertEqual(
                    "".join(pdf.page(0).get_text(clip=pymupdf.Rect(51, 121, 449, 159)).split()),
                    "".join(text1.split()),
                )

                out = os.path.join(self.tmp.name, "subset_salvo.pdf")
                pdf.save_as(out)
                reopened = core.PdfDocument(out)
                try:
                    self.assertEqual(
                        "".join(reopened.page(0).get_text(clip=pymupdf.Rect(51, 121, 449, 159)).split()),
                        "".join(text1.split()),
                    )
                finally:
                    reopened.close()
            finally:
                pdf.close()

    def test_ui_status_never_reports_shrunk_on_cell_expansion(self):
        pdf = self._make_cell_pdf("ui_cell.pdf", kind="thin_filled_strips")
        path = pdf.path
        pdf.close()

        root = tk.Tk()
        app = editor_pdf.App(root)
        try:
            root.geometry("1100x760+20+20")
            root.update_idletasks()
            app.open_path(path)
            run = self._find(app.pdf.page(0), "Referência:")

            class Answer:
                supports_retry = True
                color = run.color
                result = "Referência: " + "s" * 140

                def __init__(self, _parent, _text, _color, paragraph=None, notice=""):
                    pass

            with mock.patch.object(editor_pdf, "TextDialog", Answer), \
                    mock.patch.object(root, "wait_window"), \
                    mock.patch.object(editor_pdf.messagebox, "showerror") as err:
                app.edit_text_at((run.bbox[0] + run.bbox[2]) / 2, (run.bbox[1] + run.bbox[3]) / 2)
            err.assert_not_called()
            self.assertIn("Texto corrigido", app.status.get())
            self.assertNotIn("reduzida", app.status.get().lower())
        finally:
            app.close_document()
            if app.resize_job:
                root.after_cancel(app.resize_job)
            root.destroy()


if __name__ == "__main__":
    unittest.main()
