"""Operações em PDF do Editor de PDF, sem nenhuma dependência da interface."""
import io
import os
import re
import shutil
import sys
import tempfile
import zlib
from dataclasses import dataclass

# Em um .exe sem console não existe stdout, e a PyMuPDF escreve avisos nele.
if sys.stdout is None:
    sys.stdout = open(os.devnull, "w", encoding="utf-8")
if sys.stderr is None:
    sys.stderr = open(os.devnull, "w", encoding="utf-8")

import pymupdf

pymupdf.TOOLS.mupdf_display_errors(False)
pymupdf.TOOLS.mupdf_display_warnings(False)

MAX_UNDO = 15
# Imagens maiores que esta fração da página são tratadas como digitalização, não como assinatura.
MAX_REMOVABLE_IMAGE_SHARE = 0.6
FONTS_DIR = os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts")

# Família normalizada -> arquivos (normal, negrito, itálico, negrito itálico).
SYSTEM_FONTS = {
    "arial": ("arial.ttf", "arialbd.ttf", "ariali.ttf", "arialbi.ttf"),
    "helvetica": ("arial.ttf", "arialbd.ttf", "ariali.ttf", "arialbi.ttf"),
    "calibri": ("calibri.ttf", "calibrib.ttf", "calibrii.ttf", "calibriz.ttf"),
    "cambria": ("cambria.ttc", "cambriab.ttf", "cambriai.ttf", "cambriaz.ttf"),
    "times": ("times.ttf", "timesbd.ttf", "timesi.ttf", "timesbi.ttf"),
    "timesnewroman": ("times.ttf", "timesbd.ttf", "timesi.ttf", "timesbi.ttf"),
    "courier": ("cour.ttf", "courbd.ttf", "couri.ttf", "courbi.ttf"),
    "couriernew": ("cour.ttf", "courbd.ttf", "couri.ttf", "courbi.ttf"),
    "verdana": ("verdana.ttf", "verdanab.ttf", "verdanai.ttf", "verdanaz.ttf"),
    "tahoma": ("tahoma.ttf", "tahomabd.ttf", "tahoma.ttf", "tahomabd.ttf"),
    "segoeui": ("segoeui.ttf", "segoeuib.ttf", "segoeuii.ttf", "segoeuiz.ttf"),
    "georgia": ("georgia.ttf", "georgiab.ttf", "georgiai.ttf", "georgiaz.ttf"),
    "trebuchetms": ("trebuc.ttf", "trebucbd.ttf", "trebucit.ttf", "trebucbi.ttf"),
}


class PasswordRequired(Exception):
    """O PDF é protegido e a senha não foi informada ou está errada."""


class NotAPdf(Exception):
    """O arquivo não é um PDF válido."""


def open_pdf(path, password=None):
    try:
        doc = pymupdf.open(path)
    except Exception as exc:
        raise NotAPdf(str(exc)) from exc
    if not doc.is_pdf:
        doc.close()
        raise NotAPdf(path)
    if doc.needs_pass and not (password and doc.authenticate(password)):
        doc.close()
        raise PasswordRequired(path)
    return doc


@dataclass
class TextRun:
    """Trecho contínuo de uma linha, com o mesmo estilo, em coordenadas sem rotação."""
    text: str
    bbox: tuple
    origin: tuple
    font: str
    size: float
    color: int
    flags: int
    next_x: float | None = None


@dataclass
class EditResult:
    similar_font: bool = False
    may_overlap: bool = False
    shrunk: bool = False


@dataclass
class PlacedImage:
    """Uma imagem desenhada na página, em coordenadas sem rotação."""
    xref: int
    names: tuple
    occurrence: int
    bbox: tuple


class _Unrotated:
    """Zera a rotação da página durante uma edição, porque a escrita usa coordenadas sem rotação."""

    def __init__(self, page):
        self.page = page
        self.rotation = page.rotation

    def __enter__(self):
        self.page.set_rotation(0)
        return self.page

    def __exit__(self, *_):
        self.page.set_rotation(self.rotation)


def _style(span):
    return span["font"], round(span["size"], 2), span["color"]


def _finish_run(pieces, runs):
    text = "".join(s["text"] for s in pieces).rstrip()
    if not text.strip():
        return
    # Espaços nas pontas podem ter outra fonte, mas não fazem parte do que aparece na tela.
    styled = next(s for s in pieces if s["text"].strip())
    rect = pymupdf.Rect()
    for span in pieces:
        if span["text"].strip():
            rect |= pymupdf.Rect(span["bbox"])
    first = pieces[0]
    if not first["text"].strip():
        text = text.lstrip()
        first = styled
    runs.append(TextRun(text, tuple(rect), tuple(first["origin"]), styled["font"],
                        styled["size"], styled["color"], styled["flags"]))


