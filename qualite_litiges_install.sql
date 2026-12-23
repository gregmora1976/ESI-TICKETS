-- ESI LITIGES, migration additive. Ne modifie aucune table existante.
begin;
create table if not exists public.qualite_litiges (
  id uuid primary key default gen_random_uuid(),
  numero bigint generated always as identity unique,
  titre text not null,
  dossier text not null default '',
  categorie text not null,
  statut text not null default 'Ouvert' check (statut in ('Ouvert','En cours','Clôturé')),
  cree_par text not null,
  created_at timestamptz not null default now()
);
create table if not exists public.qualite_mails (
  id_import text primary key check (id_import ~ '^[a-f0-9]{64}$'),
  objet text not null,
  objet_normalise text not null,
  date_reception text not null,
  declarant_nom text not null,
  declarant_adresse text not null,
  contenu_texte text not null,
  references_suggerees jsonb not null,
  categories_suggerees jsonb not null,
  pieces_jointes jsonb not null,
  litige_id uuid references public.qualite_litiges(id) on delete restrict,
  qualifie_par text,
  qualifie_at timestamptz,
  created_at timestamptz not null default now()
);
create index if not exists qualite_mails_created_idx on public.qualite_mails(created_at desc,id_import);
create index if not exists qualite_mails_case_idx on public.qualite_mails(litige_id);
alter table public.qualite_mails enable row level security;
alter table public.qualite_litiges enable row level security;
revoke all on public.qualite_mails, public.qualite_litiges from public, anon, authenticated;
grant select,insert,update on public.qualite_mails, public.qualite_litiges to service_role;
grant usage,select on sequence public.qualite_litiges_numero_seq to service_role;
create or replace function public.qualite_qualifier_mail(p_mail text,p_case uuid,p_titre text,p_dossier text,p_categorie text,p_user text)
returns uuid language plpgsql security invoker set search_path = '' as $$
declare linked uuid;
begin
  select litige_id into linked from public.qualite_mails where id_import=p_mail for update;
  if not found or linked is not null then raise exception 'Mail indisponible ou deja rattache'; end if;
  if p_case is null then
    insert into public.qualite_litiges(titre,dossier,categorie,cree_par)
    values(p_titre,p_dossier,p_categorie,p_user) returning id into linked;
  else
    select id into linked from public.qualite_litiges where id=p_case;
    if not found then raise exception 'Litige inconnu'; end if;
  end if;
  update public.qualite_mails set litige_id=linked, qualifie_par=p_user, qualifie_at=now() where id_import=p_mail;
  return linked;
end;
$$;
revoke all on function public.qualite_qualifier_mail(text,uuid,text,text,text,text) from public, anon, authenticated;
grant execute on function public.qualite_qualifier_mail(text,uuid,text,text,text,text) to service_role;
commit;
