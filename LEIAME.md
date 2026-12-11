# Fábrica de Agentes Zaple

O cliente recebe um link, grava **um áudio** respondendo 10 perguntas, e o painel mostra a transcrição já separada por pergunta, pronta para montar o agente de IA no Zaple.

- **Painel (`/admin`)**: com login. Tem três abas:
  - **Links dos clientes**: gerar link, copiar, mandar por WhatsApp, desativar.
  - **Transcrições**: ouvir o áudio e ver as respostas por pergunta (as que faltam aparecem em vermelho).
  - **Configurações**: chave da OpenAI.
- **Página do cliente (`/r/<código>`)**: aberta, sem login. Grava no navegador ou envia um áudio do celular (até 25 MB).

## Como funciona

| Parte | Onde fica |
|---|---|
| Site e API | Vercel (`public/` + função Python `api/index.py`) |
| Links, transcrições, configurações | Supabase Postgres (`schema.sql`) |
| Áudios | Supabase Storage, bucket privado `audios` |
| Login | Supabase Auth (e-mail e senha) |
| Transcrição e separação das respostas | OpenAI (`whisper-1` + `gpt-4o-mini`) |

O áudio vai direto do navegador do cliente para o Supabase Storage, por um link de envio assinado. Por isso não esbarra no limite de 4,5 MB da Vercel.

## Colocar no ar (uma vez)

### 1. Supabase
1. Abra o projeto, vá em **SQL Editor > New query**, cole todo o `schema.sql` e clique em **Run**.
2. Em **Authentication > Sign In / Providers**, desligue **Allow new users to sign up**.
3. Em **Authentication > Users > Add user**, crie quem vai usar o painel e marque **Auto Confirm User**.
4. Em **Project Settings > API Keys**, copie:
   - a Project URL;
   - a chave **anon / publishable**;
   - a chave **service_role / secret**. Ela é secreta: cole só na Vercel.

### 2. Vercel
1. Em **Add New > Project**, importe este repositório.
   - Framework Preset: **Other**.
   - Root Directory: vazio.
2. Em **Settings > Environment Variables**, crie:
   - `SUPABASE_URL`
   - `SUPABASE_ANON_KEY`
   - `SUPABASE_SERVICE_ROLE_KEY`
3. Vá em **Deployments > ⋯ > Redeploy**.
4. Abra o site, entre com o usuário criado e, em **Configurações**, cole a chave da OpenAI.

Variáveis opcionais:
- `OPENAI_API_KEY`: chave fixa no servidor, em vez de colocar pelo painel.
- `TRANSCRIBE_MODEL`: padrão `whisper-1`.
- `SPLIT_MODEL`: padrão `gpt-4o-mini`.

## Rodar no computador

```powershell
$env:SUPABASE_URL="https://xxxx.supabase.co"
$env:SUPABASE_ANON_KEY="..."
$env:SUPABASE_SERVICE_ROLE_KEY="..."
python dev_server.py
```

Depois abra http://127.0.0.1:8780. Só precisa de Python 3, sem instalar pacotes.

## Status de um áudio

| Status | O que quer dizer |
|---|---|
| `recebido` | Áudio chegou. |
| `processando` | A OpenAI está transcrevendo. |
| `concluido` | Pronto: respostas separadas por pergunta. |
| `aguardando_chave` | Áudio guardado, mas falta a chave da OpenAI. Depois de colocar a chave, use **Transcrever agora**. |
| `erro` | A mensagem diz o motivo. Use **Transcrever agora** para tentar de novo. |
