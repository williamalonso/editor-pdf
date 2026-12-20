"""Operações em PDF do Editor de PDF, sem nenhuma dependência da interface."""
import io
import os
import re
import shutil
import sys
import tempfile
import unicodedata
import uuid
from collections import Counter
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
MAX_BORDER_THICKNESS = 4.0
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
    block_no: int | None = None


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
    manual: bool = False
    bottom_reason: str = "element"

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


def _same_visual_line(a, b):
    """Indica se dois trechos ocupam a mesma linha visual, tolerando leve encosto vertical entre linhas."""
    overlap = min(a.bbox[3], b.bbox[3]) - max(a.bbox[1], b.bbox[1])
    if overlap <= 0:
        return False
    min_height = min(a.bbox[3] - a.bbox[1], b.bbox[3] - b.bbox[1])
    if min_height <= 0:
        return False
    return abs(a.origin[1] - b.origin[1]) <= max(a.size, b.size) * 0.45 or overlap > min_height * 0.35


def _drawing_rect(drawing, expand_if_degenerate=True):
    """Retorna o retângulo efetivo de um desenho, considerando traços de espessura não nula e bbox degenerada."""
    drect = pymupdf.Rect(drawing["rect"]).normalize()
    if drect.is_infinite:
        return None
    has_stroke = drawing.get("color") is not None
    has_fill = drawing.get("fill") is not None
    if not has_stroke and not has_fill:
        return None
    if drect.x1 < drect.x0 or drect.y1 < drect.y0:
        return None
    if drect.x0 == drect.x1 and drect.y0 == drect.y1 and not has_stroke:
        return None
    stroke_pad = (drawing.get("width") or 0.0) / 2.0 if has_stroke else 0.0
    pad = max(1.0, stroke_pad)
    if drect.is_empty:
        return (drect + (-pad, -pad, pad, pad)) if expand_if_degenerate else drect
    return drect


def _same_text_style(a, b):
    return (a.font == b.font and abs(a.size - b.size) < .1
            and a.color == b.color and a.flags == b.flags)


def _looks_like_field(run):
    """Identifica campos curtos no formato 'Rótulo: valor' para evitar agrupamento indevido."""
    text = run.text.strip()
    if text.endswith(":"):
        return True
    match = re.match(r"^([^:,.!?;]{1,35}):\s+(.+)$", text)
    if match:
        label = match.group(1).strip()
        value = match.group(2).strip()
        if (len(label.split()) <= 3
                and len(value.split()) <= 4
                and not value.endswith((".", "!", "?"))
                and (run.bbox[2] - run.bbox[0]) < 260):
            return True
    return False


def _paragraph_alignment(page, lines):
    tolerance = max(2.0, lines[0].size * .22)
    lefts = [r.origin[0] for r in lines]
    rights = [r.bbox[2] for r in lines]
    centers = [(a + b) / 2 for a, b in zip(lefts, rights)]
    stable = lambda values: max(values) - min(values) <= tolerance
    left = median(lefts[1:]) if len(lines) > 1 else lefts[0]
    right = max(rights)
    if len(lines) >= 2 and stable(lefts[1:]) and (len(lines) == 2 or stable(rights[:-1])):
        # Margens iguais sozinhas não provam justificação: exige espaços expandidos.
        bold = bool(lines[0].flags & 16) or "bold" in lines[0].font.lower()
        if _fallback_family(lines[0]) == "timesnewroman":
            nominal = pymupdf.Font("tibo" if bold else "tiro")
        else:
            nominal = pymupdf.Font("hebo" if bold else "helv")
        space = nominal.text_length(" ", fontsize=lines[0].size)
        gaps = []
        for line in lines[:-1]:
            words = sorted((w for w in page.get_text("words")
                            if abs(w[3] - line.bbox[3]) < tolerance
                            and w[0] >= line.bbox[0] - tolerance
                            and w[2] <= line.bbox[2] + tolerance), key=lambda w: w[0])
            gaps.extend(b[0] - a[2] for a, b in zip(words, words[1:]))
        if gaps and median(gaps) > space * 1.22 and (len(lines) >= 3 or rights[0] >= rights[1] - tolerance):
            if abs(lefts[-1] - left) <= tolerance:
                last = "left"
            elif abs(rights[-1] - right) <= tolerance:
                last = "right"
            elif abs(centers[-1] - (left + right) / 2) <= tolerance:
                last = "center"
            else:
                return None
            indent = 0.0 if abs(lefts[0] - left) <= tolerance else lefts[0] - left
            return left, right, indent, "justify", last
    if stable(centers) and not stable(lefts):
        return min(lefts), max(rights), 0.0, "center", "center"
    if stable(rights) and not stable(lefts):
        return min(lefts), max(rights), 0.0, "right", "right"
    if stable(lefts):
        return median(lefts), right, 0.0, "left", "left"
    if len(lines) >= 2 and stable(lefts[1:]) and abs(lefts[0] - left) <= max(36.0, (right - left) * .25):
        return left, right, lefts[0] - left, "left", "left"
    return None


