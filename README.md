# Campath Automático (CS2 + HLAE)

Ao abrir, o programa confere se o HLAE (2.194 ou mais novo) e o FFmpeg estão instalados. O que faltar ele baixa dos endereços
oficiais no GitHub (cerca de 130 MB, conferidos por SHA-256) para `ferramentas/hlae`, configura e mostra cada passo na barra. Não
pede administrador e não mexe no que já está instalado. Sem internet, aparece **Tentar de novo**.

1. Abra `iniciar.bat`. A aba **Demos** mostra as demos da pasta do CS2 em cards, com a foto do mapa, o placar e a data em que a demo foi baixada.
   Clique em uma para abrir; uma barra mostra o carregamento (demo, mapa e CS2 pelo HLAE). Dá para filtrar por período e por mapa
   e ordenar pelas mais recentes, sempre pela data do download. O ícone de atualizar procura novas demos na pasta. O ícone de pasta serve para demos de outras pastas, que depois também viram cards.
   Para trocar de demo, volte à aba **Demos**.
   **Baixar demos novas:** um clique baixa, direto da Valve, as demos das suas últimas partidas (umas 9) que ainda não vieram. A Steam
   precisa estar aberta e o CS2, fechado, enquanto a lista é lida. Dá para usar o programa durante o download; outro clique para. As demos que já
   estiveram na pasta não voltam depois de apagadas; para ter uma de novo, baixe pelo CS2. Acima de 5 GB, o programa pergunta antes.
   **Além das 9 últimas:** na engrenagem ao lado, ponha a sua chave da Web API da Steam e o código de autenticação do histórico (os botões
   **Pegar** abrem as páginas). O programa passa a ler o histórico oficial da Valve, a partir da demo mais antiga do último mês. A Valve guarda
   as demos por cerca de um mês. A chave fica em `partidas.json`, cifrada pela sua conta do Windows. Só entram partidas dos servidores da
   Valve, não as da FACEIT. A lista é lida pelo boiler-writter (código aberto), baixado do GitHub e conferido por SHA-256; ver `baixar.py`.
   **Filtros:** o botão **+ Filtro**, em cima de cada card, abre uma janelinha para dar um nome ao filtro ou marcar um que já
   existe. O último menu do alto mostra só as demos com o filtro escolhido. Um filtro some quando nenhum card o usa mais.
   **Liberar espaço:** ponha o filtro `excluir` nas demos que não quer mais e clique em **Apagar demos com o filtro "excluir"**.
   O programa mostra quantas são e quanto ocupam e pede confirmação. Elas não vão para a Lixeira. Demos em uso no programa ficam.
2. **Escolha a jogada** na lista (rounds com 3+ kills). No menu de jogadores dá para marcar mais de um. Clique em **Kills**, no
   alto da tabela, para pôr as jogadas com mais kills primeiro; clique de novo (ou em **Round**) para voltar à ordem dos rounds.
3. **Escolha o que criar**: marque **Campaths**, **POV**, **Fake POV** e **Fake POV dos inimigos mortos** em qualquer combinação. Para fazer só um fake POV, deixe
   marcado só ele. Com Campaths, escolha também o estilo (ou deixe em Automático). Clique em **Criar e assistir**.
4. Clique em **Gravar todos os clipes**, ou selecione um e use **Gravar só este**.

**Demo inteira no Fake POV:** marque um jogador no menu (ou selecione uma jogada dele) e clique em **Demo inteira no Fake POV**, ao
lado do menu. O CS2 recarrega a demo e a toca do começo como se ele a tivesse gravado, com a barra do jogo para pausar e pular, e com o som do jogo. Os freeze times são cortados. É só
para assistir: nada é gravado.

**Todas as kills e mortes no Fake POV:** marque um jogador no menu (ou selecione uma jogada dele) e clique em **Gravar todas as kills e
mortes no Fake POV**. Escolha entre um vídeo só, com a demo toda, ou um por round; a gravação começa em seguida. Cada trecho vai de 3 s antes a 1 s
depois, e o que acontece com até 8 s de diferença fica no mesmo trecho (`PRE`, `POV_POST` e `MAX_GAP` em `camera.py`). Entram também
as mortes por queda, bomba e fogo amigo. No vídeo único, parar a gravação no meio descarta tudo; em um por round, os prontos ficam.

