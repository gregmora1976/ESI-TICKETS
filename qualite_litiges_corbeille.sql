-- Service Qualité : corbeille réversible. Exécuter avant le déploiement.
begin;

alter table public.qualite_mails
    add column if not exists supprime_at timestamptz,
    add column if not exists supprime_par text;
alter table public.qualite_litiges
    add column if not exists supprime_at timestamptz,
    add column if not exists supprime_par text;

create index if not exists qualite_mails_attente_idx
    on public.qualite_mails(created_at desc, id_import)
    where litige_id is null and supprime_at is null;
create index if not exists qualite_litiges_actifs_idx
    on public.qualite_litiges(created_at desc)
    where supprime_at is null;

-- Verrouiller le mail et le litige cible pour empêcher un rattachement
-- concurrent à une suppression. Le RPC v2 existant continue à l'appeler.
create or replace function public.qualite_qualifier_mail(
    p_mail text, p_case uuid, p_titre text, p_dossier text,
    p_categorie text, p_user text
) returns uuid language plpgsql security invoker set search_path = '' as $$
declare linked uuid;
begin
    select litige_id into linked from public.qualite_mails
      where id_import=p_mail and supprime_at is null for update;
    if not found or linked is not null then
        raise exception 'Mail indisponible ou deja rattache';
    end if;
    if p_case is null then
        insert into public.qualite_litiges(titre,dossier,categorie,cree_par)
          values(p_titre,p_dossier,p_categorie,p_user) returning id into linked;
    else
        select id into linked from public.qualite_litiges
          where id=p_case and supprime_at is null for update;
        if not found then raise exception 'Litige indisponible'; end if;
    end if;
    update public.qualite_mails
      set litige_id=linked, qualifie_par=p_user, qualifie_at=now()
      where id_import=p_mail;
    return linked;
end;
$$;
revoke all on function public.qualite_qualifier_mail(text,uuid,text,text,text,text) from public, anon, authenticated;
grant execute on function public.qualite_qualifier_mail(text,uuid,text,text,text,text) to service_role;
commit;