def paragraph_at(page, selected):
    """Retorna (parágrafo, aviso). Na dúvida, mantém a edição localizada.

    Reconhece blocos homogêneos com duas ou mais linhas, estilo uniforme e
    continuidade visual/estrutural. Não atravessa colunas, tabelas, campos
    independentes, estilos mistos ou obstáculos gráficos.
    """
    with _Unrotated(page):
        runs = sorted(text_runs(page), key=lambda r: (round(r.origin[1], 1), r.origin[0]))
        index = next((i for i, r in enumerate(runs)
                      if r.text == selected.text and pymupdf.Rect(r.bbox) == pymupdf.Rect(selected.bbox)), None)
        if index is None:
            return None, "O texto mudou. Selecione o trecho novamente."
        selected = runs[index]
        size = selected.size
        nearby = [r for r in runs if 0 < abs(r.origin[1] - selected.origin[1]) < size * 2.1
                  and r.bbox[0] < selected.bbox[2]
                  and r.bbox[2] > selected.bbox[0]]
        same_line = [r for r in runs if r is not selected and _same_visual_line(selected, r)]
        mixed_warning = ("O bloco possui estilos mistos que não podem ser unificados com segurança. "
                         "Edite somente o trecho clicado; o restante será preservado.")
        warning = "Agrupamento ou alinhamento incerto. Edite somente o trecho clicado; o restante será preservado."
        if _looks_like_field(selected):
            return None, ""
        if any(r.bbox[0] <= selected.bbox[2] + size * 1.5 and r.bbox[2] >= selected.bbox[0] - size * 1.5
               and not _same_text_style(selected, r) for r in same_line):
            return None, mixed_warning
        if same_line:
            return None, warning if nearby else ""

        def connected(a, b):
            if _looks_like_field(a) or _looks_like_field(b):
                return False
            dy = b.origin[1] - a.origin[1]
            if not (size * .95 <= dy <= size * 2.05):
                return False
            if not _same_text_style(a, b):
                return False
            overlap = min(a.bbox[2], b.bbox[2]) - max(a.bbox[0], b.bbox[0])
            min_width = min(a.bbox[2] - a.bbox[0], b.bbox[2] - b.bbox[0])
            same_block = a.block_no is not None and a.block_no == b.block_no
            min_overlap = min_width * (.4 if same_block else .55)
            if overlap < min_overlap:
                return False
            if a.text.rstrip().endswith(("-", "\u00ad", ":")):
                return False
            return True

        start, stop = index, index + 1
        while start > 0 and connected(runs[start - 1], runs[start]):
            start -= 1
        while stop < len(runs) and connected(runs[stop - 1], runs[stop]):
            stop += 1
        lines = runs[start:stop]
        if len(lines) < 2:
            has_mixed_neighbor = any(
                not _same_text_style(selected, r) and not _looks_like_field(r)
                and abs(r.size - size) < 4
                and selected.block_no is not None and r.block_no == selected.block_no
                for r in nearby
            )
            if has_mixed_neighbor:
                return None, mixed_warning
            has_similar_neighbor = any(_same_text_style(selected, r) and not _looks_like_field(r) for r in nearby)
            return None, warning if has_similar_neighbor else ""

        # Uma linha curta encerrada delimita o parágrafo mesmo sem linha em branco.
        width = max(r.bbox[2] - r.bbox[0] for r in lines)
        groups, group = [], []
        for i, line in enumerate(lines):
            group.append(line)
            line_width = line.bbox[2] - line.bbox[0]
            if (i < len(lines) - 1
                    and line.text.rstrip().endswith((".", "!", "?", ";"))
                    and line_width < width * .80):
                groups.append(group)
                group = []
        if group:
            groups.append(group)
        lines = next(g for g in groups if any(r is selected for r in g))
        if len(lines) < 2 or any(r.text.rstrip().endswith(("-", "\u00ad")) for r in lines):
            return None, warning
        if len(lines) == 2:
            w0 = lines[0].bbox[2] - lines[0].bbox[0]
            w1 = lines[1].bbox[2] - lines[1].bbox[0]
            words0 = len(lines[0].text.split())
            words1 = len(lines[1].text.split())
            if words0 < 2 or (words0 < 3 and words1 < 2) or max(w0, w1) < size * 5:
                return None, warning
        pitch = median(b.origin[1] - a.origin[1] for a, b in zip(lines, lines[1:]))
        if any(abs(b.origin[1] - a.origin[1] - pitch) > max(2.0, size * .22)
               for a, b in zip(lines, lines[1:])):
            return None, warning
        alignment = _paragraph_alignment(page, lines)
        if alignment is None:
            return None, warning
        left, right, indent, align, last = alignment
        box = pymupdf.Rect(min(left, left + indent), min(r.bbox[1] for r in lines),
                           right, max(r.bbox[3] for r in lines))
        outside = [r for r in runs if all(r is not item for item in lines)]
        # Inclui células sem bordas, estilos mistos na mesma linha e colunas paralelas.
        # Compara por linha visual para evitar falso positivo quando ascender/descender
        # de linhas vizinhas encostam por menos de 1 pt.
        same_band_outside = [r for r in outside if any(_same_visual_line(line, r) for line in lines)]
        if same_band_outside:
            if any(r.bbox[0] <= box.x1 + size * 1.5 and r.bbox[2] >= box.x0 - size * 1.5
                   and not _same_text_style(lines[0], r) for r in same_band_outside):
                return None, mixed_warning
            return None, warning
        text_obstacles = [pymupdf.Rect(r.bbox) for r in outside]
        media_obstacles = [pymupdf.Rect(info["bbox"]) for info in page.get_image_info()]
        for d in page.get_drawings():
            drect = _drawing_rect(d)
            if drect is not None:
                media_obstacles.append(drect if pymupdf.Rect(d["rect"]).normalize().is_empty else drect + (-1, -1, 1, 1))
        media_obstacles += [pymupdf.Rect(a.rect) for a in (page.annots() or [])]
        if any(box.intersects(obstacle) for obstacle in media_obstacles):
            return None, warning
        # Para textos fora do bloco, exige interseção vertical real (> 1 pt) para não rejeitar
        # parágrafos vizinhos cujos ascenders/descenders apenas se tocam na entrelinha.
        for orect in text_obstacles:
            inter = box & orect
            if not inter.is_empty and inter.width > 1.0 and inter.height > 1.0:
                return None, warning
        obstacles = text_obstacles + media_obstacles
        page_bottom = page.rect.height - 10.0
        bottom = page_bottom
        last_origin_y = max(r.origin[1] for r in lines)
        for obstacle in media_obstacles:
            if obstacle.x0 < right and obstacle.x1 > box.x0 and obstacle.y0 >= box.y1 - .5:
                bottom = min(bottom, obstacle.y0 - max(2.0, size * .2))
        for orect in text_obstacles:
            if orect.x0 < right and orect.x1 > box.x0 and orect.y0 >= last_origin_y - .5:
                bottom = min(bottom, orect.y0 - max(2.0, size * .2))
        bottom_reason = "element" if bottom < page_bottom - .01 else "page"
        return Paragraph(tuple(lines), left, right, indent, pitch, align, last, bottom,
                         bottom_reason=bottom_reason), ""


