# Explora — gerenciador de arquivos personalizável para Linux

Gerenciador de arquivos para o Zorin OS (e qualquer Linux com GNOME/GTK) que funciona como um gerenciador comum — abas, barra lateral, copiar/colar, lixeira, arrastar e soltar — mas deixa você mudar quase tudo: cores, fontes, layout, botões, atalhos, menus e até o CSS da interface.

Escrito em Python + GTK 3, que já vêm instalados no Zorin. Não precisa compilar nada nem instalar dependências.

## Instalar

```sh
cd gerenciador-arquivos
./instalar.sh            # instala só para o seu usuário (sem sudo)
./instalar.sh --padrao   # instala e passa a abrir pastas no Explora
```

Depois procure **Explora** no menu de aplicativos, ou rode `explora` no terminal (`explora ~/Downloads` abre direto numa pasta).

Para remover: `./desinstalar.sh` (mantém sua configuração) ou `./desinstalar.sh --tudo`. Se o Explora estava como padrão, as pastas voltam a abrir no Nautilus.

Para testar sem instalar: `python3 -m explora` dentro desta pasta.

## O que ele faz (uso comum)

- Lista e grade, com miniaturas de imagens (e de vídeos/PDFs que o sistema já gerou)
- Abas (Ctrl+T), várias janelas, e **painel duplo** (F3) para arrastar arquivos de um lado para o outro
- Barra lateral com Pasta pessoal, Documentos, Downloads etc., **Favoritos compartilhados com o Nautilus**, pendrives/HDs externos (montar e ejetar) e Lixeira
- Copiar, recortar, colar, renomear, nova pasta, novo arquivo, modelos (pasta *Modelos*)
- Lixeira de verdade: mover, restaurar ao local original, esvaziar
- Conflitos ao colar: substituir, mesclar pastas, manter ambos ou pular — com “aplicar a todos”
- Operações longas em segundo plano, com barra de progresso e botão de cancelar
- Pesquisa: filtra a pasta atual na hora, ou procura também nas subpastas
- Compactar (.zip, .tar.gz, .tar.xz) e extrair, sem programa extra
- Abrir com o aplicativo padrão ou escolher outro, abrir terminal na pasta (F4), propriedades com tamanho total da pasta
- Botões laterais do mouse (voltar/avançar), clique do meio abre pasta em nova aba
- Lê arquivos copiados no Nautilus: copie lá e cole no Explora

## O que dá para personalizar

Tudo em **Menu → Preferências e personalização**, aplicado na hora:

| Área | Opções |
|---|---|
| **Aparência** | 11 temas (Sistema, Claro, Escuro, Azul estilo Zorin, Nord, Dracula, Gruvbox, Solarizado, Floresta, Rosa, Alto contraste), cor de destaque, fonte, arredondamento dos cantos, linhas zebradas, imagem de fundo na área de arquivos, barra de título integrada ou clássica, texto nos botões |
| **Visualização** | lista ou grade por padrão, tamanho dos ícones (lista, grade e barra lateral), largura dos itens da grade, espaçamento das linhas, um ou dois cliques para abrir, ocultos, pastas primeiro, ordenação, miniaturas e limite de tamanho, formato da data, unidades (kB ou KiB), quais colunas aparecem |
| **Layout** | barra lateral à esquerda ou à direita, largura, quais seções mostrar; posição das abas (cima, baixo, lados); painel duplo lado a lado ou empilhado; barra de caminho em botões ou texto; barra de status; pasta inicial |
| **Barra de ferramentas** | escolha entre 19 botões, em que lado da barra de caminho cada um fica, e a ordem |
| **Atalhos de teclado** | qualquer uma das 34 ações pode ganhar o atalho que você quiser; conflitos são resolvidos automaticamente |
| **Ações personalizadas** | itens novos no menu do botão direito que rodam comandos seus (veja abaixo) |
| **CSS personalizado** | editor embutido para mudar qualquer detalhe visual |
| **Avançado** | comando do terminal, confirmações, exportar/importar a configuração para outro computador, restaurar padrões |

Ctrl + / Ctrl − aumentam e diminuem os ícones a qualquer momento.

### Ações personalizadas

Cada ação é um comando com variáveis que já entram entre aspas (nomes com espaço funcionam):

| Variável | Vira |
|---|---|
| `%f` | caminho do primeiro selecionado |
| `%F` | caminhos de todos os selecionados |
| `%n` / `%N` | só o nome do primeiro / de todos |
| `%d` | a pasta atual |

Você escolhe onde ela aparece (só arquivos, só pastas, ambos, fundo da pasta ou sempre), para quais extensões (ex.: `jpg, png`) e como roda: em silêncio, mostrando a saída numa janela, ou dentro de um terminal. Exemplos:

```
Abrir no GIMP            gimp %F                        arquivos · jpg, png
Converter para PDF       libreoffice --headless --convert-to pdf %F   arquivos · docx, odt
Abrir no VS Code         code %F                        sempre
Tamanho da pasta         du -sh %F                      pastas · mostrar saída
```

### CSS personalizado

O arquivo `~/.config/explora/estilo.css` é aplicado por cima do tema. Classes: `.explora-window`, `.explora-toolbar`, `.explora-sidebar`, `.explora-view`, `.explora-statusbar`, `.explora-pathbar`, `.explora-menu`.

```css
.explora-sidebar { background-color: #1e1e2e; }
.explora-pathbar button { border-radius: 999px; }
.explora-view treeview { font-family: "JetBrains Mono"; }
```

## Arquivos

```
~/.config/explora/config.json   todas as preferências (pode editar à mão)
~/.config/explora/estilo.css    CSS personalizado
~/.config/gtk-3.0/bookmarks     favoritos (os mesmos do Nautilus)
```

## Atalhos padrão

| Ação | Atalho | Ação | Atalho |
|---|---|---|---|
| Voltar / Avançar | Alt+← / Alt+→ | Nova aba / Fechar aba | Ctrl+T / Ctrl+W |
| Pasta acima | Alt+↑ | Painel duplo | F3 |
| Digitar endereço | Ctrl+L | Alternar painel | Ctrl+Tab |
| Pesquisar | Ctrl+F | Terminal aqui | F4 |
| Renomear | F2 | Ocultos | Ctrl+H |
| Lixeira / Excluir | Delete / Shift+Delete | Lista / Grade | Ctrl+1 / Ctrl+2 |
| Nova pasta | Ctrl+Shift+N | Propriedades | Alt+Enter |
| Copiar caminho | Ctrl+Shift+C | Preferências | Ctrl+, |

## Limitações conhecidas

- **Copiar no Explora e colar no Nautilus** cola só o caminho como texto (o contrário funciona). O GTK 3 para Python não permite publicar o formato de arquivos copiados que o Nautilus lê.
- **Locais de rede** (smb://, sftp://) só aparecem depois de montados pelo sistema; ainda não há “Conectar a servidor”.
- **“Mostrar na pasta”** em outros programas (ex.: downloads do Firefox) e os **ícones da área de trabalho** continuam usando o Nautilus, mesmo com `--padrao`: eles usam um serviço D-Bus que o Explora não implementa.
- Miniaturas de vídeo e PDF só aparecem se o sistema já as tiver gerado (por exemplo, depois de abrir a pasta uma vez no Nautilus).
- Não há “desfazer” (Ctrl+Z). Use a Lixeira para recuperar itens apagados.
- Testado com GTK 3.24 e Python 3.11–3.13 num ambiente Linux virtual; ainda não foi testado numa instalação real do Zorin.
