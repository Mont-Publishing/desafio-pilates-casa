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


-- ===== Track do Mont Info (cópia de mont-info/supabase/ofertas/track_comum.sql e track_kit.sql) =====

-- Track do Mont Info: parte comum. Rodar no Supabase DE CADA OFERTA (não no do Mont Info), antes do arquivo
-- do formato (track_kit.sql para as ofertas do kit, track_edna.sql para o Retrato do Amor). Pode rodar de novo.
--
-- O Track não lê os eventos brutos: lê track_hora, o funil já somado por hora. Ler os eventos a cada consulta
-- estoura o tempo limite do Supabase com alto volume; o resumo tem poucas linhas por hora em qualquer volume.
--
-- Coorte: cada pessoa (visitante no kit, sessão no Retrato) entra na hora em que chegou, com a campanha, o
-- conjunto, o anúncio, a origem e o dispositivo dessa chegada. Cada etapa conta a pessoa uma vez, mesmo que
-- ela passe por ali horas ou dias depois; por isso a soma das horas é exata. As compras do app (upsell, loja),
-- compra = 'app', entram pela hora do pedido, com as UTMs do pedido. E toda venda paga entra de novo com
-- compra = 'dia', pela hora do pagamento (site e app): é o número que bate com a Woovi e a UTMify.

create extension if not exists pg_cron;

create or replace function public.track_chave(v text)
returns text
language sql
immutable
as $$
  select case
    when nullif(btrim(v), '') is null then null
    when btrim(v) ~ '\|\d{6,}$' then substring(btrim(v) from '\|(\d{6,})$')   -- "nome|id do Meta" (UTMify)
    else btrim(v)
  end
$$;

create table if not exists public.track_hora (
  oferta         text not null,
  hora           timestamptz not null,   -- início da hora; as horas de Brasília (UTC-3) batem com as de UTC
  campanha       text,                   -- chave (id do Meta quando a UTM vem como "nome|id")
  campanha_texto text,
  conjunto       text,
  conjunto_texto text,
  anuncio        text,
  anuncio_texto  text,
  origem         text,                   -- utm_source
  dispositivo    text,                   -- mobile | desktop
  ordem          int  not null,
  etapa          text not null,
  rotulo         text,
  compra         text,                   -- checkout | app (pix_gerado e pago) | dia (pago, pela hora do pagamento); null nas outras
  pessoas        int  not null,
  valor_centavos bigint not null default 0,
  sem_campanha   int  not null default 0,
  sem_visitante  int  not null default 0
);
create index if not exists track_hora_oferta_hora on public.track_hora (oferta, hora);
alter table public.track_hora enable row level security;   -- sem políticas: só o servidor lê

create table if not exists public.track_estado (
  chave text primary key,
  valor text,
  atualizado_em timestamptz not null default now()
);
alter table public.track_estado enable row level security;

-- O que o Mont Info chama. Mesmo formato de linha em todas as ofertas.
-- p_quebra: campanha | conjunto | anuncio | origem | dispositivo | dia | hora (null = só o total).
-- p_filtros: {"campanha": "...", "conjunto": "...", "anuncio": "...", "origem": "...", "dispositivo": "..."};
--   "__sem__" = sem valor.
create or replace function public.track_ler(
  p_oferta  text,
  p_desde   timestamptz,
  p_ate     timestamptz,
  p_quebra  text default null,
  p_filtros jsonb default '{}'::jsonb
)
returns table (
  por_grupo      boolean,
  grupo          text,
  grupo_texto    text,
  ordem          int,
  etapa          text,
  rotulo         text,
  compra         text,
  pessoas        bigint,
  eventos        bigint,
  valor_centavos bigint,
  sem_visitante  bigint,
  sem_campanha   bigint
)
language plpgsql
stable
security invoker
set search_path = public
set plan_cache_mode = force_custom_plan
as $function$
declare
  f_campanha text := p_filtros->>'campanha';
  f_conjunto text := p_filtros->>'conjunto';
  f_anuncio  text := p_filtros->>'anuncio';
  f_origem   text := p_filtros->>'origem';
  f_disp     text := p_filtros->>'dispositivo';
