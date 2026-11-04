"""Testes das operações em PDF. Executar na pasta do projeto: python -m unittest discover tests"""
import io
import os
import sys
import tempfile
import unittest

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
        result = self.pdf.replace_text(0, self.find(self.pdf.page(0), "Valor total"), "x" * 300)
        self.assertTrue(result.shrunk)
        new = self.find(self.pdf.page(0), "xxx")
        self.assertLessEqual(new.bbox[2], self.pdf.page(0).rect.x1)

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