def build_paragraph_from_runs(page, selected_runs):
    """Monta um Paragraph a partir de linhas escolhidas explicitamente pelo usuário."""
    with _Unrotated(page):
        runs = sorted(text_runs(page), key=lambda r: (round(r.origin[1], 1), r.origin[0]))
        matched = []
        for wanted in selected_runs:
            found = next((r for r in runs
                          if r.text == wanted.text and pymupdf.Rect(r.bbox) == pymupdf.Rect(wanted.bbox)), None)
            if found is None:
                return None, "O texto mudou. Selecione as linhas novamente."
            if all(found is not item for item in matched):
                matched.append(found)
        if len(matched) < 2:
            return None, "Selecione pelo menos duas linhas para editar em conjunto."
        matched.sort(key=lambda r: (round(r.origin[1], 1), r.origin[0]))
        first = matched[0]
        size = first.size
        if any(not _same_text_style(first, r) for r in matched[1:]):
            return None, ("As linhas selecionadas possuem estilos mistos (fontes, tamanhos ou cores diferentes) "
                          "e não podem ser unificadas com segurança. Edite trecho a trecho.")
        if any(b.origin[1] - a.origin[1] < size * .6 for a, b in zip(matched, matched[1:])):
            return None, "Selecione apenas um trecho por linha vertical."
        pitch = median(b.origin[1] - a.origin[1] for a, b in zip(matched, matched[1:]))
        if pitch <= 0:
            pitch = size * 1.25
        alignment = _paragraph_alignment(page, matched)
        if alignment is None:
            left = min(r.origin[0] for r in matched)
            right = max(r.bbox[2] for r in matched)
            indent = 0.0
            align = last = "left"
        else:
            left, right, indent, align, last = alignment
        box = pymupdf.Rect(min(left, left + indent), min(r.bbox[1] for r in matched),
                           right, max(r.bbox[3] for r in matched))
        outside = [r for r in runs if all(r is not item for item in matched)]
        if any(box.intersects(pymupdf.Rect(r.bbox)) for r in outside):
            return None, "A seleção manual cruza outros textos da página. Ajuste a seleção ou edite trecho a trecho."
        obstacles = [pymupdf.Rect(r.bbox) for r in outside]
        obstacles += [pymupdf.Rect(info["bbox"]) for info in page.get_image_info()]
        for d in page.get_drawings():
            drect = _drawing_rect(d)
            if drect is not None:
                obstacles.append(drect if pymupdf.Rect(d["rect"]).normalize().is_empty else drect + (-1, -1, 1, 1))
        obstacles += [pymupdf.Rect(a.rect) for a in (page.annots() or [])]
        if any(box.intersects(obstacle) for obstacle in obstacles):
            return None, "A seleção manual sobrepõe imagens ou elementos gráficos. Edite trecho a trecho."
        page_bottom = page.rect.height - 10.0
        bottom = page_bottom
        for obstacle in obstacles:
            if obstacle.x0 < right and obstacle.x1 > box.x0 and obstacle.y0 >= box.y1 - .5:
                bottom = min(bottom, obstacle.y0 - max(2.0, size * .2))
        bottom_reason = "element" if bottom < page_bottom - .01 else "page"
        return Paragraph(tuple(matched), left, right, indent, pitch, align, last, bottom,
                         manual=True, bottom_reason=bottom_reason), ""