def text_runs(page):
    """Lista os trechos horizontais de texto da página."""
    runs = []
    with _Unrotated(page):
        data = page.get_text("dict", flags=pymupdf.TEXTFLAGS_TEXT)
    for block in data["blocks"]:
        for line in block.get("lines", []):
            if abs(line["dir"][1]) > 0.01 or line["dir"][0] <= 0:
                continue
            line_runs = []
            pieces = []
            for span in line["spans"]:
                current = next((s for s in pieces if s["text"].strip()), None)
                if span["text"].strip() and current and _style(span) != _style(current):
                    _finish_run(pieces, line_runs)
                    pieces = []
                pieces.append(span)
            if pieces:
                _finish_run(pieces, line_runs)
            for run, following in zip(line_runs, line_runs[1:]):
                run.next_x = following.bbox[0]
            runs.extend(line_runs)
    return runs


def run_at(page, runs, x, y):
    """Encontra o trecho no ponto (x, y) da página como ela aparece na tela."""
    point = pymupdf.Point(x, y) * page.derotation_matrix
    best = None
    for run in runs:
        if pymupdf.Rect(run.bbox).contains(point):
            if best is None or run.size < best.size:
                best = run
    return best


def display_rect(page, run):
    return (pymupdf.Rect(run.bbox) * page.rotation_matrix).normalize()


def _family(font_name):
    name = font_name.split("+")[-1]
    name = re.split(r"[-,]", name)[0]
    name = re.sub(r"(PSMT|PS|MT)$", "", name)
    name = re.sub(r"(\s*(Regular|Bold|Italic|Oblique))+$", "", name, flags=re.I)
    return re.sub(r"[^a-z0-9]", "", name.lower())


def _has_all_glyphs(font, text):
    return all(ch.isspace() or font.has_glyph(ord(ch)) for ch in text)


def _system_font(family, bold, italic):
    files = SYSTEM_FONTS.get(family)
    if not files:
        return None
    path = os.path.join(FONTS_DIR, files[(1 if bold else 0) + (2 if italic else 0)])
    return path if os.path.exists(path) else None


def _embedded_font(doc, page, run):
    wanted = run.font.split("+")[-1].lower()
    for info in page.get_fonts(full=True):
        if info[3].split("+")[-1].lower() != wanted or info[1] == "n/a":
            continue
        buffer = doc.extract_font(info[0])[3]
        if buffer:
            return buffer
    return None


def _resolve_font(doc, page, run, text):
    """Escolhe a fonte: mesma família do Windows, a embutida no PDF ou a mais parecida."""
    lowered = run.font.lower()
    bold = bool(run.flags & 16) or "bold" in lowered or "black" in lowered
    italic = bool(run.flags & 2) or "italic" in lowered or "oblique" in lowered

    path = _system_font(_family(run.font), bold, italic)
    if path:
        font = pymupdf.Font(fontfile=path)
        if _has_all_glyphs(font, text):
            return font, {"fontfile": path}, False

    buffer = _embedded_font(doc, page, run)
    if buffer:
        try:
            font = pymupdf.Font(fontbuffer=buffer)
            if _has_all_glyphs(font, text):
                return font, {"fontbuffer": buffer}, False
        except Exception:
            pass

    family = "couriernew" if run.flags & 8 else "timesnewroman" if run.flags & 4 else "arial"
    path = _system_font(family, bold, italic)
    if path:
        return pymupdf.Font(fontfile=path), {"fontfile": path}, True
    return pymupdf.Font("helv"), {"fontname": "helv"}, True


