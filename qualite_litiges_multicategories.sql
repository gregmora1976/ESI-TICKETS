-- Service qualité : une liste de catégories par litige.
-- Migration additive à exécuter avant déploiement.
begin;

alter table public.qualite_litiges add column if not exists categories text[];
update public.qualite_litiges set categories=array[categorie]
where categories is null or cardinality(categories)=0;

-- Compatibilité de l'ancien champ categorie : les anciens appels d'écriture
-- restent fonctionnels, et la première catégorie reflète la liste.
create or replace function public.qualite_sync_categories()
returns trigger language plpgsql security invoker set search_path='' as $$
begin
    if TG_OP='UPDATE' then
        if new.categories is not distinct from old.categories
           and new.categorie is distinct from old.categorie then
            new.categories:=array[new.categorie];
        end if;
    end if;
    if new.categories is null or cardinality(new.categories)=0 then
        new.categories:=array[new.categorie];
    end if;
    new.categorie:=new.categories[1];
    return new;
end;
$$;
revoke all on function public.qualite_sync_categories() from public, anon, authenticated;
grant execute on function public.qualite_sync_categories() to service_role;
drop trigger if exists qualite_sync_categories_trigger on public.qualite_litiges;
create trigger qualite_sync_categories_trigger
before insert or update of categorie,categories on public.qualite_litiges
for each row execute function public.qualite_sync_categories();
alter table public.qualite_litiges alter column categories set not null;

-- Le RPC existant continue d'utiliser la qualification verrouillée, qui exclut
-- les enregistrements à la corbeille. Les appels antérieurs restent compatibles.
create or replace function public.qualite_qualifier_mail_v2(
  p_mail text,p_case uuid,p_titre text,p_dossier text,p_categorie text,p_user text,p_details jsonb)
returns uuid language plpgsql security invoker set search_path='' as $$
declare linked uuid;
selected_categories text[];
begin
  linked:=public.qualite_qualifier_mail(p_mail,p_case,p_titre,p_dossier,p_categorie,p_user);
  if p_case is null then
    if jsonb_typeof(p_details->'categories')='array' then
        selected_categories:=array(select jsonb_array_elements_text(p_details->'categories'));
    else
        selected_categories:=array[p_categorie];
    end if;
    if cardinality(selected_categories)=0 or array_position(selected_categories,null) is not null
       or not (selected_categories <@ array['Dommage','Emballage','Caisserie','Transport','Manutention','Stockage','Administratif','Autre']::text[]) then
        raise exception 'Categories invalides';
    end if;
    update public.qualite_litiges
    set client=coalesce(p_details->>'client',''),
        description=coalesce(p_details->>'description',''),
        etablissement=coalesce(p_details->>'etablissement',''),
        date_incident=nullif(p_details->>'date_incident','')::date,
        categories=selected_categories
    where id=linked;
  end if;
  return linked;
end;
$$;
revoke all on function public.qualite_qualifier_mail_v2(text,uuid,text,text,text,text,jsonb) from public, anon, authenticated;
grant execute on function public.qualite_qualifier_mail_v2(text,uuid,text,text,text,text,jsonb) to service_role;
commit;
