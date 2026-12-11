import os
import uuid
import sqlite3
from functools import wraps
from pathlib import Path

from flask import Flask, render_template, request, redirect, session, url_for
from werkzeug.security import check_password_hash

app = Flask(__name__, static_folder="../public/static")
app.secret_key = os.environ["SECRET_KEY"]
app.config["MAX_CONTENT_LENGTH"] = 10 * 1024 * 1024    # 10 Mo max par envoi

ADMIN_HASH = "..."    # garde ta ligne actuelle

# Pages publiques dans l'ordre : sert à l'aperçu de la page précédente / suivante
PAGES = ["accueil", "portefolio", "apropos", "comission", "contact"]

# Dossier des images (dans public/static) et colonnes modifiables de chaque table.
# Les noms de tables et de colonnes viennent d'ici, jamais du navigateur.
TABLES = {
    "comission":  {"dossier": "images/commissions",
                   "colonnes": ["titre_fr", "titre_en", "titre_es", "prix_brut"]},
    "portefolio": {"dossier": "images/portefolio",
                   "colonnes": ["titre_fr", "titre_en", "titre_es",
                                "date_oeuvre", "type_proj", "desc_fr", "desc_en", "desc_es"]},
   "apropos":    {"dossier": "images/apropos",
                   "colonnes": ["desc_fr", "desc_en", "desc_es", "page"]},
    "contenu":    {"dossier": "images/contenu",
                   "colonnes": ["portefolio_id", "lien", "caption_fr", "caption_en", "caption_es"]},
}
EXTENSIONS = {"png", "jpg", "jpeg", "webp"}

BASE_DIR = Path(__file__).resolve().parent
DB_PATH = Path(os.environ.get("IMG_DB", BASE_DIR / "data" / "db.sqlite3"))


# ---------- Base de données ----------
def init_db():
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(DB_PATH) as db:
        db.executescript("""
            CREATE TABLE IF NOT EXISTS comission (
                id         INTEGER PRIMARY KEY AUTOINCREMENT,
                image      TEXT NOT NULL,
                titre_fr   TEXT, titre_en TEXT, titre_es TEXT,
                prix_brut  REAL,
                date_ajout TEXT DEFAULT CURRENT_TIMESTAMP
            );
            CREATE TABLE IF NOT EXISTS portefolio (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                image       TEXT NOT NULL,
                titre_fr    TEXT, titre_en TEXT, titre_es TEXT,
                date_oeuvre TEXT,
                type_proj   TEXT,
                desc_fr     TEXT, desc_en TEXT, desc_es TEXT,
                date_ajout  TEXT DEFAULT CURRENT_TIMESTAMP
            );
            CREATE TABLE IF NOT EXISTS apropos (
                id         INTEGER PRIMARY KEY AUTOINCREMENT,
                image      TEXT NOT NULL,
                desc_fr    TEXT, desc_en TEXT, desc_es TEXT,
                page       TEXT,
                date_ajout TEXT DEFAULT CURRENT_TIMESTAMP
            );
            CREATE TABLE IF NOT EXISTS contenu (
                id            INTEGER PRIMARY KEY AUTOINCREMENT,
                portefolio_id INTEGER NOT NULL REFERENCES portefolio(id),
                image         TEXT NOT NULL,
                lien          TEXT,
                caption_fr    TEXT, caption_en TEXT, caption_es TEXT,
                date_ajout    TEXT DEFAULT CURRENT_TIMESTAMP
            );
        """)
    # base déjà existante : ajoute les colonnes manquantes sans rien effacer
    existantes = {r[1] for r in db.execute("PRAGMA table_info(portefolio)")}
    for col in ("titre_fr", "titre_en", "titre_es"):
        if col not in existantes:
            db.execute(f"ALTER TABLE portefolio ADD COLUMN {col} TEXT")


def get_db():
    db = sqlite3.connect(DB_PATH)
    db.row_factory = sqlite3.Row
    return db


init_db()


def lignes(table, ordre="DESC"):
    """Toutes les lignes d'une table, avec un champ 'recherche' (textes en minuscules)."""
    cols = [c for c in TABLES[table]["colonnes"] if c != "portefolio_id"]
    resultat = []
    with get_db() as db:
        for r in db.execute(f"SELECT * FROM {table} ORDER BY id {ordre}"):
            d = dict(r)
            d["recherche"] = " ".join(str(d[c]) for c in cols if d.get(c) is not None).lower()
            resultat.append(d)
    return resultat


def donnees_admin():
    contenus = {}
    for c in lignes("contenu", "ASC"):
        contenus.setdefault(c["portefolio_id"], []).append(c)
    return {
        "portefolio": lignes("portefolio"),
        "comission": lignes("comission"),
        "apropos": lignes("apropos"),
        "contenus": contenus,
    }


# ---------- Images ----------
def extension_ok(nom):
    return "." in nom and nom.rsplit(".", 1)[1].lower() in EXTENSIONS


def chemin_image(table, nom):
    return Path(app.static_folder) / TABLES[table]["dossier"] / nom


def url_image(table, nom):
    return url_for("static", filename=f'{TABLES[table]["dossier"]}/{nom}')


app.jinja_env.globals["url_image"] = url_image


