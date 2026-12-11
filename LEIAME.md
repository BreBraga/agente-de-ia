# Fábrica de Agentes Zaple

## Rodar
```
python server.py
```
- Área interna: http://127.0.0.1:8780/admin
- Link do cliente: http://127.0.0.1:8780/r/<código>, que é gerado na área interna

Só usa Python 3 e não precisa instalar nada.

## Login (Supabase)
O painel interno (`/admin`) exige login. A página do cliente (`/r/...`) continua aberta.

1. Crie um projeto no Supabase.
2. Em **Authentication > Sign In / Providers**, desligue "Allow new users to sign up". Assim só entra quem você criar.
3. Em **Authentication > Users > Add user**, crie os usuários do time (e-mail e senha, marcando "Auto Confirm User").
4. Abra o painel. No primeiro acesso ele pede a **Project URL** e a chave **anon/publishable** (em Project Settings > API). Não use a service_role.

Também dá para passar por variável de ambiente: `SUPABASE_URL` e `SUPABASE_ANON_KEY`.
A sessão dura 7 dias. Se o servidor reiniciar, é preciso entrar de novo.

## Ligar a transcrição (depois)
O jeito mais fácil: no painel, abra **Configurações** e cole a chave da OpenAI.
Ou defina a chave antes de rodar o servidor:
```
set OPENAI_API_KEY=sk-...        (Windows, cmd)
$env:OPENAI_API_KEY="sk-..."     (PowerShell)
```
Ou aponte para um arquivo com a chave: `OPENAI_API_KEY_FILE=C:\caminho\chave.txt`.
Depois, na aba Transcrições, clique em "Transcrever agora" nos áudios que chegaram antes.

Modelos (opcional): `TRANSCRIBE_MODEL` (padrão `whisper-1`) e `SPLIT_MODEL` (padrão `gpt-4o-mini`).

## Colocar no ar para os clientes
Hoje o servidor só abre neste PC. Para mandar o link a clientes de verdade:
1. Hospede em um servidor com HTTPS (o navegador só libera o microfone em HTTPS).
2. Rode com `HOST=0.0.0.0` e `PUBLIC_URL=https://seu-dominio` para os links saírem com o endereço certo.
3. Configure o Supabase antes de publicar: enquanto ele não estiver configurado, qualquer pessoa que abrir o painel pode fazer essa configuração.

## Demonstração na Vercel
A pasta `demo/` é uma versão só de HTML, com dados de exemplo e transcrição simulada no navegador.
O `vercel.json` faz a Vercel publicar só essa pasta. Basta importar o repositório na Vercel, sem mudar configuração.
A versão real (`server.py`) não roda na Vercel: ela precisa de um servidor sempre ligado e de disco (Render, Railway ou um VPS).

## Onde ficam os dados
- `data/links.json`: links gerados
- `data/jobs/`: um arquivo por áudio, com status, transcrição e respostas
- `uploads/`: os áudios