**Tela do fake POV:** tudo que é fake POV, para assistir ou gravar, abre o CS2 em tela cheia, 1280x960 a 240 Hz (`FAKE_SCREEN` em `game.py`), seja
qual for a resolução da aba Gráficos. O resto continua em janela, então o CS2 é reaberto ao passar de um para o outro; ao gravar uma lista
misturada, os fake POVs ficam por último, para isso acontecer uma vez só. Com só fake POVs marcados no passo 2, a demo já abre assim.
Em tela cheia, o CS2 se minimiza se você mudar de janela: não faça isso durante a gravação.

Ao lado do estilo há um mini player com a prévia dele; **Ver todos** abre a prévia de todos lado a lado.

A aba **POVS** mostra os fake POVs gravados que estão na pasta dos vídeos (e nas pastas dentro dela): os `.mp4` com `FakePOV` no
nome. Clique em um para assistir num player: espaço pausa e as setas do teclado pulam 5 s.
Na barra de tempo, cada mira é uma kill: passe o mouse para ver quem morreu e clique para ir a 2 s antes dela. Embaixo do vídeo, o botão da pasta
mostra o arquivo no Explorer e **Ir para a demo** mostra, selecionada na aba Demos, a demo de onde ele saiu; se ela não estiver mais no PC, aparece "Sem o
arquivo dessa demo.". Os filtros funcionam como nas demos, mas são outros e ficam num menu à esquerda. Eles seguem
o caminho do arquivo: ao mover ou renomear o vídeo, ponha o filtro de novo.

O resto fica no menu do alto: **Estilos**, **Transição**, **Gráficos**, **Mira**, **Killfeed** e **Opções**, com as abas
Gráficos, Câmera (quem aparece, FOV, HUD), Ações, Mira, Killfeed (cores) e Vídeo (pasta e FPS).

## Executável
`gerar_exe.bat` cria a pasta `CampathAutomatico/`, com o `CampathAutomatico.exe`, que roda sem Python instalado. O `.exe`
precisa ficar junto de `_internal`: para levar a outro PC, copie a pasta inteira. Config, mapas e campaths ficam ao lado
do `.exe`. Depois de mudar o código, rode `gerar_exe.bat` de novo.

## Estilos
| Estilo | Câmera | Entra no POV? |
|---|---|---|
| Automático | escolhe por jogada, sem repetir enquanto houver outro que combine | depende |
| Aproximação no rosto | chega perto do rosto, de frente, e acaba ali, 0,5 s antes do primeiro tiro dele (as kills ficam no POV) | não |
| Recuo | começa colada e se afasta | corta |
| Sequência | uma volta contínua no jogador (frente, alto, rosto, ombro), entra nos olhos e mostra a vítima caindo | sem corte, e sai |
| Inimigos até o POV | mostra quem vai morrer, voa até os olhos de quem mata e acaba ali, antes do primeiro tiro dele (as kills ficam no POV) | sem corte |
| Voo até o jogador | vem de longe, por trás | sem corte |
| Grupo (câmera baixa) | quase parada, com até dois colegas próximos | corta |
| Ombro (colado atrás) | segue no ombro, jogador fora do centro | não |
| Corpo caindo | FOV baixo (de uns 32 a 19), segue o corpo de quem morreu até ele parar no chão; um clipe por kill | não |
| Botas correndo | rente ao chão | corta |
| Perseguição, Órbita, Frontal | acompanham do começo ao fim | não |
| Entra na primeira pessoa (POV) | segue por trás e entra nos olhos | sem corte |

**Sequência:** feita para editar a velocidade depois: tudo sai em velocidade normal e a câmera anda em ritmo constante, sem arrancadas.
O jogador fica no centro da imagem do começo até a câmera entrar nos olhos dele. Depois da última kill, um corte mostra a vítima caindo,
também no centro.
- Perto de paredes a câmera chega mais perto dele em vez de cortar. Sem espaço para a volta toda, ela começa no meio, e a lista avisa.
- O FOV, o zoom, as setas e o "centralizar" não valem nela. O Automático não a escolhe.
- Por escrito dá para mudar a velocidade, a distância, o FOV, a inclinação, o começo e o fim.
- Para câmera lenta na edição, grave com mais FPS em **Opções > Vídeo** (240, por exemplo).
- O trajeto (`PATH`), a duração (`LAP`) e as outras constantes estão no começo de `sequencia.py`.

