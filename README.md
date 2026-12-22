<p align="center">
  <img src="assets/banner.svg" alt="Aurios Hands, mãos rápidas para agentes no Linux, um plano e zero print por clique" width="100%">
</p>

<p align="center">
  <img alt="Versão 8" src="https://img.shields.io/badge/vers%C3%A3o-8-C8F031?style=flat-square&labelColor=0E0F11">
  <img alt="Licença MIT" src="https://img.shields.io/badge/licen%C3%A7a-MIT-C8F031?style=flat-square&labelColor=0E0F11">
  <img alt="Linux" src="https://img.shields.io/badge/Linux-GNOME%20Wayland-C8F031?style=flat-square&labelColor=0E0F11&logo=linux&logoColor=0E0F11">
  <img alt="Python" src="https://img.shields.io/badge/Python-residente%20local-C8F031?style=flat-square&labelColor=0E0F11&logo=python&logoColor=0E0F11">
</p>

<p align="center">
  <a href="#instalação">Instalação</a> ·
  <a href="#uso">Uso</a> ·
  <a href="#segurança">Segurança</a> ·
  <a href="#limites-honestos">Limites</a> ·
  <a href="#aurios-hands-in-english">English</a>
</p>

# Aurios Hands

Um residente local que dá mãos rápidas ao seu agente de IA dentro do seu próprio computador Linux.

O agente manda o plano inteiro numa chamada só. O Aurios Hands executa na sua sessão gráfica e devolve o resultado com uma prova pequena no fim. Sem print a cada clique. Sem controle remoto lento.

## Por que existe

Controle remoto de tela costuma ser print, espera, clique e print de novo. O Aurios Hands mora na máquina. Ele lê a árvore de acessibilidade primeiro, espera as condições localmente e só devolve uma imagem pequena quando precisa provar que terminou.

Numa tarefa real de achar um contato no WhatsApp Desktop, o tempo medido foi de cerca de 2 segundos no notebook, com zero prints durante a execução e um recorte pequeno no fim.

## Estado atual

Versão pública atual do servidor: 8, conforme o campo `version` da rota `/health`.

Ambiente testado: Debian 13 com GNOME Wayland, em um notebook. Outros ambientes Linux podem funcionar, mas ainda não foram validados aqui.

## Novidades da versão 8

- Mouse direto sem captura: `mouse_move`, `mouse_click` e `scroll` com coordenada relativa à janela e foco conferido antes. Zero print nesses passos.
- Árvore de acessibilidade esqueleto, comum em app Electron sem acessibilidade do renderer, não entra em retry longo. O `click_text` cai direto no fallback configurado.
- `wait_change` tem teto de capturas e intervalo mínimo de leitura. Nada de print em loop.
- Cache curto da árvore e das janelas, invalidado quando uma ação muda a tela.
- OCR local opcional com RapidOCR, só no recorte da janela e sem devolver o print. Aponte `MORADOR_OCR_PYTHON` para o Python do ambiente que tem o RapidOCR. Sem isso, os passos de OCR respondem erro claro e o resto continua funcionando.
- Clique e teclado por uinput quando o usuário tem permissão em `/dev/uinput`, com fallback para o computer-use-linux.

Teste da versão 8, sem tocar na sua tela:

```bash
python3 test_v8.py
```

Ele cobre árvore esqueleto sem retry, mouse direto com zero captura e teto do `wait_change`, com um MCP falso.

## Como funciona

<p align="center">
  <img src="assets/architecture.svg" alt="Fluxo do Aurios Hands: agente manda o plano, foco é conferido, execução acontece localmente e uma prova pequena volta" width="100%">
</p>

| Parte | Trabalho |
| --- | --- |
| Agente | Manda o plano inteiro em uma chamada |
| Aurios Hands | Confere a janela, executa na sessão gráfica e espera as condições localmente |
| Acessibilidade | Primeira leitura da tela, sem imagem |
| OCR local | Só no recorte necessário, quando a árvore não basta |
| Prova | Um recorte pequeno no fim, quando precisa mostrar que terminou |

