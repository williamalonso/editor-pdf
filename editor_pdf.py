"""Editor de PDF: junta, remove e reordena páginas, corrige texto e adiciona assinatura."""
import ctypes
import os
import sys
import tkinter as tk
from tkinter import colorchooser, filedialog, messagebox, simpledialog, ttk

import pymupdf

import pdf_core

APP_TITLE = "Editor de PDF"
PDF_TYPES = [("Arquivos PDF", "*.pdf")]
IMAGE_TYPES = [("Imagens", "*.png *.jpg *.jpeg *.bmp *.webp")]
THUMB_W, THUMB_H, SLOT_H = 130, 165, 195
THUMB_CACHE = 30
MIN_ZOOM, MAX_ZOOM = 0.25, 4.0
PAGE_BG, THUMB_BG = "#6b6f76", "#f0f0f0"
SELECT_COLOR = "#1a66d6"
HOVER_COLOR = "#e8590c"
TEXT_COLORS = (0x000000, 0xc8102e, 0x0b3d91, 0x1b7f3b)
MODE_CURSORS = {"text": "xterm", "erase": "hand2"}
MODE_HINTS = {"text": "Modo correção: clique no texto que deseja alterar.",
              "erase": "Modo remoção: clique na assinatura que deseja remover."}


def hex_color(color):
    return f"#{color:06x}"


def photo_from_pixmap(pix):
    return tk.PhotoImage(data=pix.tobytes("ppm"))


class TextDialog(tk.Toplevel):
    """Janela multilinha para digitar a correção de um trecho ou bloco."""

    supports_retry = True

    def __init__(self, parent, text, color=0, paragraph=None, notice=""):
        super().__init__(parent)
        self.title("Corrigir texto")
        self.transient(parent)
        self.resizable(True, True)
        self.result = None
        self.color = color
        self.paragraph = paragraph
        self.paragraph_mode = paragraph is not None
        self.select_lines_requested = False
        self.scope = tk.StringVar(value="paragraph" if paragraph else "line")
        self._texts = {"line": text, "paragraph": paragraph.text if paragraph else text}
        self._active_scope = self.scope.get()
        frame = ttk.Frame(self, padding=14)
        frame.pack(fill="both", expand=True)
        ttk.Label(frame, text="Digite o texto correto. Deixe vazio para apagar o trecho.").pack(anchor="w")
        if notice:
            ttk.Label(frame, text=notice, wraplength=680).pack(anchor="w", pady=(6, 0))
        if paragraph:
            scope = ttk.Frame(frame)
            scope.pack(anchor="w", pady=(8, 0))
            ttk.Radiobutton(scope, text="Parágrafo completo", variable=self.scope, value="paragraph",
                            command=self.switch_scope).pack(side="left")
            ttk.Radiobutton(scope, text="Somente trecho clicado", variable=self.scope, value="line",
                            command=self.switch_scope).pack(side="left", padx=12)
        self.scope_info = tk.StringVar()
        ttk.Label(frame, textvariable=self.scope_info, wraplength=680).pack(anchor="w", pady=(6, 0))
        self.value = tk.StringVar(value=text)

        editor_frame = ttk.Frame(frame)
        editor_frame.pack(fill="both", expand=True, pady=10)
        entry = tk.Text(editor_frame, width=86 if paragraph else 72, height=10 if paragraph else 5,
                        wrap="word", font=("Segoe UI", 11), undo=True)
        vscroll = ttk.Scrollbar(editor_frame, orient="vertical", command=entry.yview)
        entry.configure(yscrollcommand=vscroll.set)
        vscroll.pack(side="right", fill="y")
        entry.pack(side="left", fill="both", expand=True)
        entry.insert("1.0", paragraph.text if paragraph else text)
        self.entry = entry
        self._update_scope_info()

        colors = ttk.Frame(frame)
        colors.pack(anchor="w", pady=(0, 10))
        ttk.Label(colors, text="Cor do texto:").pack(side="left")
        self.swatch = tk.Label(colors, width=4, relief="solid", borderwidth=1)
        self.swatch.pack(side="left", padx=(6, 14), fill="y")
        ttk.Label(colors, text="Trocar por:").pack(side="left", padx=(0, 4))
        for option in TEXT_COLORS:
            tk.Button(colors, width=2, bg=hex_color(option), activebackground=hex_color(option),
                      command=lambda c=option: self.set_color(c)).pack(side="left", padx=2)
        ttk.Button(colors, text="Outra cor...", command=self.pick_color).pack(side="left", padx=(8, 0))
        self.set_color(color)

        buttons = ttk.Frame(frame)
        buttons.pack(fill="x")
        if not paragraph:
            ttk.Button(buttons, text="Selecionar linhas...",
                       command=self.request_line_selection).pack(side="left")
        ttk.Button(buttons, text="Cancelar", command=self.destroy).pack(side="right")
        ttk.Button(buttons, text="Substituir", command=self.accept).pack(side="right", padx=4)
        self.bind("<Control-Return>", self._accept_event)
        self.bind("<Escape>", lambda _: self.destroy())
        entry.focus_set()
        self.grab_set()

    def _update_scope_info(self):
        hints = "Enter insere quebra de linha; Ctrl+Enter aplica; Esc cancela."
        if self.paragraph and self.paragraph_mode:
            labels = {"left": "esquerda", "right": "direita", "center": "centro", "justify": "justificado"}
            count = len(self.paragraph.runs)
            self.scope_info.set(
                f"Escopo: bloco ({count} linhas, alinhamento {labels[self.paragraph.alignment]}). {hints}"
            )
        else:
            self.scope_info.set(
                f"Escopo: linha selecionada (com quebra automática de linhas). {hints}"
            )

    def _accept_event(self, _event=None):
        self.accept()
        return "break"

    def set_draft(self, text, scope=None):
        """Restaura texto digitado após tentativa recusada para permitir ajuste."""
        if scope in self._texts and self.paragraph:
            self.scope.set(scope)
            self._active_scope = scope
            self.paragraph_mode = scope == "paragraph"
        self._texts[self._active_scope] = text
        self.entry.delete("1.0", "end")
        self.entry.insert("1.0", text)
        self._update_scope_info()

    def request_line_selection(self):
        self.select_lines_requested = True
        self.destroy()

    def switch_scope(self):
        self._texts[self._active_scope] = self.entry.get("1.0", "end-1c")
        self._active_scope = self.scope.get()
        self.paragraph_mode = self._active_scope == "paragraph"
        self.entry.delete("1.0", "end")
        self.entry.insert("1.0", self._texts[self._active_scope])
        self._update_scope_info()

    def set_color(self, color):
        self.color = color
        self.swatch.configure(bg=hex_color(color))
        self.entry.configure(foreground=hex_color(color))

    def pick_color(self):
        chosen = colorchooser.askcolor(color=hex_color(self.color), title="Escolha a cor do texto", parent=self)[1]
        if chosen:
            self.set_color(int(chosen[1:], 16))

    def accept(self):
        self.result = self.entry.get("1.0", "end-1c")
        self.destroy()