**Como o Automático escolhe:** parado ou de AWP com scope, Aproximação; várias kills seguidas, Inimigos até o POV; colega
perto, Grupo; correndo, Voo; nos outros casos, Recuo. O último clipe é o Corpo caindo da última vítima, menos
se a engrenagem dessa kill pedir **Quem fez as kills**. As regras estão em
`choose`, em `camera.py`.

- Se o estilo não cabe no lugar sem atravessar paredes, o programa usa outro. A lista mostra o que foi usado.
- Para quem morreu, Aproximação, Recuo e Botas seguem o jogador até a morte, sem corte para o POV; Automático é o Corpo caindo.
  Com **Ambos**, Inimigos, Voo e Grupo também viram Corpo caindo para ele.
- Grupo e Inimigos usam FOV de pelo menos 50 e Voo de pelo menos 60, para caber a cena.
- Os voos usam caminhos por onde os jogadores passaram na demo (`routes.py`).

**Entrada no POV:** a câmera chega aos olhos na mesma velocidade do jogador e por trás da cabeça, sem voltas inúteis: ela
não mira quem está atrás de parede. No instante em que o jogo troca o corpo pelas mãos, o vídeo tem uma fusão de 0,05 s
(`SOFT` em `game.py`). Para isso esses clipes são gravados a 240 FPS e saem no FPS escolhido, o que demora mais. Ao assistir
no CS2 a fusão não aparece, só no vídeo. Antes de tocar, o programa passa pelo trecho uma vez (cerca de 3 s) para medir onde
estão os olhos do jogador no jogo e ajusta a ponta do campath a eles. No Voo, o programa testa até 5 caminhos (`FLIGHTS` em `camera.py`) e usa o mais
suave; Voo e Inimigos evitam atravessar smokes.

**Opções por kill:** ao escolher uma jogada, as kills dela aparecem embaixo da lista. A engrenagem de cada kill
abre uma janelinha para trocar o estilo, quem aparece e o FOV só dela, ou para não gravá-la. A lixeira tira o campath da kill
e a seta volta a kill às opções gerais. O que não for mudado segue
o geral; **Usar em todas as kills** copia as opções para as outras. A opção de não gravar não tira a kill do POV.
**Manter o jogador no centro da tela** muda só a direção da câmera, não o trajeto: ela segue o jogador sem suavizar tanto, e
estilos que o deixam de lado (Ombro, Grupo) passam a centralizá-lo. Nos que entram no POV, vale até a câmera chegar perto
dos olhos; em Inimigos, o centro é a primeira vítima. Se o
jogador passa colado na câmera (comum em Botas), ele pode sair do centro por instantes, para a imagem não rodopiar. No Corpo caindo e no POV do jogador não muda nada.
**Zoom in** fecha a imagem aos poucos até a kill (ou até o corte para o POV) e **Zoom out** começa fechado e abre até o fim.
Os dois juntos fecham e depois abrem. O FOV vai a 60% do escolhido (`SLOW_ZOOM` em `camera.py`), e volta ao
do jogo ao entrar no POV. Nessas kills o "Zoom leve em cada kill" não se soma.
Kills próximas ficam no mesmo clipe só se tiverem as mesmas opções; com opções diferentes viram clipes separados, que
podem repetir alguns segundos.

Com **Quem fez as kills**, o Corpo caindo fica apagado, porque filma quem morreu. Se ele era o estilo geral, a kill usa o
Automático. No POV do jogador ficam apagados FOV, zoom e centralizar, que não mudam nada nele; no Corpo caindo, centralizar.

Com **Quem morreu**, ficam apagados os estilos que não servem: Sequência, Inimigos, Voo e Grupo (cortam para a primeira pessoa antes da
morte), POV do jogador (é a visão de quem matou) e Frontal. Depois de mudar uma kill na engrenagem, **Criar e assistir** toca o clipe
dela primeiro; as outras kills continuam com as opções gerais (**Usar em todas as kills** copia para todas).

