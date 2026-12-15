# Arquitetura Atual e Decisões — Editor PDF

## Visão geral

O **Editor PDF** é uma aplicação desktop local, sem backend web e sem comunicação de rede. Toda a interface é construída com **Tkinter/ttk** e toda a manipulação de PDFs ocorre localmente via **PyMuPDF**, com apoio de **Pillow** para preparação de assinaturas visuais.

---

## Diagrama de contexto e componentes (estado atual)

```mermaid
flowchart TD
    U["Usuário (Mouse / Teclado)"] --> UI["Interface Gráfica (editor_pdf.py)<br/>App, TextDialog, DrawDialog, SignatureChoice"]
    UI -->|"Chama operações e consulta estado"| CORE["Núcleo PDF (pdf_core.py)<br/>PdfDocument, TextRun, Paragraph, funções de edição"]
    UI -->|"Renderização via tk.PhotoImage (PPM/PNG)"| TK["Tkinter / ttk (stdlib Python)"]
    CORE -->|"Leitura, redação, texto, páginas, renderização"| FITZ["PyMuPDF (pymupdf==2.0)"]
    CORE -->|"Importação sob demanda em assinaturas"| PIL["Pillow (pillow==13.0.0)"]
    CORE -->|"Leitura e gravação (Salvar como)"| FS["Sistema de Arquivos Local (.pdf, imagens)"]
    CORE -->|"Leitura de fontes fallback (WINDIR/Fonts)"| SYSF["Fontes do Sistema (Windows)"]
```

**Legenda:**
- As setas indicam dependência direta observada no código.
- `editor_pdf.py` importa `tkinter`, `pymupdf` (usado diretamente apenas para renderização de página/miniatura e conversão de coordenadas em alguns pontos) e `pdf_core`.
- `pdf_core.py` importa `pymupdf` no topo e importa `PIL` (`Pillow`) sob demanda dentro de `prepare_signature` e `signature_from_strokes`.

---

## Inicialização, ciclo de eventos e estado

1. **Inicialização (`main()` em [editor_pdf.py](../editor_pdf.py)):** configura DPI awareness no Windows (`ctypes.windll.shcore.SetProcessDpiAwareness(1)`), cria `tk.Tk()`, instancia `App(root)`, registra handler global de exceções (`report_error`) e inicia `root.mainloop()`.
2. **Ciclo de eventos:** orientado a eventos do Tkinter. Cliques, teclas de atalho, rolagem, redimensionamento e movimento do mouse disparam callbacks em `App`.
3. **Estado do documento:** mantido em `self.pdf` (instância de `PdfDocument` em [pdf_core.py](../pdf_core.py)), que guarda o `pymupdf.Document` atual (`self.doc`), o caminho original (`self.path`), a pilha de desfazer em disco (`self._undo`, com limite `MAX_UNDO = 15`, gravada em `self._tmp`) e a flag `self.modified`.
4. **Estado da interface:** mantido em `App` (`self.current`, `self.zoom`, `self.mode`, caches `self.runs` e `self.images`, `self.thumb_cache` com limite `THUMB_CACHE = 30`, e estado de posicionamento de assinatura `self.placing`).

---

## Fronteiras entre interface e núcleo

- **O que já está bem isolado:** `pdf_core.py` não importa `tkinter` e não conhece widgets. Toda lógica de negócio de PDF (abrir, juntar, girar, remover, editar texto/parágrafo, resolver fontes, inserir/remover assinatura, salvar e desfazer) reside em `pdf_core.py`.
- **Onde há vazamento de fronteira:** `editor_pdf.py` importa `pymupdf` diretamente para construir `pymupdf.Matrix`, `pymupdf.Rect` e `pymupdf.Point` na renderização (`draw_page`, `thumb_image`) e conversão de coordenadas (`to_page`, `on_page_motion`, `edit_text_at`, `remove_image_at`, `apply_signature`).

---

## Execução local, persistência, renderização e distribuição

