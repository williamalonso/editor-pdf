# Editor de PDF

Programa leve e gratuito para Windows que edita PDFs sem assinatura paga e sem enviar nada para a internet. Feito em Python com [PyMuPDF](https://github.com/pymupdf/PyMuPDF) e Tkinter, e distribuído como um único `.exe` que não precisa de instalação.

## O que ele faz

- **Páginas:** junta PDFs e remove, gira ou reordena páginas, inclusive arrastando as miniaturas.
- **Correção de texto:** clique em um trecho do PDF, digite a correção ou troque a cor, e o texto antigo é removido de verdade, não apenas coberto.
- **Assinatura:** desenhe com o mouse ou escolha uma imagem, depois posicione e ajuste o tamanho. Também é possível remover uma assinatura, inclusive de um PDF já salvo.
- **PDFs protegidos:** pede a senha ao abrir.
- **Segurança:** o arquivo original nunca é sobrescrito, e há a opção de desfazer as alterações.

## Download

Baixe o `EditorPDF.exe` na página de [Releases](https://github.com/williamalonso/editor-pdf/releases) e abra. Não é preciso instalar nada.

## Como usar

1. Abra o `EditorPDF.exe`.
2. Clique em **Abrir** e escolha o PDF.
3. Para corrigir texto, ligue **Corrigir texto** e clique no trecho desejado.
4. Para assinar, clique em **Assinatura**, posicione e clique em **Aplicar assinatura**.
5. Para remover uma assinatura, ligue **Remover assinatura** e clique nela.
6. Clique em **Salvar como** para gravar o resultado em um novo arquivo.

### Atalhos

| Tecla | Ação |
|---|---|
| `Ctrl+O` | Abrir |
| `Ctrl+S` | Salvar como |
| `Ctrl+Z` | Desfazer |
| `Delete` | Remover as páginas selecionadas |
| `Page Up` / `Page Down` | Trocar de página |
| `Ctrl` + roda do mouse | Zoom |

## Limitações

- **Parágrafos:** ao reconhecer prosa de pelo menos três linhas, com estilo uniforme e alinhamento confiável, o diálogo permite editar o parágrafo completo ou somente o trecho clicado. As palavras podem mudar de linha; margens, recuo, tamanho da fonte e espaçamento vertical são mantidos. No justificado, os espaços entre palavras são distribuídos nas linhas não finais, sem esticar letras. Enter cria uma quebra obrigatória e Ctrl+Enter aplica a correção.
- A detecção é conservadora: estilos mistos, títulos, assinaturas, margens da página, colunas paralelas, tabelas, gráficos sobrepostos, hifenização no fim da linha ou limites de parágrafo/alinhamento incertos mantêm a edição localizada, com aviso. PDFs não registram necessariamente a intenção do autor; não há garantia universal de agrupamento ou fidelidade tipográfica. Parágrafos que passam a ter menos de três linhas também podem exigir edição localizada na próxima correção.
- A recomposição usa apenas o espaço livre antes do próximo elemento. Se o texto ou uma palavra não couber, a alteração é recusada, preservando documento e desfazer; outros elementos não são movidos e a fonte não é reduzida. Para redistribuir todas as linhas de um parágrafo antes editado parcialmente, prefira reabrir o original: estilos já misturados por edições anteriores podem impedir o agrupamento seguro.
- Se a fonte original não estiver disponível, é usada a mais parecida, e o programa avisa.
- PDFs digitalizados são imagens, então seu texto não pode ser corrigido.
- **Remover assinatura** aceita qualquer imagem que ocupe menos de 60% da página, como um logotipo, e pede confirmação. Imagens maiores são tratadas como digitalização e não podem ser removidas. Uma assinatura que já faz parte de uma digitalização também não sai, porque é parte da mesma imagem.
- A assinatura é uma imagem na página, sem a validade jurídica de uma assinatura digital com certificado (e-CPF, gov.br).

## Estrutura

| Arquivo | Conteúdo |
|---|---|
| `editor_pdf.py` | Interface (Tkinter) e ponto de entrada do programa |
| `pdf_core.py` | Operações sobre o PDF: páginas, correção de texto, assinaturas e desfazer |
| `tests/` | Testes do núcleo (`test_core.py`), recomposição (`test_paragraphs.py`) e interface (`test_ui.py`) |
| `gerar_exe.bat` | Cria o ambiente virtual, instala as dependências e gera o `.exe` |
| `requirements.txt` | Versões fixas das bibliotecas |

## Desenvolvimento

Requer o Python 3.12 no Windows.

### Gerar o .exe

```bat
gerar_exe.bat
```

O script cria `.venv`, instala as dependências e gera `dist\EditorPDF.exe`. A PyMuPDF é instalada com `--no-deps`, porque a versão 2.0 traz pacotes de IA pesados que o programa não usa.

### Executar sem gerar o .exe

```bat
.venv\Scripts\python.exe editor_pdf.py
```

### Executar no Linux

Após clonar o repositório, entre na pasta do projeto e configure o ambiente:

1. Garanta que o Python 3.12+ e o Tkinter estejam instalados (no Ubuntu/Debian: `sudo apt install python3-venv python3-tk`).
2. Crie e ative o ambiente virtual:
   ```bash
   python3 -m venv .venv
   source .venv/bin/activate
   ```
3. Instale as dependências (a PyMuPDF vai com `--no-deps` para evitar pacotes de IA desnecessários):
   ```bash
   pip install -r requirements.txt
   pip install --no-deps pymupdf==2.0
   ```
4. Execute o programa:
   ```bash
   python editor_pdf.py
   ```

### Executar os testes

```bat
.venv\Scripts\python.exe -m unittest discover tests
```

Os testes criam os próprios PDFs em pastas temporárias.

## Privacidade

Tudo é processado localmente. O `.gitignore` impede que PDFs e imagens de assinatura entrem no repositório; não envie documentos reais em issues ou pull requests.

## Licença

[AGPL-3.0](LICENSE), a mesma licença usada aqui para a [PyMuPDF](https://github.com/pymupdf/PyMuPDF).