**＋ Mais um clipe** acrescenta um clipe no fim da lista, sem mexer nos que já existem nem nos ajustes deles. Escolha a kill (sai
um clipe só, com o estilo e as opções atuais) ou a jogada inteira; dá para juntar jogadas diferentes da mesma demo. **Criar e
assistir** continua trocando a lista toda.

**Tirar e restaurar clipes:** no alto da lista de clipes, a lixeira (ou a tecla Delete) tira o clipe selecionado e a seta volta a
lista ao que o programa criou, com os clipes removidos e sem os ajustes escritos. Vídeos já gravados não são apagados.

**Corpo caindo:** a engrenagem ao lado de **Ver todos** abre as opções gerais dele; na engrenagem de uma kill, elas aparecem no lugar
do FOV e valem só para ela.
- **Setas:** de que lado do jogador a câmera fica, visto de cima, com ele olhando para cima no instante da morte: para cima é na
  frente dele, para baixo é atrás. No centro, o programa escolhe o lado em que a queda cruza a imagem. Sem espaço na direção
  pedida, a câmera vai para a mais próxima e o clipe mostra um aviso.
- **Zoom in** e **Velocidade:** em 1x fecha ao longo do clipe todo; mais rápido, fecha a partir da morte; mais lento, não chega a fechar tudo.

**Setas nos outros estilos:** o mesmo quadro aparece na engrenagem da kill, ao lado do FOV, e na engrenagem do estilo geral. As que
não servem ao estilo ficam apagadas:
- Todas: Recuo, Grupo, Botas, Perseguição e Órbita (nela, a seta é de onde a câmera começa a girar).
- Só na frente e dos lados: Aproximação. Só na frente: Frontal. Atrás e dos lados: Voo e Entra na primeira pessoa. Ombro: esquerdo ou direito.
- Nenhuma: Automático (cada clipe tem um estilo), Inimigos (começa em quem vai morrer) e POV do jogador.
Sem espaço na direção pedida, o clipe mostra um aviso. Um lado pedido por escrito em **O que melhorar** vale mais que a seta.

**O que melhorar neste clipe?** Embaixo da lista de clipes, escreva o que mudar no clipe selecionado e clique em **Ajustar** (ou
Enter). O programa mostra o que entendeu, refaz só aquele campath, sem atravessar paredes, e toca no CS2. Os pedidos se
somam; **Desfazer** volta um de cada vez. Criar os clipes de novo apaga os ajustes.
| Para mudar | Exemplos |
|---|---|
| velocidade | "mais devagar no começo", "rápido demais no final", "metade da velocidade" |
| distância e altura | "um pouco mais longe", "está muito perto e baixo", "30% mais longe" |
| lado | "pela esquerda", "do outro lado", "de frente", "por trás" |
| suavidade | "está girando demais", "tira o zigue-zague", "mais suave" |
| imagem | "FOV 70", "menos zoom no fim", "jogador no centro", "inclina 5 graus", "zoom in" |
| tempo | "começar 1 segundo antes", "acabar antes do tiro", "mostra a kill", "mais longo" |
| estilo | "trocar para Órbita" |

São regras com palavras conhecidas (`ajustes.py`), sem internet: o programa não vê o vídeo, então "ficou feio" não diz o que
mudar. Nos estilos que acompanham o jogador, a velocidade é a dele. Se o ajuste inteiro não couber no lugar, entra só uma parte.

**POV do jogador (com killfeed):** a jogada na visão de quem fez as kills, sem campath, de 3 s antes da primeira kill até 1 s depois da
última (ou até a morte dele), num vídeo só. Os tempos são `PRE` e `POV_POST`, em `camera.py`. O killfeed mostra apenas as kills dele, sem assistências e sem as kills dos
outros. Se ele fica 8 s ou mais no mesmo lugar sem atirar, jogar granada, plantar ou defusar, esse trecho é cortado
(limites `IDLE` em `camera.py`). Use esse estilo para gravar só o POV, ou deixe marcado **POV** no passo 2 (é o padrão)
para tê-lo no fim da lista, depois dos campaths. Marcado só em algumas kills, pela engrenagem, grava só essas kills.
Com "Esconder HUD" ligado ficam só a mira e o killfeed. O FOV escolhido não vale nesses clipes: é a visão normal do jogo.