def _split_clusters(text):
    """Divide uma string em clusters gráficos básicos sem separar marcas combinantes ou ZWJ."""
    clusters = []
    join_next = False
    for ch in text:
        code = ord(ch)
        is_combining = (
            unicodedata.category(ch) in ("Mn", "Mc", "Me")
            or 0xFE00 <= code <= 0xFE0F
            or 0xE0100 <= code <= 0xE01EF
        )
        if clusters and (join_next or is_combining or ch == "\u200d"):
            clusters[-1] += ch
            join_next = ch == "\u200d"
        else:
            clusters.append(ch)
            join_next = False
    return clusters


def _fit_cluster_prefix(clusters, start, font, fontsize, limit, prefix=""):
    """Retorna o maior índice final > start cujo prefixo cabe em limit, ou start se nenhum couber."""
    end = start
    current = prefix
    while end < len(clusters):
        candidate = current + clusters[end]
        if font.text_length(candidate, fontsize=fontsize) > limit + .01:
            break
        current = candidate
        end += 1
    return end


def _wrap_text_rows(paragraph, text, font):
    """Divide o texto em linhas respeitando quebras manuais, palavras e quebra segura de sequências longas."""
    normalized = text.replace("\r\n", "\n").replace("\r", "\n")
    if any(ch.isspace() and ch not in " \n\u00a0" for ch in normalized):
        raise ValueError("Use espaços e quebras de linha; tabulações não podem ser recompostas com segurança.")
    first = paragraph.runs[0]
    full_limit = paragraph.right - paragraph.left
    rows = []
    for segment in normalized.strip().split("\n") if normalized.strip() else []:
        pending = []
        for word in re.findall(r"[^ \n]+ *", segment.strip()):
            token = word.rstrip(" ")
            trailing = word[len(token):]
            limit = full_limit - (paragraph.indent if not rows else 0)
            if limit <= 0 or full_limit <= 0:
                raise ValueError("Não há largura livre suficiente para recompor o texto neste ponto.")
            trial = "".join(pending) + token
            if font.text_length(trial, fontsize=first.size) <= limit + .01:
                pending.append(word)
                continue
            if pending and font.text_length(token, fontsize=first.size) <= full_limit + .01:
                rows.append(("".join(pending).rstrip(" "), False))
                pending = [word]
                continue
            # Sequência sem espaços maior que a largura disponível: quebra entre clusters sem hífens.
            clusters = _split_clusters(token)
            pos = 0
            if pending:
                prefix = "".join(pending)
                next_pos = _fit_cluster_prefix(clusters, 0, font, first.size, limit, prefix=prefix)
                if next_pos > 0:
                    rows.append((prefix + "".join(clusters[:next_pos]), False))
                    pos = next_pos
                else:
                    rows.append((prefix.rstrip(" "), False))
                pending = []
            while pos < len(clusters):
                cur_limit = full_limit - (paragraph.indent if not rows else 0)
                if cur_limit <= 0:
                    raise ValueError("Não há largura livre suficiente para recompor o texto neste ponto.")
                next_pos = _fit_cluster_prefix(clusters, pos, font, first.size, cur_limit)
                if next_pos == pos:
                    raise ValueError("O texto não cabe na largura disponível. O texto original foi preservado.")
                chunk = "".join(clusters[pos:next_pos])
                pos = next_pos
                if pos < len(clusters):
                    rows.append((chunk, False))
                else:
                    pending = [chunk + trailing]
        rows.append(("".join(pending).rstrip(" "), True))
    return rows


