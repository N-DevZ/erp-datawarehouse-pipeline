-- Zone d'atterrissage (landing) : copie brut des tables de erp_source.
-- Même colonnes, mêmes types, plus deux colonnes techniques en fin de table.
--
-- Ni clé étrangère, ni NOT NULL métier : la landing accepte tout ce que la 
-- source contient, y compris le pire. Le tri se fera plus tard. seule la clé
-- primaire reste. id est un BIGINT simple, un pas BIGSERIAL : la valeur vient
-- de la source. Rejouable : les tables sont recréées à chaque passage.

CREATE SCHEMA IF NOT EXISTS landing;

DROP TABLE IF EXISTS landing.factures;
DROP TABLE IF EXISTS landing.lignes_commande;
DROP TABLE IF EXISTS landing.commandes;
DROP TABLE IF EXISTS landing.articles;
DROP TABLE IF EXISTS landing.clients;

CREATE TABLE landing.clients (
    id                  BIGINT PRIMARY KEY,
    code_client         TEXT,
    raison_sociale      TEXT,
    email               TEXT,
    telephone           TEXT,
    adresse             TEXT,
    code_postal         TEXT,
    ville               TEXT,
    pays                TEXT,
    segment             TEXT,
    date_creation       DATE,
    created_at          TIMESTAMPTZ,
    updated_at          TIMESTAMPTZ,
    _extracted_at       TIMESTAMPTZ NOT NULL,
    _source             TEXT NOT NULL
);

CREATE TABLE landing.articles (
    id                  BIGINT PRIMARY KEY,
    reference           TEXT,
    libelle             TEXT,
    famille             TEXT,
    prix_unitaire_ht    NUMERIC(10,2),
    unite               TEXT,
    actif               BOOLEAN,
    created_at          TIMESTAMPTZ,
    updated_at          TIMESTAMPTZ,
    _extracted_at       TIMESTAMPTZ NOT NULL,
    _source             TEXT NOT NULL
);

CREATE TABLE landing.commandes (
    id                  BIGINT PRIMARY KEY,
    numero_commande     TEXT,
    client_id           BIGINT,
    date_commande       DATE,
    statut              TEXT,
    canal               TEXT,
    created_at          TIMESTAMPTZ,
    updated_at          TIMESTAMPTZ,
    _extracted_at       TIMESTAMPTZ NOT NULL,
    _source             TEXT NOT NULL
);

CREATE TABLE landing.lignes_commande (
    id                  BIGINT PRIMARY KEY,
    commande_id         BIGINT,
    article_id          BIGINT,
    numero_ligne        INTEGER,
    quantite            INTEGER,
    prix_unitaire_ht    NUMERIC(10,2),
    remise_pct          NUMERIC(5,2),
    created_at          TIMESTAMPTZ,
    updated_at          TIMESTAMPTZ,
    _extracted_at       TIMESTAMPTZ NOT NULL,
    _source             TEXT NOT NULL
);

CREATE TABLE landing.factures (
    id                  BIGINT PRIMARY KEY,
    numero_facture      TEXT,
    commande_id         BIGINT,
    date_facture        DATE,
    montant_ht          NUMERIC(12,2),
    statut_paiement     TEXT,
    created_at          TIMESTAMPTZ,
    updated_at          TIMESTAMPTZ,
    _extracted_at       TIMESTAMPTZ NOT NULL,
    _source             TEXT NOT NULL
);