**Fake POV (mirv_pov):** outra opção de POV, que não troca a de cima. O CS2 carrega a demo como se o próprio jogador da jogada a
tivesse gravado, com o comando `mirv_pov` do HLAE (2.194.0 ou mais novo). Mostra os mesmos trechos, com a mesma mira.
A tela é a de quem está jogando: HUD inteira (vida, munição, radar, placar) e killfeed com as kills de todos, sem assistências, mesmo com
"Esconder HUD" ligado. As cores escolhidas no menu Killfeed para nomes e ícones valem ali para as kills de todos.
Escolha o estilo **Fake POV (mirv_pov)**, no geral ou pela engrenagem de uma kill, ou marque **Fake POV**
no passo 2. O comando só vale na carga da demo: ela é recarregada ao entrar no fake POV e ao voltar para os outros clipes.
O vídeo sai com `FakePOV` no nome.

**Fake POV dos inimigos mortos:** marque no passo 2 para ter também a tela de cada inimigo que o jogador matou na jogada, um clipe
por inimigo, de alguns segundos antes da morte (`PRE` em `camera.py`) até 1 s depois. A demo é recarregada para cada inimigo, então demora
mais. Os vídeos têm `morreu` e `FakePOV` no nome, ficam em `Fake POVs inimigos`, na pasta de quem fez a jogada, e aparecem na aba **POVS**. Bots ficam de fora.

O aviso "A bomba foi armada" só aparece quando ela é armada dentro do clipe: ao voltar a demo com ele na tela, o CS2 o deixava preso
nos vídeos seguintes.

**Ações do round** (em **Opções > Ações**; só viram campath se estiverem ligadas):
| Ação | O que é detectado | Câmera |
|---|---|---|
| Granada que matou | HE ou molotov que matou alguém | mostra o arremesso, segue a granada e termina na vítima caindo |
| Pegou a C4 do chão | C4 que ficou 0,5 s ou mais no chão | de frente |
| Plantou / Defusou a C4 | do começo ao fim da ação | começa nas mãos e na C4 e abre até a frente |
| Spray | 8 ou mais tiros seguidos de arma automática | de frente ou de lado, à escolha |
| AWP com scope antes da kill | scope aberto por 2 s ou mais antes da kill | de frente, com zoom lento (até 6 s) |

Para gravar só as ações, escolha "Ninguém (só as ações marcadas)" em **Quem aparece**. Para ver rounds com menos de 3 kills, ligue
"Listar também rounds com menos de 3 kills"; neles são criadas só as ações. Os limites ficam no começo de `demo.py` e de `camera.py`.

**Mira:** vale para os clipes em primeira pessoa. O menu **Mira** mostra o desenho de cada uma; clique para escolher. "Ver mira dos jogadores na demo" usa a mira de cada jogador; as
outras opções trocam por uma mira pronta ou pela do seu CS2. Com "Esconder HUD" ligado, o campath que entra no POV
mostra só a mira; escolha "Sem mira" para não ter nada na tela.
- **Colar código da mira:** copie o código no CS2 ou num site e clique no botão. A mira entra na lista como "Importada 1", 2, 3...,
  já escolhida, e fica salva em `config.json`. Vale o código atual (`CS…`) e o antigo do CS:GO (`CSGO-…`); o antigo é convertido
  e fica parecido, não idêntico. O próprio CS2 não aceita mais o antigo.
- **X:** remove a mira da lista. "Desfazer" traz de volta a última; "Restaurar miras do programa" traz as que vieram com ele.

**Gráficos:** o botão **Qualidade gráfica** define como o CS2 do programa abre: resolução, qualidade geral (Baixa a Muito alta,
iguais às do jogo) ou cada opção do menu de vídeo, contraste e brilho. "Igual ao meu CS2" usa o que você já tem. Com o jogo
aberto, clique em **Aplicar agora**; o CS2 reabre com a demo.

**Suas configurações:** o CS2 do programa abre com uma cópia do seu perfil (`perfil_cs2/`), refeita a cada abertura, e sem a
nuvem da Steam. Mira, teclas, áudio e gráficos do seu CS2 não são alterados, mesmo que o programa trave.

