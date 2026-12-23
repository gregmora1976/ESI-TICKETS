-- ESI TICKETS uniquement. Sauvegarder la base puis exécuter AVANT le déploiement.
BEGIN;
ALTER TABLE public.esi_constats
    ADD COLUMN IF NOT EXISTS deleted_at timestamptz,
    ADD COLUMN IF NOT EXISTS deleted_by text,
    ADD COLUMN IF NOT EXISTS historical_sha256 text,
    ADD COLUMN IF NOT EXISTS historical_manifest jsonb,
    ADD COLUMN IF NOT EXISTS historical_pending boolean NOT NULL DEFAULT false,
    ADD COLUMN IF NOT EXISTS historical_imported_at timestamptz;

CREATE UNIQUE INDEX IF NOT EXISTS esi_constats_historical_sha256_unique
    ON public.esi_constats (historical_sha256) WHERE historical_sha256 IS NOT NULL;
CREATE INDEX IF NOT EXISTS esi_constats_trash_idx
    ON public.esi_constats (deleted_at DESC) WHERE deleted_at IS NOT NULL;
CREATE INDEX IF NOT EXISTS esi_constats_visible_idx
    ON public.esi_constats (created_at DESC, id) WHERE deleted_at IS NULL AND NOT historical_pending;

-- The existing PYMO reception unique index must ignore the trash. Restoration
-- will fail safely with a unique violation if an active replacement exists.
ALTER TABLE public.esi_constats
    ADD COLUMN IF NOT EXISTS reception_ticket_id text,
    ADD COLUMN IF NOT EXISTS reception_ref text;
DROP INDEX IF EXISTS public.esi_constats_reception_target_unique;
CREATE UNIQUE INDEX esi_constats_reception_target_unique
    ON public.esi_constats (reception_ticket_id, reception_ref, target_esi)
    WHERE reception_ticket_id IS NOT NULL AND reception_ref IS NOT NULL
      AND target_esi IS NOT NULL AND deleted_at IS NULL AND NOT historical_pending;
COMMIT;
NOTIFY pgrst, 'reload schema';
