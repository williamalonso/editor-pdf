# Documentação Técnica e Arquitetural — Editor PDF

Este diretório contém a auditoria arquitetural e a documentação de referência do **Editor PDF** (versão 1.1.0), voltada para compreensão gerencial e técnica, preparação de refatoração modular e apresentação do projeto.

---

## Ordem recomendada de leitura

1. **[PROJECT_OVERVIEW.md](PROJECT_OVERVIEW.md)** — Resumo executivo (30 segundos e 2 minutos) e perguntas técnicas frequentes.
2. **[ARCHITECTURE.md](ARCHITECTURE.md)** — Visão arquitetural atual, stack, fronteiras entre camadas, analogias com MVC web e metodologia futura de benchmark.
3. **[CODE_MAP.md](CODE_MAP.md)** — Mapa de arquivos, classes, funções, estado compartilhado e pontos de acoplamento.
4. **[EXECUTION_FLOWS.md](EXECUTION_FLOWS.md)** — Fluxos funcionais detalhados com diagramas e explicação sobre fontes, glifos e recomposição de parágrafos.
5. **[REFACTORING_PLAN.md](REFACTORING_PLAN.md)** — Proposta de modularização incremental e reversível (sem implementação nesta fase).

---

## Resumo de uma página

O **Editor PDF** é uma aplicação desktop local (prioritariamente Windows, com execução via código-fonte também documentada para Linux) construída em **Python 3.12** com **Tkinter/ttk** para interface gráfica, **PyMuPDF (`pymupdf==2.0`)** para manipulação e renderização de PDFs, **Pillow (`pillow==13.0.0`)** para tratamento de imagens de assinatura e **PyInstaller (`pyinstaller==6.22.3`)** para distribuição em executável único (`EditorPDF.exe`).

Atualmente, o código de produção está concentrado em dois arquivos:
- [editor_pdf.py](../editor_pdf.py) (949 linhas): interface gráfica, diálogos, eventos de mouse/teclado, cache de miniaturas e orquestração das ações do usuário.
- [pdf_core.py](../pdf_core.py) (866 linhas): núcleo de operações em PDF (abertura, páginas, detecção e edição de texto/parágrafos, resolução de fontes, assinaturas visuais, histórico de desfazer e salvamento).

Essa separação inicial já isola a lógica de PDF da interface, mas `editor_pdf.py` ainda acumula responsabilidades de visualização e controle, enquanto `pdf_core.py` concentra múltiplos subdomínios em um único módulo. A documentação abaixo registra o estado observado e propõe uma evolução modular segura antes de qualquer modernização visual.

---

## Glossário básico

| Termo | Significado no contexto do Editor PDF | Analogia aproximada (React / Laravel) |
|---|---|---|
| **Event loop** | Loop principal do Tkinter (`root.mainloop()`) que aguarda cliques, teclas e redesenhos da janela. | Ciclo de eventos do navegador / DOM. |
| **Callback** | Função passada a um botão, menu ou evento (`command=...`, `.bind(...)`) para rodar quando o usuário age. | Handler `onClick` / `onChange` no React. |
| **Widget** | Elemento visual da interface (botão, `Canvas`, `Toplevel`, barra de rolagem). | Componente de UI / elemento HTML. |
| **Documento** | Instância aberta de um PDF (`pymupdf.Document`, encapsulada em `PdfDocument`). | Entidade/Model principal carregada em memória. |
| **Página** | Uma folha do PDF (`pymupdf.Page`), com dimensões, rotação e conteúdo próprio. | Item de uma coleção/lista dentro do documento. |
| **Span** | Menor trecho contínuo de texto extraído do PDF com mesmo estilo (fonte, tamanho, cor). | Nó de texto estilizado (`<span>`). |
| **Glifo** | Representação visual de um caractere dentro de uma fonte. Se a fonte não tem o glifo, o caractere falha ou aparece incorreto. | Caractere suportado por uma `@font-face`. |
| **Fonte incorporada** | Fonte embutida dentro do próprio arquivo PDF (muitas vezes como subconjunto parcial de caracteres). | Fonte empacotada no asset da página. |
| **Reflow** | Recomposição automática das quebras de linha de um parágrafo quando o texto é alterado. | Quebra de linha automática de um bloco CSS (`word-wrap`). |
| **Transação** | Padrão usado em `PdfDocument`: opera sobre uma cópia ou gera `snapshot()` antes de alterar, evitando estado corrompido em caso de erro. | `DB::transaction()` no Laravel (com rollback manual via cópia). |
| **Undo (Desfazer)** | Pilha de snapshots em disco (`_undo`, até `MAX_UNDO = 15` estados disponíveis para desfazer, gravados em arquivos temporários em `self._tmp`) para reverter alterações sem sobrecarregar a RAM. | Histórico de estado (ex.: `useReducer` com pilha de estados). |
| **Empacotamento** | Processo de reunir Python, bibliotecas e código em um único `EditorPDF.exe` via PyInstaller. | Build de produção (`vite build`), porém incluindo o runtime inteiro. |