**Killfeed:** o menu **Killfeed** muda as cores do contorno, do nome de quem matou, do nome de quem morreu, da arma e dos ícones,
e do fundo (com opacidade). "Padrão" volta à cor do jogo. Vale onde o killfeed aparece: no POV e nas transições. Com o CS2 aberto,
muda na hora. Os comandos ficam em `feed_lines`, em `game.py`.

**Pasta dos vídeos:** dentro da escolhida, os vídeos ficam separados por jogador, mapa e jogada. As pastas são criadas na primeira gravação:

```
Haycan/
  Dust II/
    Round 14 (25-12-2026)/     o POV e o fake POV ficam aqui
      Campaths/
      Transições/
      Fake POVs inimigos/
    Kills e mortes (25-12-2026)/     todas as kills e mortes da demo
```

A data é a do download da demo: separa o mesmo round de duas partidas no mesmo mapa. O jogador é o que fez a jogada, mesmo quando a
câmera mostra a vítima; as transições ficam na jogada de saída. Se já
houver um vídeo com o mesmo nome, o novo ganha `(2)`. Nomes sem nenhuma letra ou número comum ficam na pasta `jogador`.

**Mover todos os vídeos para outra pasta** (em **Opções > Vídeo**): escolha a pasta nova; os vídeos do programa vão para lá, com os
filtros e a demo de cada um, e os próximos também são gravados nela. Outros arquivos da pasta antiga ficam onde estão. Se um vídeo
estiver em uso, a pasta não muda; feche o que o usa e repita com a mesma pasta.

**FPS:** um para os campaths, um para o POV e o fake POV e um para as transições. O campath que entra no POV é um vídeo só e usa o
dos campaths. Vai até 600. Acima de 120 a gravação demora bem mais que o clipe e o arquivo cresce; serve para câmera lenta na edição.

**Flashbangs:** o clarão que cega o jogador não aparece nos campaths, nem no POV do mesmo clipe (`mirv_noflash`).
Nos clipes só de POV ele continua. Na transição que sai do POV também, a não ser que fosse durar até o trecho de campath.

**X-ray:** sempre desligado em todos os clipes (`spec_show_xray 0`, `r_csgo_enable_glows 0` e
`cl_drawhud_force_teamid_overhead -1`). No fake POV essa última fica em 0, o normal do jogo: aparecem os nomes dos aliados sobre a cabeça.

**Paredes:** a câmera nunca atravessa paredes, teto, chão ou obstáculos sólidos. O programa lê a geometria de colisão
real do mapa, só usa posições em espaço aberto e confere o trajeto final tick a tick antes de criar o campath.

- Mudou alguma opção de câmera? Clique em **Criar e assistir** de novo.
- Os vídeos saem em MP4 (H.264) com som, um por campath, na ordem da lista. Vídeos existentes não são sobrescritos.
- O tamanho do vídeo é o da janela do CS2, definido na aba Gráficos quando o jogo abre; no fake POV é sempre 1280x960.
- Kills com mais de 8 s de distância viram campaths separados (menos no POV, que é sempre um clipe só).
- Os campaths ficam em `campaths/<demo>/` e abrem no HLAE com `mirv_campath load "caminho"`.
- Distância, zoom e margens de tempo: constantes no começo de `camera.py`.

## Transição entre mapas ou jogadas
A câmera sai dos olhos de um jogador numa demo e entra nos olhos de outro jogador em outra demo, num vídeo só.

1. Clique em **Transição**, no menu do alto. Com a primeira demo aberta, selecione a jogada na janela principal e clique em
   **Usar a jogada selecionada**, na linha "Sai desta jogada". Se o lado dessa demo estiver vazio, basta clicar na jogada.
2. Clique em **Abrir outra demo**, escolha o card dela, selecione a segunda jogada e use-a em "Entra nesta jogada".
   **Voltar para...** retorna à demo anterior na hora, com os clipes e as opções dela; o CS2 só troca de demo ao assistir.
   Em cada lado escolha também:
   - **Kill:** a kill em que a transição acontece, ou a jogada inteira.
   - **Câmera:** a visão do jogador (POV), o Corpo caindo ou outro campath. Vale qualquer combinação: POV para POV, Corpo
     caindo para POV, POV para Órbita... Os campaths usam o FOV, as setas e o zoom das opções gerais.
