"""Fábrica de Agentes Zaple - servidor.

Áreas:
  /admin          área interna: gerar links por cliente e ver as transcrições
  /r/<token>      página do cliente para gravar ou enviar o áudio

Transcrição: usa a OpenAI quando existir a chave em OPENAI_API_KEY
(ou um arquivo indicado em OPENAI_API_KEY_FILE). Sem chave, o áudio fica
guardado com status "aguardando_chave" e pode ser reprocessado depois.

Só biblioteca padrão do Python 3.
"""
import json
import mimetypes
import os
import secrets
import threading
import time
import urllib.error
import urllib.request
import uuid
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from urllib.parse import urlparse

BASE = os.path.dirname(os.path.abspath(__file__))
STATIC = os.path.join(BASE, "static")
DATA = os.path.join(BASE, "data")
JOBS = os.path.join(DATA, "jobs")
UPLOADS = os.path.join(BASE, "uploads")
LINKS_FILE = os.path.join(DATA, "links.json")
MAX_BYTES = 60 * 1024 * 1024
PUBLIC_URL = os.environ.get("PUBLIC_URL", "").rstrip("/")  # ex.: https://fabrica.zaple.com.br

TRANSCRIBE_MODEL = os.environ.get("TRANSCRIBE_MODEL", "whisper-1")
SPLIT_MODEL = os.environ.get("SPLIT_MODEL", "gpt-4o-mini")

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

lock = threading.Lock()


# ---------------- armazenamento ----------------
def _ensure():
    for d in (DATA, JOBS, UPLOADS):
        os.makedirs(d, exist_ok=True)


def load_links():
    if not os.path.exists(LINKS_FILE):
        return []
    with open(LINKS_FILE, encoding="utf-8") as f:
        return json.load(f)


def save_links(links):
    tmp = LINKS_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(links, f, ensure_ascii=False, indent=2)
    os.replace(tmp, LINKS_FILE)


def load_job(job_id):
    path = os.path.join(JOBS, os.path.basename(job_id) + ".json")
    if not os.path.exists(path):
        return None
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def save_job(job):
    path = os.path.join(JOBS, job["id"] + ".json")
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(job, f, ensure_ascii=False, indent=2)
    os.replace(tmp, path)


def all_jobs():
    out = []
    for name in os.listdir(JOBS):
        if name.endswith(".json"):
            with open(os.path.join(JOBS, name), encoding="utf-8") as f:
                out.append(json.load(f))
    out.sort(key=lambda j: j.get("criadoEm", ""), reverse=True)
    return out


def now():
    return time.strftime("%Y-%m-%dT%H:%M:%S")


# ---------------- OpenAI ----------------
CONFIG_FILE = os.path.join(DATA, "config.json")


def load_config():
    if not os.path.exists(CONFIG_FILE):
        return {}
    with open(CONFIG_FILE, encoding="utf-8") as f:
        return json.load(f)


def save_config(cfg):
    tmp = CONFIG_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)
    os.replace(tmp, CONFIG_FILE)


# ---------------- login (Supabase Auth) ----------------
SESSIONS = {}  # id da sessão -> {access, refresh, expira, email}
COOKIE = "fz_sess"
SESSION_DAYS = 7


def supabase_cfg():
    cfg = load_config()
    url = (os.environ.get("SUPABASE_URL") or cfg.get("supabaseUrl") or "").strip().rstrip("/")
    key = (os.environ.get("SUPABASE_ANON_KEY") or cfg.get("supabaseAnonKey") or "").strip()
    return (url, key) if url and key else (None, None)