begin
  return query
  with r as materialized (
    select
      t.*,
      case p_quebra
        when 'campanha'    then t.campanha
        when 'conjunto'    then t.conjunto
        when 'anuncio'     then t.anuncio
        when 'origem'      then t.origem
        when 'dispositivo' then t.dispositivo
        when 'dia'         then to_char(t.hora at time zone 'America/Sao_Paulo', 'YYYY-MM-DD')
        when 'hora'        then to_char(t.hora at time zone 'America/Sao_Paulo', 'HH24')
      end as g,
      case p_quebra
        when 'campanha'    then t.campanha_texto
        when 'conjunto'    then t.conjunto_texto
        when 'anuncio'     then t.anuncio_texto
        when 'origem'      then t.origem
        when 'dispositivo' then t.dispositivo
        when 'dia'         then to_char(t.hora at time zone 'America/Sao_Paulo', 'YYYY-MM-DD')
        when 'hora'        then to_char(t.hora at time zone 'America/Sao_Paulo', 'HH24')
      end as gt
    from track_hora t
    where t.oferta = p_oferta
      and t.hora >= date_trunc('hour', p_desde) and t.hora < p_ate
      and (f_campanha is null or (f_campanha = '__sem__' and t.campanha    is null) or t.campanha    = f_campanha)
      and (f_conjunto is null or (f_conjunto = '__sem__' and t.conjunto    is null) or t.conjunto    = f_conjunto)
      and (f_anuncio  is null or (f_anuncio  = '__sem__' and t.anuncio     is null) or t.anuncio     = f_anuncio)
      and (f_origem   is null or (f_origem   = '__sem__' and t.origem      is null) or t.origem      = f_origem)
      and (f_disp     is null or (f_disp     = '__sem__' and t.dispositivo is null) or t.dispositivo = f_disp)
  )
  select
    grouping(r.g) = 0,
    r.g,
    max(r.gt),
    r.ordem,
    r.etapa,
    max(r.rotulo),
    r.compra,
    sum(r.pessoas)::bigint,
    sum(r.pessoas)::bigint,
    sum(r.valor_centavos)::bigint,
    sum(r.sem_visitante)::bigint,
    sum(r.sem_campanha)::bigint
  from r
  group by grouping sets ((r.ordem, r.etapa, r.compra), (r.g, r.ordem, r.etapa, r.compra))
  having p_quebra is not null or grouping(r.g) = 1;
end
$function$;

-- Onde o resumo começa e quando foi atualizado pela última vez.
create or replace function public.track_status(p_oferta text)
returns jsonb
language sql
stable
security invoker
set search_path = public
as $$
  select jsonb_build_object(
    'inicio', (select min(hora) from track_hora where oferta = p_oferta and compra is distinct from 'dia'),
    'atualizado_em', (select max(atualizado_em) from track_estado where chave like 'atualizado:%'),
    'historico_completo', coalesce((select valor = 'sim' from track_estado where chave = 'historico_completo'), false)
  )
$$;

revoke all on function public.track_ler(text, timestamptz, timestamptz, text, jsonb) from public, anon, authenticated;
grant execute on function public.track_ler(text, timestamptz, timestamptz, text, jsonb) to service_role;
revoke all on function public.track_status(text) from public, anon, authenticated;
grant execute on function public.track_status(text) to service_role;

