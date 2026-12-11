-- Fábrica de Agentes Zaple: rode este arquivo inteiro uma vez no
-- Supabase > SQL Editor > New query > Run.
-- Só o servidor (chave service_role) acessa estas tabelas.

create table if not exists public.links (
  token      text primary key,
  cliente    text not null,
  whatsapp   text,
  ativo      boolean not null default true,
  criado_em  timestamptz not null default now()
);

create table if not exists public.jobs (
  id            text primary key,
  token         text not null references public.links(token) on delete cascade,
  cliente       text not null,
  audio_path    text not null,
  tipo          text,
  bytes         bigint,
  origem        text,
  status        text not null default 'aguardando_envio',
  transcricao   text,
  respostas     jsonb,
  erro          text,
  criado_em     timestamptz not null default now(),
  atualizado_em timestamptz not null default now()
);
create index if not exists jobs_token_idx on public.jobs(token);

create table if not exists public.settings (
  chave         text primary key,
  valor         text,
  atualizado_em timestamptz not null default now()
);

alter table public.links    enable row level security;
alter table public.jobs     enable row level security;
alter table public.settings enable row level security;

revoke all on public.links, public.jobs, public.settings from anon, authenticated;
grant all on public.links, public.jobs, public.settings to service_role;

-- Bucket privado para os áudios (limite de 25 MB por arquivo)
insert into storage.buckets (id, name, public, file_size_limit)
values ('audios', 'audios', false, 26214400)
on conflict (id) do nothing;
