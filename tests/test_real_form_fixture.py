"""Testes de integração obrigatórios com a fixture completa de 14 páginas (formulario_real_anonimizado.pdf)."""
import hashlib
import os
import pathlib
import shutil
import sys
import tempfile
import tkinter as tk
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import pymupdf

import editor_pdf
import pdf_core as core

FIXTURE_PATH = os.path.join(os.path.dirname(__file__), "fixtures", "formulario_real_anonimizado.pdf")


def _sha256(path):
    return hashlib.sha256(pathlib.Path(path).read_bytes()).hexdigest()


def _norm(text):
    return " ".join(text.split())


def _find_runs(page, predicate):
    return sorted(
        [r for r in core.text_runs(page) if predicate(r)],
        key=lambda r: (round(r.origin[1], 1), r.origin[0]),
    )


def _find_run(page, needle, min_y=0, max_y=1000):
    matches = _find_runs(page, lambda r: needle in r.text and min_y <= r.origin[1] <= max_y)
    if not matches:
        raise AssertionError(f"Trecho não encontrado na página: {needle!r}")
    return matches[0]


def _region_text(page, clip):
    return _norm(page.get_text(clip=pymupdf.Rect(clip)))


def _region_drawings(page, y0, y1):
    items = []
    for d in page.get_drawings():
        r = pymupdf.Rect(d["rect"]).normalize()
        if r.y1 >= y0 and r.y0 <= y1:
            items.append((tuple(round(v, 2) for v in r), d.get("color"), d.get("fill")))
    return items