def sb_request(method, path, payload=None, token=None, url=None, key=None):
    if not url:
        url, key = supabase_cfg()
    headers = {"apikey": key, "Content-Type": "application/json"}
    if token:
        headers["Authorization"] = "Bearer " + token
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    req = urllib.request.Request(url + path, data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            raw = r.read().decode("utf-8")
            return r.status, (json.loads(raw) if raw else {})
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8", "replace")
        try:
            return e.code, json.loads(raw)
        except ValueError:
            return e.code, {"msg": raw[:200]}


def new_session(tok):
    sid = secrets.token_urlsafe(32)
    SESSIONS[sid] = {
        "access": tok["access_token"], "refresh": tok["refresh_token"],
        "expira": time.time() + int(tok.get("expires_in", 3600)) - 60,
        "email": (tok.get("user") or {}).get("email", ""),
        "criada": time.time(),
    }
    return sid


def session_user(sid):
    s = SESSIONS.get(sid or "")
    if not s:
        return None
    if time.time() - s["criada"] > SESSION_DAYS * 86400:
        SESSIONS.pop(sid, None)
        return None
    if time.time() > s["expira"]:
        code, tok = sb_request("POST", "/auth/v1/token?grant_type=refresh_token", {"refresh_token": s["refresh"]})
        if code != 200 or "access_token" not in tok:
            SESSIONS.pop(sid, None)
            return None
        s.update(access=tok["access_token"], refresh=tok["refresh_token"],
                 expira=time.time() + int(tok.get("expires_in", 3600)) - 60)
    return s


PUBLIC_EXACT = {"/login", "/api/auth/status", "/api/auth/login", "/api/auth/setup", "/api/auth/logout", "/api/perguntas"}


def is_public(method, path):
    if path in PUBLIC_EXACT or path.startswith("/static/") or path.startswith("/r/"):
        return True
    if method == "POST" and path.startswith("/api/audio/"):
        return True
    # GET /api/links/<token> é a consulta do cliente; a lista (/api/links) é interna
    parts = path.strip("/").split("/")
    if method == "GET" and len(parts) == 3 and parts[:2] == ["api", "links"]:
        return True
    return False


def key_source():
    if load_config().get("openaiKey"):
        return "painel"
    if os.environ.get("OPENAI_API_KEY", "").strip() or os.environ.get("OPENAI_API_KEY_FILE", "").strip():
        return "ambiente"
    return None


def openai_key():
    key = (load_config().get("openaiKey") or "").strip()
    if key:
        return key
    key = os.environ.get("OPENAI_API_KEY", "").strip()
    if key:
        return key
    path = os.environ.get("OPENAI_API_KEY_FILE", "").strip()
    if path and os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            return f.read().strip()
    return ""


def _post_multipart(url, key, fields, file_field, file_name, file_bytes, file_type):
    boundary = "----zaple" + uuid.uuid4().hex
    parts = []
    for k, v in fields.items():
        parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode())
    parts.append(
        f'--{boundary}\r\nContent-Disposition: form-data; name="{file_field}"; filename="{file_name}"\r\n'
        f"Content-Type: {file_type}\r\n\r\n".encode() + file_bytes + b"\r\n"
    )
    parts.append(f"--{boundary}--\r\n".encode())
    req = urllib.request.Request(url, data=b"".join(parts), method="POST", headers={
        "Authorization": "Bearer " + key,
        "Content-Type": "multipart/form-data; boundary=" + boundary,
    })
    with urllib.request.urlopen(req, timeout=300) as r:
        return json.loads(r.read().decode("utf-8"))


def _post_json(url, key, payload):
    req = urllib.request.Request(url, data=json.dumps(payload).encode("utf-8"), method="POST", headers={
        "Authorization": "Bearer " + key,
        "Content-Type": "application/json",
    })
    with urllib.request.urlopen(req, timeout=180) as r:
        return json.loads(r.read().decode("utf-8"))


def split_answers(key, transcript):
    lista = "\n".join(f'- "{q["id"]}": {q["pergunta"]}' for q in QUESTIONS)
    prompt = (
        "Você recebe a transcrição de um áudio em que um cliente respondeu perguntas para configurar "
        "um agente de IA de atendimento. Separe a resposta de cada pergunta, usando só o que o cliente disse, "
        "sem inventar. Reescreva de forma clara, em português, mantendo os fatos. "
        "Se uma pergunta não foi respondida, use string vazia.\n\n"
        f"Perguntas (id: pergunta):\n{lista}\n\n"
        'Responda só com JSON no formato {"respostas": {"<id>": "<resposta>"}}.\n\n'
        f"Transcrição:\n{transcript}"
    )
    data = _post_json("https://api.openai.com/v1/chat/completions", key, {
        "model": SPLIT_MODEL,
        "response_format": {"type": "json_object"},
        "temperature": 0,
        "messages": [{"role": "user", "content": prompt}],
    })
    content = data["choices"][0]["message"]["content"]
    respostas = json.loads(content).get("respostas", {})
    return {q["id"]: (respostas.get(q["id"]) or "").strip() for q in QUESTIONS}


