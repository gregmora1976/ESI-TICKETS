-- Service qualité : préremplissage, migration additive, à exécuter avant déploiement.
begin;
alter table public.qualite_litiges
  add column if not exists client text not null default '',
  add column if not exists description text not null default '',
  add column if not exists contact_nom text not null default '',
  add column if not exists contact_email text not null default '',
  add column if not exists contact_telephone text not null default '',
  add column if not exists contact_organisation text not null default '',
  add column if not exists contact_adresse text not null default '',
  add column if not exists etablissement text not null default '',
  add column if not exists date_incident date;
create or replace function public.qualite_clients_dossier(p_dossier text)
returns table(client text)
language sql stable security invoker set search_path = '' as $$
  select distinct btrim(a.client::text) as client
  from public.articles a
  where a.dossier = p_dossier
    and nullif(btrim(a.client::text),'') is not null
    and btrim(a.client::text) <> '-'
  order by 1
  limit 51;
$$;
revoke all on function public.qualite_clients_dossier(text) from public, anon, authenticated;
grant execute on function public.qualite_clients_dossier(text) to service_role;
create or replace function public.qualite_qualifier_mail_v2(
  p_mail text,p_case uuid,p_titre text,p_dossier text,p_categorie text,p_user text,p_details jsonb)
returns uuid language plpgsql security invoker set search_path = '' as $$
declare linked uuid;
begin
  linked := public.qualite_qualifier_mail(p_mail,p_case,p_titre,p_dossier,p_categorie,p_user);
  if p_case is null then
    update public.qualite_litiges
    set client=coalesce(p_details->>'client',''),
        description=coalesce(p_details->>'description',''),
        contact_nom=coalesce(p_details->>'contact_nom',''),
        contact_email=coalesce(p_details->>'contact_email',''),
        contact_telephone=coalesce(p_details->>'contact_telephone',''),
        contact_organisation=coalesce(p_details->>'contact_organisation',''),
        contact_adresse=coalesce(p_details->>'contact_adresse',''),
        etablissement=coalesce(p_details->>'etablissement',''),
        date_incident=nullif(p_details->>'date_incident','')::date
    where id=linked;
  end if;
  return linked;
end;
$$;
revoke all on function public.qualite_qualifier_mail_v2(text,uuid,text,text,text,text,jsonb) from public, anon, authenticated;
grant execute on function public.qualite_qualifier_mail_v2(text,uuid,text,text,text,text,jsonb) to service_role;
commit;
