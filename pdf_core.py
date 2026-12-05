"""Operações em PDF do Editor de PDF, sem nenhuma dependência da interface."""
import io
import os
import re
import shutil
import sys
import tempfile
import uuid
from statistics import median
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
class Paragraph:
    """Área de prosa homogênea; não é sinônimo de bloco retornado pelo PDF."""
    runs: tuple
    left: float
    right: float
    indent: float
    line_height: float
    alignment: str
    last_alignment: str
    bottom: float

    @property
    def text(self):
        # Somente quebras visuais confirmadas são unidas. Hífens são ambíguos.
        return " ".join(run.text for run in self.runs)

    @property
    def bbox(self):
        box = pymupdf.Rect()
        for run in self.runs:
            box |= pymupdf.Rect(run.bbox)
        return tuple(box)


def _same_text_style(a, b):
    return (a.font == b.font and abs(a.size - b.size) < .1
            and a.color == b.color and a.flags == b.flags)


def _paragraph_alignment(page, lines):
    tolerance = max(1.5, lines[0].size * .15)
    lefts = [r.origin[0] for r in lines]
    rights = [r.bbox[2] for r in lines]
    centers = [(a + b) / 2 for a, b in zip(lefts, rights)]
    stable = lambda values: max(values) - min(values) <= tolerance
    left = median(lefts[1:])
    right = max(rights)
    if stable(lefts[1:]) and stable(rights[:-1]):
        # Margens iguais sozinhas não provam justificação: exige espaços expandidos.
        nominal = pymupdf.Font("tiro" if _fallback_family(lines[0]) == "timesnewroman" else "helv")
        space = nominal.text_length(" ", fontsize=lines[0].size)
        gaps = []
        for line in lines[:-1]:
            words = sorted((w for w in page.get_text("words")
                            if abs(w[3] - line.bbox[3]) < tolerance
                            and w[0] >= line.bbox[0] - tolerance
                            and w[2] <= line.bbox[2] + tolerance), key=lambda w: w[0])
            gaps.extend(b[0] - a[2] for a, b in zip(words, words[1:]))
        if gaps and median(gaps) > space * 1.22:
            if abs(lefts[-1] - left) <= tolerance:
                last = "left"
            elif abs(rights[-1] - right) <= tolerance:
                last = "right"
            elif abs(centers[-1] - (left + right) / 2) <= tolerance:
                last = "center"
            else:
                return None
            return left, right, lefts[0] - left, "justify", last
    if stable(centers) and not stable(lefts):
        return min(lefts), max(rights), 0, "center", "center"
    if stable(rights) and not stable(lefts):
        return min(lefts), max(rights), 0, "right", "right"
    if stable(lefts[1:]) and abs(lefts[0] - left) <= (right - left) * .25:
        # Um parágrafo alinhado à esquerda precisa de margem direita irregular.
        if not stable(rights[:-1]):
            return left, right, lefts[0] - left, "left", "left"
    return None


