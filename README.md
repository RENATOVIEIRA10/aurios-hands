![morador](assets/banner.svg)

# Aurios Hands

Aurios Hands: um residente local que dá mãos rápidas ao seu agente de IA dentro do seu próprio computador Linux.

O agente manda o plano inteiro numa chamada só. O Aurios Hands executa local, na sua sessão gráfica, e devolve o resultado com uma prova pequena no fim. Sem print a cada clique. Sem controle remoto lento.

## Por que existe

Controle remoto de tela é lento: print, espera, clique, print de novo. O Aurios Hands inverte isso. Ele mora na máquina, lê a árvore de acessibilidade primeiro, espera as condições localmente e só devolve uma imagem pequena quando precisa provar que terminou.

Numa tarefa real de achar um contato no WhatsApp Desktop, o tempo medido foi de cerca de 2 segundos no notebook, com zero prints durante a execução e um recorte pequeno no fim.

## Como funciona

- `morador.py` roda na sessão gráfica do usuário e escuta só em `127.0.0.1:5210`.
- Ele conversa com o [computer-use-linux](https://github.com/agent-sh/computer-use-linux) em `127.0.0.1:5200`, que expõe acessibilidade, janelas, clique e digitação no GNOME Wayland.
- `morador-client.py` é o cliente: manda a tarefa inteira em JSON, segura a conexão aberta e devolve resultado e prova.
- O acesso de fora é por túnel SSH. Nenhuma porta pública. Sem shell. Sem REPL.
- Token em arquivo com permissão 600. Toda tarefa exige o token.
- Parada de emergência só no clique físico do usuário. Mexer o mouse não para, porque às vezes ele se mexe sozinho.
- Clique destrutivo pede confirmação na tela local. Sem resposta em 30 segundos, nega.

## Instalação

Pré-requisito: computer-use-linux instalado e rodando na sessão gráfica, Debian ou derivado com GNOME Wayland foi o ambiente testado.

```bash
git clone https://github.com/RENATOVIEIRA10/aurios-hands.git
cd morador
./install.sh
```

O instalador cria o token, instala servidor e cliente em `~/.local/bin` e sobe o serviço `systemd --user`. Ele inicia sozinho no login.

Uso pelo cliente, na mesma máquina ou com túnel SSH aberto:

```bash
morador health
morador task tarefa.json prova.jpg
morador daemon-stop
```

De outra máquina, defina o host SSH e o token:

```bash
export MORADOR_SSH_HOST=usuario@seu-computador
export MORADOR_TOKEN_FILE=~/.config/morador/token
morador health
```

## Exemplo de tarefa

```json
{
  "steps": [
    {"activate_window": {"title": "WhatsApp"}},
    {"whatsapp_find": {"contact": "Nome do contato"}},
    {"crop": {"x": 640, "y": 70, "w": 900, "h": 180}}
  ]
}
```

## Segurança

- Escuta só em localhost. Quem alcança o morador é quem já tem SSH na máquina.
- Token comparado em tempo constante, arquivo 600, nunca vai no repositório.
- Sem shell e sem execução de comando arbitrário. Os passos são uma lista fechada de ações de tela.
- Foco é conferido antes de clicar e digitar. Se a janela errada estiver na frente, a tarefa para em vez de digitar no lugar errado.
- Confirmação local para ação destrutiva.

## Limites honestos

- Testado em Debian 13, GNOME Wayland, um notebook só. Outros ambientes podem quebrar.
- App Electron expõe pouco na árvore de acessibilidade. Nesses casos o morador usa cache de coordenadas e um recorte final de prova.
- O clique físico de emergência tem uma janela curta de supressão depois do clique sintético do próprio morador. Um clique físico dentro de cerca de 0,8 segundo pode ser ignorado.
- Coordenadas de cache dependem do tamanho da janela. Mudou o layout, precisa recalibrar.
- Isto dá ao agente as suas mãos na sua máquina. Rode só com agente em quem você confia, e leia o código antes.

## Licença

MIT. Veja [LICENSE](LICENSE).

---

# Aurios Hands (English)

A local resident that gives your AI agent fast hands inside your own Linux computer.

The agent sends the whole plan in one call. Morador executes it locally, in your graphical session, and returns the result with one small proof image at the end. No screenshot per click. No slow remote desktop.

It listens only on `127.0.0.1:5210`, talks to [computer-use-linux](https://github.com/agent-sh/computer-use-linux) on `127.0.0.1:5200`, and is reached from outside through an SSH tunnel. No public port, no shell, no REPL. Token in a 600-permission file. Emergency stop only on your physical click. Destructive clicks ask for local confirmation on screen.

Tested on Debian 13, GNOME Wayland, one laptop. Electron apps expose little accessibility data, so Morador falls back to a coordinate cache plus a final proof crop. This gives an agent your hands on your machine. Run it only with an agent you trust, and read the code first.

MIT licensed.
