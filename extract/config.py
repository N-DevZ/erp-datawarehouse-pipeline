"""Paramètres de connexion aux deux bases, lus depuis l'environnement (.env).

Hôte et port ont une valeur par défaut pour le poste de développement, où les
conteneurs exposent erp_source sur 5433 et dwh sur 5434. L'ochestrateur tournera lui 
même dans docker : il les surchargera (nom du conteneur, port 5432) sans qu'on ne touche
à une ligne de code.    
"""

# ===========================================================================
# 1. IMPORTATIONS DES MODULES
# ===========================================================================
import os

import psycopg2
from dotenv import load_dotenv

# ===========================================================================
# 2. INITIALISATION ET CONFIGURATION DES CONNEXIONS
# ===========================================================================

# Charge les variables définies dans le fichier .env vers l'environnement système
load_dotenv()

# --- Paramètres de connexion à la base source (ERP) ---
# os.getenv permet d'utiliser une valeur par défaut en local si la variable est absente.
# os.environ exige la présence de la variable (lève une erreur KeyError sinon).

SOURCE = {
    "host": os.getenv("ERP_SOURCE_HOST", "localhost"),
    "port": int(os.getenv("ERP_SOURCE_PORT", "5433")),
    "dbname": os.environ["ERP_SOURCE_DB"],
    "user": os.environ["ERP_SOURCE_USER"],
    "password": os.environ["ERP_SOURCE_PASSWORD"],
}

# --- Paramètres de connexion au Data Warehouse (DWH) ---
DWH = {
    "host": os.getenv("DWH_HOST", "localhost"),
    "port": int(os.getenv("DWH_PORT", "5434")),
    "dbname": os.environ["DWH_DB"],
    "user": os.environ["DWH_USER"],
    "password": os.environ["DWH_PASSWORD"],
}

# --- Référentiel des tables à extraire ---
# Tables à extraire, dans l'ordre des dépendances (parents avant enfants).
TABLES = ["clients", "articles", "commandes", "lignes_commande", "factures"]

# ===========================================================================
# 3. FONCTIONS DE CONNEXION AUX BASES DE DONNÉES
# ===========================================================================

def connexion_source():
    """Connexion en lecture seule, sur une image figéé de la base.

    REPEATABLE READ : toutes les requêtes de la transaction voient la base telle
    qu'elle était à la première lecture, même si l'activité continue entre-temps.
    """
    # Dépaquette le dictionnaire SOURCE en arguments nommés pour ouvrir la connexion
    conn = psycopg2.connect(**SOURCE)
    
    # Verrouille la session en lecture seule et fige l'état des données (snapshot)
    conn.set_session(isolation_level="REPEATABLE READ", readonly=True)
    return conn


def connexion_dwh():
    """Ouvre et retourne une connexion transactionnelle (lecture/écriture) vers le DWH."""
    # Le mode transactionnel (autocommit=False) est actif par défaut dans psycopg2
    return psycopg2.connect(**DWH)