def paragraph_at(page, selected):
    """Retorna (parágrafo, aviso). Na dúvida, mantém a edição localizada.

    Exige três linhas de prosa, estilo uniforme e passo regular. Não atravessa
    colunas, linhas curtas terminadas, mudanças de recuo ou espaços de parágrafo.
    """
    with _Unrotated(page):
        runs = sorted(text_runs(page), key=lambda r: (round(r.origin[1], 1), r.origin[0]))
        index = next((i for i, r in enumerate(runs)
                      if r.text == selected.text and pymupdf.Rect(r.bbox) == pymupdf.Rect(selected.bbox)), None)
        if index is None:
            return None, "O texto mudou. Selecione o trecho novamente."
        size = selected.size
        nearby = [r for r in runs if 0 < abs(r.origin[1] - selected.origin[1]) < size * 2
                  and pymupdf.Rect(r.bbox).x0 < selected.bbox[2]
                  and r.bbox[2] > selected.bbox[0]]
        if ((len(selected.text.split()) < 4 or selected.bbox[2] - selected.bbox[0] < 140)
                and not any(len(r.text.split()) >= 4 and r.bbox[2] - r.bbox[0] >= 140 for r in nearby)):
            return None, ""
        warning = "Agrupamento ou alinhamento incerto. Edite somente o trecho clicado; o restante será preservado."
        if (selected.flags & 16 or size > 18 or selected.bbox[1] < page.rect.height * .12
                or selected.bbox[3] > page.rect.height * .88):
            return None, warning if nearby else ""

        def connected(a, b):
            dy = b.origin[1] - a.origin[1]
            overlap = min(a.bbox[2], b.bbox[2]) - max(a.bbox[0], b.bbox[0])
            width = min(a.bbox[2] - a.bbox[0], b.bbox[2] - b.bbox[0])
            return (_same_text_style(a, b) and size * 1.05 <= dy <= size * 1.8
                    and overlap >= width * .65 and len(a.text.split()) >= 4
                    and not a.text.rstrip().endswith(("-", "\u00ad", ":")))

        start, stop = index, index + 1
        while start > 0 and connected(runs[start - 1], runs[start]):
            start -= 1
        while stop < len(runs) and connected(runs[stop - 1], runs[stop]):
            stop += 1
        lines = runs[start:stop]
        if len(lines) < 3:
            return None, warning if nearby else ""
        # Uma linha curta encerrada delimita o parágrafo mesmo sem linha em branco.
        width = max(r.bbox[2] - r.bbox[0] for r in lines)
        if any(r.text.rstrip().endswith((".", "!", "?", ";"))
               and r.bbox[2] - r.bbox[0] >= width * .88 for r in lines[:-1]):
            return None, warning  # Quebra intencional e quebra visual indistinguíveis.
        groups, group = [], []
        for line in lines:
            group.append(line)
            if line.text.rstrip().endswith((".", "!", "?", ";")) and line.bbox[2] - line.bbox[0] < width * .88:
                groups.append(group)
                group = []
        if group:
            groups.append(group)
        lines = next(g for g in groups if any(r is runs[index] for r in g))
        if (len(lines) < 3 or any(len(r.text.split()) < 4 for r in lines[:-1])
                or any(r.text.rstrip().endswith(("-", "\u00ad")) for r in lines)):
            return None, warning
        pitch = median(b.origin[1] - a.origin[1] for a, b in zip(lines, lines[1:]))
        if any(abs(b.origin[1] - a.origin[1] - pitch) > size * .12 for a, b in zip(lines, lines[1:])):
            return None, warning
        alignment = _paragraph_alignment(page, lines)
        if alignment is None:
            return None, warning
        left, right, indent, align, last = alignment
        box = pymupdf.Rect(min(left, left + indent), min(r.bbox[1] for r in lines),
                           right, max(r.bbox[3] for r in lines))
        outside = [r for r in runs if all(r is not item for item in lines)]
        # Inclui células sem bordas e colunas paralelas, mesmo fora da caixa.
        if any(box.y0 < r.bbox[3] and r.bbox[1] < box.y1 for r in outside):
            return None, warning
        obstacles = [pymupdf.Rect(r.bbox) for r in outside]
        obstacles += [pymupdf.Rect(info["bbox"]) for info in page.get_image_info()]
        obstacles += [pymupdf.Rect(d["rect"]) + (-1, -1, 1, 1) for d in page.get_drawings()]
        obstacles += [pymupdf.Rect(a.rect) for a in (page.annots() or [])]
        if any(box.intersects(obstacle) for obstacle in obstacles):
            return None, warning
        bottom = page.rect.height * .88
        for obstacle in obstacles:
            if obstacle.x0 < right and obstacle.x1 > box.x0 and obstacle.y0 >= box.y1:
                bottom = min(bottom, obstacle.y0 - max(2, size * .2))
        return Paragraph(tuple(lines), left, right, indent, pitch, align, last, bottom), ""


def layout_paragraph(paragraph, text, font):
    """Mede tudo antes de apagar. Novas quebras explícitas são obrigatórias."""
    if any(ch.isspace() and ch not in " \n\u00a0" for ch in text):
        raise ValueError("Use espaços e quebras de linha; tabulações não podem ser recompostas com segurança.")
    first = paragraph.runs[0]
    rows = []
    for segment in text.strip().split("\n") if text.strip() else []:
        pending = []
        for word in re.findall(r"[^ \n]+ *", segment.strip()):
            limit = paragraph.right - paragraph.left - (paragraph.indent if not rows else 0)
            trial = "".join(pending) + word.rstrip(" ")
            if pending and font.text_length(trial, fontsize=first.size) > limit + .01:
                rows.append(("".join(pending).rstrip(" "), False))
                pending = []
                limit = paragraph.right - paragraph.left
            if font.text_length(word.rstrip(" "), fontsize=first.size) > limit + .01:
                raise ValueError("Uma palavra não cabe na largura original. O parágrafo foi preservado.")
            pending.append(word)
        rows.append(("".join(pending).rstrip(" "), True))
    placed = []
    for i, (line, final) in enumerate(rows):
        x0 = paragraph.left + (paragraph.indent if i == 0 else 0)
        available = paragraph.right - x0
        width = font.text_length(line, fontsize=first.size)
        align = paragraph.last_alignment if final and paragraph.alignment == "justify" else paragraph.alignment
        x = paragraph.right - width if align == "right" else x0 + (available - width) / 2 if align == "center" else x0
        pieces = re.findall(r"[^ \n]+| +", line)
        gaps = sum(piece.isspace() for piece in pieces)
        extra = (available - width) / gaps if align == "justify" and gaps else 0
        y = first.origin[1] + i * paragraph.line_height
        if y + max(first.size * .3, first.bbox[3] - first.origin[1]) > paragraph.bottom:
            raise ValueError("O texto não cabe antes do próximo elemento. Reduza o texto ou edite somente a linha.")
        for piece in pieces:
            if not piece.isspace():
                placed.append((piece, x, y))
            x += font.text_length(piece, fontsize=first.size) + (extra if piece.isspace() else 0)
    return placed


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