class RealFormFixtureTests(unittest.TestCase):
    def setUp(self):
        if not os.path.isfile(FIXTURE_PATH):
            self.fail(f"Fixture obrigatória ausente: {FIXTURE_PATH}")
        self.fixture_hash_before = _sha256(FIXTURE_PATH)
        self.tmp = tempfile.TemporaryDirectory()
        self.work_path = os.path.join(self.tmp.name, "formulario_copia.pdf")
        shutil.copy2(FIXTURE_PATH, self.work_path)
        self.pdf = core.PdfDocument(self.work_path)

    def tearDown(self):
        self.pdf.close()
        self.assertEqual(self.fixture_hash_before, _sha256(FIXTURE_PATH))
        self.tmp.cleanup()

    def _fresh_copy(self, name):
        copy_path = os.path.join(self.tmp.name, name)
        shutil.copy2(FIXTURE_PATH, copy_path)
        return core.PdfDocument(copy_path)

    def out(self, name="saida_real.pdf"):
        return os.path.join(self.tmp.name, name)

    # ---------- Página 1: reprodução prioritária ----------

    def test_page1_target_selection_and_multiline_cell_area(self):
        page = self.pdf.page(0)
        self.assertAlmostEqual(page.rect.width, 612.0, delta=0.5)
        self.assertAlmostEqual(page.rect.height, 792.0, delta=0.5)
        self.assertEqual(list(page.widgets() or []), [])

        runs = core.text_runs(page)
        target = _find_run(page, "Referência da Proposta/Consulta:", min_y=305, max_y=325)
        clicked = core.run_at(
            page,
            runs,
            (target.bbox[0] + target.bbox[2]) / 2,
            (target.bbox[1] + target.bbox[3]) / 2,
        )
        self.assertEqual(clicked, target)
        self.assertAlmostEqual(target.size, 9.0, delta=0.2)

        paragraph, notice = core.paragraph_at(page, target)
        self.assertIsNone(paragraph)
        self.assertEqual(notice, "")

        left, right, line_height, bottom, _obs, reason = core._local_area(page, target)
        self.assertAlmostEqual(left, target.origin[0], delta=0.5)
        self.assertGreater(right, 560.0)
        self.assertLess(right, 575.38)
        self.assertLess(bottom, 345.28)
        self.assertGreaterEqual(bottom - target.origin[1], line_height * 2)
        self.assertEqual(reason, "element")

    def test_page1_long_text_with_spaces_wraps_inside_cell(self):
        page = self.pdf.page(0)
        target = _find_run(page, "Referência da Proposta/Consulta:", min_y=305, max_y=325)
        borders_before = _region_drawings(page, 305.0, 348.0)
        above_before = _region_text(page, (50, 234, 575, 305))
        below_before = _region_text(page, (50, 346, 575, 399))

        long_text = (
            "Referência da Proposta/Consulta: Esta proposta contempla serviços administrativos, "
            "conferência de registros, organização de documentos, controle de prazos e acompanhamento "
            "técnico conforme as condições definidas no procedimento de teste operacional."
        )
        result = self.pdf.replace_text(0, target, long_text)
        self.assertFalse(result.shrunk)

        page = self.pdf.page(0)
        cell_runs = _find_runs(page, lambda r: 306.0 <= r.origin[1] <= 345.0)
        self.assertGreaterEqual(len(cell_runs), 2)
        for row in cell_runs:
            self.assertAlmostEqual(row.size, 9.0, delta=0.15)
            self.assertGreaterEqual(row.bbox[0], 51.23)
            self.assertLessEqual(row.bbox[2], 575.38 - 1.5)
            self.assertLessEqual(row.bbox[3], 345.28 - 1.0)
        self.assertAlmostEqual(cell_runs[0].origin[0], target.origin[0], delta=0.5)
        self.assertAlmostEqual(cell_runs[0].origin[1], target.origin[1], delta=0.5)
        self.assertEqual(_region_text(page, (52, 306, 575, 345)), _norm(long_text))
        self.assertEqual(borders_before, _region_drawings(page, 305.0, 348.0))
        self.assertEqual(above_before, _region_text(page, (50, 234, 575, 305)))
        self.assertEqual(below_before, _region_text(page, (50, 346, 575, 399)))

        # Reedição do campo expandido, desfazer e salvar/reabrir.
        first_line = cell_runs[0]
        self.pdf.replace_text(0, first_line, "Referência da Proposta/Consulta: Revisão 2")
        self.assertIn("Revisão 2", self.pdf.page(0).get_text())
        self.pdf.undo()
        self.assertEqual(_region_text(self.pdf.page(0), (52, 306, 575, 345)), _norm(long_text))

        saved = self.out("p1_espacos.pdf")
        self.pdf.save_as(saved)
        reopened = core.PdfDocument(saved)
        try:
            self.assertEqual(_region_text(reopened.page(0), (52, 306, 575, 345)), _norm(long_text))
            self.assertEqual(borders_before, _region_drawings(reopened.page(0), 305.0, 348.0))
        finally:
            reopened.close()

    def test_page1_continuous_sequence_without_spaces_wraps_without_hyphens(self):
        pdf = self._fresh_copy("p1_sem_espacos.pdf")
        try:
            page = pdf.page(0)
            target = _find_run(page, "Referência da Proposta/Consulta:", min_y=305, max_y=325)
            borders_before = _region_drawings(page, 305.0, 348.0)
            below_before = _region_text(page, (50, 346, 575, 399))

            seq = "s" * 180
            new_text = "Referência da Proposta/Consulta: " + seq
            result = pdf.replace_text(0, target, new_text)
            self.assertFalse(result.shrunk)

            page = pdf.page(0)
            cell_runs = _find_runs(page, lambda r: 306.0 <= r.origin[1] <= 345.0)
            self.assertGreaterEqual(len(cell_runs), 2)
            for row in cell_runs:
                self.assertAlmostEqual(row.size, 9.0, delta=0.15)
                self.assertGreaterEqual(row.bbox[0], 51.23)
                self.assertLessEqual(row.bbox[2], 575.38 - 1.5)
                self.assertLessEqual(row.bbox[3], 345.28 - 1.0)
            extracted_raw = page.get_text(clip=pymupdf.Rect(52, 306, 575, 345))
            self.assertNotIn("-", extracted_raw.split(":", 1)[1])
            self.assertEqual("".join(extracted_raw.split()), "".join(new_text.split()))
            self.assertEqual(extracted_raw.count("s"), 180 + "Referência da Proposta/Consulta:".count("s"))
            self.assertEqual(borders_before, _region_drawings(page, 305.0, 348.0))
            self.assertEqual(below_before, _region_text(page, (50, 346, 575, 399)))
        finally:
            pdf.close()

    def test_page1_overflow_refused_preserving_state(self):
        pdf = self._fresh_copy("p1_overflow.pdf")
        try:
            page = pdf.page(0)
            target = _find_run(page, "Referência da Proposta/Consulta:", min_y=305, max_y=325)
            before_text = page.get_text()
            before_pixels = page.get_pixmap().samples
            before_drawings = _region_drawings(page, 305.0, 348.0)

            with self.assertRaisesRegex(ValueError, "não cabe"):
                pdf.replace_text(0, target, "Referência da Proposta/Consulta: " + "s" * 1000)

            self.assertFalse(pdf.modified)
            self.assertFalse(pdf.can_undo)
            self.assertEqual(before_text, pdf.page(0).get_text())
            self.assertEqual(before_pixels, pdf.page(0).get_pixmap().samples)
            self.assertEqual(before_drawings, _region_drawings(pdf.page(0), 305.0, 348.0))
        finally:
            pdf.close()

    def test_page1_description_of_functions_and_contacts_preserved(self):
        page = self.pdf.page(0)
        contacts_before = _region_text(page, (50, 346, 575, 495))
        desc_line = _find_run(page, "b) Organização de registros", min_y=270, max_y=300)
        res = self.pdf.replace_text(0, desc_line, "b) Organização de registros e conferência documental.")
        self.assertFalse(res.shrunk)
        page = self.pdf.page(0)
        self.assertIn("conferência documental.", page.get_text())
        self.assertEqual(contacts_before, _region_text(page, (50, 346, 575, 495)))

    def test_page1_ui_modal_status_no_shrink_and_draft_preserved_on_refusal(self):
        root = tk.Tk()
        app = editor_pdf.App(root)
        try:
            root.geometry("1100x760+20+20")
            root.update_idletasks()
            root.update()
            app.open_path(self.work_path)
            root.update_idletasks()
            root.update()

            page = app.pdf.page(0)
            target = _find_run(page, "Referência da Proposta/Consulta:", min_y=305, max_y=325)
            cx = (target.bbox[0] + target.bbox[2]) / 2
            cy = (target.bbox[1] + target.bbox[3]) / 2

            # 1) Recusa por overflow deve preservar rascunho e documento.
            drafts = []

            class OverflowAttempt:
                supports_retry = True
                color = target.color
                result = "Referência da Proposta/Consulta: " + "s" * 1000

                def set_draft(self, text, scope=None):
                    drafts.append((text, scope))

            class CancelAttempt:
                supports_retry = True
                color = target.color
                result = None

                def set_draft(self, text, scope=None):
                    drafts.append((text, scope))

            with mock.patch.object(editor_pdf, "TextDialog", side_effect=[OverflowAttempt(), CancelAttempt()]), \
                    mock.patch.object(root, "wait_window"), \
                    mock.patch.object(editor_pdf.messagebox, "showerror") as err:
                app.edit_text_at(cx, cy)
            err.assert_called_once()
            self.assertEqual(drafts, [("Referência da Proposta/Consulta: " + "s" * 1000, "line")])
            self.assertFalse(app.pdf.modified)

            # 2) Sucesso com sequência longa sem espaços: sem mensagem de redução de fonte.
            class SuccessAttempt:
                supports_retry = True
                color = target.color
                result = "Referência da Proposta/Consulta: " + "s" * 180

                def __init__(self, _parent, _text, _color, paragraph=None, notice=""):
                    pass

            with mock.patch.object(editor_pdf, "TextDialog", SuccessAttempt), \
                    mock.patch.object(root, "wait_window"), \
                    mock.patch.object(editor_pdf.messagebox, "showerror") as err:
                app.edit_text_at(cx, cy)
            err.assert_not_called()
            status_msg = app.status.get()
            self.assertIn("Texto corrigido", status_msg)
            self.assertNotIn("reduzida", status_msg.lower())
            self.assertTrue(app.pdf.modified)
        finally:
            app.close_document()
            if app.resize_job:
                root.after_cancel(app.resize_job)
            root.destroy()

    # ---------- Cobertura obrigatória de todas as 14 páginas ----------

    def test_page2_multicolumn_table_edit_and_overflow_refusal(self):
        page = self.pdf.page(1)
        target = _find_run(page, "Trabalho elétrico ao vivo", min_y=335, max_y=355)
        col2_before = _region_text(page, (230, 335, 360, 365))
        col3_before = _region_text(page, (370, 335, 570, 365))

        # Edição compatível com a célula preserva colunas adjacentes.
        res = self.pdf.replace_text(1, target, "Trabalho elétrico ativo")
        self.assertFalse(res.shrunk)
        page = self.pdf.page(1)
        self.assertIn("Trabalho elétrico ativo", page.get_text())
        self.assertEqual(col2_before, _region_text(page, (230, 335, 360, 365)))
        self.assertEqual(col3_before, _region_text(page, (370, 335, 570, 365)))

        # Texto que excede a célula deve ser recusado sem alterar o documento.
        updated = _find_run(page, "Trabalho elétrico ativo", min_y=335, max_y=355)
        before_pixels = page.get_pixmap().samples
        with self.assertRaises(ValueError):
            self.pdf.replace_text(1, updated, "Trabalho elétrico ao vivo " + "x" * 120)
        self.assertEqual(before_pixels, self.pdf.page(1).get_pixmap().samples)

    def test_page3_question6_reflow_and_question7_preservation(self):
        page = self.pdf.page(2)
        q6_run = _find_run(page, "6) A presença", min_y=140, max_y=165)
        q6_para, notice = core.paragraph_at(page, q6_run)
        self.assertIsNotNone(q6_para, notice)
        self.assertEqual(len(q6_para.runs), 2)
        self.assertNotIn("Sim", q6_para.text)
        self.assertNotIn("7)", q6_para.text)

        alts_before = _region_text(page, (125, 165, 250, 205))
        q7_before = _region_text(page, (50, 205, 575, 270))

        self.pdf.replace_paragraph(
            2,
            q6_para,
            "6) A presença do Contratante no local específico exige revisão de segurança do contrato.",
        )
        page = self.pdf.page(2)
        self.assertIn("exige revisão de segurança", page.get_text())
        self.assertEqual(alts_before, _region_text(page, (125, 165, 250, 205)))
        self.assertEqual(q7_before, _region_text(page, (50, 205, 575, 270)))

        # Edição localizada positiva na questão 7.
        q7_run = _find_run(page, "7) O projeto/obra", min_y=205, max_y=225)
        self.pdf.replace_text(2, q7_run, "7) O projeto/obra inclui atividades listadas abaixo?")
        self.assertIn("atividades listadas abaixo?", self.pdf.page(2).get_text())

    def test_page4_grid_cell_independence_and_overflow(self):
        page = self.pdf.page(3)
        target = _find_run(page, "Fraturamento hidráulico", min_y=175, max_y=195)
        col2_before = _region_text(page, (250, 180, 405, 205))
        col3_before = _region_text(page, (420, 180, 570, 205))

        res = self.pdf.replace_text(3, target, "Fraturamento revisado,")
        self.assertFalse(res.shrunk)
        page = self.pdf.page(3)
        edited = _find_run(page, "Fraturamento revisado,", min_y=175, max_y=195)
        self.assertAlmostEqual(edited.size, 9.0, delta=0.15)
        self.assertLessEqual(edited.bbox[2], 240.0)
        self.assertEqual(col2_before, _region_text(page, (250, 180, 405, 205)))
        self.assertEqual(col3_before, _region_text(page, (420, 180, 570, 205)))

        # Expansão que invadiria a linha abaixo na mesma célula deve ser recusada.
        with self.assertRaises(ValueError):
            self.pdf.replace_text(3, edited, "Fraturamento revisado\nSegunda linha invasora")

    def test_page5_bullet_item_localized_edit_and_tight_expansion_refusal(self):
        page = self.pdf.page(4)
        bullet_text = _find_run(page, "Descrição do projeto/obra", min_y=295, max_y=310)
        para, _ = core.paragraph_at(page, bullet_text)
        self.assertIsNone(para)
        next_item_before = _region_text(page, (75, 307, 575, 320))

        self.pdf.replace_text(4, bullet_text, "Descrição revisada do projeto/obra")
        page = self.pdf.page(4)
        self.assertIn("Descrição revisada do projeto/obra", page.get_text())
        self.assertEqual(next_item_before, _region_text(page, (75, 307, 575, 320)))

        updated = _find_run(page, "Descrição revisada", min_y=295, max_y=310)
        with self.assertRaises(ValueError):
            self.pdf.replace_text(4, updated, "Linha 1\nLinha 2 sem espaço vertical disponível")

    def test_page6_large_box_positive_expansion(self):
        page = self.pdf.page(5)
        target = _find_run(page, "Realimentação:", min_y=260, max_y=285)
        next_q_before = _region_text(page, (40, 332, 582, 360))
        borders_before = _region_drawings(page, 250.0, 335.0)

        expanded = (
            "Realimentação: Avaliação preliminar concluída com registro de evidências técnicas, "
            "verificação de certificados vigentes e acompanhamento das recomendações aplicáveis "
            "para a etapa seguinte do processo."
        )
        res = self.pdf.replace_text(5, target, expanded)
        self.assertFalse(res.shrunk)
        page = self.pdf.page(5)
        box_runs = _find_runs(page, lambda r: 265.0 <= r.origin[1] <= 326.0)
        self.assertGreaterEqual(len(box_runs), 2)
        for row in box_runs:
            self.assertAlmostEqual(row.size, 9.0, delta=0.15)
            self.assertLessEqual(row.bbox[2], 582.78)
            self.assertLessEqual(row.bbox[3], 327.68)
        self.assertEqual(next_q_before, _region_text(page, (40, 332, 582, 360)))
        self.assertEqual(borders_before, _region_drawings(page, 250.0, 335.0))

    def test_page7_dense_metrics_table_edit_and_overflow(self):
        page = self.pdf.page(6)
        target = _find_run(page, "Casos com dias de folga", min_y=560, max_y=580)
        neighbor_before = _region_text(page, (55, 580, 360, 595))
        borders_before = _region_drawings(page, 560.0, 585.0)

        res = self.pdf.replace_text(6, target, "Casos com afastamento")
        self.assertFalse(res.shrunk)
        page = self.pdf.page(6)
        self.assertIn("Casos com afastamento", page.get_text())
        self.assertEqual(neighbor_before, _region_text(page, (55, 580, 360, 595)))
        self.assertEqual(borders_before, _region_drawings(page, 560.0, 585.0))

        updated = _find_run(page, "Casos com afastamento", min_y=560, max_y=580)
        with self.assertRaises(ValueError):
            self.pdf.replace_text(6, updated, "Casos com afastamento " + "m" * 160)

    def test_page8_table_continuation_preserves_formula(self):
        page = self.pdf.page(7)
        target = _find_run(page, "Casos com dias de folga", min_y=200, max_y=220)
        formula_before = _region_text(page, (100, 330, 420, 370))

        res = self.pdf.replace_text(7, target, "Casos com dias afastados")
        self.assertFalse(res.shrunk)
        page = self.pdf.page(7)
        self.assertIn("Casos com dias afastados", page.get_text())
        self.assertEqual(formula_before, _region_text(page, (100, 330, 420, 370)))

        updated = _find_run(page, "Casos com dias afastados", min_y=200, max_y=220)
        with self.assertRaises(ValueError):
            self.pdf.replace_text(7, updated, "Casos com dias afastados " + "k" * 160)

    def test_page9_rasterized_body_not_selectable_and_header_editable(self):
        page = self.pdf.page(8)
        imgs_before = page.get_image_info(xrefs=True)
        self.assertEqual(len(imgs_before), 1)
        runs = core.text_runs(page)
        body_runs = [r for r in runs if 138.0 <= r.origin[1] <= 700.0]
        self.assertEqual(body_runs, [])
        self.assertIsNone(core.run_at(page, runs, 300.0, 400.0))

        # Cabeçalho real continua editável sem alterar a imagem raster do corpo.
        body_clip = (36, 139, 582, 699)
        body_pixels_before = page.get_pixmap(clip=body_clip).samples
        header_run = _find_run(page, "Global HSE/SQ", min_y=80, max_y=115)
        self.pdf.replace_text(8, header_run, "Global SMS/SQ")
        page = self.pdf.page(8)
        self.assertIn("Global SMS/SQ", page.get_text())
        self.assertEqual(len(page.get_image_info(xrefs=True)), 1)
        self.assertEqual(body_pixels_before, page.get_pixmap(clip=body_clip).samples)

    def test_page10_hybrid_page_refuses_image_overlapped_text_and_edits_clean_header(self):
        page = self.pdf.page(9)
        imgs_before = len(page.get_image_info(xrefs=True))
        self.assertGreaterEqual(imgs_before, 20)

        # Trecho sobreposto a imagem raster no corpo deve ser recusado com preservação integral.
        overlapped = _find_run(page, "Representante Designado/HSE", min_y=190, max_y=215)
        pixels_before = page.get_pixmap().samples
        with self.assertRaisesRegex(ValueError, "imagem"):
            self.pdf.replace_text(9, overlapped, "Representante Atualizado")
        self.assertFalse(self.pdf.modified)
        self.assertEqual(pixels_before, self.pdf.page(9).get_pixmap().samples)
        self.assertEqual(imgs_before, len(self.pdf.page(9).get_image_info(xrefs=True)))

        # Trecho realmente editável (cabeçalho sem imagem sobreposta) funciona e preserva as imagens.
        header_run = _find_run(page, "Global HSE/SQ", min_y=80, max_y=115)
        self.pdf.replace_text(9, header_run, "Global SMS/SQ")
        page = self.pdf.page(9)
        self.assertIn("Global SMS/SQ", page.get_text())
        self.assertEqual(imgs_before, len(page.get_image_info(xrefs=True)))

    def test_page11_single_box_fit_and_height_overflow_refusal(self):
        page = self.pdf.page(10)
        target = _find_run(page, "Para uso interno", min_y=155, max_y=190)
        res = self.pdf.replace_text(10, target, "Para uso interno e conferência administrativa.")
        self.assertFalse(res.shrunk)
        page = self.pdf.page(10)
        updated = _find_run(page, "Para uso interno e conferência", min_y=155, max_y=190)
        self.assertAlmostEqual(updated.size, 9.0, delta=0.15)
        self.assertLessEqual(updated.bbox[3], 192.85)

        pixels_before = page.get_pixmap().samples
        with self.assertRaisesRegex(ValueError, "não cabe"):
            self.pdf.replace_text(10, updated, "Para uso interno " + "z" * 400)
        self.assertEqual(pixels_before, self.pdf.page(10).get_pixmap().samples)

    def test_page12_extensive_prose_reduce_and_expand(self):
        page = self.pdf.page(11)
        # Parágrafo homogêneo detectado na Seção C com espaço vertical livre abaixo.
        sec_c_run = _find_run(page, "trabalho/atividades e exposições", min_y=400, max_y=425)
        para, notice = core.paragraph_at(page, sec_c_run)
        self.assertIsNotNone(para, notice)
        self.assertEqual(len(para.runs), 2)

        sec_d_before = _region_text(page, (45, 435, 575, 460))
        self.pdf.replace_paragraph(11, para, "trabalho e atividades aplicáveis em revisão.")
        self.assertIn("atividades aplicáveis", self.pdf.page(11).get_text())
        self.assertEqual(sec_d_before, _region_text(self.pdf.page(11), (45, 435, 575, 460)))

        # Desfaz e expande o mesmo parágrafo dentro do espaço vertical livre acima da Seção D.
        self.pdf.undo()
        page = self.pdf.page(11)
        para_orig, _ = core.paragraph_at(page, _find_run(page, "trabalho/atividades e exposições", 400, 425))
        expanded_p = (
            para_orig.text
            + " Incluindo conferência complementar das atividades, riscos operacionais e controles documentais."
        )
        self.pdf.replace_paragraph(11, para_orig, expanded_p)
        self.assertIn("controles documentais.", self.pdf.page(11).get_text())
        self.assertEqual(sec_d_before, _region_text(self.pdf.page(11), (45, 435, 575, 460)))

        # Também testa edição localizada no bloco inicial "Este questionário foi elaborado".
        intro = _find_run(self.pdf.page(11), "Este questionário foi elaborado", min_y=140, max_y=160)
        self.pdf.replace_text(11, intro, "Este questionário foi elaborado para avaliar requisitos de SMS.")
        self.assertIn("avaliar requisitos de SMS.", self.pdf.page(11).get_text())

    def test_page13_mixed_styles_preserved_and_no_links(self):
        page = self.pdf.page(12)
        self.assertEqual(page.get_links(), [])

        norma = _find_run(page, "NORMA-TESTE-000", min_y=160, max_y=180)
        para, notice = core.paragraph_at(page, norma)
        self.assertIsNone(para)
        self.assertIn("estilos mistos", notice.lower())
        original_color = norma.color
        neighbor_before = _region_text(page, (305, 160, 460, 180))

        self.pdf.replace_text(12, norma, "NORMA-TESTE-001")
        page = self.pdf.page(12)
        updated = _find_run(page, "NORMA-TESTE-001", min_y=160, max_y=180)
        self.assertEqual(updated.color, original_color)
        self.assertEqual(neighbor_before, _region_text(page, (305, 160, 460, 180)))
        self.assertEqual(page.get_links(), [])

    def test_page14_history_table_edit_and_short_cell_overflow(self):
        page = self.pdf.page(13)
        reviewer = _find_run(page, "Revisor A", min_y=295, max_y=315)
        desc = _find_run(page, "Revisão administrativa: somente alterações", min_y=295, max_y=315)
        row_below_before = _region_text(page, (50, 330, 575, 375))
        borders_before = _region_drawings(page, 290.0, 325.0)

        self.pdf.replace_text(13, reviewer, "Revisor X")
        page = self.pdf.page(13)
        desc = _find_run(page, "Revisão administrativa: somente alterações", min_y=295, max_y=315)
        self.pdf.replace_text(13, desc, "Revisão administrativa: ajustes pontuais.")
        page = self.pdf.page(13)
        self.assertIn("Revisor X", page.get_text())
        self.assertIn("ajustes pontuais.", page.get_text())
        self.assertEqual(row_below_before, _region_text(page, (50, 330, 575, 375)))
        self.assertEqual(borders_before, _region_drawings(page, 290.0, 325.0))

        # Overflow em célula curta de número de revisão deve ser recusado.
        short_cell = _find_run(page, "10", min_y=205, max_y=225)
        with self.assertRaises(ValueError):
            self.pdf.replace_text(13, short_cell, "10 " + "9" * 60)

    # ---------- Teste transversal de integração (14 páginas) ----------

    def test_cross_page_navigation_edits_undo_save_reopen_and_integrity(self):
        self.assertEqual(len(self.pdf), 14)
        unedited_indexes = [i for i in range(14) if i not in (0, 5, 13)]
        unedited_snapshots = {}
        for idx in range(14):
            p = self.pdf.page(idx)
            self.assertAlmostEqual(p.rect.width, 612.0, delta=0.5)
            self.assertAlmostEqual(p.rect.height, 792.0, delta=0.5)
            self.assertEqual(p.rotation, 0)
            if idx in unedited_indexes:
                unedited_snapshots[idx] = (
                    _norm(p.get_text()),
                    len(p.get_image_info(xrefs=True)),
                    len(p.get_drawings()),
                )

        # Navegação na interface (início, meio e fim).
        root = tk.Tk()
        app = editor_pdf.App(root)
        try:
            root.geometry("1100x760+20+20")
            root.update_idletasks()
            app.open_path(self.work_path)
            self.assertEqual(len(app.pdf), 14)
            self.assertEqual(app.current, 0)
            app.go_to(6)
            self.assertEqual(app.current, 6)
            app.go_to(13)
            self.assertEqual(app.current, 13)
            app.go_to(0)
            self.assertEqual(app.current, 0)
        finally:
            app.close_document()
            if app.resize_job:
                root.after_cancel(app.resize_job)
            root.destroy()

        # Edições em páginas não consecutivas (1, 6 e 14) + undo na ordem inversa.
        p1_target = _find_run(self.pdf.page(0), "Referência da Proposta/Consulta:", min_y=305, max_y=325)
        p1_text = "Referência da Proposta/Consulta: Teste transversal com quebra automática dentro da célula " + "s" * 90
        self.pdf.replace_text(0, p1_target, p1_text)

        p6_target = _find_run(self.pdf.page(5), "Realimentação:", min_y=260, max_y=285)
        p6_text = "Realimentação: Conferência transversal concluída sem alterações estruturais na tabela."
        self.pdf.replace_text(5, p6_target, p6_text)

        p14_target = _find_run(self.pdf.page(13), "Revisor A", min_y=295, max_y=315)
        self.pdf.replace_text(13, p14_target, "Revisor Z")

        # Undo na ordem correta: 14 -> 6 -> 1.
        self.pdf.undo()
        self.assertNotIn("Revisor Z", self.pdf.page(13).get_text())
        self.assertIn("Conferência transversal", self.pdf.page(5).get_text())
        self.pdf.undo()
        self.assertNotIn("Conferência transversal", self.pdf.page(5).get_text())
        self.assertIn("Teste transversal", self.pdf.page(0).get_text())
        self.pdf.undo()
        self.assertFalse(self.pdf.modified)

        # Reaplicar, salvar como novo PDF temporário, fechar e reabrir.
        self.pdf.replace_text(0, _find_run(self.pdf.page(0), "Referência da Proposta/Consulta:", 305, 325), p1_text)
        self.pdf.replace_text(5, _find_run(self.pdf.page(5), "Realimentação:", 260, 285), p6_text)
        self.pdf.replace_text(13, _find_run(self.pdf.page(13), "Revisor A", 295, 315), "Revisor Z")

        saved_path = self.out("transversal_14p.pdf")
        self.pdf.save_as(saved_path)
        reopened = core.PdfDocument(saved_path)
        try:
            self.assertEqual(len(reopened), 14)
            self.assertEqual("".join(_region_text(reopened.page(0), (52, 306, 575, 345)).split()), "".join(p1_text.split()))
            self.assertIn("Conferência transversal", reopened.page(5).get_text())
            self.assertIn("Revisor Z", reopened.page(13).get_text())
            for idx in unedited_indexes:
                rp = reopened.page(idx)
                self.assertEqual(
                    (_norm(rp.get_text()), len(rp.get_image_info(xrefs=True)), len(rp.get_drawings())),
                    unedited_snapshots[idx],
                    f"Página não editada {idx + 1} divergiu após salvar/reabrir",
                )
        finally:
            reopened.close()


if __name__ == "__main__":
    unittest.main()
