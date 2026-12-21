-- A appliquer uniquement sur la base de production ESI TICKETS vérifiée.
-- Migration additive limitée aux demandes PYMO. Aucune carte Trello modifiée.
begin;
alter table public.esi_pymo_trello_demands
  add column if not exists trello_column_key text,
  add column if not exists trello_activity_at timestamptz,
  add column if not exists trello_position double precision;
-- NULL signale une carte ancienne, pas encore rapprochée du tableau.
-- La clé de colonne vient du serveur, et non d'une requête du navigateur.
create or replace function public.esi_pymo_trello_reconcile(p_cards jsonb)
returns integer language plpgsql security invoker set search_path = '' as $$
declare n integer;
begin
  if jsonb_typeof(p_cards) <> 'array' or jsonb_array_length(p_cards) > 100 then
    raise exception 'Lot Trello invalide';
  end if;
  insert into public.esi_pymo_trello_demands as d
    (card_id,board_id,board_key,title,description,kind,source_list,source_list_id,
     observed_list_id,synced_list_id,card_url,references_detected,labels,priority,
     due_at,attachment_count,status,trello_column_key,trello_activity_at,trello_position,sync_state)
  select x.card_id,x.board_id,x.board_key,x.title,x.description,x.kind,x.source_list,x.source_list_id,
    x.observed_list_id,x.observed_list_id,x.card_url,x.references_detected,x.labels,x.priority,
    x.due_at,x.attachment_count,x.status,x.trello_column_key,x.trello_activity_at,x.trello_position,'synced'
  from jsonb_to_recordset(p_cards) as x(
    card_id text, board_id text, board_key text,title text,description text,kind text,
    source_list text,source_list_id text,observed_list_id text,card_url text,
    references_detected jsonb,labels jsonb,priority integer,due_at timestamptz,attachment_count integer,
    status text,trello_column_key text,trello_activity_at timestamptz,trello_position double precision)
  where x.trello_activity_at is not null
    and x.trello_column_key in ('a_faire','en_cours','termine','etiquettes','depart','arrivee')
    and x.status = case when x.trello_column_key in ('en_cours','termine') then x.trello_column_key else 'a_faire' end
  on conflict(card_id) do update set
    title=excluded.title,description=excluded.description,labels=excluded.labels,
    card_url=excluded.card_url,references_detected=excluded.references_detected,
    priority=excluded.priority,due_at=excluded.due_at,attachment_count=excluded.attachment_count,
    observed_list_id=excluded.observed_list_id,trello_activity_at=excluded.trello_activity_at,
    trello_position=excluded.trello_position,last_seen_at=now(),
    -- Ne jamais écraser une action ESI non confirmée.
    status=case when d.sync_state in ('pending','error','sending') then d.status else excluded.status end,
    trello_column_key=case when d.sync_state in ('pending','error','sending') then d.trello_column_key else excluded.trello_column_key end,
    synced_list_id=case when d.sync_state in ('pending','error','sending') then d.synced_list_id else excluded.synced_list_id end,
    sync_state=case when d.sync_state in ('pending','error','sending') then d.sync_state else 'synced' end,
    sync_error=case when d.sync_state in ('pending','error','sending') then d.sync_error else '' end,
    revision=case when d.sync_state not in ('pending','error','sending') and
       (d.status is distinct from excluded.status or d.trello_column_key is distinct from excluded.trello_column_key)
       then d.revision+1 else d.revision end,
    agent_name=case when d.sync_state not in ('pending','error','sending') and d.status is distinct from excluded.status
       then 'Trello' else d.agent_name end,
    updated_at=case when d.sync_state not in ('pending','error','sending') and
       (d.status is distinct from excluded.status or d.trello_column_key is distinct from excluded.trello_column_key)
       then now() else d.updated_at end
  where d.board_id=excluded.board_id and d.board_key=excluded.board_key
    and d.sync_state <> 'sending'
    and (d.trello_activity_at is null or excluded.trello_activity_at >= d.trello_activity_at);
  get diagnostics n = row_count;
  return n;
end $$;
revoke all on function public.esi_pymo_trello_reconcile(jsonb) from public, anon, authenticated;
grant execute on function public.esi_pymo_trello_reconcile(jsonb) to service_role;
create or replace function public.esi_pymo_trello_counts(p_board_key text)
returns jsonb language sql stable security invoker set search_path = '' as $$
  select coalesce(jsonb_object_agg(c,n),'{}'::jsonb) from (
    select coalesce(trello_column_key,status) as c,count(*) as n
    from public.esi_pymo_trello_demands where board_key=p_board_key group by 1
  ) grouped
$$;
revoke all on function public.esi_pymo_trello_counts(text) from public, anon, authenticated;
grant execute on function public.esi_pymo_trello_counts(text) to service_role;
notify pgrst, 'reload schema';
commit;