-- Track do Mont Info para as ofertas do kit. Rodar no Supabase DA OFERTA, depois de track_comum.sql.
-- Pode rodar de novo sem risco. Depende de kit_eventos (kit_schema.sql). Não muda kit_eventos nem o site.
--
-- A cada minuto (pg_cron), kit_track_processar lê só os eventos novos (pelo id, até 50 mil por vez):
--   1. junta cada visitante numa linha de kit_track_pessoas: hora de chegada, UTMs e dispositivo da chegada,
--      etapas por onde passou e quanto pagou no checkout;
--   2. refaz em track_hora só as horas de chegada dessas pessoas (e as horas das compras do app).
-- Na primeira vez ele processa o histórico inteiro, de 50 mil em 50 mil eventos por minuto.
-- Pessoa = visitante; sem visitante (evento só do servidor), o pedido.

drop function if exists public.kit_track(text, timestamptz, timestamptz, text, jsonb);
drop function if exists public.kit_track_chave(text);
drop function if exists public.kit_funil(text, timestamptz, timestamptz, text);

create table if not exists public.kit_track_pessoas (
  oferta         text not null,
  pessoa         text not null,
  primeira       timestamptz not null,
  campanha       text,
  campanha_texto text,
  conjunto       text,
  conjunto_texto text,
  anuncio        text,
  anuncio_texto  text,
  origem         text,
  dispositivo    text,
  sem_visitante  boolean not null default false,
  etapas         text[] not null default '{}',
  pago_centavos  bigint not null default 0,
  primary key (oferta, pessoa)
);
create index if not exists kit_track_pessoas_primeira on public.kit_track_pessoas (oferta, primeira);
alter table public.kit_track_pessoas enable row level security;

create table if not exists public.kit_track_etapas (
  oferta text not null,
  etapa  text not null,
  ordem  int,
  rotulo text,
  primary key (oferta, etapa)
);
alter table public.kit_track_etapas enable row level security;

-- Refaz as horas pedidas de uma oferta (apaga e grava na mesma transação: quem lê nunca vê a hora vazia).
create or replace function public.kit_track_recalcular(p_oferta text, p_horas timestamptz[])
returns int
language plpgsql
security invoker
set search_path = public
as $function$
declare
  n int;
  m int;
  h0 timestamptz;
  h1 timestamptz;