def enregistrer_image(fichier, table):
    """Enregistre l'image sous un nom unique et renvoie ce nom (None si invalide)."""
    if not fichier or not extension_ok(fichier.filename):
        return None
    ext = fichier.filename.rsplit(".", 1)[1].lower()
    nom = f"{uuid.uuid4().hex}.{ext}"
    dossier = Path(app.static_folder) / TABLES[table]["dossier"]
    dossier.mkdir(parents=True, exist_ok=True)
    fichier.save(dossier / nom)
    return nom


# ---------- Formulaires ----------
def lire_formulaire(table):
    """Lit les colonnes autorisées de la table ('' devient None)."""
    v = {c: (request.form.get(c, "").strip() or None) for c in TABLES[table]["colonnes"]}
    if v.get("prix_brut") is not None:
        v["prix_brut"] = float(v["prix_brut"].replace(",", "."))
    if v.get("portefolio_id") is not None:
        v["portefolio_id"] = int(v["portefolio_id"])
    return v


def retour(table, id_):
    """Retourne sur l'admin, positionné sur la bonne slide du carrousel."""
    extra = {}
    if table == "contenu":                       # on revient sur le projet parent
        table, id_ = "portefolio", request.form.get("portefolio_id")
        extra = {"contenus": 1}                  # et on garde la liste des contenus ouverte
    return redirect(url_for("upload", **extra) + f"#{table}-{id_}")


# ---------- Pages voisines (aperçu flouté) ----------
    def lien(nom):
        return url_for("index") if nom == "accueil" else url_for("afficher_page", page=nom)

    i = PAGES.index(page)
    return {
        "voisin_prec": {"nom": PAGES[i - 1], "url": lien(PAGES[i - 1])} if i > 0 else None,
        "voisin_suiv": {"nom": PAGES[i + 1], "url": lien(PAGES[i + 1])} if i < len(PAGES) - 1 else None,
    }


# ---------- Connexion admin ----------
def admin_requis(f):
    @wraps(f)
    def verifie(*args, **kwargs):
        if not session.get("admin"):
            return redirect("/admin/login")
        return f(*args, **kwargs)
    return verifie


@app.route("/admin/login", methods=["GET", "POST"])
def login():
    erreur = None
    if request.method == "POST":
        if check_password_hash(ADMIN_HASH, request.form["mdp"]):
            session["admin"] = True
            return redirect(url_for("upload"))
        erreur = "Mot de passe incorrect"
    return render_template("admin/login.html", erreur=erreur)


@app.route("/admin/logout")
def logout():
    session.clear()
    return redirect("/")


# ---------- Admin ----------
@app.route("/admin")
@admin_requis
def admin_home():
    return redirect(url_for("upload"))


@app.route("/admin/upload", methods=["GET", "POST"])
@admin_requis
def upload():
    if request.method == "GET":
        return render_template("admin/upload.html", **donnees_admin())

    table = request.form.get("table")
    if table not in TABLES:
        return "Catégorie invalide", 400
    try:
        v = lire_formulaire(table)
    except ValueError:
        return "Valeur invalide", 400

    if table == "contenu":                       # le projet parent doit exister
        with get_db() as db:
            if not db.execute("SELECT 1 FROM portefolio WHERE id = ?", (v["portefolio_id"],)).fetchone():
                return "Projet introuvable", 400

    nom = enregistrer_image(request.files.get("image"), table)
    if not nom:
        return "Fichier invalide", 400

    colonnes = ["image", *v]
    sql = f"INSERT INTO {table} ({', '.join(colonnes)}) VALUES ({', '.join('?' * len(colonnes))})"
    with get_db() as db:
        cur = db.execute(sql, [nom, *v.values()])
    if table == "contenu":
        return retour(table, cur.lastrowid)       # reste sur la vue Modifier
    return redirect(url_for("upload", ajoute=1))  # reste sur la vue Ajouter


@app.route("/admin/modify", methods=["POST"])
@admin_requis
def modify():
    table = request.form.get("table")
    id_ = request.form.get("id", type=int)
    if table not in TABLES or id_ is None:
        return "Requête invalide", 400
    try:
        v = lire_formulaire(table)
    except ValueError:
        return "Valeur invalide", 400

    modifs = ", ".join(f"{c} = ?" for c in v)
    with get_db() as db:
        db.execute(f"UPDATE {table} SET {modifs} WHERE id = ?", [*v.values(), id_])
    return retour(table, id_)


@app.route("/admin/delete", methods=["POST"])
@admin_requis
def delete():
    table = request.form.get("table")
    id_ = request.form.get("id", type=int)
    if table not in TABLES or id_ is None:
        return "Requête invalide", 400

    with get_db() as db:
        if table == "portefolio":                # supprime aussi les contenus du projet
            for c in db.execute("SELECT image FROM contenu WHERE portefolio_id = ?", (id_,)):
                chemin_image("contenu", c["image"]).unlink(missing_ok=True)
            db.execute("DELETE FROM contenu WHERE portefolio_id = ?", (id_,))
        ligne = db.execute(f"SELECT image FROM {table} WHERE id = ?", (id_,)).fetchone()
        if ligne:
            chemin_image(table, ligne["image"]).unlink(missing_ok=True)
            db.execute(f"DELETE FROM {table} WHERE id = ?", (id_,))
    return retour(table, id_)


# ---------- Pages publiques ----------
@app.route("/")
def index():
    return render_template("pages/accueil.html")


@app.route("/<page>")
def afficher_page(page):
    if page not in PAGES:
        return render_template("pages/404.html"), 404
    return render_template(f"pages/{page}.html")