def layout_paragraph(paragraph, text, font, rows=None):
    """Mede tudo antes de apagar. Novas quebras explícitas são obrigatórias."""
    if rows is None:
        rows = _wrap_text_rows(paragraph, text, font)
    first = paragraph.runs[0]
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
            if paragraph.bottom_reason == "page":
                raise ValueError("O texto não cabe antes da margem inferior da página. Reduza o texto ou ajuste a seleção.")
            raise ValueError("O texto não cabe antes do próximo elemento. Reduza o texto ou ajuste a seleção.")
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


def _finish_run(pieces, runs, block_no=None):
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
                        styled["size"], styled["color"], styled["flags"], block_no=block_no))


def text_runs(page):
    """Lista os trechos horizontais de texto da página."""
    runs = []
    with _Unrotated(page):
        data = page.get_text("dict", flags=pymupdf.TEXTFLAGS_TEXT)
    for block_idx, block in enumerate(data["blocks"]):
        block_no = block.get("number", block_idx)
        for line in block.get("lines", []):
            if abs(line["dir"][1]) > 0.01 or line["dir"][0] <= 0:
                continue
            line_runs = []
            pieces = []
            for span in line["spans"]:
                current = next((s for s in pieces if s["text"].strip()), None)
                if span["text"].strip() and current and _style(span) != _style(current):
                    _finish_run(pieces, line_runs, block_no=block_no)
                    pieces = []
                pieces.append(span)
            if pieces:
                _finish_run(pieces, line_runs, block_no=block_no)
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


def _merge_border_segments(segments, horizontal):
    """Une segmentos colineares ou contíguos (incluindo junções e bordas compartilhadas)."""
    if not segments:
        return []
    key_axis = (lambda r: (round((r.y0 + r.y1) / 2, 1), r.x0)) if horizontal else (lambda r: (round((r.x0 + r.x1) / 2, 1), r.y0))
    ordered = sorted(segments, key=key_axis)
    groups = []
    for seg in ordered:
        center = (seg.y0 + seg.y1) / 2 if horizontal else (seg.x0 + seg.x1) / 2
        placed = False
        for group in groups:
            g_center = group[0]
            if abs(center - g_center) <= 1.5:
                group[1].append(seg)
                placed = True
                break
        if not placed:
            groups.append([center, [seg]])
    merged = []
    for _, group in groups:
        group.sort(key=(lambda r: r.x0) if horizontal else (lambda r: r.y0))
        cur = pymupdf.Rect(group[0])
        for seg in group[1:]:
            gap = (seg.x0 - cur.x1) if horizontal else (seg.y0 - cur.y1)
            combined_thick = (max(cur.y1, seg.y1) - min(cur.y0, seg.y0)) if horizontal else (max(cur.x1, seg.x1) - min(cur.x0, seg.x0))
            if gap <= 2.5 and combined_thick <= MAX_BORDER_THICKNESS + 2.0:
                cur |= seg
            else:
                if (cur.width if horizontal else cur.height) >= 2.0:
                    merged.append(cur)
                cur = pymupdf.Rect(seg)
        if (cur.width if horizontal else cur.height) >= 2.0:
            merged.append(cur)
    return merged


