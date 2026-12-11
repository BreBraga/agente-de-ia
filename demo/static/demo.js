/* Fábrica de Agentes · modo demonstração.
   Simula a API no próprio navegador (localStorage). Não envia nada a servidor nenhum.
   Os dados e a transcrição são de exemplo. */
(function () {
  const KEY = 'fabrica-demo-v1';
  const QUESTIONS = [
    { id: 'empresa', pergunta: 'Qual o nome da empresa e o que vocês vendem?' },
    { id: 'publico', pergunta: 'Quem é o seu cliente?' },
    { id: 'produtos', pergunta: 'Quais os principais produtos ou serviços? O agente pode falar preço?' },
    { id: 'horario', pergunta: 'Qual o horário de atendimento e o endereço?' },
    { id: 'tom', pergunta: 'Como o agente deve falar: formal, descontraído, com emojis?' },
    { id: 'faq', pergunta: 'Quais as perguntas que os clientes mais fazem, e as respostas?' },
    { id: 'proibido', pergunta: 'O que o agente NÃO pode fazer ou falar?' },
    { id: 'humano', pergunta: 'Quando ele deve passar para um humano, e para qual equipe?' },
    { id: 'objetivo', pergunta: 'Qual o objetivo principal: vender, agendar, tirar dúvidas, qualificar?' },
    { id: 'nome', pergunta: 'Que nome o agente vai ter?' },
  ];
  const EX_RESP = {
    empresa: 'Ótica Visão Clara. Vende óculos de grau, óculos de sol e lentes de contato.',
    publico: 'Principalmente adultos de 30 a 60 anos, muitos usando óculos de grau pela primeira vez.',
    produtos: 'Armações, lentes multifocais e exame de vista. Pode falar o preço das armações (a partir de R$ 199); lentes só com orçamento.',
    horario: 'Segunda a sexta, das 9h às 18h, e sábado, das 9h às 13h. Rua das Flores, 120, Centro.',
    tom: 'Descontraído e simpático. Pode usar emojis, sem exagero.',
    faq: 'Aceita cartão? Sim. Parcela? Em até 10 vezes. Quanto tempo para ficar pronto? De 5 a 7 dias úteis.',
    proibido: 'Não pode prometer prazo menor que 5 dias nem dar diagnóstico sobre a visão de ninguém.',
    humano: 'Quando o cliente pedir para falar com uma pessoa ou tiver reclamação: passar para a equipe de vendas.',
    objetivo: 'Agendar exame de vista e vender óculos.',
    nome: '',
  };
  const EX_TX = 'Oi! A nossa empresa se chama Ótica Visão Clara, a gente vende óculos de grau, óculos de sol e lentes de contato. ' +
    'Nosso cliente é principalmente adulto de 30 a 60 anos, muita gente que vai usar óculos de grau pela primeira vez. ' +
    'Os produtos principais são armações, lentes multifocais e exame de vista. O agente pode falar o preço das armações a partir de 199 reais, mas lente só com orçamento. ' +
    'A gente abre de segunda a sexta das 9 às 18 e sábado das 9 às 13. O endereço é Rua das Flores, 120, no Centro. ' +
    'Eu quero que ele fale de um jeito descontraído e simpático, pode usar emoji mas sem exagero. ' +
    'O que mais perguntam é se aceita cartão e se parcela. A gente parcela em até 10 vezes. Também perguntam quanto tempo demora para ficar pronto, que é de 5 a 7 dias úteis. ' +
    'Ele não pode prometer prazo menor que 5 dias e nunca pode dar diagnóstico sobre a visão de ninguém. ' +
    'Quando o cliente pedir para falar com uma pessoa ou tiver reclamação, tem que passar para a equipe de vendas. ' +
    'O objetivo principal é agendar exame de vista e vender óculos.';

  const iso = (minAgo) => {
    const d = new Date(Date.now() - minAgo * 60000);
    const z = (n) => String(n).padStart(2, '0');
    return `${d.getFullYear()}-${z(d.getMonth() + 1)}-${z(d.getDate())}T${z(d.getHours())}:${z(d.getMinutes())}:${z(d.getSeconds())}`;
  };
  function seed() {
    return {
      links: [
        { token: 'demo-otica', cliente: 'Ótica Visão Clara', whatsapp: '', criadoEm: iso(60 * 26), ativo: true },
        { token: 'demo-pet', cliente: 'Pet Sublime', whatsapp: '', criadoEm: iso(60 * 3), ativo: true },
      ],
      jobs: [
        { id: 'job-otica', token: 'demo-otica', cliente: 'Ótica Visão Clara', audio: '', bytes: 3400000, origem: 'arquivo',
          criadoEm: iso(60 * 25), atualizadoEm: iso(60 * 25), status: 'concluido', transcricao: EX_TX, respostas: EX_RESP, erro: null },
      ],
    };
  }
  const load = () => {
    let db;
    try { db = JSON.parse(localStorage.getItem(KEY)) || seed(); } catch (_) { db = seed(); }
    // "transcrição" simulada: termina alguns segundos depois do envio, mesmo trocando de página
    db.jobs.forEach((j) => {
      if (j.status === 'processando' && j.prontoEm && Date.now() >= j.prontoEm) {
        j.status = 'concluido'; j.transcricao = EX_TX; j.respostas = EX_RESP; j.atualizadoEm = iso(0);
      }
    });
    return db;
  };
  const save = (db) => { try { localStorage.setItem(KEY, JSON.stringify(db)); } catch (_) { /* áudio grande demais: segue sem salvar o áudio */ } };
  const tok = () => Math.random().toString(36).slice(2, 12);
  const linkUrl = (t) => location.origin + '/gravar.html?t=' + t;
  const json = (code, data) => new Response(JSON.stringify(data), { status: code, headers: { 'Content-Type': 'application/json' } });

  function finishLater(db, j) { j.prontoEm = Date.now() + 5000; save(db); }

  async function api(method, path, body) {
    const db = load();
    const p = path.split('?')[0];
    if (p === '/api/auth/status') return json(200, { configurado: true, logado: true, local: false, email: 'Demonstração' });
    if (p === '/api/auth/logout') { localStorage.removeItem(KEY); return json(200, { ok: true }); }
    if (p === '/api/perguntas') return json(200, QUESTIONS);
    if (p === '/api/links' && method === 'GET') {
      return json(200, db.links.map((l) => {
        const mine = db.jobs.filter((j) => j.token === l.token);
        return { ...l, url: linkUrl(l.token), audios: mine.length, ultimoStatus: mine[0] ? mine[0].status : null };
      }));
    }
    if (p === '/api/links' && method === 'POST') {
      const b = JSON.parse(body || '{}'); const cliente = (b.cliente || '').trim();
      if (!cliente) return json(400, { error: 'informe o nome do cliente' });
      const l = { token: tok(), cliente, whatsapp: (b.whatsapp || '').replace(/\D/g, ''), criadoEm: iso(0), ativo: true };
      db.links.unshift(l); save(db); return json(201, { ...l, url: linkUrl(l.token) });
    }
    let m;
    if ((m = p.match(/^\/api\/links\/([^/]+)\/desativar$/))) {
      db.links.forEach((l) => { if (l.token === m[1]) l.ativo = l.ativo === false; }); save(db); return json(200, { ok: true });
    }
    if ((m = p.match(/^\/api\/links\/([^/]+)$/))) {
      const l = db.links.find((x) => x.token === m[1]);
      return l && l.ativo !== false ? json(200, { cliente: l.cliente, perguntas: QUESTIONS }) : json(404, { error: 'link inválido' });
    }
    if ((m = p.match(/^\/api\/audio\/([^/]+)$/))) {
      const l = db.links.find((x) => x.token === m[1]); if (!l) return json(404, { error: 'link inválido' });
      let audio = '';
      if (body instanceof Blob && body.size < 2.5 * 1024 * 1024) {
        audio = await new Promise((res) => { const r = new FileReader(); r.onload = () => res(r.result); r.readAsDataURL(body); });
      }
      const j = { id: 'job-' + tok(), token: l.token, cliente: l.cliente, audio, bytes: body && body.size || 0, origem: 'gravado',
        criadoEm: iso(0), atualizadoEm: iso(0), status: 'processando', transcricao: '', respostas: {}, erro: null };
      db.jobs.unshift(j); finishLater(db, j); return json(202, { id: j.id, status: j.status });
    }
    if (p === '/api/jobs') return json(200, { jobs: db.jobs, temChave: true });
    if ((m = p.match(/^\/api\/jobs\/([^/]+)\/reprocessar$/))) {
      const j = db.jobs.find((x) => x.id === m[1]); if (j) { j.status = 'processando'; finishLater(db, j); }
      return json(202, { ok: true });
    }
    if (p === '/api/config' && method === 'GET') return json(200, { temChave: true, final: 'DEMO', origem: 'painel', salvaEm: iso(60 * 30), testadaEm: iso(60 * 30), testeOk: true });
    if (p === '/api/config/testar') return json(200, { ok: true, mensagem: 'Demonstração: na versão real, aqui a chave é testada na OpenAI.' });
    if (p.startsWith('/api/config')) return json(400, { error: 'Na demonstração a chave não pode ser alterada.' });
    return json(404, { error: 'rota não encontrada' });
  }

  const realFetch = window.fetch.bind(window);
  window.fetch = (input, init = {}) => {
    const url = typeof input === 'string' ? input : input.url;
    const u = new URL(url, location.href);
    if (u.origin === location.origin && u.pathname.startsWith('/api/')) {
      return api((init.method || 'GET').toUpperCase(), u.pathname + u.search, init.body);
    }
    return realFetch(input, init);
  };
  window.__demoApi = api;
})();
