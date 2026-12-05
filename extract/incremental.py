"""Extraction incrémentale : erp_source -> dwh.landing, par watermark.

Usage : python extract/incremental.py

Pour chaque table : lire son watermark, extraire de la source les lignes dont
updated_at >= watermark, les fusionner dans landing par clé primaire (upsert),
puis avancer le watermark.

Le >= relit à chaque run les lignes posées exactement à l'instant du watermark.
C'est voulu : l'upsert ignore une ligne déjà à jour, la relecture ne coûte rien
et aucune ligne ne peut passer entre deux runs.

Mêmes garanties que le full load : la source est lue sur une image figée,
et côté dwh tout le run tient dans une seule transaction — données et
watermarks avancent ensemble, ou pas du tout.
"""

import io
import logging
import time
from datetime import datetime, timezone

from psycopg2 import sql

from config import TABLES, connexion_dwh, connexion_source
from full_load import SOURCE, colonnes  # Réutilise SOURCE, colonnes() et la config des logs

log = logging.getLogger("incremental")


# ===========================================================================
# 1. Lecture et vérification du watermark
# ===========================================================================

def lire_watermark(cur_dwh, table):
    """Lit le watermark de la table et vérifie la cohérence avec landing."""
    cur_dwh.execute(
        "SELECT last_updated_at FROM meta.extraction_watermark WHERE table_name = %s;",
        (table,),
    )
    ligne = cur_dwh.fetchone()
    if ligne is None:
        raise RuntimeError(
            f"{table} : aucun watermark. Lance d'abord python extract/full_load.py"
        )
    watermark = ligne[0]

    # Garde-fou : si un watermark existe mais que landing est vide, le full load initial manque
    cur_dwh.execute(
        sql.SQL("SELECT EXISTS (SELECT 1 FROM {});").format(sql.Identifier("landing", table))
    )
    if watermark is not None and not cur_dwh.fetchone()[0]:
        raise RuntimeError(
            f"{table} : landing est vide mais le watermark vaut {watermark}. "
            f"Lance un full load pour repartir sur une base saine."
        )
    return watermark


# ===========================================================================
# 2. Extraction et fusion du delta (source -> table temp -> landing)
# ===========================================================================

def charger_delta(cur_source, cur_dwh, table, extracted_at):
    """Lit le delta, le pose en table temporaire, l'upserte et avance le watermark."""
    debut = time.perf_counter()
    watermark = lire_watermark(cur_dwh, table)
    cols = colonnes(cur_source, table)
    toutes = cols + ["_extracted_at", "_source"]
    cible = sql.Identifier("landing", table)
    delta = sql.Identifier(f"delta_{table}")

    # 1. Lire côté source uniquement les lignes modifiées depuis le watermark
    #    (COALESCE gère le cas où la table source était vide lors du full load)
    lecture = sql.SQL(
        """COPY (SELECT {cols}, {extracted_at}, {source} FROM {table}
                 WHERE updated_at >= COALESCE({watermark}::timestamptz, '-infinity'))
           TO STDOUT"""
    ).format(
        cols=sql.SQL(", ").join(map(sql.Identifier, cols)),
        extracted_at=sql.Literal(extracted_at),
        source=sql.Literal(SOURCE),
        table=sql.Identifier(table),
        watermark=sql.Literal(watermark),
    )
    tampon = io.StringIO()
    cur_source.copy_expert(lecture, tampon)
    tampon.seek(0)

    # 2. Charger le delta dans une table temporaire (détruite automatiquement au commit)
    cur_dwh.execute(
        sql.SQL("CREATE TEMP TABLE {delta} (LIKE {cible}) ON COMMIT DROP;").format(
            delta=delta, cible=cible
        )
    )
    cur_dwh.copy_expert(
        sql.SQL("COPY {delta} ({cols}) FROM STDIN").format(
            delta=delta, cols=sql.SQL(", ").join(map(sql.Identifier, toutes))
        ),
        tampon,
    )
    cur_dwh.execute(sql.SQL("SELECT count(*) FROM {};").format(delta))
    lues = cur_dwh.fetchone()[0]

    # 3. Fusionner dans landing (insertions + mises à jour si updated_at a réellement changé)
    upsert = sql.SQL(
        """INSERT INTO {cible} AS l ({cols})
           SELECT {cols} FROM {delta}
           ON CONFLICT (id) DO UPDATE SET {maj}
           WHERE l.updated_at IS DISTINCT FROM EXCLUDED.updated_at;"""
    ).format(
        cible=cible,
        delta=delta,
        cols=sql.SQL(", ").join(map(sql.Identifier, toutes)),
        maj=sql.SQL(", ").join(
            sql.SQL("{c} = EXCLUDED.{c}").format(c=sql.Identifier(c))
            for c in toutes
            if c != "id"
        ),
    )
    cur_dwh.execute(upsert)
    ecrites = cur_dwh.rowcount

    # 4. Avancer le watermark (GREATEST ignore NULL si le delta est vide et ne recule jamais)
    cur_dwh.execute(
        sql.SQL(
            """UPDATE meta.extraction_watermark
               SET last_updated_at = GREATEST(last_updated_at,
                                              (SELECT max(updated_at) FROM {delta})),
                   last_run_at     = %s
               WHERE table_name = %s;"""
        ).format(delta=delta),
        (extracted_at, table),
    )

    log.info("%-16s lues %7d  écrites %7d  %6.2f s",
             table, lues, ecrites, time.perf_counter() - debut)
    return lues, ecrites


# ===========================================================================
# 3. Point d'entrée (transaction atomique sur les 5 tables)
# ===========================================================================

def main():
    extracted_at = datetime.now(timezone.utc)  # Horodatage unique (UTC) commun à toutes les tables du run
    log.info("Extraction incrémentale — run du %s", extracted_at.isoformat(timespec="seconds"))
    debut = time.perf_counter()
    total_lues = total_ecrites = 0

    source = connexion_source()
    dwh = connexion_dwh()
    try:
        with source.cursor() as cur_source, dwh.cursor() as cur_dwh:
            for table in TABLES:
                lues, ecrites = charger_delta(cur_source, cur_dwh, table, extracted_at)
                total_lues += lues
                total_ecrites += ecrites
        dwh.commit()  # Valide les données, met à jour les watermarks et supprime les tables temp
    except Exception as erreur:
        dwh.rollback()  # Annule tout le run en cas d'erreur sur l'une des tables
        log.error("Échec, landing et watermarks restent dans leur état précédent : %s",
                  str(erreur).strip())
        raise
    finally:
        source.close()
        dwh.close()

    log.info("Terminé : %d lignes lues, %d écrites, en %.2f s",
             total_lues, total_ecrites, time.perf_counter() - debut)


if __name__ == "__main__":
    main()