class DrawDialog(tk.Toplevel):
    """Janela para desenhar a assinatura com o mouse."""

    def __init__(self, parent):
        super().__init__(parent)
        self.title("Desenhar assinatura")
        self.transient(parent)
        self.resizable(False, False)
        self.strokes = []
        self.result = None
        frame = ttk.Frame(self, padding=14)
        frame.pack()
        ttk.Label(frame, text="Assine na área branca segurando o botão esquerdo do mouse.").pack(anchor="w")
        self.canvas = tk.Canvas(frame, width=620, height=220, bg="white", cursor="pencil",
                                highlightthickness=1, highlightbackground="#999")
        self.canvas.pack(pady=10)
        self.canvas.bind("<ButtonPress-1>", self.start)
        self.canvas.bind("<B1-Motion>", self.move)
        buttons = ttk.Frame(frame)
        buttons.pack(anchor="e")
        ttk.Button(buttons, text="Usar assinatura", command=self.accept).pack(side="left", padx=4)
        ttk.Button(buttons, text="Limpar", command=self.clear).pack(side="left", padx=4)
        ttk.Button(buttons, text="Cancelar", command=self.destroy).pack(side="left")
        self.bind("<Escape>", lambda _: self.destroy())
        self.grab_set()

    def start(self, event):
        self.strokes.append([(event.x, event.y)])

    def move(self, event):
        last = self.strokes[-1][-1]
        self.strokes[-1].append((event.x, event.y))
        self.canvas.create_line(*last, event.x, event.y, width=3, fill="#0a1e6e",
                                capstyle="round", smooth=True)

    def clear(self):
        self.strokes.clear()
        self.canvas.delete("all")

    def accept(self):
        self.result = pdf_core.signature_from_strokes(self.strokes)
        if self.result is None:
            messagebox.showinfo(APP_TITLE, "Desenhe a assinatura antes de continuar.", parent=self)
            return
        self.destroy()


class SignatureChoice(tk.Toplevel):
    """Pergunta de onde vem a assinatura."""

    def __init__(self, parent, has_previous):
        super().__init__(parent)
        self.title("Adicionar assinatura")
        self.transient(parent)
        self.resizable(False, False)
        self.choice = None
        frame = ttk.Frame(self, padding=16)
        frame.pack()
        ttk.Label(frame, text="Como deseja adicionar a assinatura?").pack(anchor="w", pady=(0, 10))
        options = [("Desenhar com o mouse", "draw"), ("Escolher uma imagem", "file")]
        if has_previous:
            options.insert(0, ("Usar a mesma assinatura", "previous"))
        for label, value in options:
            ttk.Button(frame, text=label, command=lambda v=value: self.pick(v)).pack(fill="x", pady=3)
        ttk.Button(frame, text="Cancelar", command=self.destroy).pack(fill="x", pady=(10, 0))
        self.bind("<Escape>", lambda _: self.destroy())
        self.grab_set()

    def pick(self, value):
        self.choice = value
        self.destroy()


