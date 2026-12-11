"""Fábrica de Agentes Zaple - API (função Python da Vercel).

Dados:   Supabase Postgres (tabelas links, jobs, settings - ver schema.sql)
Áudios:  Supabase Storage (bucket privado "audios")
Login:   Supabase Auth (e-mail e senha)
IA:      OpenAI (chave salva pelo painel, em Configurações)

Variáveis de ambiente (na Vercel):
  SUPABASE_URL, SUPABASE_ANON_KEY, SUPABASE_SERVICE_ROLE_KEY
  opcionais: OPENAI_API_KEY, TRANSCRIBE_MODEL, SPLIT_MODEL

Só biblioteca padrão do Python.
"""
import json
import os
import secrets
import time
import urllib.error
import urllib.request
import uuid
from http.server import BaseHTTPRequestHandler
from urllib.parse import parse_qs, quote, urlparse


def env(name):
    return (os.environ.get(name) or "").strip()


SB_URL = env("SUPABASE_URL").rstrip("/")
ANON = env("SUPABASE_ANON_KEY")
SERVICE = env("SUPABASE_SERVICE_ROLE_KEY")
OPENAI_BASE = (env("OPENAI_BASE_URL") or "https://api.openai.com").rstrip("/")
TRANSCRIBE_MODEL = env("TRANSCRIBE_MODEL") or "whisper-1"
SPLIT_MODEL = env("SPLIT_MODEL") or "gpt-4o-mini"
BUCKET = "audios"
MAX_BYTES = 25 * 1024 * 1024  # limite da transcrição da OpenAI
AT, RT = "fz_at", "fz_rt"

QUESTIONS = [
    {"id": "empresa", "pergunta": "Qual o nome da empresa e o que vocês vendem?"},
    {"id": "publico", "pergunta": "Quem é o seu cliente?"},
    {"id": "produtos", "pergunta": "Quais os principais produtos ou serviços? O agente pode falar preço?"},
    {"id": "horario", "pergunta": "Qual o horário de atendimento e o endereço?"},
    {"id": "tom", "pergunta": "Como o agente deve falar: formal, descontraído, com emojis?"},
    {"id": "faq", "pergunta": "Quais as perguntas que os clientes mais fazem, e as respostas?"},
    {"id": "proibido", "pergunta": "O que o agente NÃO pode fazer ou falar?"},
    {"id": "humano", "pergunta": "Quando ele deve passar para um humano, e para qual equipe?"},
    {"id": "objetivo", "pergunta": "Qual o objetivo principal: vender, agendar, tirar dúvidas, qualificar?"},
    {"id": "nome", "pergunta": "Que nome o agente vai ter?"},
]
EXT = {"webm": ".webm", "ogg": ".ogg", "opus": ".opus", "mp4": ".m4a", "m4a": ".m4a", "aac": ".aac",
       "mpeg": ".mp3", "mp3": ".mp3", "wav": ".wav", "x-wav": ".wav", "amr": ".amr", "3gpp": ".3gp"}


class ApiError(Exception):
    def __init__(self, msg, code=500):
        super().__init__(msg)
        self.code = code


def configured():
    return bool(SB_URL and ANON and SERVICE)


def now_iso():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def q(v):
    return quote(str(v), safe="")


# ---------------- HTTP ----------------
def http(method, url, headers=None, body=None, timeout=30, raw=False):
    data = body if (body is None or isinstance(body, bytes)) else json.dumps(body).encode("utf-8")
    req = urllib.request.Request(url, data=data, method=method, headers=headers or {})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            b = r.read()
            if raw:
                return r.status, b
            return r.status, (json.loads(b) if b else None)
    except urllib.error.HTTPError as e:
        b = e.read()
        try:
            return e.code, json.loads(b)
        except ValueError:
            return e.code, {"message": b[:300].decode("utf-8", "replace")}