begin
  select min(h), max(h) + interval '1 hour' into h0, h1 from unnest(p_horas) h;
  if h0 is null then return 0; end if;

  delete from track_hora t where t.oferta = p_oferta and t.hora = any(p_horas);

  insert into track_hora (oferta, hora, campanha, campanha_texto, conjunto, conjunto_texto, anuncio, anuncio_texto,
                          origem, dispositivo, ordem, etapa, rotulo, compra, pessoas, valor_centavos, sem_campanha, sem_visitante)
  select p_oferta, date_trunc('hour', p.primeira), p.campanha, max(p.campanha_texto), p.conjunto, max(p.conjunto_texto),
         p.anuncio, max(p.anuncio_texto), p.origem, p.dispositivo,
         coalesce(max(c.ordem), 50), x.etapa, max(c.rotulo),
         case when x.etapa in ('pix_gerado', 'pago') then 'checkout' end,
         count(*),
         coalesce(sum(p.pago_centavos) filter (where x.etapa = 'pago'), 0),
         count(*) filter (where p.campanha is null),
         count(*) filter (where p.sem_visitante)
  from kit_track_pessoas p
  cross join lateral unnest(p.etapas) as x(etapa)
  left join kit_track_etapas c on c.oferta = p.oferta and c.etapa = x.etapa
  where p.oferta = p_oferta
    and p.primeira >= h0 and p.primeira < h1
    and date_trunc('hour', p.primeira) = any(p_horas)
  group by date_trunc('hour', p.primeira), p.campanha, p.conjunto, p.anuncio, p.origem, p.dispositivo, x.etapa;
  get diagnostics n = row_count;

  -- Compras do app (upsell, loja): pela hora do pedido, com as UTMs do evento.
  insert into track_hora (oferta, hora, campanha, campanha_texto, conjunto, conjunto_texto, anuncio, anuncio_texto,
                          origem, dispositivo, ordem, etapa, rotulo, compra, pessoas, valor_centavos, sem_campanha, sem_visitante)
  select p_oferta, a.h, a.kc, max(a.tc), a.kj, max(a.tj), a.ka, max(a.ta), a.ko, a.kd,
         coalesce(max(a.ordem), case when a.etapa = 'pago' then 100 else 90 end), a.etapa, max(a.rotulo), 'app',
         count(distinct a.pessoa),
         coalesce(sum(a.valor_centavos) filter (where a.etapa = 'pago'), 0),
         count(distinct a.pessoa) filter (where a.kc is null),
         count(distinct a.pessoa) filter (where a.sem_vis)
  from (
    select date_trunc('hour', e.criado_em) as h, e.etapa, e.ordem, e.rotulo, e.valor_centavos,
           coalesce(e.visitante, e.pedido_id::text, 'ev:' || e.id) as pessoa, e.visitante is null as sem_vis,
           track_chave(e.utm_campaign) as kc, nullif(btrim(e.utm_campaign), '') as tc,
           track_chave(e.utm_medium)   as kj, nullif(btrim(e.utm_medium), '')   as tj,
           track_chave(e.utm_content)  as ka, nullif(btrim(e.utm_content), '')  as ta,
           nullif(btrim(e.utm_source), '') as ko, nullif(btrim(e.dispositivo), '') as kd
    from kit_eventos e
    where e.oferta = p_oferta
      and e.criado_em >= h0 and e.criado_em < h1
      and e.etapa in ('pix_gerado', 'pago')
      and coalesce(e.dados->>'origem', 'checkout') = 'app'
      and date_trunc('hour', e.criado_em) = any(p_horas)
  ) a
  group by a.h, a.kc, a.kj, a.ka, a.ko, a.kd, a.etapa;
  get diagnostics m = row_count;
  n := n + m;

  -- Vendas pela hora do pagamento (compra = 'dia'), de kit_pedidos (o que a Woovi confirmou, inclusive antes do
  -- rastreio), com a campanha da primeira visita da pessoa ou, sem ela, as UTMs do pedido.
  insert into track_hora (oferta, hora, campanha, campanha_texto, conjunto, conjunto_texto, anuncio, anuncio_texto,
                          origem, dispositivo, ordem, etapa, rotulo, compra, pessoas, valor_centavos, sem_campanha, sem_visitante)
  select p_oferta, v.h, v.kc, max(v.tc), v.kj, max(v.tj), v.ka, max(v.ta), v.ko, v.kd,
         100, 'pago', 'Pagou', 'dia', count(*), coalesce(sum(v.valor), 0),
         count(*) filter (where v.kc is null), count(*) filter (where v.sem_vis)
  from (
    select date_trunc('hour', k.pago_em) as h, k.valor_centavos as valor, s.pessoa is null as sem_vis,
           coalesce(s.campanha, track_chave(k.utm->>'utm_campaign')) as kc,
           coalesce(s.campanha_texto, nullif(btrim(k.utm->>'utm_campaign'), '')) as tc,
           coalesce(s.conjunto, track_chave(k.utm->>'utm_medium')) as kj,
           coalesce(s.conjunto_texto, nullif(btrim(k.utm->>'utm_medium'), '')) as tj,
           coalesce(s.anuncio, track_chave(k.utm->>'utm_content')) as ka,
           coalesce(s.anuncio_texto, nullif(btrim(k.utm->>'utm_content'), '')) as ta,
           coalesce(s.origem, nullif(btrim(k.utm->>'utm_source'), '')) as ko,
           s.dispositivo as kd
    from kit_pedidos k
    left join kit_track_pessoas s on s.oferta = k.oferta and s.pessoa = coalesce(k.rastreio->>'v', k.id::text)
    where k.oferta = p_oferta and k.status = 'pago'
      and k.pago_em >= h0 and k.pago_em < h1
      and date_trunc('hour', k.pago_em) = any(p_horas)
  ) v
  group by v.h, v.kc, v.kj, v.ka, v.ko, v.kd;
  get diagnostics m = row_count;

  return n + m;