class App:
    def __init__(self, root):
        self.root = root
        self.pdf = None
        self.current = 0
        self.selected = set()
        self.anchor = 0
        self.zoom = 1.0
        self.fit_width = True
        self.page_photo = None
        self.origin = (0, 0)
        self.thumbs = {}
        self.thumb_view = None
        self.runs = None
        self.images = None
        self.hover_item = None
        self.mode = tk.StringVar(value="view")
        self.signature_png = None
        self.placing = None
        self.selecting_lines = False
        self.selected_runs = []
        self.drag = None
        self.thumb_drag = None
        self.resize_job = None
        self.build_ui()
        self.refresh_all()
        root.protocol("WM_DELETE_WINDOW", self.on_close)

    # ---------- Interface ----------

    def build_ui(self):
        root = self.root
        root.title(APP_TITLE)
        root.geometry("1180x780")
        root.minsize(860, 520)
        style = ttk.Style()
        if "vista" in style.theme_names():
            style.theme_use("vista")

        self.bar = ttk.Frame(root, padding=(6, 6))
        self.bar.pack(side="top", fill="x")
        self.needs_doc = []
        self.add_button("Abrir", self.open_dialog, always=True)
        self.add_button("Juntar PDFs", self.merge_dialog)
        self.add_button("Salvar como", self.save_dialog)
        self.add_separator()
        self.undo_button = self.add_button("Desfazer", self.undo)
        self.add_separator()
        self.add_button("Remover página", self.delete_selected)
        self.add_button("Girar", self.rotate_selected)
        self.add_button("Subir", lambda: self.shift_selected(-1))
        self.add_button("Descer", lambda: self.shift_selected(1))
        self.add_separator()
        # Botão de alternar comum, porque o tema nativo não mostra o estado ligado.
        self.text_toggle = tk.Checkbutton(self.bar, text="Corrigir texto", indicatoron=False, padx=10,
                                          selectcolor="#ffd8a8", variable=self.mode, onvalue="text",
                                          offvalue="view", command=self.on_mode_change)
        self.text_toggle.pack(side="left", padx=2, fill="y")
        self.needs_doc.append(self.text_toggle)
        self.add_button("Assinatura", self.signature_dialog)
        self.erase_toggle = tk.Checkbutton(self.bar, text="Remover assinatura", indicatoron=False, padx=10,
                                           selectcolor="#ffd8a8", variable=self.mode, onvalue="erase",
                                           offvalue="view", command=self.on_mode_change)
        self.erase_toggle.pack(side="left", padx=2, fill="y")
        self.needs_doc.append(self.erase_toggle)

        self.sign_bar = ttk.Frame(root, padding=(8, 6))
        ttk.Button(self.sign_bar, text="Cancelar", command=self.cancel_signature).pack(side="right", padx=4)
        ttk.Button(self.sign_bar, text="Aplicar assinatura", command=self.apply_signature).pack(side="right", padx=4)
        ttk.Label(self.sign_bar, text="Arraste a assinatura até o lugar certo. "
                                      "Use o quadrado azul do canto para mudar o tamanho.").pack(side="left")

        self.select_bar = ttk.Frame(root, padding=(8, 6))
        ttk.Button(self.select_bar, text="Cancelar", command=self.cancel_line_selection).pack(side="right", padx=4)
        ttk.Button(self.select_bar, text="Editar selecionadas",
                   command=self.confirm_line_selection).pack(side="right", padx=4)
        self.select_label = ttk.Label(self.select_bar, text="")
        self.select_label.pack(side="left")

        footer = ttk.Frame(root)
        footer.pack(side="bottom", fill="x")
        for text, command, width in (("Ajustar", self.zoom_fit, None),
                                     ("+", lambda: self.change_zoom(1.25), 3),
                                     ("−", lambda: self.change_zoom(0.8), 3)):
            button = ttk.Button(footer, text=text, command=command, width=width)
            button.pack(side="right", padx=2, pady=2)
            self.needs_doc.append(button)
        self.status = tk.StringVar()
        ttk.Label(footer, textvariable=self.status, anchor="w", padding=(8, 4)).pack(side="left", fill="x", expand=True)

        body = ttk.Frame(root)
        body.pack(side="top", fill="both", expand=True)
        self.body = body

        side = ttk.Frame(body)
        side.pack(side="left", fill="y")
        self.thumb_canvas = tk.Canvas(side, width=THUMB_W + 34, bg=THUMB_BG, highlightthickness=0)
        thumb_scroll = ttk.Scrollbar(side, command=self.thumb_canvas.yview)
        self.thumb_scroll = thumb_scroll
        self.thumb_canvas.configure(yscrollcommand=self.on_thumb_scrolled)
        thumb_scroll.pack(side="right", fill="y")
        self.thumb_canvas.pack(side="left", fill="y", expand=True)

        main = ttk.Frame(body)
        main.pack(side="left", fill="both", expand=True)
        self.canvas = tk.Canvas(main, bg=PAGE_BG, highlightthickness=0)
        vscroll = ttk.Scrollbar(main, command=self.canvas.yview)
        hscroll = ttk.Scrollbar(main, orient="horizontal", command=self.canvas.xview)
        self.canvas.configure(yscrollcommand=vscroll.set, xscrollcommand=hscroll.set)
        vscroll.pack(side="right", fill="y")
        hscroll.pack(side="bottom", fill="x")
        self.canvas.pack(side="left", fill="both", expand=True)

        self.canvas.bind("<Configure>", self.on_resize)
        self.canvas.bind("<Motion>", self.on_page_motion)
        self.canvas.bind("<ButtonPress-1>", self.on_page_press)
        self.canvas.bind("<B1-Motion>", self.on_page_drag)
        self.canvas.bind("<ButtonRelease-1>", lambda _: setattr(self, "drag", None))
        self.canvas.bind("<MouseWheel>", self.on_page_wheel)
        self.canvas.bind("<Control-MouseWheel>", self.on_zoom_wheel)
        self.thumb_canvas.bind("<MouseWheel>", self.on_thumb_wheel)
        self.thumb_canvas.bind("<Configure>", lambda _: self.draw_thumbs())
        self.thumb_canvas.bind("<ButtonPress-1>", self.on_thumb_press)
        self.thumb_canvas.bind("<B1-Motion>", self.on_thumb_drag)
        self.thumb_canvas.bind("<ButtonRelease-1>", self.on_thumb_release)

        root.bind("<Control-o>", lambda _: self.open_dialog())
        root.bind("<Control-s>", lambda _: self.pdf and self.save_dialog())
        root.bind("<Control-z>", lambda _: self.undo())
        root.bind("<Delete>", lambda _: self.delete_selected())
        root.bind("<Prior>", lambda _: self.go_to(self.current - 1))
        root.bind("<Next>", lambda _: self.go_to(self.current + 1))
        root.bind("<Escape>", self.on_escape)

    def add_button(self, text, command, always=False, width=None):
        button = ttk.Button(self.bar, text=text, command=command, width=width)
        button.pack(side="left", padx=2)
        if not always:
            self.needs_doc.append(button)
        return button

    def add_separator(self):
        ttk.Separator(self.bar, orient="vertical").pack(side="left", fill="y", padx=6, pady=2)

    def refresh_all(self):
        self.thumbs.clear()
        self.forget_page_items()
        self.update_controls()
        self.draw_thumbs()
        self.draw_page()

    def update_controls(self):
        state = "normal" if self.pdf else "disabled"
        for widget in self.needs_doc:
            widget.configure(state=state)
        self.undo_button.configure(state="normal" if self.pdf and self.pdf.can_undo else "disabled")
        name = os.path.basename(self.pdf.path) if self.pdf else ""
        mark = "*" if self.pdf and self.pdf.modified else ""
        self.root.title(f"{mark}{name} - {APP_TITLE}" if name else APP_TITLE)
        self.update_status()

    def update_status(self, message=None):
        if message:
            self.status.set(message)
        elif not self.pdf:
            self.status.set("Clique em Abrir para escolher um PDF.")
        else:
            hint = MODE_HINTS.get(self.mode.get())
            hint = f"  |  {hint}" if hint else ""
            self.status.set(f"Página {self.current + 1} de {len(self.pdf)}  |  "
                            f"Zoom {round(self.zoom * 100)}%{hint}")

    # ---------- Arquivo ----------

    def ask_open(self, path, opener):
        """Abre um PDF, pedindo a senha enquanto for necessário."""
        password = None
        while True:
            try:
                return opener(path, password)
            except pdf_core.PasswordRequired:
                title = "Senha incorreta" if password else "PDF protegido"
                password = simpledialog.askstring(title, f"Digite a senha de {os.path.basename(path)}:",
                                                  show="*", parent=self.root)
                if password is None:
                    return None
            except pdf_core.NotAPdf:
                messagebox.showerror(APP_TITLE, f"Não foi possível abrir como PDF:\n{path}")
                return None

    def open_dialog(self):
        path = filedialog.askopenfilename(title="Abrir PDF", filetypes=PDF_TYPES)
        if path:
            self.open_path(path)

    def open_path(self, path):
        if not self.confirm_discard():
            return
        pdf = self.ask_open(path, pdf_core.PdfDocument)
        if pdf is None:
            return
        self.close_document()
        self.pdf = pdf
        self.current = 0
        self.selected = {0}
        self.anchor = 0
        self.fit_width = True
        self.thumb_canvas.yview_moveto(0)
        self.refresh_all()

    def close_document(self):
        self.cancel_signature()
        self.cancel_line_selection()
        if self.pdf:
            self.pdf.close()
        self.pdf = None

    def confirm_discard(self):
        if not self.pdf or not self.pdf.modified:
            return True
        answer = messagebox.askyesnocancel(APP_TITLE, "Deseja salvar as alterações antes de continuar?")
        if answer is None:
            return False
        return self.save_dialog() if answer else True

    def merge_dialog(self):
        paths = filedialog.askopenfilenames(title="Escolha os PDFs para juntar ao final", filetypes=PDF_TYPES)
        if not paths:
            return
        others = []
        try:
            for path in paths:
                other = self.ask_open(path, pdf_core.open_pdf)
                if other is None:
                    return
                others.append(other)
            first_new = len(self.pdf)
            self.pdf.merge(others)
        finally:
            for other in others:
                other.close()
        self.go_after_change(first_new)
        self.update_status(f"{len(paths)} PDF(s) adicionado(s) a partir da página {first_new + 1}.")

    def save_dialog(self):
        folder, name = os.path.split(self.pdf.path)
        stem = os.path.splitext(name)[0]
        path = filedialog.asksaveasfilename(title="Salvar como", initialdir=folder,
                                            initialfile=f"{stem} - editado.pdf",
                                            defaultextension=".pdf", filetypes=PDF_TYPES)
        if not path:
            return False
        try:
            self.pdf.save_as(path)
        except ValueError as exc:
            messagebox.showwarning(APP_TITLE, str(exc))
            return False
        except OSError as exc:
            messagebox.showerror(APP_TITLE, "Não foi possível salvar. O arquivo pode estar aberto "
                                            f"em outro programa.\n\n{exc}")
            return False
        self.update_controls()
        self.update_status(f"Salvo em {path}")
        return True

    def on_close(self):
        if self.confirm_discard():
            self.close_document()
            self.root.destroy()

    def undo(self):
        if not self.pdf or not self.pdf.can_undo:
            return
        self.pdf.undo()
        self.go_after_change(self.current)
        self.update_status("Última alteração desfeita.")

    def go_after_change(self, page):
        self.current = max(0, min(page, len(self.pdf) - 1))
        self.selected = {self.current}
        self.anchor = self.current
        self.refresh_all()

    # ---------- Páginas ----------

    def selected_pages(self):
        return sorted(self.selected) if self.selected else [self.current]

    def delete_selected(self):
        if not self.pdf:
            return
        pages = self.selected_pages()
        if len(pages) >= len(self.pdf):
            messagebox.showinfo(APP_TITLE, "O documento precisa manter ao menos uma página.")
            return
        label = f"a página {pages[0] + 1}" if len(pages) == 1 else f"{len(pages)} páginas"
        if messagebox.askyesno(APP_TITLE, f"Remover {label}?"):
            self.pdf.delete_pages(pages)
            self.go_after_change(pages[0])

    def rotate_selected(self):
        self.pdf.rotate_pages(self.selected_pages())
        keep = set(self.selected)
        self.go_after_change(self.current)
        self.selected = keep
        self.draw_thumbs()

    def shift_selected(self, step):
        pages = self.selected_pages()
        target = pages[0] - 1 if step < 0 else pages[-1] + 2
        self.move_pages(pages, target)

    def move_pages(self, pages, target):
        """Move as páginas para antes da posição target, na numeração atual."""
        total = len(self.pdf)
        target = max(0, min(target, total))
        moving = set(pages)
        before = [i for i in range(target) if i not in moving]
        after = [i for i in range(target, total) if i not in moving]
        order = before + list(pages) + after
        if order == list(range(total)):
            return
        self.pdf.reorder(order)
        self.selected = set(range(len(before), len(before) + len(pages)))
        self.current = len(before)
        self.anchor = self.current
        self.refresh_all()

    def go_to(self, index):
        if self.pdf and 0 <= index < len(self.pdf):
            self.cancel_signature()
            self.cancel_line_selection()
            self.current = index
            self.selected = {index}
            self.anchor = index
            self.forget_page_items()
            self.canvas.yview_moveto(0)
            self.draw_thumbs()
            self.scroll_thumb_into_view()
            self.draw_page()

    # ---------- Miniaturas ----------

    def thumb_image(self, index):
        photo = self.thumbs.pop(index, None)
        if photo is None:
            page = self.pdf.page(index)
            scale = min(THUMB_W / page.rect.width, THUMB_H / page.rect.height)
            photo = photo_from_pixmap(page.get_pixmap(matrix=pymupdf.Matrix(scale, scale), alpha=False))
            while len(self.thumbs) >= THUMB_CACHE:
                self.thumbs.pop(next(iter(self.thumbs)))
        self.thumbs[index] = photo
        return photo

    def on_thumb_scrolled(self, first, last):
        self.thumb_scroll.set(first, last)
        # Só redesenha se a posição mudou: desenhar também dispara este aviso.
        if (first, last) != self.thumb_view:
            self.thumb_view = (first, last)
            self.draw_thumbs()

    def set_thumb_region(self, height):
        region = f"0 0 {THUMB_W + 34} {height}"
        if self.thumb_canvas.cget("scrollregion") != region:
            self.thumb_canvas.configure(scrollregion=region)

    def draw_thumbs(self):
        canvas = self.thumb_canvas
        canvas.delete("all")
        if not self.pdf:
            self.set_thumb_region(0)
            return
        total = len(self.pdf)
        self.set_thumb_region(total * SLOT_H)
        top = canvas.canvasy(0)
        first = max(0, int(top // SLOT_H))
        last = min(total - 1, int((top + canvas.winfo_height()) // SLOT_H))
        x = (THUMB_W + 34) // 2
        for index in range(first, last + 1):
            y = index * SLOT_H
            photo = self.thumb_image(index)
            image_y = y + 8 + (THUMB_H - photo.height()) // 2
            canvas.create_image(x, image_y, image=photo, anchor="n")
            if index in self.selected:
                canvas.create_rectangle(x - photo.width() // 2 - 3, image_y - 3,
                                        x + photo.width() // 2 + 3, image_y + photo.height() + 3,
                                        outline=SELECT_COLOR, width=3)
            canvas.create_text(x, y + THUMB_H + 18, text=str(index + 1), fill="#333")
        if self.thumb_drag and self.thumb_drag.get("target") is not None:
            line_y = self.thumb_drag["target"] * SLOT_H
            canvas.create_line(4, line_y, THUMB_W + 30, line_y, fill=SELECT_COLOR, width=4)

    def scroll_thumb_into_view(self):
        total = len(self.pdf) * SLOT_H
        canvas = self.thumb_canvas
        top = canvas.canvasy(0)
        y = self.current * SLOT_H
        if y < top or y + SLOT_H > top + canvas.winfo_height():
            canvas.yview_moveto(max(0, y - SLOT_H) / max(total, 1))

    def thumb_index_at(self, event):
        index = int(self.thumb_canvas.canvasy(event.y) // SLOT_H)
        return index if self.pdf and 0 <= index < len(self.pdf) else None

    def on_thumb_press(self, event):
        index = self.thumb_index_at(event)
        if index is None:
            return
        ctrl, shift = event.state & 0x4, event.state & 0x1
        self.cancel_signature()
        collapse = False
        if shift:
            low, high = sorted((self.anchor, index))
            self.selected = set(range(low, high + 1))
        elif ctrl:
            self.selected ^= {index}
            self.selected = self.selected or {index}
            self.anchor = index
        elif index in self.selected:
            collapse = True
        else:
            self.selected = {index}
            self.anchor = index
        self.thumb_drag = {"y": event.y, "index": index, "target": None, "collapse": collapse}
        if index in self.selected and index != self.current:
            self.current = index
            self.forget_page_items()
            self.canvas.yview_moveto(0)
            self.draw_page()
        self.draw_thumbs()
        self.update_status()

    def on_thumb_drag(self, event):
        drag = self.thumb_drag
        if not drag or (drag["target"] is None and abs(event.y - drag["y"]) < 10):
            return
        y = self.thumb_canvas.canvasy(event.y)
        drag["target"] = max(0, min(int((y + SLOT_H / 2) // SLOT_H), len(self.pdf)))
        if event.y < 20:
            self.thumb_canvas.yview_scroll(-1, "units")
        elif event.y > self.thumb_canvas.winfo_height() - 20:
            self.thumb_canvas.yview_scroll(1, "units")
        self.draw_thumbs()

    def on_thumb_release(self, _event):
        drag, self.thumb_drag = self.thumb_drag, None
        if not drag:
            return
        if drag["target"] is not None:
            self.move_pages(sorted(self.selected), drag["target"])
        else:
            if drag["collapse"]:
                self.selected = {drag["index"]}
                self.anchor = drag["index"]
            self.draw_thumbs()

    def on_thumb_wheel(self, event):
        self.thumb_canvas.yview_scroll(-1 if event.delta > 0 else 1, "units")

    # ---------- Página ----------

    def draw_page(self):
        canvas = self.canvas
        canvas.delete("all")
        if not self.pdf:
            self.page_photo = None
            canvas.configure(scrollregion=(0, 0, 0, 0))
            canvas.create_text(max(canvas.winfo_width(), 400) // 2, max(canvas.winfo_height(), 300) // 2,
                               text="Clique em Abrir para escolher um PDF", fill="white",
                               font=("Segoe UI", 14))
            return
        page = self.pdf.page(self.current)
        if self.fit_width:
            available = max(canvas.winfo_width() - 40, 200)
            self.zoom = max(MIN_ZOOM, min(available / page.rect.width, MAX_ZOOM))
        matrix = pymupdf.Matrix(self.zoom, self.zoom)
        self.page_photo = photo_from_pixmap(page.get_pixmap(matrix=matrix, alpha=False))
        width, height = self.page_photo.width(), self.page_photo.height()
        ox = max(20, (canvas.winfo_width() - width) // 2)
        oy = 20
        self.origin = (ox, oy)
        canvas.create_image(ox, oy, image=self.page_photo, anchor="nw", tags="page")
        canvas.configure(scrollregion=(0, 0, max(width + 40, canvas.winfo_width()), height + 40))
        canvas.configure(cursor=MODE_CURSORS.get(self.mode.get(), ""))
        self.draw_signature()
        self.draw_line_selection()
        self.update_status()
        # Libera o cache de renderização, que por padrão pode chegar a 256 MB.
        pymupdf.TOOLS.store_shrink(100)

    def to_page(self, event):
        ox, oy = self.origin
        return ((self.canvas.canvasx(event.x) - ox) / self.zoom,
                (self.canvas.canvasy(event.y) - oy) / self.zoom)

    def on_resize(self, _event):
        if self.resize_job:
            self.root.after_cancel(self.resize_job)
        self.resize_job = self.root.after(120, self.draw_page)

    def change_zoom(self, factor):
        self.fit_width = False
        self.zoom = max(MIN_ZOOM, min(self.zoom * factor, MAX_ZOOM))
        self.draw_page()

    def zoom_fit(self):
        self.fit_width = True
        self.draw_page()

    def on_zoom_wheel(self, event):
        if self.pdf:
            self.change_zoom(1.15 if event.delta > 0 else 1 / 1.15)
        return "break"

    def on_page_wheel(self, event):
        if not self.pdf:
            return
        top, bottom = self.canvas.yview()
        if event.delta < 0 and bottom >= 1.0:
            if self.current < len(self.pdf) - 1 and not self.placing:
                self.go_to(self.current + 1)
        elif event.delta > 0 and top <= 0.0:
            if self.current > 0 and not self.placing:
                self.go_to(self.current - 1)
                self.canvas.yview_moveto(1.0)
        else:
            self.canvas.yview_scroll(-1 if event.delta > 0 else 1, "units")

    # ---------- Correção de texto ----------

    def on_mode_change(self):
        self.cancel_signature()
        self.cancel_line_selection()
        self.hover_item = None
        self.canvas.delete("hover")
        self.canvas.configure(cursor=MODE_CURSORS.get(self.mode.get(), ""))
        self.update_status()

    def on_escape(self, _event):
        if self.placing:
            self.cancel_signature()
        elif self.selecting_lines:
            self.cancel_line_selection()
        elif self.mode.get() != "view":
            self.mode.set("view")
            self.on_mode_change()

    def forget_page_items(self):
        self.runs = None
        self.images = None
        self.hover_item = None

    def current_runs(self):
        if self.runs is None:
            self.runs = pdf_core.text_runs(self.pdf.page(self.current))
        return self.runs

    def current_images(self):
        if self.images is None:
            self.images = pdf_core.page_images(self.pdf.page(self.current))
        return self.images

    def on_page_motion(self, event):
        mode = self.mode.get()
        if not self.pdf or mode == "view" or self.placing:
            return
        x, y = self.to_page(event)
        page = self.pdf.page(self.current)
        if mode == "text":
            item = pdf_core.run_at(page, self.current_runs(), x, y)
        else:
            item = pdf_core.image_at(page, self.current_images(), x, y)
        if item is self.hover_item:
            return
        self.hover_item = item
        self.canvas.delete("hover")
        if item:
            rect = pdf_core.display_rect(page, item)
            ox, oy = self.origin
            self.canvas.create_rectangle(ox + rect.x0 * self.zoom - 2, oy + rect.y0 * self.zoom - 1,
                                         ox + rect.x1 * self.zoom + 2, oy + rect.y1 * self.zoom + 1,
                                         outline=HOVER_COLOR, width=2, tags="hover")

    def highlight_selection(self, runs):
        self.canvas.delete("selection")
        if not self.pdf or not runs:
            return
        page = self.pdf.page(self.current)
        ox, oy = self.origin
        for run in runs:
            rect = pdf_core.display_rect(page, run)
            self.canvas.create_rectangle(ox + rect.x0 * self.zoom - 2, oy + rect.y0 * self.zoom - 1,
                                         ox + rect.x1 * self.zoom + 2, oy + rect.y1 * self.zoom + 1,
                                         outline=SELECT_COLOR, width=2, tags="selection")

    def clear_selection_highlight(self):
        self.canvas.delete("selection")

    def start_line_selection(self, initial_run):
        self.cancel_signature()
        self.selecting_lines = True
        self.selected_runs = [initial_run]
        self.select_bar.pack(side="top", fill="x", before=self.body)
        self.draw_line_selection()
        self.update_status("Selecione as linhas adicionais na página e clique em Editar selecionadas.")

    def draw_line_selection(self):
        self.canvas.delete("line_select")
        if not self.selecting_lines or not self.pdf:
            return
        count = len(self.selected_runs)
        label = "1 linha selecionada" if count == 1 else f"{count} linhas selecionadas"
        self.select_label.configure(
            text=f"Seleção explícita ({label}). Clique nas linhas desejadas e confirme em Editar selecionadas."
        )
        page = self.pdf.page(self.current)
        ox, oy = self.origin
        for run in self.selected_runs:
            rect = pdf_core.display_rect(page, run)
            self.canvas.create_rectangle(ox + rect.x0 * self.zoom - 2, oy + rect.y0 * self.zoom - 1,
                                         ox + rect.x1 * self.zoom + 2, oy + rect.y1 * self.zoom + 1,
                                         outline=SELECT_COLOR, width=2, tags="line_select")

    def toggle_line_selection_at(self, x, y):
        page = self.pdf.page(self.current)
        run = pdf_core.run_at(page, self.current_runs(), x, y)
        if run is None:
            return
        existing = next((i for i, item in enumerate(self.selected_runs)
                         if item.text == run.text and item.bbox == run.bbox), None)
        if existing is not None:
            self.selected_runs.pop(existing)
        else:
            self.selected_runs.append(run)
        self.draw_line_selection()

    def confirm_line_selection(self):
        if not self.selecting_lines or not self.pdf:
            return
        page = self.pdf.page(self.current)
        paragraph, reason = pdf_core.build_paragraph_from_runs(page, self.selected_runs)
        if paragraph is None:
            messagebox.showwarning(APP_TITLE, reason)
            return
        first_run = paragraph.runs[0]
        self.cancel_line_selection()
        self._open_text_editor(first_run, paragraph=paragraph)

    def cancel_line_selection(self):
        if self.selecting_lines:
            self.selecting_lines = False
            self.selected_runs = []
            self.select_bar.pack_forget()
            self.canvas.delete("line_select")
            self.update_status()

    def edit_text_at(self, x, y):
        page = self.pdf.page(self.current)
        run = pdf_core.run_at(page, self.current_runs(), x, y)
        if run is None:
            if not self.current_runs():
                messagebox.showinfo(APP_TITLE, "Esta página não tem texto editável. "
                                               "Ela provavelmente é uma imagem ou foi digitalizada.")
            return
        paragraph, notice = pdf_core.paragraph_at(page, run)
        self._open_text_editor(run, paragraph=paragraph, notice=notice)

    def _open_text_editor(self, run, paragraph=None, notice=""):
        draft_text = None
        draft_color = run.color
        draft_scope = None
        current_notice = notice
        try:
            while True:
                self.highlight_selection(paragraph.runs if paragraph else [run])
                options = {}
                if paragraph:
                    options["paragraph"] = paragraph
                if current_notice:
                    options["notice"] = current_notice
                dialog = TextDialog(self.root, run.text, draft_color, **options)
                if draft_text is not None and getattr(dialog, "supports_retry", False) is True:
                    dialog.set_draft(draft_text, draft_scope)
                self.root.wait_window(dialog)
                if getattr(dialog, "select_lines_requested", False) is True:
                    self.clear_selection_highlight()
                    self.start_line_selection(run)
                    return
                use_paragraph = paragraph is not None and getattr(dialog, "paragraph_mode", False) is True
                original = paragraph.text if use_paragraph else run.text
                if dialog.result is None or (dialog.result.strip() == original.strip() and dialog.color == run.color):
                    return
                try:
                    if use_paragraph:
                        result = self.pdf.replace_paragraph(self.current, paragraph, dialog.result, dialog.color)
                    else:
                        result = self.pdf.replace_text(self.current, run, dialog.result, dialog.color)
                except ValueError as exc:
                    self.refresh_all()
                    self.update_status("Correção cancelada; o documento foi preservado.")
                    messagebox.showerror(APP_TITLE, f"Não foi possível corrigir o texto.\n\n{exc}")
                    if getattr(dialog, "supports_retry", False) is True:
                        draft_text = dialog.result
                        draft_color = dialog.color
                        draft_scope = "paragraph" if use_paragraph else "line"
                        current_notice = str(exc)
                        continue
                    return
                except Exception as exc:
                    self.refresh_all()
                    self.update_status("Correção cancelada; o documento foi preservado.")
                    messagebox.showerror(APP_TITLE, f"Não foi possível corrigir o texto.\n\n{exc}")
                    return
                self.refresh_all()
                notes = []
                if result.similar_font:
                    notes.append("foi usada a fonte mais parecida disponível")
                if result.shrunk:
                    notes.append("a letra foi reduzida para caber na página")
                if result.may_overlap:
                    notes.append("o texto pode ter encostado no trecho seguinte")
                message = "Texto corrigido"
                self.update_status(f"{message}: {'; '.join(notes)}." if notes else f"{message}.")
                return
        finally:
            self.clear_selection_highlight()

    # ---------- Assinatura ----------

    def signature_dialog(self):
        choice = SignatureChoice(self.root, self.signature_png is not None)
        self.root.wait_window(choice)
        png = None
        if choice.choice == "previous":
            png = self.signature_png
        elif choice.choice == "draw":
            dialog = DrawDialog(self.root)
            self.root.wait_window(dialog)
            png = dialog.result
        elif choice.choice == "file":
            path = filedialog.askopenfilename(title="Escolha a imagem da assinatura", filetypes=IMAGE_TYPES)
            if path:
                try:
                    png = pdf_core.prepare_signature(path)
                except Exception as exc:
                    messagebox.showerror(APP_TITLE, f"Não foi possível usar esta imagem.\n\n{exc}")
        if png:
            self.start_placing(png)

    def start_placing(self, png):
        import io
        from PIL import Image

        self.signature_png = png
        self.mode.set("view")
        self.on_mode_change()
        image = Image.open(io.BytesIO(png))
        image.load()
        page = self.pdf.page(self.current)
        width = page.rect.width * 0.3
        height = width * image.height / image.width
        # Começa no meio do trecho visível, para não surgir fora da tela.
        ox, oy = self.origin
        center_x = (self.canvas.canvasx(self.canvas.winfo_width() / 2) - ox) / self.zoom
        center_y = (self.canvas.canvasy(self.canvas.winfo_height() / 2) - oy) / self.zoom
        x = max(0, min(center_x - width / 2, page.rect.width - width))
        y = max(0, min(center_y - height / 2, page.rect.height - height))
        self.placing = {"image": image, "x": x, "y": y, "w": width, "h": height, "photo": None}
        self.sign_bar.pack(side="top", fill="x", before=self.body)
        self.draw_signature()

    def draw_signature(self):
        from_canvas = self.canvas
        from_canvas.delete("sign")
        sign = self.placing
        if not sign:
            return
        from PIL import ImageTk

        ox, oy = self.origin
        x0, y0 = ox + sign["x"] * self.zoom, oy + sign["y"] * self.zoom
        width, height = max(int(sign["w"] * self.zoom), 1), max(int(sign["h"] * self.zoom), 1)
        sign["photo"] = ImageTk.PhotoImage(sign["image"].resize((width, height)))
        from_canvas.create_image(x0, y0, image=sign["photo"], anchor="nw", tags="sign")
        from_canvas.create_rectangle(x0, y0, x0 + width, y0 + height, outline=SELECT_COLOR,
                                     dash=(4, 3), tags="sign")
        from_canvas.create_rectangle(x0 + width - 7, y0 + height - 7, x0 + width + 7, y0 + height + 7,
                                     fill=SELECT_COLOR, outline="white", tags="sign")

    def on_page_press(self, event):
        if not self.pdf:
            return
        x, y = self.to_page(event)
        sign = self.placing
        if sign:
            margin = 10 / self.zoom
            if abs(x - (sign["x"] + sign["w"])) <= margin and abs(y - (sign["y"] + sign["h"])) <= margin:
                self.drag = {"kind": "resize"}
            elif sign["x"] <= x <= sign["x"] + sign["w"] and sign["y"] <= y <= sign["y"] + sign["h"]:
                self.drag = {"kind": "move", "dx": x - sign["x"], "dy": y - sign["y"]}
            return
        if self.selecting_lines:
            self.toggle_line_selection_at(x, y)
            return
        if self.mode.get() == "text":
            self.edit_text_at(x, y)
        elif self.mode.get() == "erase":
            self.remove_image_at(x, y)

    def on_page_drag(self, event):
        sign = self.placing
        if not sign or not self.drag:
            return
        x, y = self.to_page(event)
        page = self.pdf.page(self.current)
        if self.drag["kind"] == "move":
            sign["x"] = max(0, min(x - self.drag["dx"], page.rect.width - sign["w"]))
            sign["y"] = max(0, min(y - self.drag["dy"], page.rect.height - sign["h"]))
        else:
            ratio = sign["h"] / sign["w"]
            width = max(20, min(x - sign["x"], page.rect.width - sign["x"]))
            if sign["y"] + width * ratio > page.rect.height:
                width = (page.rect.height - sign["y"]) / ratio
            sign["w"], sign["h"] = width, width * ratio
        self.draw_signature()

    def apply_signature(self):
        sign = self.placing
        if not sign:
            return
        rect = (sign["x"], sign["y"], sign["x"] + sign["w"], sign["y"] + sign["h"])
        self.pdf.add_signature(self.current, rect, self.signature_png)
        self.cancel_signature()
        self.refresh_all()
        self.update_status("Assinatura aplicada.")

    def cancel_signature(self):
        if self.placing:
            self.placing = None
            self.drag = None
            self.sign_bar.pack_forget()
            self.canvas.delete("sign")

    def remove_image_at(self, x, y):
        image = pdf_core.image_at(self.pdf.page(self.current), self.current_images(), x, y)
        if image is None:
            self.update_status("Nenhuma assinatura neste ponto. Passe o mouse até ela ficar destacada e clique.")
            return
        if not messagebox.askyesno(APP_TITLE, "Remover a assinatura ou imagem destacada?"):
            return
        try:
            self.pdf.remove_image(self.current, image)
        except ValueError as exc:
            messagebox.showwarning(APP_TITLE, str(exc))
            return
        self.refresh_all()
        self.update_status("Assinatura removida. Use Desfazer para trazê-la de volta.")


def main():
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except (AttributeError, OSError):
        pass
    root = tk.Tk()
    app = App(root)
    root.state("zoomed")

    def report_error(_type, value, _traceback):
        messagebox.showerror(APP_TITLE, f"Ocorreu um erro inesperado:\n\n{value}")

    root.report_callback_exception = report_error
    if len(sys.argv) > 1 and os.path.isfile(sys.argv[1]):
        root.after(100, lambda: app.open_path(sys.argv[1]))
    root.mainloop()


if __name__ == "__main__":
    main()
