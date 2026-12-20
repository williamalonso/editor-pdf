"""Testes das operações em PDF. Executar na pasta do projeto: python -m unittest discover tests"""
import io
import os
import pathlib
import re
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import pymupdf
from PIL import Image

import pdf_core


def make_pdf(path, pages=3, rotation=0, fontname="helv"):
    doc = pymupdf.open()
    for number in range(pages):
        page = doc.new_page()
        page.insert_text((72, 100), f"Pagina {number + 1}", fontsize=14, fontname="hebo")
        page.insert_text((72, 130), "Valor total: 1.500 reais", fontsize=12, fontname=fontname)
        page.insert_text((72, 145), "Linha de baixo intacta", fontsize=12, fontname=fontname)
        page.set_rotation(rotation)
    doc.save(path)
    doc.close()


def split_png(size=(200, 100)):
    """Imagem com a esquerda vermelha e a direita azul, para conferir a orientação."""
    image = Image.new("RGBA", size, (255, 0, 0, 255))
    image.paste((0, 0, 255, 255), (size[0] // 2, 0, size[0], size[1]))
    buffer = io.BytesIO()
    image.save(buffer, "PNG")
    return buffer.getvalue()


def pixel(page, x, y):
    pix = page.get_pixmap(alpha=False)
    return pix.pixel(int(x), int(y))


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.tmp.name, "a.pdf")
        make_pdf(self.path)
        self.pdf = pdf_core.PdfDocument(self.path)

    def tearDown(self):
        self.pdf.close()
        self.tmp.cleanup()

    def out(self, name="saida.pdf"):
        return os.path.join(self.tmp.name, name)


class Pages(Base):
    def first_lines(self):
        return [self.pdf.page(i).get_text().splitlines()[0] for i in range(len(self.pdf))]

    def test_delete(self):
        self.pdf.delete_pages([0, 2])
        self.assertEqual(self.first_lines(), ["Pagina 2"])

    def test_cannot_delete_all(self):
        with self.assertRaises(ValueError):
            self.pdf.delete_pages([0, 1, 2])

    def test_reorder(self):
        self.pdf.reorder([2, 0, 1])
        self.assertEqual(self.first_lines(), ["Pagina 3", "Pagina 1", "Pagina 2"])

    def test_rotate(self):
        self.pdf.rotate_pages([1])
        self.assertEqual(self.pdf.page(1).rotation, 90)

    def test_merge(self):
        other_path = self.out("b.pdf")
        make_pdf(other_path, pages=2)
        other = pdf_core.open_pdf(other_path)
        self.pdf.merge([other])
        other.close()
        self.assertEqual(len(self.pdf), 5)

    def test_undo(self):
        self.pdf.delete_pages([0])
        self.pdf.undo()
        self.assertEqual(len(self.pdf), 3)
        self.assertFalse(self.pdf.modified)

    def test_save_never_overwrites_original(self):
        self.pdf.rotate_pages([0])
        with self.assertRaises(ValueError):
            self.pdf.save_as(self.path)
        self.pdf.save_as(self.out())
        self.assertEqual(pymupdf.open(self.path)[0].rotation, 0)
        self.assertEqual(pymupdf.open(self.out())[0].rotation, 90)


class TextEdit(Base):
    def find(self, page, needle):
        return next(r for r in pdf_core.text_runs(page) if needle in r.text)

    def test_replace_removes_old_text(self):
        page = self.pdf.page(0)
        run = self.find(page, "Valor total")
        self.pdf.replace_text(0, run, "Valor total: 2.750 reais com ção")
        self.pdf.save_as(self.out())
        text = pymupdf.open(self.out())[0].get_text()
        self.assertIn("2.750 reais com ção", text)
        self.assertNotIn("1.500", text)
        self.assertIn("Linha de baixo intacta", text)
        self.assertIn("Pagina 1", text)

    def test_keeps_position_and_size(self):
        page = self.pdf.page(0)
        run = self.find(page, "Valor total")
        self.pdf.replace_text(0, run, "Novo")
        new = self.find(self.pdf.page(0), "Novo")
        self.assertAlmostEqual(new.origin[0], run.origin[0], delta=0.1)
        self.assertAlmostEqual(new.origin[1], run.origin[1], delta=0.1)
        self.assertAlmostEqual(new.size, run.size, delta=0.1)

    def test_empty_text_deletes(self):
        self.pdf.replace_text(0, self.find(self.pdf.page(0), "Valor total"), "")
        self.assertNotIn("Valor total", self.pdf.page(0).get_text())

    def test_long_text_stays_on_page(self):
        # Palavra única maior que a largura disponível deve ser recusada sem encolher fonte.
        run = self.find(self.pdf.page(0), "Valor total")
        before = self.pdf.page(0).get_pixmap().samples
        with self.assertRaises(ValueError):
            self.pdf.replace_text(0, run, "x" * 300)
        self.assertFalse(self.pdf.modified)
        self.assertFalse(self.pdf.can_undo)
        self.assertEqual(before, self.pdf.page(0).get_pixmap().samples)

        # Texto longo com múltiplas palavras em área livre quebra automaticamente mantendo a fonte.
        doc = pymupdf.open()
        page = doc.new_page()
        page.insert_text((72, 130), "Linha curta original", fontsize=12, fontname="helv")
        path = self.out("reflow_local.pdf")
        doc.save(path)
        doc.close()
        pdf = pdf_core.PdfDocument(path)
        try:
            target = self.find(pdf.page(0), "Linha curta")
            long_text = " ".join(["palavra longa para testar quebra automática"] * 6)
            result = pdf.replace_text(0, target, long_text)
            self.assertFalse(result.shrunk)
            lines = pdf_core.text_runs(pdf.page(0))
            self.assertGreaterEqual(len(lines), 2)
            for line in lines:
                self.assertAlmostEqual(line.size, 12.0, delta=0.1)
                self.assertLessEqual(line.bbox[2], pdf.page(0).rect.x1)
            extracted = pdf.page(0).get_text()
            self.assertEqual("".join(long_text.split()), "".join(extracted.split()))
        finally:
            pdf.close()

    def test_neighbor_style_survives(self):
        doc = pymupdf.open()
        page = doc.new_page()
        writer = pymupdf.TextWriter(page.rect)
        writer.append((72, 100), "Nome: ", font=pymupdf.Font("hebo"), fontsize=12)
        writer.append(writer.last_point, "Maria", font=pymupdf.Font("helv"), fontsize=12)
        writer.write_text(page)
        path = self.out("estilos.pdf")
        doc.save(path)
        doc.close()
        pdf = pdf_core.PdfDocument(path)
        try:
            run = self.find(pdf.page(0), "Maria")
            self.assertNotIn("Nome", run.text)
            pdf.replace_text(0, run, "Joana")
            text = pdf.page(0).get_text()
            self.assertIn("Nome:", text)
            self.assertIn("Joana", text)
            self.assertNotIn("Maria", text)
        finally:
            pdf.close()

    def test_change_color_only(self):
        page = self.pdf.page(0)
        run = self.find(page, "Valor total")
        self.pdf.replace_text(0, run, run.text, 0xc8102e)
        new = self.find(self.pdf.page(0), "Valor total")
        self.assertEqual(new.text, run.text)
        self.assertEqual(new.color, 0xc8102e)
        self.assertEqual(self.find(self.pdf.page(0), "Linha de baixo").color, 0)

    def test_keeps_color_by_default(self):
        page = self.pdf.page(0)
        page.insert_text((72, 300), "Texto vermelho", color=(1, 0, 0), fontsize=12)
        self.pdf.replace_text(0, self.find(page, "vermelho"), "Texto corrigido")
        self.assertEqual(self.find(self.pdf.page(0), "corrigido").color, 0xff0000)

    def test_rotated_page_edit_and_click(self):
        path = self.out("girado.pdf")
        make_pdf(path, pages=1, rotation=90)
        pdf = pdf_core.PdfDocument(path)
        try:
            page = pdf.page(0)
            runs = pdf_core.text_runs(page)
            run = next(r for r in runs if "Valor" in r.text)
            shown = pdf_core.display_rect(page, run)
            self.assertTrue(page.rect.contains(shown))
            found = pdf_core.run_at(page, runs, (shown.x0 + shown.x1) / 2, (shown.y0 + shown.y1) / 2)
            self.assertEqual(found.text, run.text)
            pdf.replace_text(0, run, "Corrigido")
            self.assertEqual(pdf.page(0).rotation, 90)
            self.assertIn("Corrigido", pdf.page(0).get_text())
            self.assertNotIn("Valor", pdf.page(0).get_text())
        finally:
            pdf.close()

    def test_embedded_subset_font_fallback(self):
        doc = pymupdf.open()
        page = doc.new_page()
        font_path = os.path.join(pdf_core.FONTS_DIR, "consola.ttf")
        if not os.path.exists(font_path):
            self.skipTest("Consolas indisponível")
        page.insert_font(fontname="F0", fontfile=font_path)
        page.insert_text((72, 100), "Texto em Consolas", fontname="F0", fontsize=12)
        path = self.out("embutida.pdf")
        doc.save(path)
        doc.close()
        pdf = pdf_core.PdfDocument(path)
        try:
            pdf.replace_text(0, self.find(pdf.page(0), "Consolas"), "Texto Corrigido")
            pdf.save_as(self.out("embutida2.pdf"))
            self.assertIn("Texto Corrigido", pymupdf.open(self.out("embutida2.pdf"))[0].get_text())
        finally:
            pdf.close()

    def _open_single_line_pdf(self, name="single.pdf", y=130, color=(0, 0, 0), rotation=0, extra=None):
        doc = pymupdf.open()
        page = doc.new_page()
        page.insert_text((72, y), "Linha inicial simples", fontsize=12, fontname="helv", color=color)
        if extra:
            extra(page)
        page.set_rotation(rotation)
        path = self.out(name)
        doc.save(path)
        doc.close()
        return pdf_core.PdfDocument(path)

    def test_local_replace_wraps_into_two_lines(self):
        pdf = self._open_single_line_pdf("duas_linhas.pdf")
        try:
            run = self.find(pdf.page(0), "Linha inicial")
            new_text = ("Este texto localizado é maior que uma única linha na página A4 "
                        "e deve quebrar automaticamente em duas linhas mantendo o tamanho original.")
            result = pdf.replace_text(0, run, new_text)
            self.assertFalse(result.shrunk)
            lines = pdf_core.text_runs(pdf.page(0))
            self.assertEqual(len(lines), 2)
            self.assertTrue(all(abs(r.size - 12.0) < 0.1 for r in lines))
            self.assertEqual("".join(new_text.split()), "".join(pdf.page(0).get_text().split()))
        finally:
            pdf.close()

    def test_local_replace_wraps_into_three_or_more_lines(self):
        pdf = self._open_single_line_pdf("tres_ou_mais.pdf")
        try:
            run = self.find(pdf.page(0), "Linha inicial")
            new_text = (" ".join(["Conteúdo ampliado para recomposição automática em múltiplas linhas"] * 5))
            result = pdf.replace_text(0, run, new_text)
            self.assertFalse(result.shrunk)
            lines = pdf_core.text_runs(pdf.page(0))
            self.assertGreaterEqual(len(lines), 3)
            self.assertTrue(all(abs(r.size - 12.0) < 0.1 for r in lines))
            self.assertEqual("".join(new_text.split()), "".join(pdf.page(0).get_text().split()))
        finally:
            pdf.close()

    def test_local_replace_manual_line_breaks_and_word_wrap(self):
        pdf = self._open_single_line_pdf("quebra_manual.pdf")
        try:
            run = self.find(pdf.page(0), "Linha inicial")
            new_text = "Primeira linha com acentuação: ação e café.\nSegunda linha manual.\nTerceira linha final."
            result = pdf.replace_text(0, run, new_text)
            self.assertFalse(result.shrunk)
            lines = sorted(pdf_core.text_runs(pdf.page(0)), key=lambda r: r.origin[1])
            self.assertEqual(len(lines), 3)
            self.assertIn("ação e café", lines[0].text)
            self.assertIn("Segunda linha manual", lines[1].text)
            self.assertIn("Terceira linha final", lines[2].text)
        finally:
            pdf.close()

    def test_local_replace_preserves_font_size_position_and_color(self):
        pdf = self._open_single_line_pdf("cor_pos.pdf", color=(0.04, 0.24, 0.57))
        try:
            run = self.find(pdf.page(0), "Linha inicial")
            original_color = run.color
            new_text = "Primeira parte preservando cor e posição.\nSegunda parte abaixo."
            pdf.replace_text(0, run, new_text)
            lines = sorted(pdf_core.text_runs(pdf.page(0)), key=lambda r: r.origin[1])
            self.assertEqual(len(lines), 2)
            self.assertAlmostEqual(lines[0].origin[0], run.origin[0], delta=0.2)
            self.assertAlmostEqual(lines[0].origin[1], run.origin[1], delta=0.2)
            self.assertAlmostEqual(lines[1].origin[0], run.origin[0], delta=0.2)
            self.assertTrue(all(r.color == original_color and abs(r.size - 12.0) < 0.1 for r in lines))
        finally:
            pdf.close()

    def test_local_replace_rejects_when_no_vertical_space(self):
        # Em make_pdf há "Linha de baixo intacta" logo abaixo de "Valor total".
        run = self.find(self.pdf.page(0), "Valor total")
        before = self.pdf.page(0).get_pixmap().samples
        with self.assertRaisesRegex(ValueError, "não cabe antes do próximo elemento"):
            self.pdf.replace_text(0, run, "Linha um\nLinha dois que invadiria a linha abaixo")
        self.assertFalse(self.pdf.modified)
        self.assertFalse(self.pdf.can_undo)
        self.assertEqual(before, self.pdf.page(0).get_pixmap().samples)
        self.assertIn("Linha de baixo intacta", self.pdf.page(0).get_text())

    def test_local_replace_rejects_at_page_bottom_without_obstacle(self):
        # Sem obstáculo abaixo, a recusa deve apontar limite inferior da página e preservar estado.
        pdf = self._open_single_line_pdf("limite_pagina.pdf", y=818)
        try:
            run = self.find(pdf.page(0), "Linha inicial")
            before = pdf.page(0).get_pixmap().samples
            with self.assertRaisesRegex(ValueError, "margem inferior da página"):
                pdf.replace_text(0, run, "Primeira linha\nSegunda linha além da margem inferior")
            self.assertFalse(pdf.modified)
            self.assertFalse(pdf.can_undo)
            self.assertEqual(before, pdf.page(0).get_pixmap().samples)
            self.assertIn("Linha inicial simples", pdf.page(0).get_text())
        finally:
            pdf.close()

    def test_local_replace_respects_thick_degenerate_stroke(self):
        # Traço horizontal com espessura não nula e bbox degenerada (y0 == y1).
        def add_thick_line(page):
            page.draw_line((60, 142), (500, 142), width=8.0)

        pdf = self._open_single_line_pdf("traco_espesso.pdf", extra=add_thick_line)
        try:
            run = self.find(pdf.page(0), "Linha inicial")
            before = pdf.page(0).get_pixmap().samples
            with self.assertRaisesRegex(ValueError, "não cabe"):
                pdf.replace_text(0, run, "Linha um\nLinha dois sobre traço espesso")
            self.assertFalse(pdf.modified)
            self.assertFalse(pdf.can_undo)
            self.assertEqual(before, pdf.page(0).get_pixmap().samples)
        finally:
            pdf.close()

    def test_local_replace_allows_single_line_above_graphic(self):
        # Caso positivo: linha única sem colisão com o traço gráfico abaixo.
        def add_line(page):
            page.draw_line((60, 148), (500, 148), width=1.0)

        pdf = self._open_single_line_pdf("traco_livre.pdf", extra=add_line)
        try:
            run = self.find(pdf.page(0), "Linha inicial")
            pdf.replace_text(0, run, "Linha atualizada sem colidir")
            self.assertIn("Linha atualizada sem colidir", pdf.page(0).get_text())
            self.assertNotIn("Linha inicial simples", pdf.page(0).get_text())
        finally:
            pdf.close()

    def test_local_replace_respects_adjacent_fields_images_and_graphics(self):
        # Obstáculo à direita (campo adjacente), imagem abaixo e linha gráfica abaixo.
        for kind in ("adjacent_field", "image_below", "graphic_below"):
            with self.subTest(kind=kind):
                def add_obstacle(page):
                    if kind == "adjacent_field":
                        page.insert_text((260, 130), "Coluna 2 intacta", fontsize=12, fontname="helv")
                    elif kind == "image_below":
                        page.insert_image((72, 136, 300, 200), stream=split_png())
                    else:
                        page.draw_line((60, 136), (500, 136))

                pdf = self._open_single_line_pdf(f"obs_{kind}.pdf", extra=add_obstacle)
                try:
                    run = self.find(pdf.page(0), "Linha inicial")
                    if kind == "adjacent_field":
                        # Deve quebrar antes de x=260 sem invadir "Coluna 2 intacta".
                        pdf.replace_text(0, run, "Texto que precisa quebrar antes da coluna ao lado")
                        lines = [r for r in pdf_core.text_runs(pdf.page(0)) if "Coluna 2" not in r.text]
                        self.assertGreaterEqual(len(lines), 2)
                        self.assertTrue(all(r.bbox[2] < 260 for r in lines))
                        self.assertIn("Coluna 2 intacta", pdf.page(0).get_text())
                    else:
                        before = pdf.page(0).get_pixmap().samples
                        with self.assertRaises(ValueError):
                            pdf.replace_text(0, run, "Primeira linha\nSegunda linha sobre obstáculo")
                        self.assertEqual(before, pdf.page(0).get_pixmap().samples)
                        self.assertFalse(pdf.modified)
                finally:
                    pdf.close()

    def test_local_replace_successive_edits_save_reopen_and_undo(self):
        pdf = self._open_single_line_pdf("sucessivas.pdf")
        try:
            run = self.find(pdf.page(0), "Linha inicial")
            before = pdf.page(0).get_pixmap().samples
            text1 = "Primeira edição com quebra manual.\nSegunda linha com acento e cedilha: ação."
            pdf.replace_text(0, run, text1)
            out = self.out("sucessivas_salvo.pdf")
            pdf.save_as(out)
            reopened = pdf_core.PdfDocument(out)
            try:
                extracted = reopened.page(0).get_text()
                self.assertEqual("".join(text1.split()), "".join(extracted.split()))
            finally:
                reopened.close()
            # Segunda edição na primeira linha gerada e depois desfazer.
            first_line = sorted(pdf_core.text_runs(pdf.page(0)), key=lambda r: r.origin[1])[0]
            pdf.replace_text(0, first_line, "Primeira linha ajustada novamente.")
            self.assertIn("ajustada novamente", pdf.page(0).get_text())
            pdf.undo()
            self.assertIn("Primeira edição", pdf.page(0).get_text())
            pdf.undo()
            self.assertEqual(before, pdf.page(0).get_pixmap().samples)
            self.assertFalse(pdf.modified)
        finally:
            pdf.close()

    def test_local_replace_multiline_on_rotated_page(self):
        pdf = self._open_single_line_pdf("rotacionado_multi.pdf", rotation=90)
        try:
            run = self.find(pdf.page(0), "Linha inicial")
            text = "Texto em página girada.\nCom segunda linha preservando rotação."
            pdf.replace_text(0, run, text)
            self.assertEqual(pdf.page(0).rotation, 90)
            extracted = pdf.page(0).get_text()
            self.assertEqual("".join(text.split()), "".join(extracted.split()))
        finally:
            pdf.close()

    def test_local_multiline_with_protected_pdf_and_subset_font(self):
        doc = pymupdf.open()
        page = doc.new_page()
        page.insert_font(fontname="Fixture", fontbuffer=pymupdf.Font("cjk").buffer)
        page.insert_text((72, 130), "Campo protegido inicial", fontname="Fixture", fontsize=12)
        doc.subset_fonts()
        protected = self.out("protegido_multi.pdf")
        doc.save(protected, encryption=pymupdf.PDF_ENCRYPT_AES_256,
                 owner_pw="owner", user_pw="reader", permissions=pymupdf.PDF_PERM_PRINT)
        doc.close()
        pdf = pdf_core.PdfDocument(protected, "reader")
        try:
            with mock.patch.object(pdf_core, "_system_font", return_value=None):
                run = self.find(pdf.page(0), "Campo protegido")
                text = "Campo protegido corrigido em duas linhas.\nSegunda linha com ação e café."
                pdf.replace_text(0, run, text)
                out = self.out("protegido_multi_out.pdf")
                pdf.save_as(out)
            with pymupdf.open(out) as saved:
                self.assertTrue(saved.needs_pass)
                self.assertTrue(saved.authenticate("reader"))
                self.assertEqual("".join(text.split()), "".join(saved[0].get_text().split()))
        finally:
            pdf.close()


class FontNames(unittest.TestCase):
    def test_family_variants(self):
        cases = {
            "Calibri Regular": "calibri",
            "Calibri-Bold": "calibri",
            "ABCDEF+Calibri Bold Italic": "calibri",
            "ArialMT": "arial",
            "Arial-BoldMT": "arial",
            "TimesNewRomanPSMT": "timesnewroman",
            "TimesNewRomanPS-BoldItalicMT": "timesnewroman",
            "Times New Roman Regular": "timesnewroman",
        }
        for name, family in cases.items():
            with self.subTest(name=name):
                self.assertEqual(pdf_core._family(name), family)

    def test_family_beats_incorrect_serif_flag(self):
        for name, expected in (("AAAAAA+DejaVuSans", "arial"),
                               ("DejaVuSerif", "timesnewroman"),
                               ("NimbusSans-Regular", "arial"),
                               ("DejaVuSansMono", "couriernew")):
            run = pdf_core.TextRun("A", (0, 0, 20, 20), (0, 15), name, 12, 0, 4)
            self.assertEqual(pdf_core._fallback_family(run), expected)


class TextIntegrity(Base):
    """Fixtures livres do próprio MuPDF; sem fontes do Windows ou PDFs externos."""

    def fixture(self, simple=False, subset=True):
        self.pdf.close()
        with pymupdf.open() as doc:
            page = doc.new_page()
            # Droid Sans Fallback é TrueType distribuída com MuPDF.
            page.insert_font(fontname="Fixture", fontbuffer=pymupdf.Font("cjk").buffer,
                             set_simple=simple)
            page.insert_text((72, 100), "Nome: Maria Silva", fontname="Fixture", fontsize=12)
            page.insert_text((72, 125), "CPF: 123.456.789-00", fontname="Fixture", fontsize=12)
            page.insert_text((72, 150), "Vizinho intacto", fontsize=12)
            page.draw_line((60, 160), (350, 160))
            page.insert_image((300, 250, 400, 300), stream=split_png())
            doc.new_page().insert_text((72, 100), "Outra pagina")
            if subset:
                doc.subset_fonts()
            doc.save(self.path)
        self.pdf = pdf_core.PdfDocument(self.path)

    def find(self, needle):
        return next(r for r in pdf_core.text_runs(self.pdf.page(0)) if needle in r.text)

    def assert_rendered(self, text, font=None):
        """Compara pixels com escrita independente via TextWriter + Font."""
        run = self.find(text)
        page = self.pdf.page(0)
        if font is None:
            font, _, _ = pdf_core._resolve_font(self.pdf.doc, page, run, text)
        with pymupdf.open() as reference:
            ref = reference.new_page(width=page.rect.width, height=page.rect.height)
            writer = pymupdf.TextWriter(ref.rect)
            x = run.origin[0]
            for piece in re.findall(r"\s+|\S+", text):
                if not piece.isspace():
                    writer.append((x, run.origin[1]), piece, font=font, fontsize=run.size)
                x += font.text_length(piece, fontsize=run.size)
            writer.write_text(ref, color=pymupdf.sRGB_to_pdf(run.color))
            clip = (run.origin[0] - 2, run.origin[1] - run.size * 1.5,
                    x + 2, run.origin[1] + run.size * .5)
            actual = page.get_pixmap(clip=clip, colorspace=pymupdf.csGRAY)
            expected = ref.get_pixmap(clip=clip, colorspace=pymupdf.csGRAY)
            # PDF grava coordenadas arredondadas: tolera antialiasing subpixel.
            delta = sum(abs(a - b) for a, b in zip(actual.samples, expected.samples))
            self.assertLess(delta / len(actual.samples), 2.0)
            self.assertLess(min(actual.samples), 100)
        for span in page.get_texttrace():
            self.assertTrue(all(ch[1] != 0 for ch in span['chars']))

    def test_portable_subset_two_save_reopen_cycles(self):
        with mock.patch.object(pdf_core, "_system_font", return_value=None):
            for simple in (False, True):
                with self.subTest(simple=simple):
                    self.fixture(simple=simple)
                    original = pathlib.Path(self.path).read_bytes()
                    neighbor = self.pdf.page(0).get_pixmap(clip=(60, 135, 450, 320)).samples
                    other = self.pdf.page(1).get_pixmap().samples
                    for cycle in range(3):
                        for needle, text in (("Nome:", f"Nome: João Gonçalves {cycle}"),
                                             ("CPF:", f"CPF: 987.654.321-0{cycle}")):
                            run = self.find(needle)
                            font, _, _ = pdf_core._resolve_font(self.pdf.doc, self.pdf.page(0), run, text)
                            self.pdf.replace_text(0, run, text)
                            self.assert_rendered(text, font)
                            self.assertAlmostEqual(self.find(text).origin[1], run.origin[1], delta=.01)
                        # Reedição sem salvar, além dos ciclos de serialização.
                        run = self.find("Nome:")
                        font, _, _ = pdf_core._resolve_font(self.pdf.doc, self.pdf.page(0), run,
                                                           run.text.replace("João", "José"))
                        self.pdf.replace_text(0, run, run.text.replace("João", "José"))
                        self.assert_rendered(run.text.replace("João", "José"), font)
                        self.assertEqual(neighbor, self.pdf.page(0).get_pixmap(clip=(60, 135, 450, 320)).samples)
                        self.assertEqual(other, self.pdf.page(1).get_pixmap().samples)
                        out = self.out(f"cycle{simple}_{cycle}.pdf")
                        live = self.pdf.page(0).get_pixmap().samples
                        self.pdf.save_as(out)
                        self.assertEqual(live, self.pdf.page(0).get_pixmap().samples)
                        self.pdf.close()
                        self.pdf = pdf_core.PdfDocument(out)
                        self.assertEqual(live, self.pdf.page(0).get_pixmap().samples)
                        self.assertIn(f"Nome: José Gonçalves {cycle}", self.pdf.page(0).get_text())
                        self.assertIn(f"CPF: 987.654.321-0{cycle}", self.pdf.page(0).get_text())
                    self.assertEqual(original, pathlib.Path(self.path).read_bytes())

    def test_partial_variants_and_color(self):
        with mock.patch.object(pdf_core, "_system_font", return_value=None):
            for text in ("Valor total: 1.501 reais", "Valor total: 1.501 mês",
                         "Data: 25 / 06 / 1994", "Observação: ação e café", "Substituição inteira"):
                run = self.find("Valor") if not self.pdf.modified else self.find(previous)
                self.pdf.replace_text(0, run, text)
                self.assert_rendered(text)
                previous = text
            run = self.find(previous)
            self.pdf.replace_text(0, run, run.text, 0xc8102e)
            self.assertEqual(self.find(previous).color, 0xc8102e)
            self.pdf.undo()
            self.assertEqual(self.find(previous).color, 0)
            self.pdf.replace_text(0, self.find(previous), "")
            self.assertNotIn(previous, self.pdf.page(0).get_text())

    def test_fallback_preserves_serif_bold_italic(self):
        with mock.patch.object(pdf_core, "_system_font", return_value=None), \
                mock.patch.object(pdf_core, "_embedded_font", return_value=None):
            for name, flags, expected in (("MissingSans", 16 | 2 | 4, "hebi"),
                                          ("MissingSerif", 16 | 2, "tibi"),
                                          ("MissingMono", 16 | 2, "cobi")):
                run = pdf_core.TextRun("A", (0, 0, 20, 20), (0, 15), name, 12, 0, flags)
                font, source, similar = pdf_core._resolve_font(self.pdf.doc, self.pdf.page(0), run, "Ação 123")
                self.assertTrue(similar)
                self.assertEqual(source['fontname'], expected)
                self.assertTrue(pdf_core._validated_font(font, source, "Ação 123"))

    def test_unavailable_glyph_rejected_before_redaction(self):
        run = self.find("Valor")
        with mock.patch.object(pdf_core, "_system_font", return_value=None), \
                mock.patch.object(pdf_core, "_embedded_font", return_value=None), \
                mock.patch.object(pymupdf.Page, "apply_redactions") as redact:
            with self.assertRaises(ValueError):
                self.pdf.replace_text(0, run, "Sem glifo: \U0001f984")
            redact.assert_not_called()
        self.assertFalse(self.pdf.modified)
        self.assertFalse(self.pdf.can_undo)

    def test_rollback_at_each_stage_with_full_history(self):
        for _ in range(pdf_core.MAX_UNDO):
            self.pdf.rotate_pages([1])
        for method in ("apply_redactions", "insert_font", "insert_text", "get_pixmap"):
            with self.subTest(method=method):
                before = self.pdf.doc.tobytes(no_new_id=True)
                pixels = self.pdf.page(0).get_pixmap().samples
                history = list(self.pdf._undo)
                modified = self.pdf.modified
                run = self.find("Valor")
                original = getattr(pymupdf.Page, method)
                def fail(page, *args, **kwargs):
                    result = original(page, *args, **kwargs)
                    # Não interrompe a validação isolada de fontes.
                    if page.parent.page_count == 3:
                        raise RuntimeError("falha injetada após mutação")
                    return result
                with mock.patch.object(pymupdf.Page, method, fail):
                    with self.assertRaises(RuntimeError):
                        self.pdf.replace_text(0, run, "Corrigido")
                self.assertEqual(before, self.pdf.doc.tobytes(no_new_id=True))
                self.assertEqual(pixels, self.pdf.page(0).get_pixmap().samples)
                self.assertEqual(history, self.pdf._undo)
                self.assertTrue(all(os.path.exists(path) for path, _ in history))
                self.assertEqual(modified, self.pdf.modified)
        self.pdf.undo()
        self.assertEqual(len(self.pdf._undo), pdf_core.MAX_UNDO - 1)

    def test_save_failure_does_not_change_live_document_or_target(self):
        self.pdf.replace_text(0, self.find("Valor"), "Valor: 123")
        before = self.pdf.doc.tobytes(no_new_id=True)
        out = self.out()
        with open(out, "wb") as stream:
            stream.write(b"preservar destino")
        with mock.patch.object(pymupdf.Document, "subset_fonts", side_effect=RuntimeError("falha")):
            with self.assertRaises(RuntimeError):
                self.pdf.save_as(out)
        self.assertEqual(before, self.pdf.doc.tobytes(no_new_id=True))
        self.assertEqual(pathlib.Path(out).read_bytes(), b"preservar destino")
        self.assertTrue(self.pdf.modified)

    def test_two_saves_and_editing_previously_untouched_run(self):
        self.fixture()
        with mock.patch.object(pdf_core, "_system_font", return_value=None):
            self.pdf.replace_text(0, self.find("Nome:"), "Nome: João Silva")
            self.pdf.save_as(self.out("primeiro.pdf"))
            self.pdf.save_as(self.out("segundo.pdf"))
            self.pdf.replace_text(0, self.find("CPF:"), "CPF: 123.456.789-01")
            self.assert_rendered("CPF: 123.456.789-01")
            self.pdf.undo()
            self.assertIn("CPF: 123.456.789-00", self.pdf.page(0).get_text())
            self.assertFalse(self.pdf.modified)

    def test_subset_reedit_does_not_double_space_width(self):
        with mock.patch.object(pdf_core, "_system_font", return_value=None):
            text = "CPF fictício: 123.456.789-01"
            self.pdf.replace_text(0, self.find("Valor"), text)
            before = self.pdf.page(0).get_pixmap().samples
            self.pdf.save_as(self.out())
            self.pdf.close()
            self.pdf = pdf_core.PdfDocument(self.out())
            run = self.find("CPF")
            self.pdf.replace_text(0, run, text)
            self.assertEqual(before, self.pdf.page(0).get_pixmap().samples)

    def test_complete_embedded_font_can_be_used(self):
        self.fixture(subset=False)
        run = self.find("Nome")
        with mock.patch.object(pdf_core, "_system_font", return_value=None):
            font, source, similar = pdf_core._resolve_font(self.pdf.doc, self.pdf.page(0), run, "Nome: Maria Silva")
        self.assertIn("fontbuffer", source)
        self.assertFalse(similar)
        self.assertTrue(pdf_core._validated_font(font, source, run.text))

    def test_encryption_survives_edit_save_and_undo(self):
        self.pdf.close()
        protected = self.out("protegido.pdf")
        with pymupdf.open(self.path) as doc:
            doc.save(protected, encryption=pymupdf.PDF_ENCRYPT_AES_256,
                     owner_pw="owner", user_pw="reader", permissions=pymupdf.PDF_PERM_PRINT)
        self.pdf = pdf_core.PdfDocument(protected, "reader")
        permissions = self.pdf.doc.permissions
        self.pdf.replace_text(0, self.find("Valor"), "Valor: ação 123")
        self.pdf.save_as(self.out())
        with pymupdf.open(self.out()) as doc:
            self.assertTrue(doc.needs_pass)
            self.assertFalse(doc.authenticate("wrong"))
            self.assertTrue(doc.authenticate("reader"))
            self.assertEqual(permissions, doc.permissions)
            self.assertIn("Valor: ação 123", doc[0].get_text())
        self.pdf.undo()
        self.assertIn("1.500", self.pdf.page(0).get_text())
        self.assertEqual(permissions, self.pdf.doc.permissions)

    def test_bad_mapping_after_insertion_rolls_back(self):
        original = self.pdf.doc
        real = pymupdf.Page.get_texttrace
        def broken_trace(page):
            traces = real(page)
            if page.parent.page_count == 3 and any(t['font'] not in ('Helvetica', 'Helvetica-Bold') for t in traces):
                for tr in traces:
                    tr['chars'] = tuple((ch[0], 0, *ch[2:]) for ch in tr['chars'])
            return traces
        with mock.patch.object(pymupdf.Page, "get_texttrace", broken_trace):
            with self.assertRaises(ValueError):
                self.pdf.replace_text(0, self.find("Valor"), "Valor: João")
        self.assertIs(original, self.pdf.doc)
        self.assertIn("1.500", self.pdf.page(0).get_text())
        self.assertFalse(self.pdf.modified)
        self.assertFalse(self.pdf.can_undo)


class Signature(Base):
    def test_position_on_each_rotation(self):
        for rotation in (0, 90, 180, 270):
            with self.subTest(rotation=rotation):
                path = self.out(f"r{rotation}.pdf")
                make_pdf(path, pages=1, rotation=rotation)
                pdf = pdf_core.PdfDocument(path)
                try:
                    pdf.add_signature(0, (100, 200, 300, 300), split_png())
                    page = pdf.page(0)
                    self.assertEqual(page.rotation, rotation)
                    self.assertEqual(pixel(page, 140, 250), (255, 0, 0))
                    self.assertEqual(pixel(page, 260, 250), (0, 0, 255))
                    self.assertEqual(pixel(page, 90, 250), (255, 255, 255))
                finally:
                    pdf.close()

    def test_white_background_becomes_transparent(self):
        image = Image.new("RGB", (100, 50), "white")
        image.paste((0, 0, 0), (20, 20, 80, 30))
        path = self.out("assinatura.jpg")
        image.save(path)
        result = Image.open(io.BytesIO(pdf_core.prepare_signature(path)))
        self.assertEqual(result.mode, "RGBA")
        self.assertLessEqual(result.width, 62)
        self.assertEqual(result.getpixel((result.width // 2, result.height // 2))[3], 255)

    def test_keeps_page_text_under_signature(self):
        png = pdf_core.signature_from_strokes([[(0, 0), (50, 20), (100, 0)]])
        self.pdf.add_signature(0, (72, 90, 200, 150), png)
        self.assertIn("Valor total", self.pdf.page(0).get_text())


class RemoveSignature(Base):
    RECT = (100, 200, 300, 300)

    def test_removed_from_saved_file(self):
        self.pdf.add_signature(0, self.RECT, split_png())
        self.pdf.remove_image(0, pdf_core.page_images(self.pdf.page(0))[0])
        self.assertEqual(pixel(self.pdf.page(0), 140, 250), (255, 255, 255))
        self.assertIn("Valor total", self.pdf.page(0).get_text())
        self.pdf.save_as(self.out())
        saved = pymupdf.open(self.out())
        self.assertEqual(saved[0].get_images(), [])
        streams = [saved.xref_get_key(x, "Subtype")[1] for x in range(1, saved.xref_length())]
        self.assertNotIn("/Image", streams)

    def test_undo_brings_it_back(self):
        self.pdf.add_signature(0, self.RECT, split_png())
        self.pdf.remove_image(0, pdf_core.page_images(self.pdf.page(0))[0])
        self.pdf.undo()
        self.assertEqual(pixel(self.pdf.page(0), 140, 250), (255, 0, 0))

    def test_each_rotation_after_reopening(self):
        for rotation in (0, 90, 180, 270):
            with self.subTest(rotation=rotation):
                path = self.out(f"r{rotation}.pdf")
                make_pdf(path, pages=1, rotation=rotation)
                pdf = pdf_core.PdfDocument(path)
                try:
                    pdf.add_signature(0, self.RECT, split_png())
                    signed = self.out(f"assinado{rotation}.pdf")
                    pdf.save_as(signed)
                finally:
                    pdf.close()
                pdf = pdf_core.PdfDocument(signed)
                try:
                    page = pdf.page(0)
                    image = pdf_core.image_at(page, pdf_core.page_images(page), 200, 250)
                    self.assertIsNotNone(image)
                    self.assertIsNone(pdf_core.image_at(page, pdf_core.page_images(page), 90, 250))
                    pdf.remove_image(0, image)
                    self.assertEqual(pixel(pdf.page(0), 140, 250), (255, 255, 255))
                    self.assertEqual(pdf.page(0).rotation, rotation)
                finally:
                    pdf.close()

    def test_same_signature_elsewhere_survives(self):
        png = split_png()
        self.pdf.add_signature(0, (100, 200, 300, 300), png)
        self.pdf.add_signature(0, (100, 400, 300, 500), png)
        self.pdf.add_signature(1, (100, 200, 300, 300), png)
        page = self.pdf.page(0)
        self.pdf.remove_image(0, pdf_core.image_at(page, pdf_core.page_images(page), 200, 450))
        self.assertEqual(pixel(self.pdf.page(0), 140, 250), (255, 0, 0))
        self.assertEqual(pixel(self.pdf.page(0), 140, 450), (255, 255, 255))
        self.assertEqual(pixel(self.pdf.page(1), 140, 250), (255, 0, 0))
        page = self.pdf.page(0)
        self.pdf.remove_image(0, pdf_core.image_at(page, pdf_core.page_images(page), 200, 250))
        self.assertEqual(pixel(self.pdf.page(0), 140, 250), (255, 255, 255))
        self.pdf.save_as(self.out())
        saved = pymupdf.open(self.out())
        self.assertEqual(pixel(saved[1], 140, 250), (255, 0, 0))

    def test_scanned_background_is_kept(self):
        page = self.pdf.page(0)
        page.insert_image(page.rect, stream=split_png(), keep_proportion=False)
        self.pdf.add_signature(0, self.RECT, pdf_core.signature_from_strokes([[(0, 0), (100, 50)]]))
        images = pdf_core.page_images(self.pdf.page(0))
        self.assertEqual(len(images), 1)
        self.pdf.remove_image(0, images[0])
        self.assertEqual(pixel(self.pdf.page(0), 140, 250), (255, 0, 0))

    def test_after_text_edit(self):
        self.pdf.add_signature(0, self.RECT, split_png())
        run = next(r for r in pdf_core.text_runs(self.pdf.page(0)) if "Valor" in r.text)
        self.pdf.replace_text(0, run, "Corrigido")
        self.pdf.remove_image(0, pdf_core.page_images(self.pdf.page(0))[0])
        self.assertEqual(pixel(self.pdf.page(0), 140, 250), (255, 255, 255))
        self.assertIn("Corrigido", self.pdf.page(0).get_text())


if __name__ == "__main__":
    unittest.main()