def sh(extra=None):
    h = {"apikey": SERVICE, "Authorization": "Bearer " + SERVICE, "Content-Type": "application/json"}
    if extra:
        h.update(extra)
    return h


def _check(code, data, what):
    if code >= 300:
        msg = (data or {}).get("message") or (data or {}).get("msg") or (data or {}).get("error") or str(data)
        if code == 404 or "does not exist" in str(msg) or "schema cache" in str(msg):
            msg += " (rode o schema.sql no SQL Editor do Supabase)"
        raise ApiError(f"Supabase ({what}, {code}): {msg}")
    return data


def db_get(table, query):
    code, d = http("GET", f"{SB_URL}/rest/v1/{table}?{query}", sh())
    return _check(code, d, table) or []


def db_insert(table, row):
    code, d = http("POST", f"{SB_URL}/rest/v1/{table}", sh({"Prefer": "return=representation"}), row)
    return _check(code, d, table)[0]


def db_upsert(table, row):
    code, d = http("POST", f"{SB_URL}/rest/v1/{table}",
                   sh({"Prefer": "resolution=merge-duplicates,return=representation"}), row)
    return _check(code, d, table)[0]


def db_update(table, filt, patch):
    code, d = http("PATCH", f"{SB_URL}/rest/v1/{table}?{filt}", sh({"Prefer": "return=representation"}), patch)
    d = _check(code, d, table)
    return d[0] if d else None


# ---------------- Storage ----------------
def sign_upload(path):
    code, d = http("POST", f"{SB_URL}/storage/v1/object/upload/sign/{BUCKET}/{path}", sh(), {})
    _check(code, d, "storage")
    return SB_URL + "/storage/v1" + d["url"]


def sign_download(path):
    code, d = http("POST", f"{SB_URL}/storage/v1/object/sign/{BUCKET}/{path}", sh(), {"expiresIn": 3600})
    _check(code, d, "storage")
    return SB_URL + "/storage/v1" + (d.get("signedURL") or d.get("signedUrl"))


def download(path):
    code, b = http("GET", f"{SB_URL}/storage/v1/object/{BUCKET}/{path}",
                   {"apikey": SERVICE, "Authorization": "Bearer " + SERVICE}, timeout=60, raw=True)
    if code != 200:
        raise ApiError(f"Áudio não encontrado no Storage ({code}).")
    return b


# ---------------- configurações ----------------
def get_openai_cfg():
    rows = db_get("settings", "chave=eq.openai&select=valor")
    try:
        return json.loads(rows[0]["valor"]) if rows and rows[0].get("valor") else {}
    except ValueError:
        return {}


def save_openai_cfg(cfg):
    db_upsert("settings", {"chave": "openai", "valor": json.dumps(cfg), "atualizado_em": now_iso()})


def openai_key(cfg=None):
    cfg = get_openai_cfg() if cfg is None else cfg
    return (cfg.get("key") or "").strip() or env("OPENAI_API_KEY")


# ---------------- OpenAI ----------------
def _multipart(url, key, fields, file_name, file_bytes, file_type):
    boundary = "----zaple" + uuid.uuid4().hex
    parts = [f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode() for k, v in fields.items()]
    parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="{file_name}"\r\n'
                 f"Content-Type: {file_type}\r\n\r\n".encode() + file_bytes + b"\r\n")
    parts.append(f"--{boundary}--\r\n".encode())
    req = urllib.request.Request(url, data=b"".join(parts), method="POST", headers={
        "Authorization": "Bearer " + key, "Content-Type": "multipart/form-data; boundary=" + boundary})
    with urllib.request.urlopen(req, timeout=50) as r:
        return json.loads(r.read().decode("utf-8"))