def process_job(job_id):
    job = load_job(job_id)
    if not job:
        return
    key = openai_key()
    if not key:
        job.update(status="aguardando_chave", erro=None, atualizadoEm=now())
        save_job(job)
        return
    job.update(status="processando", erro=None, atualizadoEm=now())
    save_job(job)
    try:
        audio_path = os.path.join(UPLOADS, job["audio"])
        with open(audio_path, "rb") as f:
            audio = f.read()
        t = _post_multipart("https://api.openai.com/v1/audio/transcriptions", key,
                            {"model": TRANSCRIBE_MODEL, "language": "pt", "response_format": "json"},
                            "file", job["audio"], audio, job.get("tipo") or "audio/webm")
        transcript = (t.get("text") or "").strip()
        job["transcricao"] = transcript
        job["respostas"] = split_answers(key, transcript) if transcript else {}
        job.update(status="concluido", atualizadoEm=now())
    except urllib.error.HTTPError as e:
        detail = e.read().decode("utf-8", "replace")[:400]
        job.update(status="erro", erro=f"OpenAI {e.code}: {detail}", atualizadoEm=now())
    except Exception as e:  # noqa: BLE001
        job.update(status="erro", erro=str(e)[:400], atualizadoEm=now())
    save_job(job)


def start_processing(job_id):
    threading.Thread(target=process_job, args=(job_id,), daemon=True).start()


# ---------------- HTTP ----------------
EXT = {"webm": ".webm", "ogg": ".ogg", "mp4": ".m4a", "m4a": ".m4a", "mpeg": ".mp3", "mp3": ".mp3", "wav": ".wav", "aac": ".aac", "opus": ".opus"}


