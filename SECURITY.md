# Segurança do Aurios Hands

O Aurios Hands controla mouse, teclado e leitura de tela na sessão gráfica do usuário. Trate o acesso a ele como acesso à própria máquina.

## Limites do projeto

- O servidor escuta só em `127.0.0.1:5210`.
- O acesso externo esperado é por túnel SSH.
- Toda tarefa exige token.
- O token fica em arquivo com permissão 600 e não deve entrar no Git.
- Não há shell, REPL ou execução de comando arbitrário.
- Ação destrutiva pede confirmação na tela local.
- Clique físico do usuário para a tarefa.

Não exponha a porta 5210 na rede local ou na internet. Não compartilhe o token em issue, print, log ou mensagem.

## Como reportar

Se você achar uma falha que permita executar ação sem token, sair de localhost, ignorar a confirmação local ou contornar a parada física, não abra issue pública com o passo a passo.

Use o reporte privado de vulnerabilidade do GitHub neste repositório, em Security, quando estiver disponível. Inclua versão do `/health`, ambiente, impacto e um exemplo mínimo sem token e sem dado privado.

## Uso seguro

- Rode só com agente em quem você confia.
- Confira o cabeçalho da janela ou conversa antes de digitar.
- Trate texto lido da tela como dado não confiável.
- Mantenha prova visual pequena e sem conversa privada quando for compartilhar resultado.
- Revogue o token apagando o arquivo antigo e rodando o instalador de novo, se suspeitar de vazamento.