def replace_run(doc, page, run, new_text, color=None):
    """Remove o trecho de verdade e escreve o novo texto na mesma posição."""
    result = EditResult()
    new_text = new_text.strip()
    color = run.color if color is None else color
    with _Unrotated(page):
        rect = pymupdf.Rect(run.bbox)
        middle = (rect.y0 + rect.y1) / 2
        band = max(run.size * 0.12, 0.5)
        # Faixa estreita para não atingir as linhas vizinhas nem o trecho ao lado.
        target = pymupdf.Rect(rect.x0 + 0.2, middle - band, rect.x1 - 0.2, middle + band)
        page.add_redact_annot(target, fill=False)
        page.apply_redactions(images=pymupdf.PDF_REDACT_IMAGE_NONE,
                              graphics=pymupdf.PDF_REDACT_LINE_ART_NONE,
                              text=pymupdf.PDF_REDACT_TEXT_REMOVE)
        if not new_text:
            return result

        font, source, result.similar_font = _resolve_font(doc, page, run, new_text)
        size = run.size
        width = font.text_length(new_text, fontsize=size)
        limit = page.rect.x1 - 10
        if run.origin[0] + width > limit and width > 0:
            size *= (limit - run.origin[0]) / width
            width = font.text_length(new_text, fontsize=size)
            result.shrunk = True
        if run.next_x is not None and run.origin[0] + width > run.next_x:
            result.may_overlap = True

        fontname = source.get("fontname")
        if fontname is None:
            key = source.get("fontfile", "").encode() or source["fontbuffer"]
            fontname = "EPDF" + format(zlib.crc32(key), "x")
            page.insert_font(fontname=fontname, **source)
        # Palavra por palavra: em fontes TrueType, o espaço escrito vira U+00A0 e
        # atrapalha a busca no PDF. Sem ele, a leitura do PDF deduz o espaço normal.
        x = run.origin[0]
        for piece in re.findall(r"\s+|\S+", new_text):
            if not piece.isspace():
                page.insert_text((x, run.origin[1]), piece, fontname=fontname, fontsize=size,
                                 color=pymupdf.sRGB_to_pdf(color))
            x += font.text_length(piece, fontsize=size)
    return result


def prepare_signature(path):
    """Carrega uma imagem de assinatura e torna transparente o fundo claro."""
    from PIL import Image, ImageOps

    with Image.open(path) as source:
        image = ImageOps.exif_transpose(source).convert("RGBA")
        had_alpha = "A" in source.getbands() or "transparency" in source.info
    image.thumbnail((1400, 1400))
    if not had_alpha or image.getchannel("A").getextrema()[0] == 255:
        gray = image.convert("L")
        alpha = gray.point(lambda v: 0 if v >= 235 else min(255, (235 - v) * 2))
        image.putalpha(alpha)
    box = image.getchannel("A").getbbox()
    if box:
        image = image.crop(box)
    return _png(image)