3. Escolha o tipo, clique em **Criar transição** e depois em **Gravar transição**.

| Tipo | Como esconde a troca |
|---|---|
| Automática | testa parede, giro e céu nos dois mapas e usa o melhor; se nenhum couber, a GTA |
| Objeto na frente | passa colada numa parede que tapa a tela e sai de trás de outra |
| Giro rápido | o giro começa num mapa e termina no outro |
| Pelo céu | sobe olhando para o céu e desce do céu no outro mapa; só onde há céu aberto |
| Pelo chão | mergulha até o chão tapar a tela e sai do chão do outro mapa; a Automática não a usa |
| GTA (visto de cima) | corta para cima do jogador, sobe em três saltos, corre para o lado e desce no outro jogador; cabe em qualquer lugar |
| Voo pelo mapa | só para duas jogadas no mesmo mapa: um campath contínuo que sai de uma e chega à outra; a Automática não o usa |

- **Voo pelo mapa:** depois da última kill, corta da visão do jogador para ele de fora, com a imagem inclinada, e mostra a kill de novo.
  A câmera recua, sobe por cima das paredes, quase para no alto, arranca e desce até o outro jogador, de onde corta para a visão dele
  0,5 s antes do tiro. O round troca no trecho mais rápido, com as duas demos filmadas do mesmo ponto: as paredes coincidem e só os
  jogadores mudam.
  - As jogadas podem ser da **mesma demo** (com o Voo escolhido, clique numa e depois na outra) ou de duas demos do mesmo mapa.
  - Com um campath na saída ou na chegada, o voo sai do último quadro dele ou chega ao primeiro, sem corte.
  - Jogadas vizinhas: a câmera dá a volta por um ponto no alto. Em lugar muito apertado (dentro da Nuke, por exemplo) a busca pode levar
    uns 20 s, e a janela avisa se o resultado puder sair com um tranco.
  - **Assistir saída** começa no voo; a visão do jogador que vem antes é gravada à parte e entra no vídeo.
  - Ritmo, duração, FOV e inclinação: constantes no começo de `voo.py`.
- **Pelo chão** combina com a câmera **Sequência** ou Corpo caindo na saída e **Sequência** na entrada.
- O vídeo começa 3 s antes da primeira kill do último grupo de kills da primeira jogada e vai até o fim do primeiro grupo
  da segunda (kills com mais de 8 s de distância são de grupos diferentes).
- Menos no Voo, a câmera chega à segunda jogada 1,5 s antes de o jogador começar a atirar (`CALM` em `transicao.py`). Se ele já vinha
  atirando, a chegada recua até uma pausa entre os tiros.
- O killfeed (só as kills do jogador) aparece enquanto a imagem é a visão dele; nos trechos de campath, não.
- Na GTA, embaixo de um teto a câmera fica logo abaixo dele ou, se não couber, mostra o telhado. Tempos e alturas: `TOP_*`
  em `transicao.py`.
- Na troca, as duas câmeras têm a mesma velocidade, giro, inclinação e FOV, e continuam iguais durante a fusão.
- A transição é gravada a 960 FPS para criar o borrão de movimento sem cópias visíveis da imagem (`BLUR_FPS` em `game.py`),
  então demora mais que um clipe comum. O arquivo final sai no FPS escolhido.
- O borrão cresce aos poucos até a troca de mapa e some aos poucos depois. Para mudar a força, ajuste `BLUR` em `game.py`
  (0 = sem borrão, 0.9 = padrão, 2 = forte); `SWAP_BLUR` é o da saída e da entrada nos olhos do jogador.
- O CS2 abre uma demo por vez: ao assistir dá para ver só um lado de cada vez. A emenda aparece no vídeo gravado.
- Mapas com cores muito diferentes ainda mudam de tom na fusão.
- Os tipos e seus tempos estão em `PLANS`, em `transicao.py`. Os campaths ficam em `campaths/transicoes/`.

**Prévias:** são imagens em `previas/`, com os quadros empilhados (176x99, 12 por segundo). Sem o arquivo de um estilo, o
mini player mostra "Sem prévia" e o resto funciona igual.

