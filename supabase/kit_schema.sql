-- Rode no SQL Editor do Supabase (uma vez por projeto; rodar de novo é seguro e atualiza a tabela).
-- A mesma tabela serve todas as ofertas do kit: cada pedido guarda o slug da oferta na coluna "oferta".
create table if not exists public.kit_pedidos (
  id               uuid primary key default gen_random_uuid(),
  oferta           text not null,
  token            text unique,
  status           text not null default 'aguardando_pagamento',  -- lead | aguardando_pagamento | pago
  nome             text not null,
  email            text,
  whatsapp         text,
  cpf              text,
  itens            jsonb not null default '[]',   -- ids dos itens da cobrança atual
  valor_centavos   integer not null default 0,
  correlation_id   text,
  cobrancas        jsonb not null default '{}',   -- correlationID -> {itens, valor}
  br_code          text,
  qr_code_image    text,
  pix_criado_em    timestamptz,
  pix_expira_em    timestamptz,
  utm              jsonb,
  rastreio         jsonb,                         -- fbp, fbc, user agent e página (API de Conversões da Meta)
  ip               text,
  email_enviado    boolean not null default false,
  parceiro_pix     boolean not null default false,
  utmify_pago      boolean not null default false,
  meta_enviado     boolean not null default false,
  parceiro_pago    boolean not null default false,
  criado_em        timestamptz not null default now(),
  pago_em          timestamptz
);

-- Atualiza tabelas criadas por versões anteriores do kit.
alter table public.kit_pedidos alter column email drop not null;
alter table public.kit_pedidos add column if not exists pix_criado_em    timestamptz;
alter table public.kit_pedidos add column if not exists rastreio         jsonb;
alter table public.kit_pedidos add column if not exists parceiro_pix     boolean not null default false;
alter table public.kit_pedidos add column if not exists meta_enviado     boolean not null default false;
alter table public.kit_pedidos add column if not exists parceiro_pago    boolean not null default false;
alter table public.kit_pedidos add column if not exists origem           text not null default 'checkout';  -- checkout | app
alter table public.kit_pedidos add column if not exists cliente_id       uuid;
alter table public.kit_pedidos add column if not exists dados            jsonb;  -- escolhas do funil e o que a extensão da oferta guarda
alter table public.kit_pedidos add column if not exists numero           bigint generated always as identity;

create index if not exists kit_pedidos_oferta_idx on public.kit_pedidos (oferta, status);
create index if not exists kit_pedidos_pix_idx on public.kit_pedidos (oferta, status, pix_expira_em);

-- App de membros (oferta.json > app). Cliente = quem comprou; ref = o link pessoal que abre o app.
create table if not exists public.kit_clientes (
  id               uuid primary key default gen_random_uuid(),
  oferta           text not null,
  contato          text not null,                 -- e-mail ou WhatsApp (55DDDNÚMERO), conforme canalAcesso
  ref              text not null unique,
  nome             text not null default '',
  email            text,
  whatsapp         text,
  link_enviado_em  timestamptz,
  criado_em        timestamptz not null default now(),
  unique (oferta, contato)
);

create table if not exists public.kit_compras (
  id               uuid primary key default gen_random_uuid(),
  oferta           text not null,
  cliente_id       uuid not null references public.kit_clientes (id) on delete cascade,
  produto          text not null,
  pedido_id        uuid,
  valor_centavos   integer,
  pago_em          timestamptz not null default now(),
  criado_em        timestamptz not null default now(),
  unique (cliente_id, produto)
);
create index if not exists kit_compras_cliente_idx on public.kit_compras (oferta, cliente_id);

-- Registro de acessos ao conteúdo (prova de entrega e uso numa MED do Pix; o Mont Info lê esta tabela).
-- tipo: app (abriu a área de membros) | midia (abriu/baixou arquivo) | pagina_acesso | item (página de acesso sem app)
create table if not exists public.kit_acessos (
  id               bigint generated always as identity primary key,
  oferta           text not null,
  tipo             text not null,
  detalhe          text,
  pedido_id        uuid,
  cliente_id       uuid,
  ip               text,
  user_agent       text,
  criado_em        timestamptz not null default now()
);
create index if not exists kit_acessos_cliente_idx on public.kit_acessos (oferta, cliente_id, criado_em);
create index if not exists kit_acessos_pedido_idx on public.kit_acessos (oferta, pedido_id, criado_em);

-- Rastreamento do funil: uma linha por etapa (o Mont Info lê esta tabela para o painel de cada oferta).
-- etapa/ordem seguem o padrão do kit (oferta_kit/track.py): visita 10, etapas da oferta 20+, lead 80,
-- checkout 85, pix_gerado 90, pix_copiado 92, pago 100, app 110. Funil = visitantes distintos por etapa.
create table if not exists public.kit_eventos (
  id               bigint generated always as identity primary key,
  oferta           text not null,
  etapa            text not null,
  rotulo           text,
  ordem            int,
  origem           text not null default 'navegador',   -- navegador | servidor
  visitante        text,
  sessao           text,
  pedido_id        uuid,
  valor_centavos   int,
  pagina           text,
  utm_source       text,
  utm_medium       text,
  utm_campaign     text,
  utm_content      text,
  utm_term         text,
  dispositivo      text,                                -- mobile | desktop
  pais             text,
  dados            jsonb not null default '{}'::jsonb,
  criado_em        timestamptz not null default now()
);
create index if not exists kit_eventos_etapa_idx on public.kit_eventos (oferta, criado_em, etapa);
create index if not exists kit_eventos_visitante_idx on public.kit_eventos (oferta, visitante, criado_em);
create index if not exists kit_eventos_campanha_idx on public.kit_eventos (oferta, utm_campaign, criado_em);

-- Bucket privado para mídias grandes do app (áudio, vídeo, PDF > 4 MB). O app entrega por link temporário.
insert into storage.buckets (id, name, public) values ('kit-midia', 'kit-midia', false) on conflict (id) do nothing;

-- Sem políticas: só o servidor (service_role / secret key) lê e escreve.
alter table public.kit_pedidos  enable row level security;
alter table public.kit_clientes enable row level security;
alter table public.kit_compras  enable row level security;
alter table public.kit_acessos  enable row level security;
alter table public.kit_eventos  enable row level security;