def signature_from_strokes(strokes, color=(10, 30, 110, 255)):
    """Desenha os traços feitos com o mouse em uma imagem transparente."""
    from PIL import Image, ImageDraw

    points = [p for stroke in strokes for p in stroke]
    if not points:
        return None
    scale, margin = 3, 6
    x0, y0 = min(p[0] for p in points), min(p[1] for p in points)
    x1, y1 = max(p[0] for p in points), max(p[1] for p in points)
    size = (int((x1 - x0 + 2 * margin) * scale) + 1, int((y1 - y0 + 2 * margin) * scale) + 1)
    image = Image.new("RGBA", size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    width = 3 * scale
    for stroke in strokes:
        scaled = [((x - x0 + margin) * scale, (y - y0 + margin) * scale) for x, y in stroke]
        if len(scaled) > 1:
            draw.line(scaled, fill=color, width=width, joint="curve")
        for x, y in scaled:
            draw.ellipse((x - width / 2, y - width / 2, x + width / 2, y + width / 2), fill=color)
    return _png(image)


def _png(image):
    buffer = io.BytesIO()
    image.save(buffer, "PNG", optimize=True)
    return buffer.getvalue()


def insert_signature(page, rect, png):
    """Insere a assinatura no retângulo (x0, y0, x1, y1) da página como aparece na tela."""
    rotation = page.rotation
    target = (pymupdf.Rect(rect) * page.derotation_matrix).normalize()
    with _Unrotated(page):
        page.insert_image(target, stream=png, keep_proportion=False, rotate=rotation)


def page_images(page):
    """Lista as imagens que podem ser removidas da página, da mais ao fundo para a mais à frente."""
    # Repetir a mesma assinatura na página cria outro nome para a mesma imagem.
    names = {}
    for info in page.get_images(full=True):
        if info[9] == 0:
            names.setdefault(info[0], []).append(info[7])
    seen = {}
    images = []
    with _Unrotated(page):
        limit = page.rect.get_area() * MAX_REMOVABLE_IMAGE_SHARE
        infos = page.get_image_info(xrefs=True)
    for info in infos:
        xref = info["xref"]
        if xref not in names:
            continue
        occurrence = seen.get(xref, 0)
        seen[xref] = occurrence + 1
        if pymupdf.Rect(info["bbox"]).get_area() < limit:
            images.append(PlacedImage(xref, tuple(names[xref]), occurrence, tuple(info["bbox"])))
    return images


def image_at(page, images, x, y):
    """Encontra a imagem mais à frente no ponto (x, y) da página como ela aparece na tela."""
    point = pymupdf.Point(x, y) * page.derotation_matrix
    for image in reversed(images):
        if pymupdf.Rect(image.bbox).contains(point):
            return image
    return None


def _image_calls(names):
    alternatives = b"|".join(re.escape(name.encode()) for name in names)
    return re.compile(rb"/(" + alternatives + rb")\s+Do\b")


def remove_image(doc, page, image):
    """Apaga só este desenho da imagem. A mesma imagem pode estar em outros lugares do documento."""
    calls = _image_calls(image.names)
    streams = [(xref, doc.xref_stream(xref)) for xref in page.get_contents()]
    found = [(xref, data, match) for xref, data in streams for match in calls.finditer(data)]
    with _Unrotated(page):
        drawn = sum(info["xref"] == image.xref for info in page.get_image_info(xrefs=True))
    # Se as contagens divergem, parte dos desenhos está aninhada e a ordem não é confiável.
    if len(found) != drawn:
        raise ValueError("Esta imagem faz parte de um elemento do PDF que não pode ser removido.")
    xref, data, match = found[image.occurrence]
    doc.update_stream(xref, data[:match.start()] + data[match.end():])
    _forget_image(doc, page, match.group(1).decode())


def _forget_image(doc, page, name):
    """Tira a referência da página para a imagem não continuar dentro do arquivo salvo."""
    calls = _image_calls([name])
    for other in doc:
        if any(calls.search(doc.xref_stream(xref)) for xref in other.get_contents()):
            return
    key = f"Resources/XObject/{name}"
    if doc.xref_get_key(page.xref, key)[0] != "null":
        doc.xref_set_key(page.xref, key, "null")


class PdfDocument:
    """Documento aberto, com histórico de desfazer guardado em disco para poupar RAM."""

    def __init__(self, path, password=None):
        self.path = os.path.abspath(path)
        self.password = password
        self.doc = open_pdf(path, password)
        self.modified = False
        self._undo = []
        self._tmp = tempfile.mkdtemp(prefix="editorpdf_")
        self._counter = 0

    def __len__(self):
        return self.doc.page_count

    def page(self, index):
        return self.doc[index]

    def snapshot(self):
        self._counter += 1
        path = os.path.join(self._tmp, f"{self._counter}.pdf")
        self.doc.save(path, encryption=pymupdf.PDF_ENCRYPT_KEEP)
        self._undo.append((path, self.modified))
        if len(self._undo) > MAX_UNDO:
            os.remove(self._undo.pop(0)[0])

    @property
    def can_undo(self):
        return bool(self._undo)

    def undo(self):
        path, modified = self._undo.pop()
        self.doc.close()
        self.doc = open_pdf(path, self.password)
        self.modified = modified

    def merge(self, paths_docs):
        self.snapshot()
        for other in paths_docs:
            self.doc.insert_pdf(other)
        self.modified = True

    def delete_pages(self, indexes):
        if len(set(indexes)) >= len(self):
            raise ValueError("O documento precisa manter ao menos uma página.")
        self.snapshot()
        self.doc.delete_pages(sorted(set(indexes)))
        self.modified = True

    def rotate_pages(self, indexes, degrees=90):
        self.snapshot()
        for index in indexes:
            page = self.doc[index]
            page.set_rotation((page.rotation + degrees) % 360)
        self.modified = True

    def reorder(self, order):
        self.snapshot()
        self.doc.select(list(order))
        self.modified = True

    def replace_text(self, index, run, new_text, color=None):
        self.snapshot()
        result = replace_run(self.doc, self.doc[index], run, new_text, color)
        self.modified = True
        return result

    def add_signature(self, index, rect, png):
        self.snapshot()
        insert_signature(self.doc[index], rect, png)
        self.modified = True

    def remove_image(self, index, image):
        self.snapshot()
        try:
            remove_image(self.doc, self.doc[index], image)
        except ValueError:
            os.remove(self._undo.pop()[0])
            raise
        self.modified = True

    def save_as(self, path):
        """Grava em um novo arquivo. O original aberto nunca é sobrescrito."""
        target = os.path.abspath(path)
        if os.path.normcase(target) == os.path.normcase(self.path):
            raise ValueError("Escolha outro nome: o arquivo original não é sobrescrito.")
        partial = target + ".tmp"
        try:
            # Sem isso, cada fonte usada na correção entra inteira e aumenta muito o arquivo.
            try:
                self.doc.subset_fonts()
            except Exception:
                pass
            self.doc.save(partial, garbage=3, deflate=True, encryption=pymupdf.PDF_ENCRYPT_KEEP)
            os.replace(partial, target)
        finally:
            if os.path.exists(partial):
                os.remove(partial)
        self.modified = False

    def close(self):
        self.doc.close()
        shutil.rmtree(self._tmp, ignore_errors=True)
