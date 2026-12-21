-- Exécuter uniquement sur ESI-TICKETS après validation du schéma utilisateur.
-- Ne crée aucun compte ni aucune carte Trello.
begin;
create table if not exists public.esi_pymo_client_requests (
    id uuid primary key,
    owner_id text not null,
    board_key text not null,
    payload jsonb not null,
    state text not null check (state in ('sending','refused','created','attachment_pending','synced')),
    card_id text,
    attachment jsonb,
    created_at timestamptz not null default now()
);
create index if not exists esi_pymo_client_requests_owner_idx
 on public.esi_pymo_client_requests(owner_id,board_key,created_at desc);
alter table public.esi_pymo_client_requests enable row level security;
revoke all on public.esi_pymo_client_requests from public, anon, authenticated;
grant select,insert,update on public.esi_pymo_client_requests to service_role;
-- Extension du contrôle de profil existant ; conserve exactement les anciens rôles.
do $$
declare c record; a smallint; sql_expr text; typ text;
begin
 select attnum, atttypid::regtype::text into a,typ from pg_attribute
 where attrelid='public.utilisateurs_esi'::regclass and attname='profil' and not attisdropped;
 if a is null or typ not in ('text','character varying') then
   raise exception 'Type profil non attendu : migration annulée';
 end if;
 if exists(select 1 from pg_constraint where conrelid='public.utilisateurs_esi'::regclass
    and contype='c' and a=any(conkey) and cardinality(conkey)<>1) then
   raise exception 'Contrainte profil composite : vérification manuelle nécessaire';
 end if;
 for c in select conname,pg_get_expr(conbin,conrelid) as expr from pg_constraint
   where conrelid='public.utilisateurs_esi'::regclass and contype='c' and conkey=array[a]::smallint[]
 loop
   if c.expr not like '%CLIENT_PYMO%' then
     if c.expr not like '%DEMANDEUR%' or c.expr not like '%AGENT_PYMO%' then
       raise exception 'Contrainte de profil non reconnue : migration annulée';
     end if;
     execute format('alter table public.utilisateurs_esi drop constraint %I',c.conname);
     execute format('alter table public.utilisateurs_esi add constraint %I check ((%s) or profil = %L)',c.conname,c.expr,'CLIENT_PYMO');
   end if;
 end loop;
end $$;
notify pgrst,'reload schema';
commit;
