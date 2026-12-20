"""Exercita a interface de verdade, sem caixas de diálogo. Executar: python -m unittest discover tests"""
import os
import sys
import tempfile
import tkinter as tk
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import pymupdf

import editor_pdf
import pdf_core
from test_core import make_pdf, split_png


class Interface(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.tmp.name, "a.pdf")
        make_pdf(self.path, pages=4)
        self.root = tk.Tk()
        self.app = editor_pdf.App(self.root)
        self.root.geometry("1100x760+20+20")
        self.pump()
        self.app.open_path(self.path)
        self.pump()

    def tearDown(self):
        self.app.close_document()
        if self.app.resize_job:
            self.root.after_cancel(self.app.resize_job)
        self.root.destroy()
        self.tmp.cleanup()

    def pump(self):
        self.root.update_idletasks()
        self.root.update()

    def click_thumb(self, index, state=0):
        event = mock.Mock(y=index * editor_pdf.SLOT_H + 20 - self.app.thumb_canvas.canvasy(0), state=state)
        self.app.on_thumb_press(event)
        self.app.on_thumb_release(event)

    def first_lines(self):
        return [self.app.pdf.page(i).get_text().splitlines()[0] for i in range(len(self.app.pdf))]

    def test_opens_and_draws(self):
        self.assertIsNotNone(self.app.page_photo)
        self.assertEqual(self.app.current, 0)
        self.assertTrue(self.app.thumbs)
        self.assertIn("a.pdf", self.root.title())

    def test_delete_with_confirmation(self):
        self.click_thumb(1)
        with mock.patch.object(editor_pdf.messagebox, "askyesno", return_value=True):
            self.app.delete_selected()
        self.assertEqual(self.first_lines(), ["Pagina 1", "Pagina 3", "Pagina 4"])

    def test_multi_select_then_shift_and_undo(self):
        self.click_thumb(0)
        self.click_thumb(1, state=0x4)
        self.assertEqual(self.app.selected, {0, 1})
        self.app.shift_selected(1)
        self.assertEqual(self.first_lines(), ["Pagina 3", "Pagina 1", "Pagina 2", "Pagina 4"])
        self.assertEqual(self.app.selected, {1, 2})
        self.app.undo()
        self.assertEqual(self.first_lines()[0], "Pagina 1")

    def test_drag_thumbnail_reorders(self):
        self.click_thumb(0)
        slot = editor_pdf.SLOT_H
        self.app.on_thumb_press(mock.Mock(y=20, state=0))
        self.app.on_thumb_drag(mock.Mock(y=2 * slot))
        self.app.on_thumb_release(mock.Mock(y=2 * slot))
        self.assertEqual(self.first_lines()[:3], ["Pagina 2", "Pagina 1", "Pagina 3"])

    def test_click_on_text_opens_correction(self):
        page = self.app.pdf.page(0)
        run = next(r for r in pdf_core.text_runs(page) if "Valor" in r.text)
        self.app.mode.set("text")
        self.app.on_mode_change()

        class Answer:
            result = "Valor total: 9.999 reais"
            color = run.color

            def __init__(self, _parent, text, _color, paragraph=None, notice=""):
                assert text == run.text

        with mock.patch.object(editor_pdf, "TextDialog", Answer), \
                mock.patch.object(self.root, "wait_window"):
            self.app.edit_text_at((run.bbox[0] + run.bbox[2]) / 2, (run.bbox[1] + run.bbox[3]) / 2)
        text = self.app.pdf.page(0).get_text()
        self.assertIn("9.999", text)
        self.assertNotIn("1.500", text)
        self.assertTrue(self.app.pdf.modified)
        self.assertTrue(self.root.title().startswith("*"))

    def test_color_change_without_text_change(self):
        run = next(r for r in pdf_core.text_runs(self.app.pdf.page(0)) if "Valor" in r.text)

        class Answer:
            result = run.text
            color = 0xc8102e

            def __init__(self, _parent, _text, _color, paragraph=None, notice=""):
                pass

        with mock.patch.object(editor_pdf, "TextDialog", Answer), \
                mock.patch.object(self.root, "wait_window"):
            self.app.edit_text_at((run.bbox[0] + run.bbox[2]) / 2, (run.bbox[1] + run.bbox[3]) / 2)
        new = next(r for r in pdf_core.text_runs(self.app.pdf.page(0)) if "Valor" in r.text)
        self.assertEqual(new.color, 0xc8102e)

    def test_failed_text_edit_reports_error_without_success(self):
        run = next(r for r in pdf_core.text_runs(self.app.pdf.page(0)) if "Valor" in r.text)
        answer = mock.Mock(result="Valor: corrigido", color=run.color)
        before = self.app.pdf.page(0).get_pixmap().samples
        original = pdf_core.replace_run
        def fail(*args, **kwargs):
            original(*args, **kwargs)
            raise RuntimeError("falha após inserção")
        with mock.patch.object(editor_pdf, "TextDialog", return_value=answer), \
                mock.patch.object(self.root, "wait_window"), \
                mock.patch.object(pdf_core, "replace_run", side_effect=fail), \
                mock.patch.object(editor_pdf.messagebox, "showerror") as error, \
                mock.patch.object(self.app, "update_status") as status:
            self.app.edit_text_at((run.bbox[0] + run.bbox[2]) / 2,
                                  (run.bbox[1] + run.bbox[3]) / 2)
        error.assert_called_once()
        self.assertNotIn("Texto corrigido", str(status.call_args_list))
        self.assertFalse(self.app.pdf.modified)
        self.assertFalse(self.app.pdf.can_undo)
        self.assertEqual(before, self.app.pdf.page(0).get_pixmap().samples)

    def test_text_dialog_color_buttons(self):
        dialog = editor_pdf.TextDialog(self.root, "Texto", 0xff0000)
        self.pump()
        self.assertEqual(dialog.color, 0xff0000)
        dialog.set_color(0x0b3d91)
        with mock.patch.object(editor_pdf.colorchooser, "askcolor", return_value=((1, 2, 3), "#010203")):
            dialog.pick_color()
        dialog.accept()
        self.assertEqual(dialog.color, 0x010203)
        self.assertEqual(dialog.result, "Texto")

    def test_paragraph_dialog_is_multiline_and_retains_scope_edits(self):
        from test_paragraphs import make_paragraph_pdf
        path = os.path.join(self.tmp.name, "paragrafo.pdf")
        make_paragraph_pdf(path)
        self.app.open_path(path)
        run = next(r for r in pdf_core.text_runs(self.app.pdf.page(0)) if "Recebi" in r.text)
        paragraph, _ = pdf_core.paragraph_at(self.app.pdf.page(0), run)
        dialog = editor_pdf.TextDialog(self.root, run.text, run.color, paragraph=paragraph)
        self.pump()
        self.assertIsInstance(dialog.entry, tk.Text)
        self.assertEqual(dialog.entry.get("1.0", "end-1c"), paragraph.text)
        dialog.entry.insert("end", " Mais texto.")
        dialog.scope.set("line")
        dialog.switch_scope()
        self.assertEqual(dialog.entry.get("1.0", "end-1c"), run.text)
        self.assertFalse(dialog.paragraph_mode)
        dialog.entry.insert("end", "\nOutra linha")
        dialog.scope.set("paragraph")
        dialog.switch_scope()
        self.assertTrue(dialog.entry.get("1.0", "end-1c").endswith(" Mais texto."))
        dialog.scope.set("line")
        dialog.switch_scope()
        self.assertIn("\nOutra linha", dialog.entry.get("1.0", "end-1c"))
        dialog.accept()
        self.assertFalse(dialog.paragraph_mode)
        self.assertIn("\nOutra linha", dialog.result)

    def test_single_line_dialog_is_multiline_and_accepts_paste(self):
        dialog = editor_pdf.TextDialog(self.root, "Linha única", 0)
        self.pump()
        self.assertIsInstance(dialog.entry, tk.Text)
        self.assertIn("linha selecionada", dialog.scope_info.get().lower())
        dialog.entry.delete("1.0", "end")
        dialog.entry.insert("1.0", "Primeira linha colada\nSegunda linha colada")
        dialog.accept()
        self.assertEqual(dialog.result, "Primeira linha colada\nSegunda linha colada")

    def test_dialog_keyboard_shortcuts_ctrl_enter_and_escape(self):
        dialog = editor_pdf.TextDialog(self.root, "Texto inicial", 0)
        self.pump()
        dialog.entry.insert("end", "\nNova linha")
        dialog._accept_event()
        self.assertEqual(dialog.result, "Texto inicial\nNova linha")

        dialog2 = editor_pdf.TextDialog(self.root, "Cancelar texto", 0)
        self.pump()
        dialog2.event_generate("<Escape>")
        self.pump()
        self.assertIsNone(dialog2.result)

    def test_three_line_block_opens_with_full_content(self):
        path = os.path.join(self.tmp.name, "tres_linhas.pdf")
        with pymupdf.open() as doc:
            page = doc.new_page()
            page.insert_text((72, 120), "Primeira linha curta", fontsize=12)
            page.insert_text((72, 136), "Segunda linha curta", fontsize=12)
            page.insert_text((72, 152), "Terceira linha curta", fontsize=12)
            doc.save(path)
        self.app.open_path(path)
        run = next(r for r in pdf_core.text_runs(self.app.pdf.page(0)) if "Segunda" in r.text)
        captured = {}

        class Answer:
            color = 0
            paragraph_mode = True

            def __init__(self, _parent, _text, _color, paragraph=None, notice=""):
                captured["paragraph"] = paragraph
                captured["notice"] = notice
                self.result = "Bloco inteiro atualizado em conjunto."

        with mock.patch.object(editor_pdf, "TextDialog", Answer), \
                mock.patch.object(self.root, "wait_window"):
            self.app.edit_text_at((run.bbox[0] + run.bbox[2]) / 2, (run.bbox[1] + run.bbox[3]) / 2)
        self.assertIsNotNone(captured.get("paragraph"))
        self.assertEqual(len(captured["paragraph"].runs), 3)
        self.assertEqual(captured.get("notice"), "")
        extracted = self.app.pdf.page(0).get_text()
        self.assertEqual(" ".join(extracted.split()), "Bloco inteiro atualizado em conjunto.")
        for old_line in ("Primeira linha curta", "Segunda linha curta", "Terceira linha curta"):
            self.assertNotIn(old_line, extracted)
        new_runs = sorted(pdf_core.text_runs(self.app.pdf.page(0)), key=lambda r: r.origin[1])
        self.assertGreaterEqual(len(new_runs), 2)
        self.assertTrue(all(abs(r.size - 12.0) < 0.1 for r in new_runs))
        self.assertTrue(all(
            r.bbox[0] >= captured["paragraph"].left - 0.5
            and r.bbox[2] <= captured["paragraph"].right + 1.0
            for r in new_runs
        ))

    def test_explicit_line_selection_flow(self):
        path = os.path.join(self.tmp.name, "manual_ui.pdf")
        with pymupdf.open() as doc:
            page = doc.new_page()
            page.insert_text((72, 120), "Linha A isolada", fontsize=12)
            page.insert_text((72, 165), "Linha B isolada", fontsize=12)
            doc.save(path)
        self.app.open_path(path)
        runs = pdf_core.text_runs(self.app.pdf.page(0))
        self.app.start_line_selection(runs[0])
        self.assertTrue(self.app.selecting_lines)
        self.app.toggle_line_selection_at((runs[1].bbox[0] + runs[1].bbox[2]) / 2,
                                          (runs[1].bbox[1] + runs[1].bbox[3]) / 2)
        self.assertEqual(len(self.app.selected_runs), 2)

        captured = {}

        class Answer:
            color = 0
            paragraph_mode = True
            result = "Texto unificado manualmente"

            def __init__(self, _parent, _text, _color, paragraph=None, notice=""):
                assert paragraph is not None and paragraph.manual
                captured["paragraph"] = paragraph
                captured["notice"] = notice

        with mock.patch.object(editor_pdf, "TextDialog", Answer), \
                mock.patch.object(self.root, "wait_window"):
            self.app.confirm_line_selection()
        self.assertFalse(self.app.selecting_lines)
        extracted = self.app.pdf.page(0).get_text()
        self.assertEqual(" ".join(extracted.split()), "Texto unificado manualmente")
        self.assertNotIn("Linha A isolada", extracted)
        self.assertNotIn("Linha B isolada", extracted)
        new_runs = sorted(pdf_core.text_runs(self.app.pdf.page(0)), key=lambda r: r.origin[1])
        self.assertGreaterEqual(len(new_runs), 2)
        self.assertTrue(all(abs(r.size - 12.0) < 0.1 for r in new_runs))
        self.assertTrue(all(r.bbox[0] >= 71.5 and r.bbox[2] <= captured["paragraph"].right + 1.0 for r in new_runs))

    def test_failed_validation_preserves_typed_draft_and_document(self):
        run = next(r for r in pdf_core.text_runs(self.app.pdf.page(0)) if "Valor" in r.text)
        before = self.app.pdf.page(0).get_pixmap().samples
        drafts = []

        class FirstAttempt:
            supports_retry = True
            color = run.color
            result = "x" * 300

            def set_draft(self, text, scope=None):
                drafts.append((text, scope))

        class SecondAttempt:
            supports_retry = True
            color = run.color
            result = None

            def set_draft(self, text, scope=None):
                drafts.append((text, scope))

        with mock.patch.object(editor_pdf, "TextDialog", side_effect=[FirstAttempt(), SecondAttempt()]), \
                mock.patch.object(self.root, "wait_window"), \
                mock.patch.object(editor_pdf.messagebox, "showerror") as error:
            self.app.edit_text_at((run.bbox[0] + run.bbox[2]) / 2, (run.bbox[1] + run.bbox[3]) / 2)
        error.assert_called_once()
        self.assertEqual(drafts, [("x" * 300, "line")])
        self.assertFalse(self.app.pdf.modified)
        self.assertEqual(before, self.app.pdf.page(0).get_pixmap().samples)

    def test_click_paragraph_edits_amount_and_words_in_one_undo(self):
        from test_paragraphs import make_paragraph_pdf
        path = os.path.join(self.tmp.name, "paragrafo.pdf")
        make_paragraph_pdf(path)
        self.app.open_path(path)
        run = next(r for r in pdf_core.text_runs(self.app.pdf.page(0)) if "Recebi" in r.text)
        class Answer:
            color = 0
            paragraph_mode = True
            def __init__(self, _parent, _text, _color, paragraph=None, notice=""):
                assert paragraph is not None
                self.result = paragraph.text.replace("1.200,00", "100,00").replace("mil e duzentos", "cem")
        with mock.patch.object(editor_pdf, "TextDialog", Answer), \
                mock.patch.object(self.root, "wait_window"), \
                mock.patch.object(editor_pdf.messagebox, "showerror") as error:
            self.app.edit_text_at((run.bbox[0] + run.bbox[2]) / 2, (run.bbox[1] + run.bbox[3]) / 2)
        error.assert_not_called()
        text = self.app.pdf.page(0).get_text()
        self.assertNotIn("1.200,00", text)
        self.assertNotIn("mil e duzentos", text)
        self.assertIn("100,00", text)
        self.assertEqual(len(self.app.pdf._undo), 1)
        self.app.undo()
        self.assertIn("1.200,00", self.app.pdf.page(0).get_text())

    def test_paragraph_dialog_can_choose_local_edit(self):
        from test_paragraphs import make_paragraph_pdf
        path = os.path.join(self.tmp.name, "paragrafo.pdf")
        make_paragraph_pdf(path)
        self.app.open_path(path)
        run = next(r for r in pdf_core.text_runs(self.app.pdf.page(0)) if "Recebi" in r.text)
        class Answer:
            color = 0
            paragraph_mode = False
            result = run.text.replace("1.200,00", "100,00")
            def __init__(self, _parent, _text, _color, paragraph=None, notice=""):
                assert paragraph is not None
        with mock.patch.object(editor_pdf, "TextDialog", Answer), \
                mock.patch.object(self.root, "wait_window"), \
                mock.patch.object(self.app.pdf, "replace_paragraph") as reflow:
            self.app.edit_text_at((run.bbox[0] + run.bbox[2]) / 2, (run.bbox[1] + run.bbox[3]) / 2)
        reflow.assert_not_called()
        self.assertIn("mil e duzentos", self.app.pdf.page(0).get_text())

    def test_remove_signature_by_click_and_undo(self):
        self.app.pdf.add_signature(0, (100, 200, 300, 300), split_png())
        self.app.refresh_all()
        self.app.mode.set("erase")
        self.app.on_mode_change()
        ox, oy = self.app.origin
        zoom = self.app.zoom
        event = mock.Mock(x=ox + 200 * zoom, y=oy + 250 * zoom)
        self.app.on_page_motion(event)
        self.assertIsNotNone(self.app.hover_item)
        with mock.patch.object(editor_pdf.messagebox, "askyesno", return_value=True):
            self.app.on_page_press(event)
        pix = self.app.pdf.page(0).get_pixmap(alpha=False)
        self.assertEqual(pix.pixel(140, 250), (255, 255, 255))
        self.app.undo()
        pix = self.app.pdf.page(0).get_pixmap(alpha=False)
        self.assertEqual(pix.pixel(140, 250), (255, 0, 0))

    def test_signature_place_move_resize_apply(self):
        self.app.start_placing(split_png())
        self.pump()
        sign = self.app.placing
        zoom = self.app.zoom
        ox, oy = self.app.origin

        def at(x, y):
            return mock.Mock(x=ox + x * zoom, y=oy + y * zoom)

        self.app.on_page_press(at(sign["x"] + 5, sign["y"] + 5))
        self.assertEqual(self.app.drag["kind"], "move")
        self.app.on_page_drag(at(105, 205))
        self.app.drag = None
        self.assertAlmostEqual(sign["x"], 100, delta=1)
        self.assertAlmostEqual(sign["y"], 200, delta=1)

        self.app.on_page_press(at(sign["x"] + sign["w"], sign["y"] + sign["h"]))
        self.assertEqual(self.app.drag["kind"], "resize")
        self.app.on_page_drag(at(300, 300))
        self.app.drag = None
        self.assertAlmostEqual(sign["w"], 200, delta=1)
        self.assertAlmostEqual(sign["h"], 100, delta=1)

        self.app.apply_signature()
        self.assertIsNone(self.app.placing)
        pix = self.app.pdf.page(0).get_pixmap(alpha=False)
        self.assertEqual(pix.pixel(140, 250), (255, 0, 0))

    def test_save_as_keeps_original(self):
        self.app.pdf.rotate_pages([0])
        out = os.path.join(self.tmp.name, "b.pdf")
        with mock.patch.object(editor_pdf.filedialog, "asksaveasfilename", return_value=out):
            self.assertTrue(self.app.save_dialog())
        self.assertFalse(self.app.pdf.modified)
        with pymupdf.open(self.path) as original, pymupdf.open(out) as saved:
            self.assertEqual(original[0].rotation, 0)
            self.assertEqual(saved[0].rotation, 90)

    def test_close_asks_when_modified(self):
        self.app.pdf.rotate_pages([0])
        with mock.patch.object(editor_pdf.messagebox, "askyesnocancel", return_value=None) as ask:
            self.assertFalse(self.app.confirm_discard())
        ask.assert_called_once()

    def test_many_pages_keep_thumbnail_cache_small(self):
        path = os.path.join(self.tmp.name, "longo.pdf")
        make_pdf(path, pages=200)
        self.app.open_path(path)
        for fraction in (0.2, 0.5, 0.8, 1.0):
            self.app.thumb_canvas.yview_moveto(fraction)
            self.pump()
        self.assertLessEqual(len(self.app.thumbs), editor_pdf.THUMB_CACHE)


if __name__ == "__main__":
    unittest.main()