class Handler(BaseHTTPRequestHandler):
    server_version = "FabricaZaple/1.0"

    def log_message(self, fmt, *args):
        print("%s %s" % (now(), fmt % args))

    # utilitários
    def _send(self, code, body, ctype, extra=None):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def _json(self, code, data):
        self._send(code, json.dumps(data, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")

    def _file(self, path):
        if not os.path.isfile(path):
            return self._json(404, {"error": "não encontrado"})
        ctype = mimetypes.guess_type(path)[0] or "application/octet-stream"
        if ctype.startswith("text/") or ctype in ("application/javascript",):
            ctype += "; charset=utf-8"
        with open(path, "rb") as f:
            self._send(200, f.read(), ctype)

    def _body_json(self):
        n = int(self.headers.get("Content-Length", 0) or 0)
        if n <= 0 or n > 100_000:
            return {}
        try:
            return json.loads(self.rfile.read(n).decode("utf-8"))
        except ValueError:
            return {}

    def _sid(self):
        for part in (self.headers.get("Cookie") or "").split(";"):
            k, _, v = part.strip().partition("=")
            if k == COOKIE:
                return v
        return None

    def _cookie(self, value, max_age):
        secure = "; Secure" if PUBLIC_URL.startswith("https://") else ""
        return f"{COOKIE}={value}; Path=/; HttpOnly; SameSite=Lax; Max-Age={max_age}{secure}"

    def _local_mode(self):
        """Sem Supabase, o painel abre sem login, mas só para quem está neste computador."""
        return (not supabase_cfg()[0]) and self.client_address[0] in ("127.0.0.1", "::1")

    def _guard(self, method, path):
        """Devolve True quando a requisição pode seguir; senão já respondeu."""
        if is_public(method, path):
            return True
        if self._local_mode():
            return True
        self.user = session_user(self._sid())
        if self.user:
            return True
        if path.startswith("/api/") or path.startswith("/uploads/"):
            self._json(401, {"error": "faça login"})
        else:
            self._send(302, b"", "text/plain", {"Location": "/login"})
        return False

    def _auth_routes(self, method, path):
        """Rotas de login. Devolve True quando tratou a requisição."""
        if method == "GET" and path == "/login":
            if session_user(self._sid()):
                self._send(302, b"", "text/plain", {"Location": "/admin"})
            else:
                self._file(os.path.join(STATIC, "login.html"))
            return True
        if method == "GET" and path == "/api/auth/status":
            url, _ = supabase_cfg()
            s = session_user(self._sid())
            local = self._local_mode()
            self._json(200, {"configurado": bool(url), "logado": bool(s), "local": local,
                             "email": s["email"] if s else ("modo local" if local else None)})
            return True
        if method == "POST" and path == "/api/auth/setup":
            if supabase_cfg()[0]:
                self._json(403, {"error": "O Supabase já está configurado."})
                return True
            body = self._body_json()
            url = (body.get("url") or "").strip().rstrip("/")
            key = (body.get("anonKey") or "").strip()
            if not url.startswith("https://") or not key:
                self._json(400, {"error": "Informe a URL (https://...supabase.co) e a chave anon/publishable."})
                return True
            try:
                code, settings = sb_request("GET", "/auth/v1/settings", url=url, key=key)
            except Exception:  # noqa: BLE001
                self._json(400, {"error": "Não encontrei esse projeto. Confira a URL (Project URL do Supabase) e a internet."})
                return True
            if code != 200:
                self._json(400, {"error": f"O Supabase recusou a chave ({code}). Confira a URL e a chave anon."})
                return True
            with lock:
                cfg = load_config()
                cfg.update(supabaseUrl=url, supabaseAnonKey=key)
                save_config(cfg)
            aviso = None
            if not settings.get("disable_signup"):
                aviso = ("O cadastro público está ligado no Supabase. Desligue em Authentication > Sign In / Providers "
                         "> 'Allow new users to sign up', senão qualquer pessoa cria conta e entra no painel.")
            self._json(200, {"ok": True, "aviso": aviso})
            return True
        if method == "POST" and path == "/api/auth/login":
            if not supabase_cfg()[0]:
                self._json(400, {"error": "Configure o Supabase primeiro."})
                return True
            body = self._body_json()
            email = (body.get("email") or "").strip().lower()
            senha = body.get("senha") or ""
            if not email or not senha:
                self._json(400, {"error": "Informe e-mail e senha."})
                return True
            try:
                code, tok = sb_request("POST", "/auth/v1/token?grant_type=password", {"email": email, "password": senha})
            except Exception as e:  # noqa: BLE001
                self._json(502, {"error": "Não consegui falar com o Supabase: " + str(e)[:150]})
                return True
            if code != 200 or "access_token" not in tok:
                msg = "E-mail ou senha incorretos." if code in (400, 401) else f"Erro do Supabase ({code})."
                if "not confirmed" in json.dumps(tok).lower():
                    msg = "Este e-mail ainda não foi confirmado no Supabase."
                self._json(401, {"error": msg})
                return True
            sid = new_session(tok)
            body = json.dumps({"ok": True, "email": SESSIONS[sid]["email"]}).encode("utf-8")
            self._send(200, body, "application/json; charset=utf-8", {"Set-Cookie": self._cookie(sid, SESSION_DAYS * 86400)})
            return True
        if method == "POST" and path == "/api/auth/logout":
            s = SESSIONS.pop(self._sid() or "", None)
            if s:
                try:
                    sb_request("POST", "/auth/v1/logout", {}, token=s["access"])
                except Exception:  # noqa: BLE001
                    pass
            self._send(200, b'{"ok":true}', "application/json", {"Set-Cookie": self._cookie("", 0)})
            return True
        return False

    def _link_url(self, token):
        base = PUBLIC_URL or f"http://{self.headers.get('Host', '127.0.0.1')}"
        return f"{base}/r/{token}"

    # rotas
    def do_GET(self):
        path = urlparse(self.path).path
        if self._auth_routes("GET", path) or not self._guard("GET", path):
            return
        if path in ("/", "/admin"):
            return self._file(os.path.join(STATIC, "admin.html"))
        if path.startswith("/r/"):
            return self._file(os.path.join(STATIC, "gravar.html"))
        if path.startswith("/static/"):
            return self._file(os.path.join(STATIC, os.path.basename(path)))
        if path.startswith("/uploads/"):
            return self._file(os.path.join(UPLOADS, os.path.basename(path)))
        if path == "/api/perguntas":
            return self._json(200, QUESTIONS)
        if path == "/api/links":
            jobs = all_jobs()
            links = load_links()
            for l in links:
                mine = [j for j in jobs if j.get("token") == l["token"]]
                l["url"] = self._link_url(l["token"])
                l["audios"] = len(mine)
                l["ultimoStatus"] = mine[0]["status"] if mine else None
            return self._json(200, links)
        if path.startswith("/api/links/"):
            token = os.path.basename(path)
            link = next((l for l in load_links() if l["token"] == token), None)
            if not link or not link.get("ativo", True):
                return self._json(404, {"error": "link inválido ou desativado"})
            return self._json(200, {"cliente": link["cliente"], "perguntas": QUESTIONS})
        if path == "/api/jobs":
            return self._json(200, {"jobs": all_jobs(), "temChave": bool(openai_key())})
        if path == "/api/config":
            key = openai_key()
            cfg = load_config()
            return self._json(200, {
                "temChave": bool(key),
                "final": key[-4:] if key else None,
                "origem": key_source(),
                "salvaEm": cfg.get("salvaEm"),
                "testadaEm": cfg.get("testadaEm"),
                "testeOk": cfg.get("testeOk"),
            })
        if path.startswith("/api/jobs/"):
            job = load_job(os.path.basename(path))
            return self._json(200, job) if job else self._json(404, {"error": "não encontrado"})
        return self._json(404, {"error": "rota não encontrada"})

    def do_POST(self):
        path = urlparse(self.path).path
        if self._auth_routes("POST", path) or not self._guard("POST", path):
            return

        if path == "/api/links":
            body = self._body_json()
            cliente = (body.get("cliente") or "").strip()[:120]
            if not cliente:
                return self._json(400, {"error": "informe o nome do cliente"})
            link = {
                "token": secrets.token_urlsafe(9),
                "cliente": cliente,
                "whatsapp": "".join(c for c in (body.get("whatsapp") or "") if c.isdigit())[:15],
                "criadoEm": now(),
                "ativo": True,
            }
            with lock:
                links = load_links()
                links.insert(0, link)
                save_links(links)
            link["url"] = self._link_url(link["token"])
            return self._json(201, link)

        if path.startswith("/api/links/") and path.endswith("/desativar"):
            token = path.split("/")[3]
            with lock:
                links = load_links()
                for l in links:
                    if l["token"] == token:
                        l["ativo"] = not l.get("ativo", True)
                save_links(links)
            return self._json(200, {"ok": True})

        if path.startswith("/api/audio/"):
            token = os.path.basename(path)
            link = next((l for l in load_links() if l["token"] == token), None)
            if not link or not link.get("ativo", True):
                return self._json(404, {"error": "link inválido ou desativado"})
            length = int(self.headers.get("Content-Length", 0) or 0)
            if length <= 0:
                return self._json(400, {"error": "áudio vazio"})
            if length > MAX_BYTES:
                return self._json(413, {"error": "áudio maior que 60 MB"})
            ctype = (self.headers.get("Content-Type") or "audio/webm").split(";")[0].strip()
            ext = next((v for k, v in EXT.items() if k in ctype), ".webm")
            job_id = uuid.uuid4().hex[:12]
            with open(os.path.join(UPLOADS, job_id + ext), "wb") as f:
                f.write(self.rfile.read(length))
            job = {
                "id": job_id, "token": token, "cliente": link["cliente"],
                "audio": job_id + ext, "tipo": ctype, "bytes": length,
                "origem": self.headers.get("X-Origem", "gravado"),
                "criadoEm": now(), "atualizadoEm": now(),
                "status": "recebido", "transcricao": "", "respostas": {}, "erro": None,
            }
            save_job(job)
            start_processing(job_id)
            return self._json(202, {"id": job_id, "status": "recebido"})

        if path == "/api/config":
            body = self._body_json()
            key = (body.get("openaiKey") or "").strip()
            if not key.startswith("sk-") or len(key) < 20 or any(c.isspace() for c in key):
                return self._json(400, {"error": "Chave inválida. Ela começa com sk- e não tem espaços."})
            with lock:
                cfg = load_config()
                cfg.update(openaiKey=key, salvaEm=now(), testadaEm=None, testeOk=None)
                save_config(cfg)
            return self._json(200, {"ok": True, "final": key[-4:]})

        if path == "/api/config/remover":
            with lock:
                cfg = load_config()
                for k in ("openaiKey", "salvaEm", "testadaEm", "testeOk"):
                    cfg.pop(k, None)
                save_config(cfg)
            return self._json(200, {"ok": True})

        if path == "/api/config/testar":
            key = openai_key()
            if not key:
                return self._json(400, {"error": "Nenhuma chave configurada."})
            ok, msg = True, "Chave aceita pela OpenAI."
            try:
                req = urllib.request.Request("https://api.openai.com/v1/models",
                                             headers={"Authorization": "Bearer " + key})
                with urllib.request.urlopen(req, timeout=20) as r:
                    r.read()
            except urllib.error.HTTPError as e:
                ok = False
                msg = {401: "A OpenAI recusou a chave (401). Confira se ela está certa e ativa.",
                       429: "A chave existe, mas a conta está sem crédito ou no limite (429). Adicione crédito na OpenAI."}.get(e.code, f"Erro da OpenAI ({e.code}).")
            except Exception as e:  # noqa: BLE001
                ok, msg = False, "Não foi possível falar com a OpenAI: " + str(e)[:200]
            with lock:
                cfg = load_config()
                cfg.update(testadaEm=now(), testeOk=ok)
                save_config(cfg)
            return self._json(200, {"ok": ok, "mensagem": msg})

        if path.startswith("/api/jobs/") and path.endswith("/reprocessar"):
            job_id = path.split("/")[3]
            if not load_job(job_id):
                return self._json(404, {"error": "não encontrado"})
            start_processing(job_id)
            return self._json(202, {"ok": True})

        return self._json(404, {"error": "rota não encontrada"})


if __name__ == "__main__":
    _ensure()
    host = os.environ.get("HOST", "127.0.0.1")
    port = int(os.environ.get("PORT", "8780"))
    print(f"Fábrica de Agentes Zaple: http://{host}:{port}/admin")
    ThreadingHTTPServer((host, port), Handler).serve_forever()
