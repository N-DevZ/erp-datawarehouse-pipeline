"""Extraction complète (full load) : erp_source -> dwh.landing.

Usage : python extract/full_load.py

Chaque table source est recopiée en entier dans landing.<table>, avec deux
colonnes techniques : _extracted_at (l'instant du run) et _source.

Deux garanties :
- côté source, une seule transaction REPEATABLE READ : les cinq tables sont lues
  sur la même image de la base, même si l'activité continue pendant le run ;
- côté dwh, une seule transaction : soit les cinq tables sont remplacées,
  soit aucune ne l'est.
"""

# ===========================================================================
# 1. IMPORTATIONS DES MODULES
# ===========================================================================
import io
import logging
import time
from datetime import datetime, timezone

from psycopg2 import sql

from config import TABLES, connexion_dwh, connexion_source

# ===========================================================================
# 2. INITIALISATION ET CONFIGURATION DES LOGS
# ===========================================================================

# Nom de la base source injecté dans la colonne technique _source
SOURCE = "erp_source"

# Configure l'affichage du journal : Heure | Niveau (aligné sur 7 caractères) | Message
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)-7s %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger("full_load")

# ===========================================================================
# 3. FONCTIONS UTILITAIRES ET D'EXTRACTION
# ===========================================================================

def colonnes(cur_source, table):
    """Les colonnes de la table source, dans leur ordre de création."""

    # Interroge le catalogue système PostgreSQL pour récupérer dynamiquement le schéma de la table
    cur_source.execute(
        """SELECT column_name
           FROM information_schema.columns
           WHERE table_schema = 'public' AND table_name = %s
           ORDER BY ordinal_position;""",
        (table,),
    )
    # Transforme la liste de tuples [('id',), ('nom',)] en une simple liste de chaînes ['id', 'nom']
    return [ligne[0] for ligne in cur_source.fetchall()]


def copier_table(cur_source, cur_dwh, table, extracted_at):
    """Lit la table source, la réécrit dans landing, vérifie les comptages."""
    debut = time.perf_counter()
    cols = colonnes(cur_source, table)

    # 1. Lire : COPY ... TO STDOUT déverse la table dans un tampon en mémoire,
    #    avec les deux colonnes techniques ajoutées en constantes.
    lecture = sql.SQL(
        "COPY (SELECT {cols}, {extracted_at}, {source} FROM {table}) TO STDOUT"
    ).format(
        cols=sql.SQL(", ").join(map(sql.Identifier, cols)), # Échappe les noms de colonnes (guillemets doubles)
        extracted_at=sql.Literal(extracted_at),             # Échappe la valeur temporelle (guillemets simples)
        source=sql.Literal(SOURCE),                         # Échappe la chaîne du nom de la source
        table=sql.Identifier(table),                        # Échappe le nom de la table source
    )

    # Création d'un fichier virtuel en mémoire vive (RAM) pour capter le flux sans écrire sur le disque
    tampon = io.StringIO()
    cur_source.copy_expert(lecture, tampon)
    tampon.seek(0)                                  # on rembobine avant de relire

    # 2. Écrire : vider la cible, puis COPY ... FROM STDIN relit le tampon.
    cible = sql.Identifier("landing", table)
    cur_dwh.execute(sql.SQL("TRUNCATE {};").format(cible)) # Purge la table landing avant rechargement
    ecriture = sql.SQL("COPY {cible} ({cols}) FROM STDIN").format(
        cible=cible,
        cols=sql.SQL(", ").join(
            map(sql.Identifier, cols + ["_extracted_at", "_source"])
        ),
    )
    cur_dwh.copy_expert(ecriture, tampon) # Charge l'intégralité du tampon en une seule opération

    # 3. Contrôler : autant de lignes à l'arrivée qu'au départ.
    cur_source.execute(sql.SQL("SELECT count(*) FROM {};").format(sql.Identifier(table)))
    attendu = cur_source.fetchone()[0]
    cur_dwh.execute(sql.SQL("SELECT count(*) FROM {};").format(cible))
    obtenu = cur_dwh.fetchone()[0]

    # Déclenche une erreur volontaire si les volumes divergent afin de provoquer un rollback global
    if obtenu != attendu:
        raise RuntimeError(f"{table} : {obtenu} lignes chargées pour {attendu} en source")

    # Affiche le bilan de la table aligné en colonnes (nom | nombre de lignes | durée)
    log.info("%-16s %8d lignes  %6.2f s", table, obtenu, time.perf_counter() - debut)
    return obtenu

# ===========================================================================
# 4. Mise à jour du watermark (meta.extraction_watermark)
# ===========================================================================

def poser_watermark(cur_dwh, table, extracted_at):
    """Après un full load, le watermark repart de ce que landing contient vraiment."""
    cur_dwh.execute(
        sql.SQL(
            """INSERT INTO meta.extraction_watermark (table_name, last_updated_at, last_run_at)
               SELECT %s, max(updated_at), %s FROM {cible}
               ON CONFLICT (table_name) DO UPDATE
               SET last_updated_at = EXCLUDED.last_updated_at,
                   last_run_at     = EXCLUDED.last_run_at;"""
        ).format(cible=sql.Identifier("landing", table)),
        (table, extracted_at),                                                                                                          
    )

# ===========================================================================
# 5. TRAITEMENT PRINCIPAL
# ===========================================================================

def main():
    """Orchestre l'extraction complète des tables et garantit l'atomicité transactionnelle."""
    extracted_at = datetime.now(timezone.utc) # Horodatage unique (UTC) commun à toutes les tables du run
    log.info("Extraction complète — run du %s", extracted_at.isoformat(timespec="seconds"))
    debut = time.perf_counter()
    total = 0

    # Ouverture des deux connexions (source en REPEATABLE READ, cible DWH en transactionnel)
    source = connexion_source()
    dwh = connexion_dwh()
    try:
        # Assurance que les deux curseurs soient proprement fermés même en cas d'erreur
        with source.cursor() as cur_source, dwh.cursor() as cur_dwh:
            for table in TABLES:
                total += copier_table(cur_source, cur_dwh, table, extracted_at)
                poser_watermark(cur_dwh, table, extracted_at)
        
        # Validation globale : rend les 5 tables visibles simultanément dans le DWH
        dwh.commit()
    except Exception as erreur:
        # En cas de crash sur n'importe quelle table, annule toutes les modifications en cours
        dwh.rollback()
        log.error("Échec, landing reste dans son état précédent : %s", str(erreur).strip())
        raise                                       # code retour non nul : Airflow le verra
    finally:
        # Clôture sécurisée des deux connexions quoi qu'il arrive (succès ou crash)
        source.close()
        dwh.close()

    # Affiche le bilan global d'exécution
    log.info("Terminé : %d lignes en %.2f s", total, time.perf_counter() - debut)

# Lance la fonction main seulement si le fichier est exécuté directement
if __name__ == "__main__":
    main()
