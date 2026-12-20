"""Testes de integração com a fixture permanente validacao_manual.pdf."""
import os
import pathlib
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import pymupdf
import pdf_core as core

FIXTURE_PATH = os.path.join(os.path.dirname(__file__), "fixtures", "validacao_manual.pdf")


def _norm(text):
    return " ".join(text.split())


def _find_runs(page, predicate):
    return sorted([r for r in core.text_runs(page) if predicate(r)], key=lambda r: (round(r.origin[1], 1), r.origin[0]))


def _find_run(page, needle, min_y=0, max_y=1000):
    matches = _find_runs(page, lambda r: needle in r.text and min_y <= r.origin[1] <= max_y)
    if not matches:
        raise AssertionError(f"Trecho não encontrado na página: {needle!r}")
    return matches[0]


def _region_text(page, clip):
    return _norm(page.get_text(clip=pymupdf.Rect(clip)))


class FixtureIntegrationTests(unittest.TestCase):
    def setUp(self):
        if not os.path.isfile(FIXTURE_PATH):
            self.fail(f"Fixture obrigatória ausente: {FIXTURE_PATH}")
        self.tmp = tempfile.TemporaryDirectory()
        self.work_path = os.path.join(self.tmp.name, "validacao_copia.pdf")
        shutil.copy2(FIXTURE_PATH, self.work_path)
        self.fixture_bytes_before = pathlib.Path(FIXTURE_PATH).read_bytes()
        self.pdf = core.PdfDocument(self.work_path)

    def tearDown(self):
        self.pdf.close()
        self.assertEqual(self.fixture_bytes_before, pathlib.Path(FIXTURE_PATH).read_bytes())
        self.tmp.cleanup()

    def out(self, name="saida.pdf"):
        return os.path.join(self.tmp.name, name)

    def test_page1_block_recognition_2_3_5_10_lines(self):
        page = self.pdf.page(0)
        cases = (
            ("A2", "Bloco A2, linha", 2, (0, 1)),
            ("A3", "Bloco A3, linha", 3, (0, 1, 2)),
            ("A5", "Bloco A5, linha", 5, (0, 2, 4)),
            ("A10", "Bloco A10, linha", 10, (0, 4, 9)),
        )
        labels = [
            "A2 - bloco de 2 linhas",
            "A3 - bloco de 3 linhas",
            "A5 - bloco de 5 linhas",
            "A10 - bloco de 10 linhas",
        ]
        for label, prefix, count, click_indexes in cases:
            with self.subTest(block=label):
                lines = _find_runs(page, lambda r, p=prefix: r.text.startswith(p))
                self.assertEqual(len(lines), count)
                expected = None
                for idx in click_indexes:
                    paragraph, notice = core.paragraph_at(page, lines[idx])
                    self.assertIsNotNone(paragraph, notice)
                    self.assertEqual(notice, "")
                    self.assertEqual(len(paragraph.runs), count)
                    self.assertTrue(all(r.text.startswith(prefix) for r in paragraph.runs))
                    for other_label in labels:
                        self.assertNotIn(other_label, paragraph.text)
                    if expected is None:
                        expected = paragraph
                    else:
                        self.assertEqual(paragraph, expected)

    def test_page2_extensive_paragraphs_reduce_and_expand(self):
        page = self.pdf.page(1)
        b1_run = _find_run(page, "O relatório apresenta")
        b2_run = _find_run(page, "A análise dos registros")
        b1, notice1 = core.paragraph_at(page, b1_run)
        b2, notice2 = core.paragraph_at(page, b2_run)
        self.assertIsNotNone(b1, notice1)
        self.assertIsNotNone(b2, notice2)
        self.assertEqual(len(b1.runs), 5)
        self.assertEqual(len(b2.runs), 10)

        # Reduzir B1 mantendo B2 intacto.
        b2_before = page.get_pixmap(clip=(40, 350, 450, 530)).samples
        b1_short = "O relatório apresenta resumo objetivo da conferência realizada pela equipe."
        self.pdf.replace_paragraph(1, b1, b1_short)
        page = self.pdf.page(1)
        self.assertEqual(_region_text(page, (40, 145, 440, 320)), _norm(b1_short))
        self.assertNotIn("período de acompanhamento", page.get_text())
        self.assertEqual(b2_before, page.get_pixmap(clip=(40, 350, 450, 530)).samples)

        # Expandir B1 além de 5 linhas dentro da área livre acima de B2.
        b1_after_short, _ = core.paragraph_at(page, _find_run(page, "O relatório apresenta"))
        b1_long = (
            "O relatório apresenta os resultados detalhados da conferência dos documentos recebidos "
            "durante o período de acompanhamento. Cada etapa foi registrada com clareza para facilitar "
            "a consulta posterior pela equipe responsável. As verificações preliminares confirmaram a "
            "consistência geral das informações, preservando os registros originais e destacando os "
            "pontos que merecem acompanhamento complementar ao longo das próximas atividades."
        )
        # Reconstruir área livre sobre o parágrafo original de 5 linhas (via undo para testar a partir do original).
        self.pdf.undo()
        page = self.pdf.page(1)
        b1_orig, _ = core.paragraph_at(page, _find_run(page, "O relatório apresenta"))
        self.pdf.replace_paragraph(1, b1_orig, b1_long)
        page = self.pdf.page(1)
        self.assertEqual(_region_text(page, (40, 145, 440, 320)), _norm(b1_long))
        b1_new_runs = _find_runs(page, lambda r: 145 <= r.origin[1] <= 320)
        self.assertGreater(len(b1_new_runs), 5)
        self.assertTrue(all(abs(r.size - 12.0) < 0.1 for r in b1_new_runs))
        self.assertEqual(b2_before, page.get_pixmap(clip=(40, 350, 450, 530)).samples)

        # Reduzir e depois expandir B2 mantendo B1 intacto.
        b1_snapshot = page.get_pixmap(clip=(40, 145, 440, 320)).samples
        b2_orig, _ = core.paragraph_at(page, _find_run(page, "A análise dos registros"))
        b2_short = "A análise dos registros foi concluída e consolidada em versão única para consulta."
        self.pdf.replace_paragraph(1, b2_orig, b2_short)
        page = self.pdf.page(1)
        self.assertEqual(_region_text(page, (40, 355, 450, 560)), _norm(b2_short))
        self.assertNotIn("particularidades de cada caso", page.get_text())
        self.assertEqual(b1_snapshot, page.get_pixmap(clip=(40, 145, 440, 320)).samples)

        self.pdf.undo()
        page = self.pdf.page(1)
        b2_orig, _ = core.paragraph_at(page, _find_run(page, "A análise dos registros"))
        b2_long = b2_orig.text + (
            " Além disso, foram registradas recomendações objetivas para padrões de organização, "
            "conferência periódica e arquivamento seguro das versões futuras do documento."
        )
        self.pdf.replace_paragraph(1, b2_orig, b2_long)
        page = self.pdf.page(1)
        self.assertEqual(_region_text(page, (40, 355, 450, 620)), _norm(b2_long))
        b2_new_runs = _find_runs(page, lambda r: 355 <= r.origin[1] <= 620)
        self.assertGreater(len(b2_new_runs), 10)
        self.assertTrue(all(abs(r.size - 12.0) < 0.1 for r in b2_new_runs))
        self.assertEqual(b1_snapshot, page.get_pixmap(clip=(40, 145, 440, 320)).samples)

    def test_page3_expand_single_lines_without_shrinking(self):
        page = self.pdf.page(2)
        c1 = _find_run(page, "Registro inicial.")
        c1_text = " ".join(["Texto expandido com quebra automática preservando o tamanho original."] * 3)
        res1 = self.pdf.replace_text(2, c1, c1_text)
        self.assertFalse(res1.shrunk)
        page = self.pdf.page(2)
        c1_runs = _find_runs(page, lambda r: 145 <= r.origin[1] <= 340)
        self.assertGreaterEqual(len(c1_runs), 3)
        self.assertTrue(all(abs(r.size - 12.0) < 0.1 for r in c1_runs))
        self.assertAlmostEqual(c1_runs[0].origin[0], c1.origin[0], delta=0.5)
        self.assertAlmostEqual(c1_runs[0].origin[1], c1.origin[1], delta=0.5)
        self.assertEqual(_region_text(page, (40, 145, 560, 340)), _norm(c1_text))
        self.assertNotIn("Registro inicial.", page.get_text())

        c2 = _find_run(page, "Observação preliminar.")
        c2_text = "Primeira linha manual com 14 pontos.\nSegunda linha manual abaixo.\nTerceira linha manual final."
        res2 = self.pdf.replace_text(2, c2, c2_text)
        self.assertFalse(res2.shrunk)
        page = self.pdf.page(2)
        c2_runs = _find_runs(page, lambda r: 380 <= r.origin[1] <= 580)
        self.assertEqual(len(c2_runs), 3)
        self.assertTrue(all(abs(r.size - 14.0) < 0.1 for r in c2_runs))
        self.assertEqual(_region_text(page, (40, 380, 560, 580)), _norm(c2_text))
        self.assertNotIn("Observação preliminar.", page.get_text())

        c3 = _find_run(page, "Revisão pendente:")
        c3_text = (
            "Revisão atualizada com acentuação: ação, órgão, café, coração e nº 12.\n"
            "Segunda linha com caracteres especiais: R$ 1.250,00 (100% conferido).\n"
            "Terceira linha preservando posição e tamanho da fonte."
        )
        res3 = self.pdf.replace_text(2, c3, c3_text)
        self.assertFalse(res3.shrunk)
        page = self.pdf.page(2)
        c3_runs = _find_runs(page, lambda r: 625 <= r.origin[1] <= 790)
        self.assertGreaterEqual(len(c3_runs), 3)
        self.assertTrue(all(abs(r.size - 12.0) < 0.1 for r in c3_runs))
        self.assertEqual(_region_text(page, (40, 625, 560, 790)), _norm(c3_text))
        self.assertNotIn("Revisão pendente:", page.get_text())

    def test_page4_uniform_styles_and_mixed_warning(self):
        page = self.pdf.page(3)
        # D1: negrito uniforme
        d1, notice1 = core.paragraph_at(page, _find_run(page, "Conferência de documentos."))
        self.assertIsNotNone(d1, notice1)
        self.assertEqual(len(d1.runs), 3)
        self.pdf.replace_paragraph(3, d1, "Conferência concluída com registro atualizado em negrito.")
        page = self.pdf.page(3)
        d1_runs = _find_runs(page, lambda r: 145 <= r.origin[1] <= 260)
        self.assertTrue(all(r.flags & 16 or "bold" in r.font.lower() for r in d1_runs))
        self.assertNotIn("Encaminhamento para revisão.", page.get_text())

        # D2: itálico uniforme
        d2, notice2 = core.paragraph_at(page, _find_run(page, "Observação complementar."))
        self.assertIsNotNone(d2, notice2)
        self.assertEqual(len(d2.runs), 3)
        self.pdf.replace_paragraph(3, d2, "Observação atualizada em estilo itálico uniforme.")
        page = self.pdf.page(3)
        d2_runs = _find_runs(page, lambda r: 295 <= r.origin[1] <= 410)
        self.assertTrue(all(r.flags & 2 or "italic" in r.font.lower() or "oblique" in r.font.lower() for r in d2_runs))
        self.assertNotIn("Revisão em andamento.", page.get_text())

        # D3: centralizado
        d3, notice3 = core.paragraph_at(page, _find_run(page, "Comunicado de revisão"))
        self.assertIsNotNone(d3, notice3)
        self.assertEqual(len(d3.runs), 3)
        self.assertEqual(d3.alignment, "center")
        expected_center = (d3.left + d3.right) / 2
        self.pdf.replace_paragraph(3, d3, "Aviso central\nRevisão pronta")
        page = self.pdf.page(3)
        d3_runs = _find_runs(page, lambda r: 445 <= r.origin[1] <= 545)
        self.assertEqual(len(d3_runs), 2)
        for row in d3_runs:
            self.assertAlmostEqual((row.origin[0] + row.bbox[2]) / 2, expected_center, delta=1.5)

        # D4: estilos mistos - deve recusar agrupamento com aviso e permitir edição localizada.
        d4_bold = _find_run(page, "em revisão")
        d4_para, d4_notice = core.paragraph_at(page, d4_bold)
        self.assertIsNone(d4_para)
        self.assertIn("estilos mistos", d4_notice.lower())
        self.pdf.replace_text(3, d4_bold, "aprovado")
        page = self.pdf.page(3)
        self.assertIn("aprovado", page.get_text())
        self.assertIn("O documento está", page.get_text())
        self.assertIn("pela equipe.", page.get_text())

    def test_page5_limits_obstacles_and_table_preservation(self):
        page = self.pdf.page(4)
        before_doc = self.pdf.doc.tobytes(no_new_id=True)
        before_pixels = page.get_pixmap().samples
        drawings_before = len(page.get_drawings())
        images_before = len(page.get_image_info(xrefs=True))

        # E1: texto vizinho abaixo
        e1 = _find_run(page, "Nota breve.")
        with self.assertRaises(ValueError):
            self.pdf.replace_text(4, e1, "Primeira linha\nSegunda linha que invade o texto abaixo")

        # E2: traço gráfico abaixo
        e2 = _find_run(page, "Descrição curta.")
        with self.assertRaises(ValueError):
            self.pdf.replace_text(4, e2, "Linha 1\nLinha 2\nLinha 3 sobre o traço gráfico")

        # E3: imagem abaixo
        e3 = _find_run(page, "Legenda inicial.")
        with self.assertRaises(ValueError):
            self.pdf.replace_text(4, e3, "Linha 1\nLinha 2\nLinha 3 sobre a imagem raster")

        # E4: tabela com campos independentes não deve agrupar
        for cell_text in ("Código", "Descrição", "001", "Material de escritório", "002", "Serviço de revisão"):
            cell = _find_run(page, cell_text)
            para, _ = core.paragraph_at(page, cell)
            self.assertIsNone(para)

        # E5: margem inferior / rodapé
        e5 = _find_run(page, "Nota final curta.")
        with self.assertRaises(ValueError):
            self.pdf.replace_text(4, e5, "Linha 1\nLinha 2\nLinha 3 além do rodapé")

        # Garantir rollback integral e preservação de gráficos/imagens.
        self.assertFalse(self.pdf.modified)
        self.assertFalse(self.pdf.can_undo)
        self.assertEqual(before_doc, self.pdf.doc.tobytes(no_new_id=True))
        self.assertEqual(before_pixels, self.pdf.page(4).get_pixmap().samples)
        self.assertEqual(drawings_before, len(self.pdf.page(4).get_drawings()))
        self.assertEqual(images_before, len(self.pdf.page(4).get_image_info(xrefs=True)))

    def test_page6_end_to_end_edit_expand_undo_save_reopen(self):
        page = self.pdf.page(5)
        f1, n1 = core.paragraph_at(page, _find_run(page, "A documentação encaminhada"))
        f2, n2 = core.paragraph_at(page, _find_run(page, "A revisão dos documentos"))
        self.assertIsNotNone(f1, n1)
        self.assertIsNotNone(f2, n2)
        self.assertEqual(len(f1.runs), 4)
        self.assertEqual(len(f2.runs), 3)

        # Preservar áreas de identificação e controle independente.
        ident_before = _region_text(page, (40, 115, 300, 195))
        ctrl_before = _region_text(page, (40, 720, 420, 770))

        # 1) Editar parágrafo F1
        f1_new = "A documentação encaminhada foi integralmente conferida e validada pela equipe responsável."
        self.pdf.replace_paragraph(5, f1, f1_new)

        # 2) Expandir linha F3
        page = self.pdf.page(5)
        f3 = _find_run(page, "Aguardando revisão final.")
        f3_expanded = "Revisão final em andamento.\nSegunda linha com detalhamento adicional."
        self.pdf.replace_text(5, f3, f3_expanded)

        # 3) Editar F3 novamente e desfazer essa última edição
        page = self.pdf.page(5)
        f3_line1 = _find_run(page, "Revisão final em andamento.")
        self.pdf.replace_text(5, f3_line1, "Revisão final concluída.")
        self.assertIn("Revisão final concluída.", self.pdf.page(5).get_text())
        self.pdf.undo()
        self.assertIn("Revisão final em andamento.", self.pdf.page(5).get_text())
        self.assertNotIn("Revisão final concluída.", self.pdf.page(5).get_text())

        # 4) Salvar em arquivo temporário e reabrir
        saved_path = self.out("integracao_salvo.pdf")
        self.pdf.save_as(saved_path)
        reopened = core.PdfDocument(saved_path)
        try:
            rpage = reopened.page(5)
            self.assertEqual(_region_text(rpage, (40, 245, 450, 325)), _norm(f1_new))
            self.assertEqual(_region_text(rpage, (40, 535, 500, 620)), _norm(f3_expanded))
            self.assertEqual(_region_text(rpage, (40, 115, 300, 195)), ident_before)
            self.assertEqual(_region_text(rpage, (40, 720, 420, 770)), ctrl_before)
        finally:
            reopened.close()


if __name__ == "__main__":
    unittest.main()