def _extract_drawing_geometry(page, run_center):
    """Extrai bordas horizontais/verticais (traços e faixas finas preenchidas) separando fundos."""
    h_raw, v_raw, obstacles = [], [], []
    for drawing in page.get_drawings():
        has_stroke = drawing.get("color") is not None and (
            drawing.get("stroke_opacity") is None or drawing.get("stroke_opacity") > 0
        )
        has_fill = drawing.get("fill") is not None and (
            drawing.get("fill_opacity") is None or drawing.get("fill_opacity") > 0
        )
        if not has_stroke and not has_fill:
            continue
        raw_rect = pymupdf.Rect(drawing["rect"]).normalize()
        if raw_rect.is_infinite or raw_rect.x1 < raw_rect.x0 or raw_rect.y1 < raw_rect.y0:
            continue
        if raw_rect.x0 == raw_rect.x1 and raw_rect.y0 == raw_rect.y1 and not has_stroke:
            continue
        stroke_width = (drawing.get("width") or 0.0) if has_stroke else 0.0
        half_stroke = stroke_width / 2.0
        items = drawing.get("items") or ()
        had_rect_item = False
        for item in items:
            kind = item[0]
            if kind == "l":
                if not has_stroke:
                    continue
                p1, p2 = item[1], item[2]
                dx, dy = abs(p2.x - p1.x), abs(p2.y - p1.y)
                if dy <= 0.5 and dx > 0.2:
                    h_raw.append(pymupdf.Rect(
                        min(p1.x, p2.x) - half_stroke, min(p1.y, p2.y) - half_stroke,
                        max(p1.x, p2.x) + half_stroke, max(p1.y, p2.y) + half_stroke,
                    ))
                elif dx <= 0.5 and dy > 0.2:
                    v_raw.append(pymupdf.Rect(
                        min(p1.x, p2.x) - half_stroke, min(p1.y, p2.y) - half_stroke,
                        max(p1.x, p2.x) + half_stroke, max(p1.y, p2.y) + half_stroke,
                    ))
                elif dx > 0.2 or dy > 0.2:
                    obstacles.append(pymupdf.Rect(p1, p2).normalize() + (-half_stroke, -half_stroke, half_stroke, half_stroke))
            elif kind in ("re", "qu"):
                had_rect_item = True
                r = pymupdf.Rect(item[1]).normalize() if kind == "re" else item[1].rect.normalize()
                if r.is_infinite:
                    continue
                if has_stroke:
                    h_raw.append(pymupdf.Rect(r.x0 - half_stroke, r.y0 - half_stroke, r.x1 + half_stroke, r.y0 + half_stroke))
                    h_raw.append(pymupdf.Rect(r.x0 - half_stroke, r.y1 - half_stroke, r.x1 + half_stroke, r.y1 + half_stroke))
                    v_raw.append(pymupdf.Rect(r.x0 - half_stroke, r.y0 - half_stroke, r.x0 + half_stroke, r.y1 + half_stroke))
                    v_raw.append(pymupdf.Rect(r.x1 - half_stroke, r.y0 - half_stroke, r.x1 + half_stroke, r.y1 + half_stroke))
                elif has_fill:
                    if r.width <= MAX_BORDER_THICKNESS and r.height > r.width and r.height > 0.2:
                        v_raw.append(r)
                    elif r.height <= MAX_BORDER_THICKNESS and r.width > r.height and r.width > 0.2:
                        h_raw.append(r)
                    elif r.width <= MAX_BORDER_THICKNESS and r.height <= MAX_BORDER_THICKNESS:
                        h_raw.append(r)
                        v_raw.append(r)
                    elif not r.contains(run_center):
                        obstacles.append(r)
            elif kind == "c":
                pts = item[1:]
                cbox = pymupdf.Rect(
                    min(p.x for p in pts), min(p.y for p in pts),
                    max(p.x for p in pts), max(p.y for p in pts),
                )
                if has_stroke:
                    obstacles.append(cbox + (-half_stroke, -half_stroke, half_stroke, half_stroke))
                elif has_fill and not raw_rect.contains(run_center):
                    obstacles.append(cbox)
        if has_fill and not has_stroke and not had_rect_item:
            if raw_rect.width <= MAX_BORDER_THICKNESS and raw_rect.height > raw_rect.width and raw_rect.height > 0.2:
                v_raw.append(raw_rect)
            elif raw_rect.height <= MAX_BORDER_THICKNESS and raw_rect.width > raw_rect.height and raw_rect.width > 0.2:
                h_raw.append(raw_rect)
            elif raw_rect.width <= MAX_BORDER_THICKNESS and raw_rect.height <= MAX_BORDER_THICKNESS:
                h_raw.append(raw_rect)
                v_raw.append(raw_rect)
            elif not raw_rect.contains(run_center):
                obstacles.append(raw_rect)
    h_borders = _merge_border_segments(h_raw, horizontal=True)
    v_borders = _merge_border_segments(v_raw, horizontal=False)
    return h_borders, v_borders, obstacles


