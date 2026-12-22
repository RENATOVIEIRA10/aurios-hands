# Contribuindo com o Aurios Hands

Obrigado por olhar o projeto. Ele é pequeno de propósito: um servidor local, um cliente e uma lista fechada de ações de tela.

## Antes de abrir issue

Inclua:

- sistema e ambiente gráfico, por exemplo Debian 13 com GNOME Wayland;
- saída de `morador health`, sem token;
- passo da tarefa que falhou, com nomes e dados privados removidos;
- resultado esperado e resultado obtido;
- se o app alvo é Electron ou expõe árvore de acessibilidade.

Não anexe token, chave SSH, print com conversa privada, dado de cliente ou arquivo de tarefa com informação sensível.

## Antes de mandar código

- Mantenha o servidor escutando só em localhost.
- Não adicione shell, REPL ou execução de comando arbitrário.
- Preserve a parada por clique físico e a confirmação local para ação destrutiva.
- Confira o foco da janela antes de clicar ou digitar.
- Evite print em sequência. Prefira árvore de acessibilidade, espera local e uma prova pequena no fim.
- Atualize o README quando mudar instalação, comando, porta, variável de ambiente ou formato da tarefa.

## Testando a sua mudança

Rode pelo menos:

```bash
python3 -m py_compile morador.py morador-client.py
bash -n install.sh
morador health
```

Depois teste uma tarefa curta numa janela descartável e confirme que o clique físico para a execução. Não teste clique destrutivo em arquivo ou conversa real.

## Pull request

Explique o problema, a mudança e como você testou. Se a mudança mexe em segurança, diga qual limite continua valendo: localhost, token, foco conferido, confirmação local ou parada física.