def _fallback_family(run):
    name = _family(run.font)
    if any(part in name for part in ("mono", "courier", "consolas")) or run.flags & 8:
        return "couriernew"
    # Alguns PDFs (inclusive DejaVuSans) trazem a flag serif incorreta.
    if any(part in name for part in ("sans", "arial", "helvetica", "calibri", "segoe", "verdana", "tahoma")):
        return "arial"
    if any(part in name for part in ("serif", "times", "cambria", "georgia")):
        return "timesnewroman"
    return "timesnewroman" if run.flags & 4 else "arial"


def _has_all_glyphs(font, text):
    return all(ch.isspace() or font.has_glyph(ord(ch)) for ch in text)


def _validated_font(font, source, text):
    """Exercita o encoding PDF e o rasterizador, não apenas o cmap da fonte."""
    if not _has_all_glyphs(font, text):
        return False
    chars = list(dict.fromkeys(ch for ch in text if not ch.isspace()))
    if not chars:
        return True
    try:
        with pymupdf.open() as probe:
            page = probe.new_page(width=680, height=60 + 45 * ((len(chars) + 15) // 16))
            name = source.get("fontname", "Probe")
            if "fontname" not in source:
                page.insert_font(fontname=name, **source)
            for i, ch in enumerate(chars):
                page.insert_text((20 + i % 16 * 40, 35 + i // 16 * 45), ch,
                                 fontname=name, fontsize=16)
            traced = [ch for span in page.get_texttrace() for ch in span["chars"]]
            if [ch[0] for ch in traced] != [ord(ch) for ch in chars]:
                return False
            if any(ch[1] != font.has_glyph(ord(expected)) for ch, expected in zip(traced, chars)):
                return False
            for i in range(len(chars)):
                x, y = 20 + i % 16 * 40, 35 + i // 16 * 45
                pix = page.get_pixmap(clip=(x - 5, y - 25, x + 30, y + 10),
                                      colorspace=pymupdf.csGRAY, alpha=False)
                if not pix.samples or min(pix.samples) == 255:
                    return False
        return True
    except Exception:
        return False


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
        # A extração de subsets pode conservar os desenhos, mas perder o cmap
        # ou as métricas de espaços não desenhados. Use uma fonte completa.
        if re.match(r"^[A-Z]{6}\+", info[3]):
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
        if _validated_font(font, {"fontfile": path}, text):
            return font, {"fontfile": path}, False

    buffer = _embedded_font(doc, page, run)
    if buffer:
        try:
            font = pymupdf.Font(fontbuffer=buffer)
            if _validated_font(font, {"fontbuffer": buffer}, text):
                return font, {"fontbuffer": buffer}, False
        except Exception:
            pass

    family = _fallback_family(run)
    path = _system_font(family, bold, italic)
    if path:
        font = pymupdf.Font(fontfile=path)
        if _validated_font(font, {"fontfile": path}, text):
            return font, {"fontfile": path}, True
    variants = {"arial": ("helv", "hebo", "heit", "hebi"),
                "timesnewroman": ("tiro", "tibo", "tiit", "tibi"),
                "couriernew": ("cour", "cobo", "coit", "cobi")}
    name = variants[family][int(bold) + 2 * int(italic)]
    font = pymupdf.Font(name)
    # A escrita usa o buffer completo como fonte CID, inclusive para Base14.
    # Validar como Type1/WinAnsi rejeitaria aspas tipográficas que o CID suporta.
    if _validated_font(font, {"fontbuffer": font.buffer}, text):
        return font, {"fontname": name}, True
    raise ValueError("Nenhuma fonte segura consegue representar todos os caracteres deste texto.")


def replace_run(doc, page, run, new_text, color=None):
    """Remove o trecho de verdade e escreve o novo texto na mesma posição."""
    result = EditResult()
    new_text = new_text.strip()
    color = run.color if color is None else color
    if new_text:
        font, source, result.similar_font = _resolve_font(doc, page, run, new_text)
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

        size = run.size
        width = font.text_length(new_text, fontsize=size)
        limit = page.rect.x1 - 10
        if run.origin[0] + width > limit and width > 0:
            size *= (limit - run.origin[0]) / width
            width = font.text_length(new_text, fontsize=size)
            result.shrunk = True
        if run.next_x is not None and run.origin[0] + width > run.next_x:
            result.may_overlap = True

        # Um nome derivado do caminho volta a apontar para a fonte subset antiga
        # depois de salvar. Cada edição precisa de seu próprio recurso.
        fontname = "EPDF" + uuid.uuid4().hex
        if "fontname" in source:
            # Também isola Base14 de recursos preexistentes com outro encoding.
            page.insert_font(fontname=fontname, fontbuffer=font.buffer)
        else:
            page.insert_font(fontname=fontname, **source)
        before = len(page.get_texttrace())
        # Palavra por palavra: em fontes TrueType, o espaço escrito vira U+00A0 e
        # atrapalha a busca no PDF. Sem ele, a leitura do PDF deduz o espaço normal.
        x = run.origin[0]
        for piece in re.findall(r"\s+|\S+", new_text):
            if not piece.isspace():
                page.insert_text((x, run.origin[1]), piece, fontname=fontname, fontsize=size,
                                 color=pymupdf.sRGB_to_pdf(color))
            x += font.text_length(piece, fontsize=size)
        chars = [ch for span in page.get_texttrace()[before:] for ch in span["chars"]
                 if not chr(ch[0]).isspace()]
        expected = [ch for ch in new_text if not ch.isspace()]
        if ([ch[0] for ch in chars] != [ord(ch) for ch in expected]
                or any(ch[1] != font.has_glyph(ord(expected_ch))
                       for ch, expected_ch in zip(chars, expected))):
            raise ValueError("A fonte do PDF não representou o texto corretamente. A correção foi cancelada.")
        page.get_pixmap(alpha=False)
    return result


def _draw_paragraph(page, paragraph, placed, font, source, color):
    name = "EPDF" + uuid.uuid4().hex
    page.insert_font(fontname=name, **({"fontbuffer": font.buffer} if "fontname" in source else source))
    before = len(page.get_texttrace())
    for word, x, y in placed:
        page.insert_text((x, y), word, fontname=name, fontsize=paragraph.runs[0].size,
                         color=pymupdf.sRGB_to_pdf(color))
    traces = page.get_texttrace()[before:]
    actual = [ch for span in traces for ch in span["chars"] if not chr(ch[0]).isspace()]
    expected = [ch for word, _, _ in placed for ch in word if not ch.isspace()]
    if ([ch[0] for ch in actual] != [ord(ch) for ch in expected]
            or any(ch[1] != font.has_glyph(ord(wanted)) for ch, wanted in zip(actual, expected))):
        raise ValueError("A fonte não representou o parágrafo corretamente. A alteração foi cancelada.")
    for trace in traces:
        for ch in trace["chars"]:
            x, y = ch[2]
            if (x < min(paragraph.left, paragraph.left + paragraph.indent) - .1
                    or ch[3][2] > paragraph.right + .5 or ch[3][3] > paragraph.bottom + .1
                    or ch[3][1] < paragraph.bbox[1] - .5
                    or y < paragraph.runs[0].origin[1] - .1):
                raise ValueError("A fonte ultrapassou a área segura do parágrafo.")
    # Confere também a extração e aciona o rasterizador antes do commit.
    box = pymupdf.Rect(min(paragraph.left, paragraph.left + paragraph.indent) - 1,
                       min(r.bbox[1] for r in paragraph.runs) - paragraph.runs[0].size,
                       paragraph.right + 1, paragraph.bottom)
    extracted = page.get_text(clip=box)
    if "".join(extracted.split()) != "".join(expected):
        raise ValueError("O texto extraído divergiu da correção. O parágrafo foi preservado.")
    page.get_pixmap(clip=box, alpha=False)


def replace_paragraph(doc, page, paragraph, new_text, color=None):
    """Recompõe apenas prosa detectada; a sessão fornece a transação externa."""
    with _Unrotated(page):
        confirmed, _ = paragraph_at(page, paragraph.runs[0])
        if confirmed != paragraph:
            raise ValueError("A seleção do parágrafo mudou. Selecione novamente.")
        if any(a.type[0] == pymupdf.PDF_ANNOT_REDACT for a in (page.annots() or [])):
            raise ValueError("Há redações pendentes nesta página. A recomposição foi cancelada.")
        first = paragraph.runs[0]
        color = first.color if color is None else color
        result = EditResult()
        placed = []
        if new_text.strip():
            font, source, result.similar_font = _resolve_font(doc, page, first, new_text)
            placed = layout_paragraph(paragraph, new_text, font)
            with pymupdf.open() as probe:
                target = probe.new_page(width=page.rect.width, height=page.rect.height)
                _draw_paragraph(target, paragraph, placed, font, source, color)

        def signature(traces, exclude=False):
            # MuPDF pode emitir espaços residuais ao reescrever uma redação.
            # A integridade externa é comparada por glifos visíveis e posições;
            # a extração completa da área editada é validada separadamente.
            return [(ch[0], round(ch[2][0], 2), round(ch[2][1], 2), span["color"])
                    for span in traces for ch in span["chars"]
                    if not chr(ch[0]).isspace()
                    and (not exclude or not any((pymupdf.Rect(r.bbox) + (-.25, -.25, .25, .25)).contains(pymupdf.Point(ch[2]))
                                                for r in paragraph.runs))]

        outside = signature(page.get_texttrace(), exclude=True)
        for run in paragraph.runs:
            rect = pymupdf.Rect(run.bbox)
            middle, band = (rect.y0 + rect.y1) / 2, max(run.size * .12, .5)
            page.add_redact_annot((rect.x0 + .2, middle - band, rect.x1 - .2, middle + band), fill=False)
        page.apply_redactions(images=pymupdf.PDF_REDACT_IMAGE_NONE,
                              graphics=pymupdf.PDF_REDACT_LINE_ART_NONE,
                              text=pymupdf.PDF_REDACT_TEXT_REMOVE)
        if signature(page.get_texttrace()) != outside:
            raise ValueError("A remoção atingiria texto fora do parágrafo. A alteração foi cancelada.")
        if placed:
            _draw_paragraph(page, paragraph, placed, font, source, color)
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
        self.doc.save(path, encryption=pymupdf.PDF_ENCRYPT_KEEP, no_new_id=True)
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
        # A cópia só vira o documento ativo depois de validar toda a operação.
        # Falhas não alteram modified nem expulsam entradas de um undo cheio.
        candidate = self._copy_document()
        try:
            result = replace_run(candidate, candidate[index], run, new_text, color)
            self.snapshot()
        except Exception:
            candidate.close()
            raise
        previous, self.doc = self.doc, candidate
        previous.close()
        self.modified = True
        return result

    def replace_paragraph(self, index, paragraph, new_text, color=None):
        candidate = self._copy_document()
        try:
            result = replace_paragraph(candidate, candidate[index], paragraph, new_text, color)
            self.snapshot()
        except Exception:
            candidate.close()
            raise
        previous, self.doc = self.doc, candidate
        previous.close()
        self.modified = True
        return result

    def _copy_document(self):
        data = self.doc.tobytes(encryption=pymupdf.PDF_ENCRYPT_KEEP, no_new_id=True)
        clone = pymupdf.open(stream=data, filetype="pdf")
        if clone.needs_pass and not clone.authenticate(self.password or ""):
            clone.close()
            raise PasswordRequired(self.path)
        return clone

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
        if (os.path.normcase(os.path.realpath(target)) == os.path.normcase(os.path.realpath(self.path))
                or (os.path.exists(target) and os.path.samefile(target, self.path))):
            raise ValueError("Escolha outro nome: o arquivo original não é sobrescrito.")
        partial = target + ".tmp"
        try:
            # Mantém a otimização, sem trocar os glyph IDs do documento vivo.
            with self._copy_document() as output:
                output.subset_fonts()
                output.save(partial, garbage=3, deflate=True, encryption=pymupdf.PDF_ENCRYPT_KEEP)
            os.replace(partial, target)
        finally:
            if os.path.exists(partial):
                os.remove(partial)
        self.modified = False

    def close(self):
        self.doc.close()
        shutil.rmtree(self._tmp, ignore_errors=True)