- **Execução local e persistência:** não há banco de dados nem servidor. O arquivo original nunca é sobrescrito diretamente; `PdfDocument.save_as(path)` grava sempre em um caminho escolhido pelo usuário (ou novo arquivo), usando `garbage=3, deflate=True`.
- **Renderização:** `PyMuPDF` rasteriza a página/miniatura para `Pixmap`, convertido em bytes PPM para `tk.PhotoImage` em `photo_from_pixmap`.
- **Distribuição:** o script [gerar_exe.bat](../gerar_exe.bat) cria `.venv` com Python 3.12, instala `requirements.txt`, instala `pymupdf==2.0` com `--no-deps` (evitando pacotes de IA pesados) e gera `dist\EditorPDF.exe` via `PyInstaller --onefile --windowed`, excluindo módulos não utilizados.

---

## Dependências por categoria

| Categoria | Tecnologia | Uso real no projeto | Link oficial |
|---|---|---|---|
| **Runtime** | Python 3.12 | Linguagem e runtime principal | [python.org](https://www.python.org/) |
| **Runtime** | Tkinter / ttk | Interface gráfica (biblioteca padrão) | [docs.python.org](https://docs.python.org/3/library/tkinter.html) |
| **Runtime** | PyMuPDF (`pymupdf==2.0`) | Leitura, edição, renderização e redação de PDF | [pymupdf.readthedocs.io](https://pymupdf.readthedocs.io/) |
| **Runtime** | Pillow (`pillow==13.0.0`) | Conversão/transparência de imagens e traços de assinatura | [pillow.readthedocs.io](https://pillow.readthedocs.io/) |
| **Build** | PyInstaller (`pyinstaller==6.22.3`) | Empacotamento em `.exe` único no Windows | [pyinstaller.org](https://pyinstaller.org/) |
| **Desenvolvimento** | `unittest` | Suíte de testes automatizados (stdlib) | [docs.python.org](https://docs.python.org/3/library/unittest.html) |
| **Desenvolvimento** | `pip` / `venv` | Gerenciamento de pacotes e ambiente virtual | [packaging.python.org](https://packaging.python.org/) |

---

## Comparação conceitual: MVC Web (Laravel) vs. Desktop Atual

| Conceito MVC | Equivalente aproximado no Editor PDF | Situação atual |
|---|---|---|
| **Model** | `PdfDocument`, `TextRun`, `Paragraph`, `PlacedImage` e funções de `pdf_core.py` | Bem separado da UI, mas sem divisão interna por subdomínio. |
| **View** | Widgets Tkinter em `App`, `TextDialog`, `DrawDialog`, `SignatureChoice` | Misturada com lógica de controle dentro de `App`. |
| **Controller** | Callbacks e handlers de eventos em `App` (`open_dialog`, `edit_text_at`, `undo`, etc.) | Acoplado à View na mesma classe `App`. |

**Conclusão:** o projeto **não** é um MVC completo; ele segue uma separação prática em **2 camadas** (Interface + Núcleo).

---

## Motivação da stack, trade-offs e metodologia futura de benchmark

- **Motivação declarada:** baixo consumo de CPU/RAM, simplicidade de código e distribuição local em um único executável, evitando o peso de empacotar um navegador (como ocorreria em Electron).
- **Trade-offs observados:**
  - *Vantagens:* poucas dependências, inicialização direta, sem processo Node/Chromium embarcado.
  - *Limitações:* visual nativo mais simples do Tkinter, ausência de reatividade declarativa (estilo React) e necessidade de gerenciar manualmente cache e redesenho.
  - *Impacto em RAM/CPU/Disco:* operações transacionais (`_copy_document()`) manipulam cópias em memória, enquanto `snapshot()` em `PdfDocument` grava cada estado de undo em arquivo temporário no disco (`self._tmp`, até 15 estados) para poupar RAM; a renderização de páginas em zoom alto gera `Pixmap`s maiores.
- **Nota:** não há medições executadas nesta fase; qualquer afirmação de desempenho depende de benchmark futuro.

### Metodologia sugerida para benchmark futuro
1. **Cenários:** estado ocioso (*idle*), abertura, navegação/zoom, edição localizada, recomposição de parágrafo e salvamento.
2. **Amostras:** PDF pequeno (1–5 páginas, texto simples) e PDF grande (50+ páginas ou com imagens).
3. **Métricas:** pico de memória (MB), uso médio de CPU (%), tempo até janela pronta (ms/s) e tamanho final do `EditorPDF.exe` (MB).
