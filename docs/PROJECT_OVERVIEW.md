# Resumo para Apresentação — Editor PDF

## Explicação de 30 segundos

O **Editor PDF** é um aplicativo desktop gratuito e de código aberto para Windows que permite editar PDFs localmente — corrigir textos, recompor parágrafos, juntar ou reorganizar páginas e inserir assinaturas visuais — sem enviar documentos para a internet e sem exigir assinatura paga. Foi construído em **Python** com **Tkinter** e **PyMuPDF**, e distribuído como um único executável (`EditorPDF.exe`) que funciona sem instalação.

---

## Explicação de 2 minutos

- **Problema:** muitas pessoas precisam fazer pequenos ajustes em PDFs (corrigir um dado, remover ou girar páginas, assinar um documento), mas acabam recorrendo a sites online (expondo documentos sensíveis) ou softwares pagos pesados.
- **Solução:** um editor desktop 100% local, com interface direta e foco em segurança: o arquivo original nunca é sobrescrito (sempre **Salvar como**), há histórico de **Desfazer** (`Ctrl+Z`) e suporte a PDFs protegidos por senha.
- **Arquitetura:** separação em duas camadas principais — interface gráfica em [editor_pdf.py](../editor_pdf.py) (Tkinter/ttk) e núcleo de processamento em [pdf_core.py](../pdf_core.py) (PyMuPDF + Pillow sob demanda). O empacotamento via **PyInstaller** gera um único `.exe` para Windows.
- **Trade-offs:** a escolha por Python + Tkinter priorizou simplicidade e ausência de runtime web embarcado (como Electron). Por outro lado, o visual é mais simples e operações transacionais em memória (`_copy_document()`) ainda consomem RAM em PDFs grandes (embora o histórico de undo use arquivos temporários em disco para poupar RAM) — algo que ainda precisa ser medido em benchmark formal.

---

## Perguntas técnicas prováveis e respostas verificáveis

1. **Por que Python e Tkinter em vez de Electron/React?**
   - Para evitar empacotar um navegador inteiro e manter o código enxuto em poucos arquivos. *Nota:* a intenção foi baixo consumo de CPU/RAM, mas ainda não há benchmark comparativo medido.
2. **Por que não há backend?**
   - Todo o processamento ocorre localmente na máquina do usuário via PyMuPDF e sistema de arquivos, garantindo privacidade sem tráfego de rede.
3. **Como funciona a edição de texto no PDF?**
   - O programa não "pinta um quadrado branco" por cima: ele aplica redação (`add_redact_annot` + `apply_redactions`) para remover o texto antigo e insere o novo texto com `insert_text`.
4. **Como o programa lida com fontes e bugs de glifos?**
   - Ele tenta usar primeiro a fonte equivalente no sistema (`WINDIR\Fonts`); se não encontrar ou faltarem glifos (caracteres), tenta a fonte incorporada no PDF ou usa fonte alternativa/padrão segura, sinalizando `EditResult.similar_font` para avisar o usuário.
5. **Como funciona a recomposição de parágrafos (reflow)?**
   - Quando detecta prosa com pelo menos 3 linhas, estilo uniforme e alinhamento confiável, recalcula as quebras de linha (e justificação, se aplicável) dentro do espaço livre disponível. Se não couber, recusa a alteração para não sobrepor outros elementos.
6. **A assinatura tem validade jurídica de certificado digital?**
   - Não. Trata-se de uma assinatura visual (imagem PNG transparente inserida na página), diferente de assinatura digital criptográfica (e-CPF, gov.br).
7. **Como o projeto se compara ao MVC (Laravel)?**
   - `pdf_core.py` atua próximo à camada de Model/Serviços, enquanto `editor_pdf.py` mistura View e Controller. Uma refatoração modular está planejada para separar essas responsabilidades.