def split_answers(key, transcript):
    lista = "\n".join(f'- "{x["id"]}": {x["pergunta"]}' for x in QUESTIONS)
    prompt = (
        "Você recebe a transcrição de um áudio em que um cliente respondeu perguntas para configurar "
        "um agente de IA de atendimento. Separe a resposta de cada pergunta, usando só o que o cliente disse, "
        "sem inventar. Reescreva de forma clara, em português, mantendo os fatos. "
        "Se uma pergunta não foi respondida, use string vazia.\n\n"
        f"Perguntas (id: pergunta):\n{lista}\n\n"
        'Responda só com JSON no formato {"respostas": {"<id>": "<resposta>"}}.\n\n'
        f"Transcrição:\n{transcript}"
    )
    req = urllib.request.Request(OPENAI_BASE + "/v1/chat/completions", method="POST", data=json.dumps({
        "model": SPLIT_MODEL, "response_format": {"type": "json_object"}, "temperature": 0,
        "messages": [{"role": "user", "content": prompt}],
    }).encode("utf-8"), headers={"Authorization": "Bearer " + key, "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=40) as r:
        data = json.loads(r.read().decode("utf-8"))
    resp = json.loads(data["choices"][0]["message"]["content"]).get("respostas", {})
    return {x["id"]: (resp.get(x["id"]) or "").strip() for x in QUESTIONS}


def process_job(job_id):
    rows = db_get("jobs", f"id=eq.{q(job_id)}&select=*")
    if not rows:
        return None
    j = rows[0]
    if j["status"] == "aguardando_envio":
        return j
    filt = f"id=eq.{q(job_id)}"
    key = openai_key()
    if not key:
        return db_update("jobs", filt, {"status": "aguardando_chave", "erro": None, "atualizado_em": now_iso()})
    db_update("jobs", filt, {"status": "processando", "erro": None, "atualizado_em": now_iso()})
    try:
        audio = download(j["audio_path"])
        name = j["audio_path"].rsplit("/", 1)[-1]
        t = _multipart(OPENAI_BASE + "/v1/audio/transcriptions", key,
                       {"model": TRANSCRIBE_MODEL, "language": "pt", "response_format": "json"},
                       name, audio, j.get("tipo") or "audio/webm")
        transcript = (t.get("text") or "").strip()
        respostas = split_answers(key, transcript) if transcript else {}
        return db_update("jobs", filt, {"status": "concluido", "transcricao": transcript, "respostas": respostas,
                                        "erro": None, "atualizado_em": now_iso()})
    except urllib.error.HTTPError as e:
        detail = e.read().decode("utf-8", "replace")[:300]
        erro = f"OpenAI {e.code}: {detail}"
    except Exception as e:  # noqa: BLE001
        erro = str(e)[:300]
    return db_update("jobs", filt, {"status": "erro", "erro": erro, "atualizado_em": now_iso()})


# ---------------- formatos de saída ----------------
def job_out(r):
    return {
        "id": r["id"], "token": r["token"], "cliente": r["cliente"],
        "audio": bool(r.get("audio_path")) and r.get("status") != "aguardando_envio",
        "tipo": r.get("tipo"), "bytes": r.get("bytes") or 0, "origem": r.get("origem") or "gravado",
        "criadoEm": r.get("criado_em"), "atualizadoEm": r.get("atualizado_em"), "status": r["status"],
        "transcricao": r.get("transcricao") or "", "respostas": r.get("respostas") or {}, "erro": r.get("erro"),
    }


# ---------------- login (Supabase Auth) ----------------
def auth_user(access):
    code, d = http("GET", f"{SB_URL}/auth/v1/user", {"apikey": ANON, "Authorization": "Bearer " + access})
    return d if code == 200 and isinstance(d, dict) and d.get("id") else None


def auth_refresh(refresh):
    code, d = http("POST", f"{SB_URL}/auth/v1/token?grant_type=refresh_token",
                   {"apikey": ANON, "Content-Type": "application/json"}, {"refresh_token": refresh})
    return d if code == 200 and isinstance(d, dict) and d.get("access_token") else None


# ---------------- handler ----------------
class handler(BaseHTTPRequestHandler):  # noqa: N801 (nome exigido pela Vercel)
    def log_message(self, fmt, *args):
        print("%s %s" % (now_iso(), fmt % args))

    def do_GET(self):
        self._route("GET")

    def do_POST(self):
        self._route("POST")

    # utilitários
    def _send(self, code, body, ctype, extra=None):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for c in getattr(self, "cookies_out", []):
            self.send_header("Set-Cookie", c)
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def _json(self, code, data):
        self._send(code, json.dumps(data, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")

    def _body(self):
        n = int(self.headers.get("Content-Length") or 0)
        if n <= 0 or n > 100_000:
            return {}
        try:
            return json.loads(self.rfile.read(n).decode("utf-8")) or {}
        except ValueError:
            return {}

    def _host(self):
        return (self.headers.get("x-forwarded-host") or self.headers.get("Host") or "").split(",")[0].strip()

    def _https(self):
        proto = (self.headers.get("x-forwarded-proto") or "").split(",")[0].strip()
        if proto:
            return proto == "https"
        return not self._host().startswith(("127.0.0.1", "localhost"))

    def _base_url(self):
        return ("https://" if self._https() else "http://") + self._host()

    def _cookies(self):
        out = {}
        for part in (self.headers.get("Cookie") or "").split(";"):
            k, _, v = part.strip().partition("=")
            if k:
                out[k] = v
        return out

    def _cookie(self, name, value, max_age):
        sec = "; Secure" if self._https() else ""
        self.cookies_out.append(f"{name}={value}; Path=/; HttpOnly; SameSite=Lax; Max-Age={max_age}{sec}")

    def _set_session(self, tok):
        self._cookie(AT, tok["access_token"], int(tok.get("expires_in") or 3600))
        self._cookie(RT, tok["refresh_token"], 30 * 86400)

    def _user(self):
        c = self._cookies()
        u = auth_user(c[AT]) if c.get(AT) else None
        if not u and c.get(RT):
            tok = auth_refresh(c[RT])
            if tok:
                self._set_session(tok)
                u = tok.get("user") or auth_user(tok["access_token"])
        return u

    # roteamento
    def _route(self, method):
        self.cookies_out = []
        u = urlparse(self.path)
        path = (parse_qs(u.query).get("__p") or [u.path])[0]
        parts = [p for p in path.split("/") if p]
        try:
            self._dispatch(method, path, parts)
        except ApiError as e:
            self._json(e.code, {"error": str(e)})
        except Exception as e:  # noqa: BLE001
            self._json(500, {"error": "Erro interno: " + str(e)[:200]})

    def _dispatch(self, method, path, parts):
        # ---- rotas abertas ----
        if path == "/api/auth/status":
            if not configured():
                return self._json(200, {"configurado": False, "logado": False, "local": False, "email": None})
            user = self._user()
            return self._json(200, {"configurado": True, "logado": bool(user), "local": False,
                                    "email": user.get("email") if user else None})
        if path == "/api/perguntas":
            return self._json(200, QUESTIONS)
        if not configured():
            raise ApiError("O painel ainda não foi configurado. Defina SUPABASE_URL, SUPABASE_ANON_KEY e "
                           "SUPABASE_SERVICE_ROLE_KEY nas variáveis de ambiente da Vercel.", 503)

        if method == "POST" and path == "/api/auth/login":
            b = self._body()
            email, senha = (b.get("email") or "").strip().lower(), b.get("senha") or ""
            if not email or not senha:
                raise ApiError("Informe e-mail e senha.", 400)
            code, tok = http("POST", f"{SB_URL}/auth/v1/token?grant_type=password",
                             {"apikey": ANON, "Content-Type": "application/json"}, {"email": email, "password": senha})
            if code != 200 or not (tok or {}).get("access_token"):
                msg = "E-mail ou senha incorretos." if code in (400, 401) else f"Erro do Supabase ({code})."
                if "not confirmed" in json.dumps(tok).lower():
                    msg = "Este e-mail ainda não foi confirmado no Supabase."
                raise ApiError(msg, 401)
            self._set_session(tok)
            return self._json(200, {"ok": True, "email": (tok.get("user") or {}).get("email", email)})
        if method == "POST" and path == "/api/auth/logout":
            at = self._cookies().get(AT)
            if at:
                http("POST", f"{SB_URL}/auth/v1/logout", {"apikey": ANON, "Authorization": "Bearer " + at}, {})
            self._cookie(AT, "", 0)
            self._cookie(RT, "", 0)
            return self._json(200, {"ok": True})

        # cliente: /api/links/<token>[/upload|/enviado]
        if len(parts) >= 3 and parts[:2] == ["api", "links"] and (len(parts) == 3 or parts[3] in ("upload", "enviado")):
            token = parts[2]
            if not (len(parts) == 3 and method == "POST"):
                return self._client_route(method, token, parts[3] if len(parts) > 3 else None)

        # ---- daqui para baixo, só com login ----
        if not self._user():
            raise ApiError("faça login", 401)

        if path == "/api/links" and method == "GET":
            links = db_get("links", "select=*&order=criado_em.desc")
            jobs = db_get("jobs", "select=token,status,criado_em&status=neq.aguardando_envio&order=criado_em.desc")
            out = []
            for l in links:
                mine = [j for j in jobs if j["token"] == l["token"]]
                out.append({"token": l["token"], "cliente": l["cliente"], "whatsapp": l.get("whatsapp") or "",
                            "criadoEm": l["criado_em"], "ativo": l["ativo"],
                            "url": f"{self._base_url()}/r/{l['token']}",
                            "audios": len(mine), "ultimoStatus": mine[0]["status"] if mine else None})
            return self._json(200, out)
        if path == "/api/links" and method == "POST":
            b = self._body()
            cliente = (b.get("cliente") or "").strip()[:120]
            if not cliente:
                raise ApiError("informe o nome do cliente", 400)
            row = db_insert("links", {"token": secrets.token_urlsafe(9), "cliente": cliente,
                                      "whatsapp": "".join(c for c in (b.get("whatsapp") or "") if c.isdigit())[:15]})
            return self._json(201, {"token": row["token"], "cliente": row["cliente"], "whatsapp": row.get("whatsapp") or "",
                                    "criadoEm": row["criado_em"], "ativo": row["ativo"],
                                    "url": f"{self._base_url()}/r/{row['token']}"})
        if method == "POST" and len(parts) == 4 and parts[:2] == ["api", "links"] and parts[3] == "desativar":
            rows = db_get("links", f"token=eq.{q(parts[2])}&select=ativo")
            if not rows:
                raise ApiError("link não encontrado", 404)
            db_update("links", f"token=eq.{q(parts[2])}", {"ativo": not rows[0]["ativo"]})
            return self._json(200, {"ok": True})

        if path == "/api/jobs" and method == "GET":
            rows = db_get("jobs", "select=*&status=neq.aguardando_envio&order=criado_em.desc")
            return self._json(200, {"jobs": [job_out(r) for r in rows], "temChave": bool(openai_key())})
        if len(parts) == 4 and parts[:2] == ["api", "jobs"]:
            rows = db_get("jobs", f"id=eq.{q(parts[2])}&select=*")
            if not rows:
                raise ApiError("não encontrado", 404)
            if parts[3] == "audio" and method == "GET":
                return self._send(302, b"", "text/plain", {"Location": sign_download(rows[0]["audio_path"])})
            if parts[3] == "reprocessar" and method == "POST":
                return self._json(200, job_out(process_job(parts[2])))

        if path == "/api/config" and method == "GET":
            cfg = get_openai_cfg()
            key = openai_key(cfg)
            return self._json(200, {"temChave": bool(key), "final": key[-4:] if key else None,
                                    "origem": "painel" if cfg.get("key") else ("ambiente" if key else None),
                                    "salvaEm": cfg.get("salvaEm"), "testadaEm": cfg.get("testadaEm"),
                                    "testeOk": cfg.get("testeOk")})
        if path == "/api/config" and method == "POST":
            key = (self._body().get("openaiKey") or "").strip()
            if not key.startswith("sk-") or len(key) < 20 or any(c.isspace() for c in key):
                raise ApiError("Chave inválida. Ela começa com sk- e não tem espaços.", 400)
            save_openai_cfg({"key": key, "salvaEm": now_iso(), "testadaEm": None, "testeOk": None})
            return self._json(200, {"ok": True, "final": key[-4:]})
        if path == "/api/config/remover" and method == "POST":
            save_openai_cfg({})
            return self._json(200, {"ok": True})
        if path == "/api/config/testar" and method == "POST":
            cfg = get_openai_cfg()
            key = openai_key(cfg)
            if not key:
                raise ApiError("Nenhuma chave configurada.", 400)
            code, _ = http("GET", OPENAI_BASE + "/v1/models", {"Authorization": "Bearer " + key}, timeout=20)
            ok = code == 200
            msg = {200: "Chave aceita pela OpenAI.",
                   401: "A OpenAI recusou a chave (401). Confira se ela está certa e ativa.",
                   429: "A chave existe, mas a conta está sem crédito ou no limite (429). Adicione crédito na OpenAI."
                   }.get(code, f"Erro da OpenAI ({code}).")
            if cfg.get("key"):
                cfg.update(testadaEm=now_iso(), testeOk=ok)
                save_openai_cfg(cfg)
            return self._json(200, {"ok": ok, "mensagem": msg})

        raise ApiError("rota não encontrada", 404)

    def _client_route(self, method, token, action):
        rows = db_get("links", f"token=eq.{q(token)}&select=*")
        link = rows[0] if rows else None
        if not link or not link["ativo"]:
            raise ApiError("link inválido ou desativado", 404)

        if method == "GET" and action is None:
            return self._json(200, {"cliente": link["cliente"], "perguntas": QUESTIONS})

        if method == "POST" and action == "upload":
            b = self._body()
            tipo = (b.get("tipo") or "audio/webm").split(";")[0].strip().lower()
            size = int(b.get("bytes") or 0)
            if not tipo.startswith("audio/") and tipo not in ("video/webm", "video/mp4", "application/ogg"):
                raise ApiError("O arquivo precisa ser um áudio.", 400)
            if size <= 0:
                raise ApiError("áudio vazio", 400)
            if size > MAX_BYTES:
                raise ApiError("O áudio passa de 25 MB. Envie um áudio menor.", 413)
            sub = tipo.split("/", 1)[1]
            ext = next((v for k, v in EXT.items() if k == sub), None) or next((v for k, v in EXT.items() if k in sub), ".webm")
            job_id = uuid.uuid4().hex[:12]
            audio_path = f"{token}/{job_id}{ext}"
            db_insert("jobs", {"id": job_id, "token": token, "cliente": link["cliente"], "audio_path": audio_path,
                               "tipo": tipo, "bytes": size, "origem": "arquivo" if b.get("origem") == "arquivo" else "gravado",
                               "status": "aguardando_envio"})
            return self._json(200, {"jobId": job_id, "uploadUrl": sign_upload(audio_path), "apikey": ANON})

        if method == "POST" and action == "enviado":
            job_id = str(self._body().get("jobId") or "")
            rows = db_get("jobs", f"id=eq.{q(job_id)}&token=eq.{q(token)}&select=status")
            if not rows:
                raise ApiError("envio não encontrado", 404)
            if rows[0]["status"] == "aguardando_envio":
                db_update("jobs", f"id=eq.{q(job_id)}", {"status": "recebido", "atualizado_em": now_iso()})
                process_job(job_id)
            return self._json(200, {"ok": True})

        raise ApiError("rota não encontrada", 404)