## Do primeiro vídeo para o programa
| Vídeo | Programa |
|---|---|
| mínimo de 4 pontos | um ponto a cada 0,125 s, nunca menos de 4 |
| `mirv_campath add` / `edit position` / `edit angles` | pontos calculados pela trajetória do jogador na demo |
| `edit fov` (zoom) | FOV escolhido na tela; zoom leve nas kills é opcional |
| `mirv_fov default` | enviado sempre antes de tocar |
| `edit interp` | mantém cubic, como o vídeo recomenda |
| `mirv_campath print` | confere se os ticks bateram com a demo |
| `demo_gototick`, `enabled 1` | feitos ao clicar em Assistir |
| `save` / `load` | arquivos XML do HLAE |

## Do segundo vídeo (campath que entra no POV)
| Vídeo | Programa |
|---|---|
| estar no POV do jogador com o campath ligado | a demo fica no POV desde o início; o campath só leva a câmera para fora |
| último ponto dentro do POV, quando ele começa a atirar | chega aos olhos 0,25 s antes do primeiro tiro |
| penúltimo ponto enquadrando o boneco | a câmera segue atrás dele, centralizado, até começar a entrar |
| `cl_crosshairsize 0` para esconder a mira | com HUD ligada, só a mira some até a câmera chegar aos olhos |
| não marcar o ponto com a demo pausada | a posição exata dos olhos vem direto da demo |

Os vídeos são de CS:GO. As transcrições estão em `docs/` (legenda automática do YouTube, com erros como
"merv cam path" = `mirv_campath`).

## Limites
- A proteção vale para tudo que é sólido no jogo. Enfeites sem colisão (folhas, panos, fios) não contam como parede.
- Um objeto pode tapar o jogador por instantes, e smokes também, quando ele está dentro delas.
- Na primeira vez em cada mapa o programa leva de 3 a 20 s para ler as paredes; depois fica guardado em `mapas/`.
- A leitura usa o Source2Viewer-CLI (projeto ValveResourceFormat, código aberto), em `ferramentas/`. Se a pasta for
  apagada, ele é baixado de novo do GitHub oficial e conferido por SHA-256.
- O filtro do killfeed não funciona no HLAE 2.193.2 com o CS2 atual; por isso o programa exige o 2.194 (ver `preparo.py`).
- Se o jogador morre logo depois da última kill, o clipe em primeira pessoa acaba ali.
- Não minimize o CS2 durante a gravação.
- O CS2 aberto pelo programa fica mudo no mixer do Windows, menos na **Demo inteira no Fake POV**; os vídeos saem com som. O som volta quando o jogo ou o
  programa fecha. Se o programa travar com o CS2 mudo, o som volta no fim da próxima sessão do programa,
  ou reative-o no Mixer de volume do Windows.
- Ao fechar o programa, o CS2 aberto por ele fecha junto. O que você abriu pela Steam não é tocado.
- O CS2 abre com `-insecure`: não dá para jogar online nessa sessão. Feche e abra pela Steam para jogar.
- O programa controla o jogo pela porta 29731 (`-netconport`), que o CS2 abre sem senha para a rede inteira.
  Em rede pública, bloqueie essa porta no firewall.
- O corpo de quem morre não está na demo. A câmera estima a queda pelo embalo do jogador e pela força do impacto, e abre o
  FOV se estiver perto demais para o corpo caber (`BODY_VIEW` em `camera.py`). Em escadas e beiradas ela pode errar.
- A explosão de um HE arremessa o corpo e o jogo calcula isso na hora, então a vítima pode cair fora do centro.
- Depois de um clipe que chega ao fim da partida, o programa recarrega a demo: o CS2 não tira a tela de vitória ao voltar.
- Se a granada matar mais de um, a câmera termina em quem estava mais perto da explosão.
- A demo não guarda a queda do corpo, e a física do jogo muda um pouco a cada vez. No Corpo caindo um script do HLAE
  lê onde o corpo está em cada quadro e mira nele (`_follow_body` em `game.py`); aberto fora do programa, o campath usa uma estimativa.
- Miras de 1 pixel perdem um pouco de cor no vídeo, por causa da compressão. As com contorno aparecem melhor.
- "Esconder HUD" também esconde a barra da demo, mas a barra só muda ao reabrir a demo.