def _local_area(page, run):
    """Calcula área segura horizontal e vertical para edição localizada com quebra automática."""
    runs = text_runs(page)
    outside_runs = [r for r in runs
                    if not (r.text == run.text and pymupdf.Rect(r.bbox) == pymupdf.Rect(run.bbox))]
    size = run.size
    left = run.origin[0]
    run_rect = pymupdf.Rect(run.bbox)
    run_center = pymupdf.Point((run_rect.x0 + run_rect.x1) / 2, (run_rect.y0 + run_rect.y1) / 2)
    default_margin = max(10.0, min(left, 36.0))
    right = max(page.rect.x1 - default_margin, min(page.rect.x1 - 10.0, run_rect.x1))
    bottom = page.rect.height - 10.0
    obstacles = []
    below_candidates = []

    h_borders, v_borders, drawing_obstacles = _extract_drawing_geometry(page, run_center)
    border_pad_x = max(2.0, size * .25)
    border_pad_y = max(2.0, size * .2)

    right_border = None
    for vb in v_borders:
        expanded_vb = vb + (-0.5, -0.5, 0.5, 0.5)
        obstacles.append(expanded_vb)
        if vb.y0 < run_rect.y1 + 2.0 and vb.y1 > run_rect.y0 - 2.0 and vb.x0 >= run_rect.x1 - 1.5:
            candidate = vb.x0 - border_pad_x
            if right_border is None or candidate < right_border:
                right_border = candidate
    if right_border is not None:
        right = min(page.rect.x1 - 6.0, right_border)

    for hb in h_borders:
        expanded_hb = hb + (-0.5, -0.5, 0.5, 0.5)
        obstacles.append(expanded_hb)
        below_candidates.append((hb, False))

    for dob in drawing_obstacles:
        expanded = dob + (-1, -1, 1, 1)
        obstacles.append(expanded)
        below_candidates.append((expanded, False))
        if expanded.y0 < run_rect.y1 and expanded.y1 > run_rect.y0 and expanded.x0 >= run_rect.x1 - 1.0:
            right = min(right, expanded.x0 - 2.0)

    if run.next_x is not None and run.next_x > left:
        gap = 2.0 if run.next_x - run_rect.x1 > 2.5 else 0.0
        right = min(right, run.next_x - gap)

    for other in outside_runs:
        orect = pymupdf.Rect(other.bbox)
        same_line = _same_visual_line(run, other)
        if not same_line:
            obstacles.append(orect)
            below_candidates.append((orect, True))
        elif orect.x0 >= run_rect.x1 - 1.0:
            gap = 2.0 if orect.x0 - run_rect.x1 > 2.5 else 0.0
            right = min(right, orect.x0 - gap)

    page_area = max(page.rect.get_area(), 1.0)
    run_area = max(run_rect.get_area(), 1.0)
    for info in page.get_image_info():
        irect = pymupdf.Rect(info["bbox"])
        inter = run_rect & irect
        if not inter.is_empty and (inter.get_area() / run_area) >= 0.3 and irect.get_area() < page_area * MAX_REMOVABLE_IMAGE_SHARE:
            raise ValueError("Este trecho está sobreposto a uma imagem e não pode ser corrigido com segurança.")
        if irect.contains(run_center):
            continue
        obstacles.append(irect)
        below_candidates.append((irect, False))
        if irect.y0 < run_rect.y1 and irect.y1 > run_rect.y0 and irect.x0 >= run_rect.x1 - 1.0:
            right = min(right, irect.x0 - max(2.0, size * .2))

    for annot in (page.annots() or []):
        arect = pymupdf.Rect(annot.rect)
        if arect.contains(run_center):
            continue
        obstacles.append(arect)
        below_candidates.append((arect, False))
        if arect.y0 < run_rect.y1 and arect.y1 > run_rect.y0 and arect.x0 >= run_rect.x1 - 1.0:
            right = min(right, arect.x0 - 2.0)

    page_bottom = page.rect.height - 10.0
    for obs, is_text in below_candidates:
        y_threshold = (run_rect.y0 + size * .4) if is_text else (run_rect.y1 - 1.5)
        if obs.x0 < right and obs.x1 > left and obs.y0 >= y_threshold:
            pad = max(1.5, size * .15) if is_text else border_pad_y
            bottom = min(bottom, obs.y0 - pad)
    bottom_reason = "element" if bottom < page_bottom - .01 else "page"

    spacings = [
        abs(other.origin[1] - run.origin[1])
        for other in outside_runs
        if abs(other.size - size) <= 0.5
        and other.bbox[0] < right and other.bbox[2] > left
        and size * 1.0 <= abs(other.origin[1] - run.origin[1]) <= size * 2.0
    ]
    line_height = min(spacings) if spacings else max(size * 1.25, (run_rect.y1 - run_rect.y0) * 1.1)
    return left, right, line_height, bottom, obstacles, bottom_reason


