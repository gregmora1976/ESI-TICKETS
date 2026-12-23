-- Service Qualité : classification nature + activité, migration unique.
-- À exécuter avant déploiement. Aucun effacement de litige ou mail.
begin;
alter table public.qualite_litiges
  add column if not exists categories text[],
  add column if not exists activites text[] not null default array[]::text[],
  add column if not exists categories_historiques text[],
  add column if not exists classification_confirmee boolean not null default false;

-- Compatible même si la migration multicatégorie intermédiaire a été appliquée.
drop trigger if exists qualite_sync_categories_trigger on public.qualite_litiges;
-- Le libellé original est conservé. Ne transformer que les correspondances explicites.
update public.qualite_litiges
set categories_historiques=case when cardinality(categories)>0 then categories else array[categorie] end
where categories_historiques is null and not classification_confirmee;

update public.qualite_litiges q set
 categories=array(select distinct mapped from
    (select case v when 'Dommage' then 'Dommage matériel' when 'Autre' then 'Autre' else null end mapped
     from unnest(q.categories_historiques) as t(v)) s where mapped is not null order by mapped),
 activites=array(select distinct mapped from
    (select case v when 'Transport' then 'Transport' when 'Manutention' then 'Manutention'
       when 'Caisserie' then 'Caisserie' when 'Stockage' then 'Stockage'
       when 'Emballage' then 'Emballage / déballage' else null end mapped
     from unnest(q.categories_historiques) as t(v)) s where mapped is not null order by mapped)
where not classification_confirmee and categories_historiques is not null;

update public.qualite_litiges set categories=array[]::text[] where categories is null;
alter table public.qualite_litiges alter column categories set default array[]::text[];
alter table public.qualite_litiges alter column categories set not null;

-- Le RPC conserve la qualification verrouillée, y compris les exclusions corbeille.
-- Les anciens appels pendant la transition restent possibles mais non confirmés.
create or replace function public.qualite_qualifier_mail_v2(
 p_mail text,p_case uuid,p_titre text,p_dossier text,p_categorie text,p_user text,p_details jsonb)
returns uuid language plpgsql security invoker set search_path='' as $$
declare
 linked uuid;
 nature text[];
 activity text[];
 confirmed boolean;
begin
 linked:=public.qualite_qualifier_mail(p_mail,p_case,p_titre,p_dossier,p_categorie,p_user);
 if p_case is null then
   confirmed:=coalesce(jsonb_typeof(p_details->'categories')='array' and jsonb_typeof(p_details->'activites')='array',false);
   if confirmed then
     nature:=array(select jsonb_array_elements_text(p_details->'categories'));
     activity:=array(select jsonb_array_elements_text(p_details->'activites'));
     if cardinality(nature)=0 or array_position(nature,null) is not null
       or array_position(activity,null) is not null
       or not (nature <@ array['Dommage matériel','Retard','Perte ou erreur d’identification','Non-conformité technique','Défaut de protection','Conditions de conservation','Comportement équipe','Gestion de projet','Sécurité','Autre']::text[])
       or not (activity <@ array['Transport','Manutention','Installation / accrochage','Démontage / décrochage','Caisserie','Emballage / déballage','Réception / expédition','Stockage','Gestion de projet']::text[]) then
         raise exception 'Classification invalide';
     end if;
   else
     nature:=case p_categorie when 'Dommage' then array['Dommage matériel'] when 'Autre' then array['Autre'] else array[]::text[] end;
     activity:=case p_categorie when 'Transport' then array['Transport'] when 'Manutention' then array['Manutention'] when 'Caisserie' then array['Caisserie'] when 'Stockage' then array['Stockage'] when 'Emballage' then array['Emballage / déballage'] else array[]::text[] end;
   end if;
   update public.qualite_litiges
   set client=coalesce(p_details->>'client',''),
       description=coalesce(p_details->>'description',''),
       etablissement=coalesce(p_details->>'etablissement',''),
       date_incident=nullif(p_details->>'date_incident','')::date,
       categories=nature, activites=activity,
       classification_confirmee=confirmed,
       categories_historiques=case when confirmed then null else array[p_categorie] end
   where id=linked;
 end if;
 return linked;
end;
$$;
revoke all on function public.qualite_qualifier_mail_v2(text,uuid,text,text,text,text,jsonb) from public, anon, authenticated;
grant execute on function public.qualite_qualifier_mail_v2(text,uuid,text,text,text,text,jsonb) to service_role;
commit;
