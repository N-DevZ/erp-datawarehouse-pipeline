-- ================================================================================
-- SESSION 5 -> CRÉATION DU SCHÉMA META. 

-- Son contenu (table extaction_watermark) va permettre de récuperer les dernières
-- informations liées. L'heure du lancement du script python (chargement complet
-- ou incrémental).
-- ================================================================================


CREATE SCHEMA IF NOT EXISTS meta;

CREATE TABLE IF NOT EXISTS meta.extraction_watermark (
    table_name          TEXT PRIMARY KEY,
    last_updated_at     TIMESTAMPTZ,            -- NULL tant que la table source est vide
    last_run_at         TIMESTAMPTZ NOT NULL
);