def replace_run(doc, page, run, new_text, color=None):
    """Remove o trecho de verdade e escreve o novo texto com quebra automática segura."""
    result = EditResult()
    normalized = new_text.replace("\r\n", "\n").replace("\r", "\n")
    stripped = normalized.strip()
    color = run.color if color is None else color
    font = source = None
    if stripped:
        font, source, result.similar_font = _resolve_font(doc, page, run, stripped)
    with _Unrotated(page):
        area = None
        placed = []
        extra_obstacles = ()
        if stripped:
            left, right, line_height, bottom, obstacles, bottom_reason = _local_area(page, run)
            area = Paragraph((run,), left, right, 0.0, line_height, "left", "left", bottom,
                             manual=True, bottom_reason=bottom_reason)
            rows = _wrap_text_rows(area, normalized, font)
            if len(rows) == 1:
                area.bottom = max(bottom, min(page.rect.height - 2.0,
                                              max(run.bbox[3], run.origin[1] + run.size * .45)))
            else:
                extra_obstacles = tuple(obstacles)
            placed = layout_paragraph(area, normalized, font, rows=rows)
            with pymupdf.open() as probe:
                target = probe.new_page(width=page.rect.width, height=page.rect.height)
                _draw_paragraph(target, area, placed, font, source, color,
                                obstacles=extra_obstacles, check_clip_exact=True)

        rect = pymupdf.Rect(run.bbox)
        middle = (rect.y0 + rect.y1) / 2
        band = max(run.size * 0.12, 0.5)
        # Faixa estreita para não atingir as linhas vizinhas nem o trecho ao lado.
        target_rect = pymupdf.Rect(rect.x0 + 0.2, middle - band, rect.x1 - 0.2, middle + band)
        page.add_redact_annot(target_rect, fill=False)
        page.apply_redactions(images=pymupdf.PDF_REDACT_IMAGE_NONE,
                              graphics=pymupdf.PDF_REDACT_LINE_ART_NONE,
                              text=pymupdf.PDF_REDACT_TEXT_REMOVE)
        if not stripped:
            return result

        _draw_paragraph(page, area, placed, font, source, color,
                        obstacles=extra_obstacles, check_clip_exact=False)
        page.get_pixmap(alpha=False)
    return result


def _word_key(word):
    return (word[4], round(word[0], 2), round(word[1], 2), round(word[2], 2), round(word[3], 2))


def _draw_paragraph(page, paragraph, placed, font, source, color, obstacles=(), check_clip_exact=True):
    name = "EPDF" + uuid.uuid4().hex
    page.insert_font(fontname=name, **({"fontbuffer": font.buffer} if "fontname" in source else source))
    first = paragraph.runs[0]
    min_left = min(paragraph.left, paragraph.left + paragraph.indent)
    min_top = max(0.0, min(paragraph.bbox[1], first.origin[1] - first.size * 1.25) - 1.0)
    box = pymupdf.Rect(max(0.0, min_left - 1),
                       max(0.0, min_top),
                       min(page.rect.width, paragraph.right + 1),
                       min(page.rect.height, paragraph.bottom + 1))
    before_words = page.get_text("words", clip=box)
    before = len(page.get_texttrace())
    for word, x, y in placed:
        page.insert_text((x, y), word, fontname=name, fontsize=first.size,
                         color=pymupdf.sRGB_to_pdf(color))
    traces = page.get_texttrace()[before:]
    actual = [ch for span in traces for ch in span["chars"] if not chr(ch[0]).isspace()]
    expected = [ch for word, _, _ in placed for ch in word if not ch.isspace()]
    if ([ch[0] for ch in actual] != [ord(ch) for ch in expected]
            or any(ch[1] != font.has_glyph(ord(wanted)) for ch, wanted in zip(actual, expected))):
        raise ValueError("A fonte não representou o texto corretamente. A alteração foi cancelada.")
    for trace in traces:
        for ch in trace["chars"]:
            x, y = ch[2]
            cbox = pymupdf.Rect(ch[3])
            if (x < min_left - .2
                    or cbox.x1 > paragraph.right + .6 or cbox.y1 > paragraph.bottom + .5
                    or cbox.y0 < min_top
                    or y < first.origin[1] - .2):
                raise ValueError("O texto ultrapassou a área segura disponível.")
            if obstacles and y > first.origin[1] + first.size * .5:
                if any(cbox.intersects(obs) for obs in obstacles):
                    raise ValueError("O texto invadiria outro elemento da página. A alteração foi cancelada.")
    # Confere a extração exata somente das palavras recém-inseridas (isolando vizinhos pré-existentes)
    # e aciona o rasterizador antes do commit.
    after_words = page.get_text("words", clip=box)
    remaining_before = Counter(_word_key(w) for w in before_words)
    added_words = []
    for word in after_words:
        key = _word_key(word)
        if remaining_before[key] > 0:
            remaining_before[key] -= 1
        else:
            added_words.append(word)
    if any(remaining_before.values()):
        raise ValueError("A inserção alterou texto vizinho na página. O documento foi preservado.")
    extracted_tokens = [tok for word in added_words for tok in word[4].split()]
    expected_tokens = [tok for word, _, _ in placed for tok in word.split()]
    if extracted_tokens != expected_tokens:
        raise ValueError("O texto extraído divergiu da correção. O documento foi preservado.")
    if check_clip_exact:
        page.get_pixmap(clip=box, alpha=False)


def replace_paragraph(doc, page, paragraph, new_text, color=None):
    """Recompõe apenas prosa detectada ou seleção explícita; a sessão fornece a transação externa."""
    with _Unrotated(page):
        if paragraph.manual:
            confirmed, _ = build_paragraph_from_runs(page, paragraph.runs)
        else:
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