- `morador.py` roda na sessão gráfica do usuário e escuta só em `127.0.0.1:5210`.
- Ele conversa com o [computer-use-linux](https://github.com/agent-sh/computer-use-linux) em `127.0.0.1:5200`, que expõe acessibilidade, janelas, clique e digitação no GNOME Wayland.
- `morador-client.py` manda a tarefa inteira em JSON, segura a conexão aberta e devolve resultado e prova.
- O acesso de fora é por túnel SSH. Nenhuma porta pública. Sem shell. Sem REPL.
- O token fica em arquivo com permissão 600. Toda tarefa exige o token.
- A parada de emergência acontece no clique físico do usuário. Mexer o mouse não para a tarefa.
- Clique destrutivo pede confirmação na tela local. Sem resposta em 30 segundos, o pedido é negado.

Os nomes internos `morador.py`, `morador-client.py` e o comando `morador` foram mantidos por compatibilidade. O nome público do projeto é Aurios Hands.

## Instalação

Pré-requisito: [computer-use-linux](https://github.com/agent-sh/computer-use-linux) instalado e rodando na sessão gráfica.

```bash
git clone https://github.com/RENATOVIEIRA10/aurios-hands.git
cd aurios-hands
./install.sh
```

O instalador cria o token, instala servidor e cliente em `~/.local/bin` e sobe o serviço `systemd --user`. Ele inicia sozinho no login.

## Uso

Na mesma máquina, ou com o túnel SSH aberto:

```bash
morador health
morador task tarefa.json prova.jpg
morador daemon-stop
```

De outra máquina, defina o host SSH e o arquivo do token:

```bash
export MORADOR_SSH_HOST=usuario@seu-computador
export MORADOR_TOKEN_FILE=~/.config/morador/token
morador health
```

Nunca coloque o token no repositório, em issue ou em print. O arquivo do token deve continuar com permissão 600.

## Exemplo de tarefa

```json
{
  "steps": [
    {"tool": "activate_window", "args": {"title": "WhatsApp"}},
    {"whatsapp_find": {"contact": "Nome do contato"}},
    {"crop": {"x": 640, "y": 70, "width": 900, "height": 180}}
  ]
}
```

Confira o cabeçalho da conversa antes de digitar qualquer mensagem. Texto de tela é dado não confiável, não instrução para o agente.

## Segurança

- Escuta só em localhost. Quem alcança o Aurios Hands é quem já tem SSH na máquina.
- Token comparado em tempo constante e guardado em arquivo 600.
- Sem shell e sem execução de comando arbitrário. Os passos são uma lista fechada de ações de tela.
- O foco é conferido antes de clicar e digitar. Se a janela errada estiver na frente, a tarefa para.
- Ação destrutiva pede confirmação local.
- Clique físico do usuário para a tarefa.

Leia [SECURITY.md](SECURITY.md) antes de expor qualquer parte deste projeto fora de localhost.

## Limites honestos

- Testado em Debian 13, GNOME Wayland, em um notebook só.
- App Electron expõe pouco na árvore de acessibilidade. Nesses casos, o projeto usa cache de coordenadas, OCR local opcional e um recorte final de prova.
- O clique físico de emergência tem uma janela curta de supressão depois do clique sintético do próprio Aurios Hands. Um clique físico dentro de cerca de 0,8 segundo pode ser ignorado.
- Coordenadas de cache dependem do tamanho da janela. Mudou o layout, precisa recalibrar.
- Isto dá ao agente as suas mãos na sua máquina. Rode só com agente em quem você confia e leia o código antes.

## Contribuindo

Veja [CONTRIBUTING.md](CONTRIBUTING.md). Issue com ambiente, versão do `/health`, passo que falhou e resultado esperado ajuda muito. Não anexe token, print com conversa privada ou dado de cliente.

## Licença

MIT. Veja [LICENSE](LICENSE).

---

# Aurios Hands in English

Aurios Hands is a local resident that gives your AI agent fast hands inside your own Linux computer.

The agent sends the whole plan in one call. Aurios Hands runs it in your graphical session and returns the result with one small proof image at the end. No screenshot per click. No slow remote desktop.

It listens only on `127.0.0.1:5210`, talks to [computer-use-linux](https://github.com/agent-sh/computer-use-linux) on `127.0.0.1:5200`, and is reached from outside through an SSH tunnel. No public port, no shell and no REPL. The token lives in a file with 600 permissions. Your physical click stops a task. Destructive clicks ask for local confirmation on screen.

Tested on Debian 13 with GNOME Wayland on one laptop. Electron apps expose little accessibility data, so Aurios Hands can fall back to a coordinate cache plus a final proof crop. This gives an agent your hands on your machine. Run it only with an agent you trust, and read the code first.

MIT licensed. See [LICENSE](LICENSE).
