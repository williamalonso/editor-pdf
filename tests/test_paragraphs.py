"""Recomposição de prosa com PDFs sintéticos, sem documentos ou fontes privadas."""
import os
import pathlib
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import pymupdf
import pdf_core as core


TEXT = ("Recebi da empresa Exemplo Serviços a importância de R$ 1.200,00 "
        "(mil e duzentos reais), referente ao serviço prestado durante o mês indicado. "
        "Este documento é uma amostra sintética para testar a recomposição de texto "
        "com acentos, espaços e margens preservadas. O valor e sua descrição por extenso "
        "podem ser corrigidos juntos pelo usuário. Nenhum outro campo deve ser alterado "
        "e todas as informações externas ao parágrafo devem permanecer intactas.")


def make_paragraph_pdf(path, align=3, embedded=False, indent=0):
    with pymupdf.open() as doc:
        page = doc.new_page()
        page.insert_text((72, 60), "RECIBO SINTETICO", fontsize=16, fontname="hebo")
        name = "Fixture" if embedded else "tiro"
        if embedded:
            page.insert_font(fontname=name, fontbuffer=pymupdf.Font("cjk").buffer)
        if indent:
            # Primeira linha já justificada; restante é criado pelo compositor do MuPDF.
            first, rest = TEXT.split("(mil", 1)
            page.insert_textbox((72 + indent, 130, 492, 155), first.strip(),
                                fontname=name, fontsize=12, align=3)
            pitch = 12 * 1.4 * pymupdf.Font("tiro").ascender
            page.insert_textbox((72, 130 + pitch, 492, 306), "(mil" + rest,
                                fontname=name, fontsize=12, align=align, lineheight=1.4)
        else:
            unused = page.insert_textbox((72, 130, 492, 306), TEXT, fontname=name,
                                        fontsize=12, align=align, lineheight=1.4)
            assert unused >= 0
        page.insert_text((72, 335), "Outro parágrafo, independente da correção.", fontname="tiro", fontsize=12)
        page.draw_rect((72, 365, 492, 425))
        page.draw_line((72, 395), (492, 395))
        page.draw_line((400, 365), (400, 425))
        page.insert_text((80, 385), "Descricao da tabela", fontsize=11)
        page.insert_text((410, 385), "Valor", fontsize=11)
        page.insert_text((80, 415), "Servico", fontsize=11)
        page.insert_text((410, 415), "100,00", fontsize=11)
        page.insert_text((72, 700), "Assinatura: ____________________", fontsize=12)
        if embedded:
            doc.subset_fonts()
        doc.save(path)


class ParagraphTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.tmp.name, "original.pdf")
        make_paragraph_pdf(self.path)
        self.pdf = core.PdfDocument(self.path)
        self.fonts = mock.patch.object(core, "_system_font", return_value=None)
        self.fonts.start()

    def tearDown(self):
        self.fonts.stop()
        self.pdf.close()
        self.tmp.cleanup()

    def paragraph(self):
        run = next(r for r in core.text_runs(self.pdf.page(0)) if 130 < r.origin[1] < 160)
        paragraph, reason = core.paragraph_at(self.pdf.page(0), run)
        self.assertIsNotNone(paragraph, reason)
        return paragraph

    def reload_fixture(self, **kwargs):
        self.pdf.close()
        make_paragraph_pdf(self.path, **kwargs)
        self.pdf = core.PdfDocument(self.path)

    def test_detect_justified_separate_from_table(self):
        paragraph = self.paragraph()
        self.assertEqual(paragraph.alignment, "justify")
        self.assertEqual(paragraph.last_alignment, "left")
        self.assertNotIn("Outro parágrafo", paragraph.text)
        self.assertNotIn("Descricao da tabela", paragraph.text)
        self.assertAlmostEqual(paragraph.left, 72, delta=.1)
        self.assertAlmostEqual(paragraph.right, 492, delta=.2)

    def test_reduce_amount_and_words_reflows_and_undo(self):
        p = self.paragraph()
        original = pathlib.Path(self.path).read_bytes()
        neighbor = self.pdf.page(0).get_pixmap(clip=(50, 320, 520, 750)).samples
        old_body = self.pdf.page(0).get_pixmap(clip=(60, 125, 500, 310)).samples
        text = p.text.replace("1.200,00", "100,00").replace("mil e duzentos", "cem")
        self.pdf.replace_paragraph(0, p, text)
        extracted = self.pdf.page(0).get_text(clip=(60, 125, 500, 310))
        self.assertEqual("".join(text.split()), "".join(extracted.split()))
        self.assertNotIn("1.200,00", extracted)
        self.assertEqual(len(self.pdf._undo), 1)
        self.assertEqual(neighbor, self.pdf.page(0).get_pixmap(clip=(50, 320, 520, 750)).samples)
        self.assertNotEqual(old_body, self.pdf.page(0).get_pixmap(clip=(60, 125, 500, 310)).samples)
        # Palavras migram entre linhas; todas as linhas não finais chegam à margem.
        lines = [r for r in core.text_runs(self.pdf.page(0)) if 125 < r.origin[1] < 310]
        self.assertNotEqual(p.runs[0].text, lines[0].text)
        for run in lines[:-1]:
            self.assertAlmostEqual(run.bbox[2], p.right, delta=.3)
        self.assertLess(lines[-1].bbox[2], p.right - 10)
        self.assertAlmostEqual(lines[-1].origin[0], p.left, delta=.1)
        self.assertTrue(all(ch[1] for span in self.pdf.page(0).get_texttrace() for ch in span['chars']))
        self.pdf.undo()
        self.assertEqual(old_body, self.pdf.page(0).get_pixmap(clip=(60, 125, 500, 310)).samples)
        self.assertFalse(self.pdf.modified)
        self.assertEqual(original, pathlib.Path(self.path).read_bytes())

    def test_left_right_center_are_not_assumed_justified(self):
        for align, name in ((0, "left"), (1, "center"), (2, "right")):
            with self.subTest(alignment=name):
                self.reload_fixture(align=align)
                p = self.paragraph()
                self.assertEqual(p.alignment, name)
                self.pdf.replace_paragraph(0, p, p.text.replace("Serviços", "Apoio"))
                rows = [r for r in core.text_runs(self.pdf.page(0)) if 125 < r.origin[1] < 310]
                for row in rows:
                    edge = row.origin[0] if name == "left" else row.bbox[2] if name == "right" else (row.origin[0] + row.bbox[2]) / 2
                    expected = p.left if name == "left" else p.right if name == "right" else (p.left + p.right) / 2
                    self.assertAlmostEqual(edge, expected, delta=.3)

    def test_first_indent_and_last_line_click(self):
        self.reload_fixture(indent=24)
        p = self.paragraph()
        self.assertAlmostEqual(p.indent, 24, delta=.1)
        final, _ = core.paragraph_at(self.pdf.page(0), p.runs[-1])
        self.assertEqual(final, p)
        self.pdf.replace_paragraph(0, p, p.text.replace("1.200,00", "100,00"))
        rows = [r for r in core.text_runs(self.pdf.page(0)) if 125 < r.origin[1] < 310]
        self.assertAlmostEqual(rows[0].origin[0], 96, delta=.1)
        self.assertTrue(all(abs(row.origin[0] - 72) < .1 for row in rows[1:]))

    def test_render_matches_independent_mupdf_compositor(self):
        p = self.paragraph()
        text = p.text.replace("1.200,00", "100,00").replace("mil e duzentos", "cem")
        self.pdf.replace_paragraph(0, p, text)
        with pymupdf.open() as reference:
            page = reference.new_page()
            page.insert_textbox((72, 130, 492, 306), text, fontname="tiro",
                                fontsize=12, lineheight=1.4, align=3)
            expected = page.get_pixmap(clip=(60, 125, 500, 310), colorspace=pymupdf.csGRAY)
            actual = self.pdf.page(0).get_pixmap(clip=(60, 125, 500, 310), colorspace=pymupdf.csGRAY)
            delta = sum(abs(a - b) for a, b in zip(actual.samples, expected.samples)) / len(actual.samples)
            self.assertLess(delta, 1.0)

    def test_increase_text_and_color_without_shrinking(self):
        p = self.paragraph()
        value = p.text.replace("Serviços", "Serviços de apoio e manutenção preventiva")
        self.pdf.replace_paragraph(0, p, value, 0x0b3d91)
        rows = [r for r in core.text_runs(self.pdf.page(0)) if 125 < r.origin[1] < 315]
        self.assertGreaterEqual(len(rows), len(p.runs))
        self.assertTrue(all(r.size == 12 and r.color == 0x0b3d91 for r in rows))

    def test_adjacent_paragraph_short_last_line_is_boundary(self):
        p = self.paragraph()
        last = p.runs[-1]
        page = self.pdf.page(0)
        y = last.origin[1] + p.line_height
        for i, text in enumerate(("Novo parágrafo independente com palavras suficientes para uma linha.",
                                   "Esta segunda linha também pertence ao novo parágrafo independente.",
                                   "Final do outro parágrafo.")):
            page.insert_text((72, y + i * p.line_height), text, fontname="tiro", fontsize=12)
        selected, _ = core.paragraph_at(page, p.runs[0])
        self.assertIsNotNone(selected)
        self.assertNotIn("Novo parágrafo", selected.text)
        self.assertLess(selected.bottom, y)

    def test_delete_whole_paragraph_is_one_undo(self):
        p = self.paragraph()
        self.pdf.replace_paragraph(0, p, "")
        self.assertNotIn("Recebi", self.pdf.page(0).get_text())
        self.assertIn("Outro parágrafo", self.pdf.page(0).get_text())
        self.assertEqual(len(self.pdf._undo), 1)
        self.pdf.undo()
        self.assertIn("Recebi", self.pdf.page(0).get_text())

    def test_overflow_or_bad_font_rolls_back_with_full_undo(self):
        p = self.paragraph()
        for _ in range(core.MAX_UNDO):
            self.pdf.snapshot()
        original = self.pdf.doc
        pixels = self.pdf.page(0).get_pixmap().samples
        history = list(self.pdf._undo)
        for value in (p.text * 15, "X" * 1000):
            with self.assertRaisesRegex(ValueError, "não cabe"):
                self.pdf.replace_paragraph(0, p, value)
        with mock.patch.object(core, "_resolve_font", side_effect=ValueError("fonte inválida")):
            with self.assertRaisesRegex(ValueError, "fonte inválida"):
                self.pdf.replace_paragraph(0, p, p.text + " Teste.")
        self.assertIs(original, self.pdf.doc)
        self.assertEqual(pixels, self.pdf.page(0).get_pixmap().samples)
        self.assertEqual(history, self.pdf._undo)
        self.assertFalse(self.pdf.modified)

    def test_failure_after_redaction_rolls_back(self):
        p = self.paragraph()
        before = self.pdf.page(0).get_pixmap().samples
        real = pymupdf.Page.apply_redactions
        def fail(page, *args, **kwargs):
            real(page, *args, **kwargs)
            raise RuntimeError("falha após remover")
        with mock.patch.object(pymupdf.Page, "apply_redactions", fail):
            with self.assertRaises(RuntimeError):
                self.pdf.replace_paragraph(0, p, p.text.replace("1.200,00", "100,00"))
        self.assertFalse(self.pdf.can_undo)
        self.assertFalse(self.pdf.modified)
        self.assertEqual(before, self.pdf.page(0).get_pixmap().samples)

    def test_two_cycles_and_embedded_subset(self):
        for embedded in (False, True):
            with self.subTest(embedded=embedded):
                self.reload_fixture(embedded=embedded)
                for cycle in range(3):
                    p = self.paragraph()
                    text = p.text.replace("1.200,00", "100,00").replace("mil e duzentos", "cem")
                    text = text.replace("margens", "bordas") if cycle % 2 == 0 else text.replace("bordas", "margens")
                    self.pdf.replace_paragraph(0, p, text)
                    before = self.pdf.page(0).get_pixmap().samples
                    out = os.path.join(self.tmp.name, f"salvo{embedded}{cycle}.pdf")
                    self.pdf.save_as(out)
                    self.assertEqual(before, self.pdf.page(0).get_pixmap().samples)
                    self.pdf.close()
                    self.pdf = core.PdfDocument(out)
                    self.assertEqual(before, self.pdf.page(0).get_pixmap().samples)
                    body = self.pdf.page(0).get_text(clip=(60, 125, 500, 315))
                    self.assertEqual("".join(text.split()), "".join(body.split()))

    def test_explicit_breaks_spaces_and_hyphens(self):
        p = self.paragraph()
        text = "Primeira linha com ação e café.\nSegunda linha com palavra-hifenizada."
        font = pymupdf.Font("tiro")
        placed = core.layout_paragraph(p, text, font)
        self.assertEqual(len({round(y, 2) for _, _, y in placed}), 2)
        self.assertIn("palavra-hifenizada.", [word for word, _, _ in placed])
        a = core.layout_paragraph(p, "A  B", font)
        self.assertAlmostEqual(a[1][1] - a[0][1], font.text_length("A  ", fontsize=12), delta=.01)

    def test_typographic_quotes_and_hyphen_use_validated_cid_fallback(self):
        p = self.paragraph()
        text = p.text.replace("Exemplo Serviços", "“Exemplo-Serviços”")
        self.pdf.replace_paragraph(0, p, text)
        extracted = self.pdf.page(0).get_text(clip=(60, 125, 500, 315))
        self.assertEqual("".join(text.split()), "".join(extracted.split()))

    def test_mixed_styles_columns_and_graphics_use_local_edit(self):
        for kind in ("mixed", "columns", "image", "grid"):
            with self.subTest(kind=kind):
                self.reload_fixture()
                page = self.pdf.page(0)
                run = self.paragraph().runs[1]
                if kind == "mixed":
                    page.insert_text((200, run.origin[1]), "negrito", fontname="hebo", fontsize=12)
                elif kind == "columns":
                    page.insert_text((510, run.origin[1]), "coluna", fontsize=12)
                elif kind == "grid":
                    page.draw_rect((60, 120, 500, 310))
                else:
                    from test_core import split_png
                    page.insert_image((150, 180, 200, 200), stream=split_png())
                candidate, reason = core.paragraph_at(page, run)
                self.assertIsNone(candidate)
                self.assertIn("trecho", reason)
                if kind == "mixed":
                    self.assertIn("estilos mistos", reason)

    def _open_lines_pdf(self, lines, name="linhas.pdf", fontname="helv", fontsize=12,
                        start_y=150, pitch=16, x=72, extra=None):
        path = os.path.join(self.tmp.name, name)
        with pymupdf.open() as doc:
            page = doc.new_page()
            for i, item in enumerate(lines):
                if isinstance(item, tuple):
                    lx, ly, text = item[0], item[1], item[2]
                    lfont = item[3] if len(item) > 3 else fontname
                    lsize = item[4] if len(item) > 4 else fontsize
                else:
                    lx, ly, text, lfont, lsize = x, start_y + i * pitch, item, fontname, fontsize
                page.insert_text((lx, ly), text, fontname=lfont, fontsize=lsize)
            if extra:
                extra(page)
            doc.save(path)
        return core.PdfDocument(path)

    def test_detect_two_line_block(self):
        pdf = self._open_lines_pdf([
            "Este bloco possui duas linhas contínuas de texto",
            "que devem ser reconhecidas em conjunto no editor.",
        ], name="duas_linhas.pdf")
        try:
            runs = core.text_runs(pdf.page(0))
            paragraph, reason = core.paragraph_at(pdf.page(0), runs[0])
            self.assertIsNotNone(paragraph, reason)
            self.assertEqual(len(paragraph.runs), 2)
        finally:
            pdf.close()

    def test_detect_three_short_lines_and_click_each_line(self):
        pdf = self._open_lines_pdf([
            "Linha um curta",
            "Linha dois curta",
            "Linha tres curta",
        ], name="tres_curtas.pdf")
        try:
            runs = core.text_runs(pdf.page(0))
            self.assertEqual(len(runs), 3)
            first, reason = core.paragraph_at(pdf.page(0), runs[0])
            middle, _ = core.paragraph_at(pdf.page(0), runs[1])
            last, _ = core.paragraph_at(pdf.page(0), runs[2])
            self.assertIsNotNone(first, reason)
            self.assertEqual(len(first.runs), 3)
            self.assertEqual(first, middle)
            self.assertEqual(first, last)
        finally:
            pdf.close()

    def test_detect_uniform_bold_three_line_block(self):
        pdf = self._open_lines_pdf([
            "Aviso importante em negrito uniforme",
            "distribuído em exatamente três linhas",
            "para conferência do reconhecimento.",
        ], name="negrito.pdf", fontname="hebo")
        try:
            runs = core.text_runs(pdf.page(0))
            paragraph, reason = core.paragraph_at(pdf.page(0), runs[1])
            self.assertIsNotNone(paragraph, reason)
            self.assertEqual(len(paragraph.runs), 3)
            pdf.replace_paragraph(0, paragraph, "Aviso atualizado em negrito mantendo o bloco completo.")
            self.assertIn("Aviso atualizado em negrito", pdf.page(0).get_text())
        finally:
            pdf.close()

    def test_detect_block_near_top_and_bottom(self):
        for label, start_y in (("topo", 28), ("rodape", 770)):
            with self.subTest(position=label):
                pdf = self._open_lines_pdf([
                    "Primeira linha próxima da borda",
                    "Segunda linha do mesmo bloco",
                    "Terceira linha final do bloco",
                ], name=f"borda_{label}.pdf", start_y=start_y)
                try:
                    runs = core.text_runs(pdf.page(0))
                    paragraph, reason = core.paragraph_at(pdf.page(0), runs[0])
                    self.assertIsNotNone(paragraph, reason)
                    self.assertEqual(len(paragraph.runs), 3)
                finally:
                    pdf.close()

    def test_detect_block_with_small_spacing_and_alignment_variations(self):
        pdf = self._open_lines_pdf([
            (72.0, 150.0, "Primeira linha com leve variação"),
            (73.5, 166.0, "Segunda linha deslocada um ponto"),
            (71.2, 183.5, "Terceira linha com espaçamento próximo"),
        ], name="variacoes.pdf")
        try:
            runs = core.text_runs(pdf.page(0))
            paragraph, reason = core.paragraph_at(pdf.page(0), runs[0])
            self.assertIsNotNone(paragraph, reason)
            self.assertEqual(len(paragraph.runs), 3)
        finally:
            pdf.close()

    def test_independent_fields_and_separated_lines_are_not_grouped(self):
        pdf = self._open_lines_pdf([
            (72, 120, "Nome: Maria Silva"),
            (72, 136, "CPF: 123.456.789-00"),
            (72, 152, "Cidade: Campinas"),
            (72, 240, "Bloco solto acima"),
            (72, 290, "Outro texto distante abaixo"),
        ], name="independentes.pdf")
        try:
            runs = core.text_runs(pdf.page(0))
            for run in runs:
                paragraph, _ = core.paragraph_at(pdf.page(0), run)
                self.assertIsNone(paragraph)
        finally:
            pdf.close()

    def test_colon_in_clause_lines_groups_while_form_fields_stay_separate(self):
        pdf = self._open_lines_pdf([
            (48, 120, "Protocolo: 2026-0042"),
            (48, 136, "Responsável: Equipe técnica"),
            (48, 152, "Situação: Em análise"),
            (48, 220, "Item A, etapa 1: registro de conferência."),
            (48, 236, "Item A, etapa 2: registro de conferência."),
            (48, 252, "Item A, etapa 3: registro de conferência."),
        ], name="dois_pontos_clausula.pdf")
        try:
            runs = core.text_runs(pdf.page(0))
            for field_run in runs[:3]:
                para, notice = core.paragraph_at(pdf.page(0), field_run)
                self.assertIsNone(para)
                self.assertEqual(notice, "")
            expected = None
            for clause_run in runs[3:]:
                para, notice = core.paragraph_at(pdf.page(0), clause_run)
                self.assertIsNotNone(para, notice)
                self.assertEqual(notice, "")
                self.assertEqual(len(para.runs), 3)
                if expected is None:
                    expected = para
                else:
                    self.assertEqual(para, expected)
        finally:
            pdf.close()

    def test_tables_and_columns_are_not_grouped(self):
        pdf = self._open_lines_pdf([
            (72, 150, "Coluna esquerda linha um"),
            (320, 150, "Coluna direita linha um"),
            (72, 166, "Coluna esquerda linha dois"),
            (320, 166, "Coluna direita linha dois"),
            (72, 182, "Coluna esquerda linha tres"),
            (320, 182, "Coluna direita linha tres"),
        ], name="colunas.pdf")
        try:
            runs = core.text_runs(pdf.page(0))
            paragraph, reason = core.paragraph_at(pdf.page(0), runs[0])
            self.assertIsNone(paragraph)
            self.assertIn("trecho", reason)
        finally:
            pdf.close()

    def test_explicit_line_selection_builds_and_replaces_block(self):
        # Duas linhas separadas por espaço maior não agrupam automaticamente,
        # mas podem ser editadas em conjunto via seleção explícita.
        pdf = self._open_lines_pdf([
            (72, 150, "Primeira linha escolhida manualmente"),
            (72, 190, "Segunda linha escolhida manualmente"),
        ], name="manual.pdf")
        try:
            runs = core.text_runs(pdf.page(0))
            auto, _ = core.paragraph_at(pdf.page(0), runs[0])
            self.assertIsNone(auto)
            manual, reason = core.build_paragraph_from_runs(pdf.page(0), runs)
            self.assertIsNotNone(manual, reason)
            self.assertTrue(manual.manual)
            pdf.replace_paragraph(0, manual, "Conteúdo unificado após seleção explícita das linhas.")
            self.assertIn("Conteúdo unificado", pdf.page(0).get_text())
        finally:
            pdf.close()

    def test_explicit_line_selection_rejects_mixed_styles(self):
        pdf = self._open_lines_pdf([
            (72, 150, "Linha em fonte normal", "helv", 12),
            (72, 166, "Linha em fonte negrito", "hebo", 12),
        ], name="manual_misto.pdf")
        try:
            runs = core.text_runs(pdf.page(0))
            manual, reason = core.build_paragraph_from_runs(pdf.page(0), runs)
            self.assertIsNone(manual)
            self.assertIn("estilos mistos", reason)
        finally:
            pdf.close()


if __name__ == "__main__":
    unittest.main()