end
$function$;

create or replace function public.kit_track_processar(p_lote int default 50000)
returns text
language plpgsql
security invoker
set search_path = public
as $function$
declare
  ultimo bigint;
  novo_ultimo bigint;
  lidos int;
  linhas int := 0;
  r record;
begin
  -- um por vez (o cron é de minuto em minuto; um lote grande pode passar disso)
  if not pg_try_advisory_xact_lock(hashtext('kit_track_processar')) then return 'ocupado'; end if;

  select coalesce(valor::bigint, 0) into ultimo from track_estado where chave = 'kit_ultimo_id';
  ultimo := coalesce(ultimo, 0);

  -- 20 s de folga: um evento gravado agora pode ter id menor que outro já gravado e ainda não confirmado.
  create temp table if not exists kit_track_novos on commit drop as
    select e.id, e.oferta, e.etapa, e.ordem, e.rotulo, e.criado_em, e.valor_centavos,
           coalesce(e.visitante, e.pedido_id::text, 'ev:' || e.id) as pessoa,
           e.visitante is null as sem_vis,
           (e.etapa in ('pix_gerado', 'pago') and coalesce(e.dados->>'origem', 'checkout') = 'app') as do_app,
           nullif(btrim(e.utm_campaign), '') as tc, nullif(btrim(e.utm_medium), '') as tj,
           nullif(btrim(e.utm_content), '')  as ta, nullif(btrim(e.utm_source), '') as ko,
           nullif(btrim(e.dispositivo), '')  as kd
    from kit_eventos e
    where e.id > ultimo and e.criado_em < now() - interval '20 seconds'
    order by e.id
    limit p_lote;

  select count(*), max(id) into lidos, novo_ultimo from kit_track_novos;

  if lidos > 0 then
    insert into kit_track_etapas as c (oferta, etapa, ordem, rotulo)
    select oferta, etapa, max(ordem), max(rotulo) from kit_track_novos where not do_app group by oferta, etapa
    on conflict (oferta, etapa) do update set
      ordem  = coalesce(excluded.ordem, c.ordem),
      rotulo = coalesce(excluded.rotulo, c.rotulo);

    insert into kit_track_pessoas as s (oferta, pessoa, primeira, campanha, campanha_texto, conjunto, conjunto_texto,
                                        anuncio, anuncio_texto, origem, dispositivo, sem_visitante, etapas, pago_centavos)
    select n.oferta, n.pessoa, min(n.criado_em),
           track_chave((array_agg(n.tc order by n.criado_em) filter (where n.tc is not null))[1]),
           (array_agg(n.tc order by n.criado_em) filter (where n.tc is not null))[1],
           track_chave((array_agg(n.tj order by n.criado_em) filter (where n.tj is not null))[1]),
           (array_agg(n.tj order by n.criado_em) filter (where n.tj is not null))[1],
           track_chave((array_agg(n.ta order by n.criado_em) filter (where n.ta is not null))[1]),
           (array_agg(n.ta order by n.criado_em) filter (where n.ta is not null))[1],
           (array_agg(n.ko order by n.criado_em) filter (where n.ko is not null))[1],
           (array_agg(n.kd order by n.criado_em) filter (where n.kd is not null))[1],
           bool_and(n.sem_vis),
           array_agg(distinct n.etapa),
           coalesce(sum(n.valor_centavos) filter (where n.etapa = 'pago'), 0)
    from kit_track_novos n
    where not n.do_app
    group by n.oferta, n.pessoa
    on conflict (oferta, pessoa) do update set
      primeira       = least(s.primeira, excluded.primeira),
      campanha       = case when excluded.primeira < s.primeira then coalesce(excluded.campanha, s.campanha) else coalesce(s.campanha, excluded.campanha) end,
      campanha_texto = case when excluded.primeira < s.primeira then coalesce(excluded.campanha_texto, s.campanha_texto) else coalesce(s.campanha_texto, excluded.campanha_texto) end,
      conjunto       = case when excluded.primeira < s.primeira then coalesce(excluded.conjunto, s.conjunto) else coalesce(s.conjunto, excluded.conjunto) end,
      conjunto_texto = case when excluded.primeira < s.primeira then coalesce(excluded.conjunto_texto, s.conjunto_texto) else coalesce(s.conjunto_texto, excluded.conjunto_texto) end,
      anuncio        = case when excluded.primeira < s.primeira then coalesce(excluded.anuncio, s.anuncio) else coalesce(s.anuncio, excluded.anuncio) end,
      anuncio_texto  = case when excluded.primeira < s.primeira then coalesce(excluded.anuncio_texto, s.anuncio_texto) else coalesce(s.anuncio_texto, excluded.anuncio_texto) end,
      origem         = case when excluded.primeira < s.primeira then coalesce(excluded.origem, s.origem) else coalesce(s.origem, excluded.origem) end,
      dispositivo    = case when excluded.primeira < s.primeira then coalesce(excluded.dispositivo, s.dispositivo) else coalesce(s.dispositivo, excluded.dispositivo) end,
      sem_visitante  = s.sem_visitante and excluded.sem_visitante,
      etapas         = array(select distinct x from unnest(s.etapas || excluded.etapas) x),
      pago_centavos  = s.pago_centavos + excluded.pago_centavos;

    insert into track_estado (chave, valor, atualizado_em) values ('kit_ultimo_id', novo_ultimo::text, now())
    on conflict (chave) do update set valor = excluded.valor, atualizado_em = now();
  end if;

  -- horas a refazer: a da chegada de quem teve evento novo, a das compras do app e a dos pagamentos recentes
  -- (a venda pela hora do pagamento vem de kit_pedidos, mesmo que o evento "pago" não chegue)
  for r in
    select h.oferta, array_agg(distinct h.hora) as horas
    from (
      select p.oferta, date_trunc('hour', p.primeira) as hora
      from kit_track_pessoas p
      join (select distinct oferta, pessoa from kit_track_novos where not do_app) n
        on n.oferta = p.oferta and n.pessoa = p.pessoa
      union
      select oferta, date_trunc('hour', criado_em) from kit_track_novos where do_app
      union
      select oferta, date_trunc('hour', pago_em) from kit_pedidos
      where status = 'pago' and pago_em >= now() - interval '3 minutes'
    ) h
    group by h.oferta
  loop
    linhas := linhas + kit_track_recalcular(r.oferta, r.horas);
  end loop;

  insert into track_estado (chave, valor, atualizado_em) values ('atualizado:kit', lidos::text, now())
  on conflict (chave) do update set valor = excluded.valor, atualizado_em = now();
  if lidos < p_lote then
    insert into track_estado (chave, valor, atualizado_em) values ('historico_completo', 'sim', now())
    on conflict (chave) do update set valor = 'sim', atualizado_em = now();
  end if;

  drop table if exists kit_track_novos;
  return lidos || ' eventos, ' || linhas || ' linhas';
end
$function$;

revoke all on function public.kit_track_recalcular(text, timestamptz[]) from public, anon, authenticated;
revoke all on function public.kit_track_processar(int) from public, anon, authenticated;

-- cron.schedule com o mesmo nome substitui o job anterior.
select cron.schedule('kit-track', '* * * * *', 'select public.kit_track_processar()');

-- Primeira carga agora (o histórico que sobrar entra nos próximos minutos).
select public.kit_track_processar();

-- Vendas pela hora do pagamento de todo o histórico de kit_pedidos (uma vez; depois o job cuida).
select public.kit_track_recalcular(k.oferta, array_agg(distinct date_trunc('hour', k.pago_em)))
from public.kit_pedidos k
where k.status = 'pago' and k.pago_em is not null
group by k.oferta;
