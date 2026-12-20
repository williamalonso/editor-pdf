"""Regressões sintéticas V5: validação estrita de extração com vizinhos próximos e rollback."""
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import pymupdf

import pdf_core as core


def _norm(text):
    return " ".join(text.split())


class ExtractionIntegrityTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()

    def tearDown(self):
        self.tmp.cleanup()

    def _make_tight_neighbor_pdf(self, name, embedded_subset=False):
        """Cria PDF sintético com linha imediatamente acima do parágrafo (entrelinha 12,0 pt).

        Com Helvetica/CJK em 9 pt (ascender ~9,68 pt, descender ~2,72 pt), a linha acima em y=188,0
        mantém sobreposição de bbox <= 0,40 pt (abaixo do limiar de 1,0 pt de paragraph_at), mas
        ainda é interceptada por min_top (~187,75) no clip de validação de _draw_paragraph.
        """
        path = os.path.join(self.tmp.name, name)
        with pymupdf.open() as doc:
            page = doc.new_page(width=612, height=792)
            font_body = "Fixture" if embedded_subset else "helv"
            if embedded_subset:
                page.insert_font(fontname=font_body, fontbuffer=pymupdf.Font("cjk").buffer)
            # Linha acima com estilo distinto (não entra no parágrafo, mas intercepta min_top).
            page.insert_text(
                (67.2, 188.0),
                "Item superior independente com pontuação, acentuação e descendentes pqgy.",
                fontsize=8.85,
                fontname="hebo" if not embedded_subset else "helv",
            )
            # Parágrafo homogêneo de 2 linhas (9 pt, pitch 11,5 pt) com espaço livre abaixo.
            page.insert_text(
                (67.2, 200.0),
                "trabalho/atividades e exposições ocupacionais para conferência técnica",
                fontsize=9.0,
                fontname=font_body,
            )
            page.insert_text(
                (67.2, 211.5),
                "e consideração documental.",
                fontsize=9.0,
                fontname=font_body,
            )
            # Seção independente abaixo com espaço suficiente para expansão até 3 linhas.
            page.insert_text(
                (67.2, 245.0),
                "Seção seguinte completamente preservada.",
                fontsize=9.0,
                fontname="hebo" if not embedded_subset else "helv",
            )
            if embedded_subset:
                doc.subset_fonts()
            doc.save(path)
        return core.PdfDocument(path)

    def _find(self, page, needle):
        return next(r for r in core.text_runs(page) if needle in r.text)

    def test_paragraph_with_tight_upper_neighbor_reduce_expand_reedit_undo_save(self):
        pdf = self._make_tight_neighbor_pdf("vizinho_proximo.pdf", embedded_subset=False)
        try:
            page = pdf.page(0)
            upper_clip = (60, 178, 560, 191)
            lower_clip = (60, 236, 560, 252)
            upper_before = page.get_pixmap(clip=upper_clip).samples
            lower_before = page.get_pixmap(clip=lower_clip).samples

            target = self._find(page, "trabalho/atividades")
            para, notice = core.paragraph_at(page, target)
            self.assertIsNotNone(para, notice)
            self.assertEqual(len(para.runs), 2)
            self.assertNotIn("Item superior", para.text)

            # 1) Redução com acentos.
            reduced = "trabalho e atividades aplicáveis em revisão."
            res1 = pdf.replace_paragraph(0, para, reduced)
            self.assertFalse(res1.shrunk)
            page = pdf.page(0)
            self.assertIn(reduced, _norm(page.get_text()))
            self.assertEqual(upper_before, page.get_pixmap(clip=upper_clip).samples)
            self.assertEqual(lower_before, page.get_pixmap(clip=lower_clip).samples)

            # 2) Undo e expansão para 3 linhas dentro do espaço disponível.
            pdf.undo()
            page = pdf.page(0)
            para_orig, notice_orig = core.paragraph_at(page, self._find(page, "trabalho/atividades"))
            self.assertIsNotNone(para_orig, notice_orig)
            expanded = (
                "trabalho e atividades aplicáveis em revisão técnica, incluindo conferência "
                "documental, controle de exposições ocupacionais, registros de inspeção "
                "e validação final pela equipe responsável."
            )
            res2 = pdf.replace_paragraph(0, para_orig, expanded)
            self.assertFalse(res2.shrunk)
            page = pdf.page(0)
            para_runs = [r for r in core.text_runs(page) if 196.0 <= r.origin[1] <= 232.0]
            self.assertGreaterEqual(len(para_runs), 3)
            self.assertTrue(all(abs(r.size - 9.0) < 0.15 for r in para_runs))
            self.assertEqual(
                _norm(page.get_text(clip=pymupdf.Rect(65, 192, 550, 232))),
                _norm(expanded),
            )
            self.assertEqual(upper_before, page.get_pixmap(clip=upper_clip).samples)
            self.assertEqual(lower_before, page.get_pixmap(clip=lower_clip).samples)

            # 3) Reedição do parágrafo expandido, salvar como e reabrir.
            para_reedit, _ = core.paragraph_at(page, para_runs[0])
            self.assertIsNotNone(para_reedit)
            final_text = "trabalho e atividades revisadas com ação, café e órgão competente."
            pdf.replace_paragraph(0, para_reedit, final_text)
            out = os.path.join(self.tmp.name, "vizinho_salvo.pdf")
            pdf.save_as(out)
            reopened = core.PdfDocument(out)
            try:
                rpage = reopened.page(0)
                self.assertIn(final_text, _norm(rpage.get_text()))
                self.assertIn("Item superior independente", rpage.get_text())
                self.assertIn("Seção seguinte completamente preservada.", rpage.get_text())
            finally:
                reopened.close()
        finally:
            pdf.close()

    def test_paragraph_with_tight_upper_neighbor_embedded_subset_font(self):
        with mock.patch.object(core, "_system_font", return_value=None):
            pdf = self._make_tight_neighbor_pdf("vizinho_subset.pdf", embedded_subset=True)
            try:
                page = pdf.page(0)
                para, notice = core.paragraph_at(page, self._find(page, "trabalho/atividades"))
                self.assertIsNotNone(para, notice)
                new_text = "trabalho e atividades aplicáveis em revisão com acentuação."
                pdf.replace_paragraph(0, para, new_text)
                self.assertIn(new_text, _norm(pdf.page(0).get_text()))
                self.assertIn("Item superior independente", pdf.page(0).get_text())
            finally:
                pdf.close()

    def test_local_replace_with_tight_upper_neighbor_wraps_cleanly(self):
        path = os.path.join(self.tmp.name, "local_vizinho.pdf")
        with pymupdf.open() as doc:
            page = doc.new_page(width=612, height=792)
            page.insert_text((67.2, 188.0), "Rótulo superior próximo pqgy", fontsize=9.0, fontname="hebo")
            page.insert_text((67.2, 200.0), "Campo curto inicial", fontsize=9.0, fontname="helv")
            page.insert_text((67.2, 245.0), "Rodapé inferior intacto", fontsize=9.0, fontname="helv")
            doc.save(path)

        pdf = core.PdfDocument(path)
        try:
            page = pdf.page(0)
            # ROI cobre ascenders/baseline/descenders de y=188,0 (178..191) sem atingir o topo de y=200,0 (>=192).
            upper_clip = (60, 178, 300, 191)
            upper_before = page.get_pixmap(clip=upper_clip).samples
            upper_run_before = self._find(page, "Rótulo superior")
            run = self._find(page, "Campo curto inicial")
            long_text = (
                "Campo atualizado com acentuação, revisão e texto suficientemente extenso para quebrar "
                "em duas linhas preservando integralmente o rótulo superior próximo e o rodapé inferior."
            )
            res = pdf.replace_text(0, run, long_text)
            self.assertFalse(res.shrunk)
            page = pdf.page(0)
            rows = [r for r in core.text_runs(page) if 196.0 <= r.origin[1] <= 232.0]
            self.assertGreaterEqual(len(rows), 2)
            self.assertTrue(all(abs(r.size - 9.0) < 0.15 for r in rows))
            self.assertEqual(upper_before, page.get_pixmap(clip=upper_clip).samples)
            upper_run_after = self._find(page, "Rótulo superior")
            self.assertEqual(upper_run_after.text, upper_run_before.text)
            self.assertEqual(upper_run_after.origin, upper_run_before.origin)
            self.assertEqual(upper_run_after.font, upper_run_before.font)
            self.assertAlmostEqual(upper_run_after.size, upper_run_before.size, delta=0.05)
            self.assertIn("Rodapé inferior intacto", page.get_text())
        finally:
            pdf.close()

    def test_genuine_extraction_divergence_in_paragraph_rolls_back(self):
        cases = (
            ("dropped_char", lambda words: [(*w[:4], w[4][:-1], *w[5:]) if i == len(words) - 1 else w for i, w in enumerate(words)]),
            ("swapped_accent", lambda words: [(*w[:4], w[4].replace("á", "a"), *w[5:]) for w in words]),
            ("duplicated_word", lambda words: list(words) + [words[-1]]),
            ("merged_words", lambda words: [(*words[0][:4], words[0][4] + words[1][4], *words[0][5:])] + list(words[2:])),
        )
        for label, mutate in cases:
            with self.subTest(case=label):
                pdf = self._make_tight_neighbor_pdf(f"div_para_{label}.pdf")
                try:
                    page = pdf.page(0)
                    before_bytes = pdf.doc.tobytes(no_new_id=True)
                    before_pixels = page.get_pixmap().samples
                    para, notice = core.paragraph_at(page, self._find(page, "trabalho/atividades"))
                    self.assertIsNotNone(para, notice)
                    self.assertEqual(len(para.runs), 2)
                    real_get_text = pymupdf.Page.get_text
                    calls = {"n": 0}

                    def corrupted_get_text(self_page, *args, **kwargs):
                        result = real_get_text(self_page, *args, **kwargs)
                        if args and args[0] == "words" and "clip" in kwargs and self_page.parent is not None:
                            calls["n"] += 1
                            # 2ª chamada de words ocorre após insert_text no probe.
                            if calls["n"] == 2 and len(result) >= 2:
                                return mutate(result)
                        return result

                    with mock.patch.object(pymupdf.Page, "get_text", corrupted_get_text):
                        with self.assertRaisesRegex(ValueError, "texto extraído divergiu"):
                            pdf.replace_paragraph(0, para, "trabalho e atividades aplicáveis em revisão.")

                    self.assertGreaterEqual(calls["n"], 2)

                    self.assertFalse(pdf.modified)
                    self.assertFalse(pdf.can_undo)
                    self.assertEqual(before_bytes, pdf.doc.tobytes(no_new_id=True))
                    self.assertEqual(before_pixels, pdf.page(0).get_pixmap().samples)
                finally:
                    pdf.close()

    def test_genuine_extraction_divergence_in_local_replace_rolls_back(self):
        pdf = self._make_tight_neighbor_pdf("div_local.pdf")
        try:
            page = pdf.page(0)
            before_bytes = pdf.doc.tobytes(no_new_id=True)
            before_pixels = page.get_pixmap().samples
            run = self._find(page, "Seção seguinte")
            real_get_text = pymupdf.Page.get_text
            calls = {"n": 0}

            def corrupted_on_real_page(self_page, *args, **kwargs):
                result = real_get_text(self_page, *args, **kwargs)
                if args and args[0] == "words" and "clip" in kwargs:
                    calls["n"] += 1
                    # 1-2: probe; 3: before na página real; 4: after na página real.
                    if calls["n"] == 4 and result:
                        return list(result) + [result[-1]]
                return result

            with mock.patch.object(pymupdf.Page, "get_text", corrupted_on_real_page):
                with self.assertRaisesRegex(ValueError, "texto extraído divergiu"):
                    pdf.replace_text(0, run, "Seção seguinte atualizada com revisão.")

            self.assertGreaterEqual(calls["n"], 4)

            self.assertFalse(pdf.modified)
            self.assertFalse(pdf.can_undo)
            self.assertEqual(before_bytes, pdf.doc.tobytes(no_new_id=True))
            self.assertEqual(before_pixels, pdf.page(0).get_pixmap().samples)
        finally:
            pdf.close()

    def test_preexisting_neighbor_mutation_detected_and_rolled_back(self):
        pdf = self._make_tight_neighbor_pdf("div_vizinho.pdf")
        try:
            page = pdf.page(0)
            before_bytes = pdf.doc.tobytes(no_new_id=True)
            before_pixels = page.get_pixmap().samples
            para, notice = core.paragraph_at(page, self._find(page, "trabalho/atividades"))
            self.assertIsNotNone(para, notice)
            self.assertEqual(len(para.runs), 2)
            real_get_text = pymupdf.Page.get_text
            calls = {"n": 0}

            def drop_neighbor(self_page, *args, **kwargs):
                result = real_get_text(self_page, *args, **kwargs)
                if args and args[0] == "words" and "clip" in kwargs:
                    calls["n"] += 1
                    # 4ª chamada: after na página real; remove uma palavra pré-existente do vizinho.
                    if calls["n"] == 4:
                        return [w for w in result if w[4] != "Item"]
                return result

            with mock.patch.object(pymupdf.Page, "get_text", drop_neighbor):
                with self.assertRaisesRegex(ValueError, "alterou texto vizinho"):
                    pdf.replace_paragraph(0, para, "trabalho e atividades aplicáveis em revisão.")

            self.assertGreaterEqual(calls["n"], 4)

            self.assertFalse(pdf.modified)
            self.assertFalse(pdf.can_undo)
            self.assertEqual(before_bytes, pdf.doc.tobytes(no_new_id=True))
            self.assertEqual(before_pixels, pdf.page(0).get_pixmap().samples)
        finally:
            pdf.close()


if __name__ == "__main__":
    unittest.main()
