#!/usr/bin/env python3
"""Transcrit un PDF en Markdown fidèle : titres, paragraphes, listes, gras/italique,
liens, blocs de code, tableaux, images, figures vectorielles, pages scannées (OCR).

Usage :
  python pdf_vers_md.py document.pdf                      -> document.md + document_images/
  python pdf_vers_md.py document.pdf -o sortie.md --pages 1-5,9
  python pdf_vers_md.py document.pdf --ocr force --langue fra+eng
  python pdf_vers_md.py document.pdf --rendu-pages 1,4    -> PNG des pages pour contrôle visuel
  python pdf_vers_md.py document.pdf --marqueurs-pages --sans-images

Dépendances : pip install pymupdf pymupdf4llm
  (pymupdf4llm est facultatif : sans lui, le moteur interne plus léger est utilisé)
  OCR des pages scannées : Tesseract installé avec la langue « fra » (sinon les pages
  scannées sont rendues en PNG pour une transcription visuelle par Claude).
"""
import argparse
import json
import re
import sys
from collections import Counter, defaultdict
from datetime import date
from pathlib import Path

try:
    import pymupdf
except ImportError:  # anciennes versions
    try:
        import fitz as pymupdf
    except ImportError:
        sys.exit("PyMuPDF manquant : pip install pymupdf")

PUCES = "•●◦▪■□–—-*·►▶✓✔➢➤"
RE_NUM = re.compile(r"^\s*((\d{1,2}|[a-zA-Z]|[ivxIVX]{1,4})[\.\)])\s+")
RE_NUM_PAGE = re.compile(r"^\s*(page\s*)?\d{1,4}(\s*(/|sur|of)\s*\d{1,4})?\s*$", re.I)
FIN_PHRASE = tuple(".!?:;»\")…")
GRAS, ITALIQUE, MONO, EXPOSANT = 16, 2, 8, 1


# ----------------------------------------------------------------------------- utilitaires
def plages(spec, n):
    if not spec:
        return list(range(n))
    pages = set()
    for morceau in spec.split(","):
        morceau = morceau.strip()
        if "-" in morceau:
            a, b = morceau.split("-")
            pages.update(range(int(a) - 1, min(int(b), n)))
        elif morceau:
            pages.add(int(morceau) - 1)
    return sorted(p for p in pages if 0 <= p < n)


def normaliser(t):
    return re.sub(r"\d+", "#", re.sub(r"\s+", " ", t.strip().lower()))


def est_mono(span):
    f = span["font"].lower()
    return bool(span["flags"] & MONO) or any(k in f for k in ("mono", "courier", "consol", "menlo", "code"))


def echapper(t):
    t = t.replace("­", "")
    if re.match(r"^(#{1,6}\s|>|\d+\.\s|[-+*]\s)", t):
        t = "\\" + t
    return t


def joindre(a, b):
    """Joint deux lignes en gérant les coupures de mots."""
    if not a:
        return b
    if a.endswith("-") and b[:1].islower() and len(a) > 1 and a[-2].isalpha():
        return a[:-1] + b
    return a + " " + b


# ----------------------------------------------------------------------------- lecture d'une page
def puces_graphiques(page):
    """Petites formes pleines dessinées à gauche des lignes (puces vectorielles)."""
    try:
        return [d["rect"] for d in page.get_drawings()
                if d.get("fill") is not None and 1.5 <= d["rect"].width <= 8 and 1.5 <= d["rect"].height <= 8
                and abs(d["rect"].width - d["rect"].height) < 1.5]
    except Exception:
        return []


def lignes_de_page(page, textpage=None):
    """Retourne blocs texte, blocs image et liens de la page."""
    puces = puces_graphiques(page)
    d = page.get_text("dict", textpage=textpage, flags=pymupdf.TEXT_PRESERVE_IMAGES | pymupdf.TEXT_PRESERVE_WHITESPACE)
    liens = [(pymupdf.Rect(l["from"]), l["uri"]) for l in page.get_links() if l.get("uri")]
    blocs_txt, blocs_img = [], []
    for b in d["blocks"]:
        if b["type"] == 1:
            blocs_img.append(b)
            continue
        lignes = []
        for l in b["lines"]:
            spans = [s for s in l["spans"] if s["text"].strip() or s["text"] == " "]
            if textpage is not None:          # texte issu de l'OCR : pas de style fiable
                for s in spans:
                    s["flags"] &= ~(MONO | GRAS | ITALIQUE)
                    s["font"] = "ocr"
            if not spans or not "".join(s["text"] for s in spans).strip():
                continue
            for s in spans:
                r = pymupdf.Rect(s["bbox"])
                s["lien"] = next((u for rect, u in liens if rect.contains(pymupdf.Point((r.x0 + r.x1) / 2, (r.y0 + r.y1) / 2))), None)
            texte = "".join(s["text"] for s in spans)
            taille = max(s["size"] for s in spans if s["text"].strip())
            lignes.append({"spans": spans, "texte": texte, "taille": round(taille * 2) / 2,
                           "bbox": pymupdf.Rect(l["bbox"]),
                           "gras": all(s["flags"] & GRAS or "bold" in s["font"].lower() for s in spans if s["text"].strip()),
                           "mono": textpage is None and all(est_mono(s) for s in spans if s["text"].strip()),
                           "puce": any(r.x1 <= l["bbox"][0] + 1 and l["bbox"][0] - r.x1 < 20
                                       and l["bbox"][1] - 1 <= (r.y0 + r.y1) / 2 <= l["bbox"][3] + 1 for r in puces)})
        if lignes:
            blocs_txt.append({"bbox": pymupdf.Rect(b["bbox"]), "lignes": lignes})
    return blocs_txt, blocs_img


def texte_enrichi(spans):
    """Gras, italique, code en ligne et liens en Markdown."""
    morceaux = []
    for s in spans:
        t = s["text"].replace("­", "")
        if not t:
            continue
        g = bool(s["flags"] & GRAS) or "bold" in s["font"].lower()
        i = bool(s["flags"] & ITALIQUE) or "italic" in s["font"].lower() or "oblique" in s["font"].lower()
        m = est_mono(s)
        cle = (g, i, m, s.get("lien"))
        if morceaux and morceaux[-1][0] == cle:
            morceaux[-1][1] += t
        else:
            morceaux.append([cle, t])
    sortie = []
    for (g, i, m, lien), t in morceaux:
        coeur = t.strip()
        if not coeur:
            sortie.append(t)
            continue
        av, ap = t[: len(t) - len(t.lstrip())], t[len(t.rstrip()):]
        if m:
            coeur = f"`{coeur}`"
        else:
            if i:
                coeur = f"*{coeur}*"
            if g:
                coeur = f"**{coeur}**"
        if lien:
            coeur = f"[{coeur}]({lien})"
        sortie.append(av + coeur + ap)
    return "".join(sortie).replace("****", "").replace("``", "")


# ----------------------------------------------------------------------------- analyse du document
def styles_du_document(doc, pages):
    tailles = Counter()
    for p in pages:
        for b in doc[p].get_text("dict")["blocks"]:
            for l in b.get("lines", []):
                for s in l["spans"]:
                    if s["text"].strip():
                        tailles[round(s["size"] * 2) / 2] += len(s["text"].strip())
    corps = tailles.most_common(1)[0][0] if tailles else 10
    grandes = sorted({t for t, n in tailles.items() if t >= corps * 1.15 and n >= 3}, reverse=True)
    niveaux = {t: min(i + 1, 4) for i, t in enumerate(grandes[:4])}
    for t in grandes[4:]:
        niveaux[t] = 4
    return corps, niveaux


def entetes_pieds(doc, pages):
    """Lignes répétées en haut ou en bas des pages (en-têtes, pieds, numéros)."""
    vus = defaultdict(set)
    for p in pages:
        page = doc[p]
        h = page.rect.height
        for b in page.get_text("dict")["blocks"]:
            for l in b.get("lines", []):
                y0, y1 = l["bbox"][1], l["bbox"][3]
                if y0 < 0.08 * h or y1 > 0.92 * h:
                    t = "".join(s["text"] for s in l["spans"]).strip()
                    if t:
                        vus[normaliser(t)].add(p)
    seuil = max(2, int(0.4 * len(pages)))
    return {t for t, ps in vus.items() if len(ps) >= seuil and len(pages) > 1}


def ordre_colonnes(blocs, largeur):
    """Ordre de lecture : texte normal de haut en bas ; dans une zone à deux colonnes,
    colonne gauche puis colonne droite."""
    milieu = largeur / 2
    droite = [b for b in blocs if b["bbox"].x0 >= milieu * 0.95]
    if not droite:
        return sorted(blocs, key=lambda b: (round(b["bbox"].y0), b["bbox"].x0))
    # zones verticales couvertes par la colonne droite
    zones = []
    for b in sorted(droite, key=lambda b: b["bbox"].y0):
        if zones and b["bbox"].y0 - zones[-1][1] < 30:
            zones[-1][1] = max(zones[-1][1], b["bbox"].y1)
            zones[-1][2].append(b)
        else:
            zones.append([b["bbox"].y0, b["bbox"].y1, [b]])
    elements, pris = [], set()
    for ya, yb, dr in zones:
        gauche = [b for b in blocs if b not in droite and id(b) not in pris
                  and b["bbox"].x1 <= milieu + 0.05 * largeur
                  and b["bbox"].y1 > ya - 20 and b["bbox"].y0 < yb + 20]
        pris.update(id(b) for b in gauche)
        groupe = sorted(gauche, key=lambda b: b["bbox"].y0) + sorted(dr, key=lambda b: b["bbox"].y0)
        haut = min(b["bbox"].y0 for b in groupe)
        elements.append((haut, 0, groupe))
    for b in blocs:
        if b not in droite and id(b) not in pris:
            elements.append((b["bbox"].y0, b["bbox"].x0, [b]))
    resultat = []
    for _, _, groupe in sorted(elements, key=lambda e: (round(e[0]), e[1])):
        resultat.extend(groupe)
    return resultat


# ----------------------------------------------------------------------------- conversion
def tableau_md(tab):
    lignes = tab.extract()
    lignes = [[(c or "").replace("\n", " ").replace("|", "\\|").strip() for c in l] for l in lignes]
    lignes = [l for l in lignes if any(l)]
    if len(lignes) < 2 or max(len(l) for l in lignes) < 2:
        return None
    n = max(len(l) for l in lignes)
    cellules = [c for l in lignes for c in l]
    pleines = [c for c in cellules if c]
    # Filtre anti-faux tableaux (encadrés, mises en page) : cellules vides ou énormes
    if len(pleines) < 0.6 * len(cellules) or max(len(c) for c in pleines) > 350:
        return None
    lignes = [l + [""] * (n - len(l)) for l in lignes]
    md = ["| " + " | ".join(lignes[0]) + " |", "|" + "---|" * n]
    md += ["| " + " | ".join(l) + " |" for l in lignes[1:]]
    return "\n".join(md)


def moteur_interne(doc, pages, sortie, args, rapport):
    """Moteur léger (PyMuPDF seul) : bon sur les documents simples, sans dépendance lourde."""
    dossier_img = sortie.parent / (sortie.stem + "_images")
    corps, niveaux = styles_du_document(doc, pages)
    repetes = entetes_pieds(doc, pages)
    rapport.update({"taille_corps": corps, "titres": 0, "tableaux": 0, "images": 0, "figures": 0,
                    "blocs_code": 0, "lignes_entete_pied_retirees": 0})
    elements = []  # (type, contenu, page)

    for p in pages:
        page = doc[p]
        larg, haut = page.rect.width, page.rect.height
        textpage = None
        brut = page.get_text("text").strip()
        surface_img = sum(pymupdf.Rect(i["bbox"]).get_area() for i in page.get_image_info())
        scannee = len(brut) < 25 and surface_img > 0.3 * page.rect.get_area()
        if args.ocr != "non" and (scannee or args.ocr == "force"):
            langue = langues_ocr(args.langue)
            if langue:
                try:
                    textpage = page.get_textpage_ocr(language=langue, dpi=300, full=True)
                    rapport["pages_ocr"].append(p + 1)
                except Exception:
                    textpage = None
        if scannee and textpage is None:   # pas d'OCR possible : rendu pour transcription visuelle
            dossier_pages = sortie.parent / (sortie.stem + "_pages")
            dossier_pages.mkdir(parents=True, exist_ok=True)
            png = dossier_pages / f"page-{p + 1:03d}.png"
            page.get_pixmap(dpi=150).save(png)
            elements.append(("marqueur", f"<!-- PAGE {p + 1} SCANNÉE : à transcrire visuellement depuis {dossier_pages.name}/{png.name} -->", p))
            rapport["pages_a_transcrire"].append(p + 1)
            continue
        if args.marqueurs_pages:
            elements.append(("marqueur", f"<!-- page {p + 1} -->", p))

        blocs, imgs = lignes_de_page(page, textpage)

        # Tableaux (règles tracées)
        zones_tab = []
        try:
            for tab in page.find_tables().tables:
                md = tableau_md(tab)
                if md:
                    r = pymupdf.Rect(tab.bbox)
                    zones_tab.append(r)
                    blocs.append({"bbox": r, "tableau": md})
                    rapport["tableaux"] += 1
        except Exception:
            pass

        # Figures vectorielles (graphiques, schémas) rendues en PNG
        if not args.sans_images:
            try:
                for r in page.cluster_drawings():
                    r = pymupdf.Rect(r)
                    if r.get_area() < 0.04 * page.rect.get_area() or any(r.intersects(z) for z in zones_tab):
                        continue
                    if r.width > 0.97 * larg and r.height > 0.97 * haut:
                        continue  # fond de page
                    texte_dedans = sum(len(l["texte"]) for b in blocs if "lignes" in b for l in b["lignes"] if r.contains(l["bbox"]))
                    if texte_dedans > 1200:
                        continue  # encadré de texte, pas une figure
                    dossier_img.mkdir(parents=True, exist_ok=True)
                    nom = f"p{p + 1:03d}-figure{rapport['figures'] + 1}.png"
                    page.get_pixmap(dpi=150, clip=r).save(dossier_img / nom)
                    blocs.append({"bbox": r, "image": f"{dossier_img.name}/{nom}", "legende": f"Figure (page {p + 1})", "figure": True})
                    rapport["figures"] += 1
            except Exception:
                pass

        # Images matricielles
        if not args.sans_images:
            for k, im in enumerate(imgs):
                r = pymupdf.Rect(im["bbox"])
                if im["width"] * im["height"] < 64 * 64 or r.get_area() < 0.01 * page.rect.get_area():
                    continue
                if any(b.get("figure") and b["bbox"].contains(r) for b in blocs):
                    continue
                dossier_img.mkdir(parents=True, exist_ok=True)
                ext = im.get("ext", "png")
                nom = f"p{p + 1:03d}-image{k + 1}.{ext}"
                (dossier_img / nom).write_bytes(im["image"])
                blocs.append({"bbox": r, "image": f"{dossier_img.name}/{nom}", "legende": f"Image (page {p + 1})"})
                rapport["images"] += 1

        # Retirer le texte contenu dans les tableaux et figures ; en-têtes / pieds
        zones_exclues = zones_tab + [b["bbox"] for b in blocs if b.get("figure")]
        propres = []
        for b in blocs:
            if "lignes" not in b:
                propres.append(b)
                continue
            gardees = []
            for l in b["lignes"]:
                c = pymupdf.Point((l["bbox"].x0 + l["bbox"].x1) / 2, (l["bbox"].y0 + l["bbox"].y1) / 2)
                if any(z.contains(c) for z in zones_exclues):
                    continue
                marge = l["bbox"].y0 < 0.08 * haut or l["bbox"].y1 > 0.92 * haut
                if marge and (normaliser(l["texte"]) in repetes or RE_NUM_PAGE.match(l["texte"])):
                    rapport["lignes_entete_pied_retirees"] += 1
                    continue
                gardees.append(l)
            if gardees:
                b["lignes"] = gardees
                propres.append(b)

        for b in ordre_colonnes(propres, larg):
            if "tableau" in b:
                elements.append(("tableau", b["tableau"], p))
            elif "image" in b:
                elements.append(("image", f"![{b['legende']}]({b['image']})", p))
            else:
                elements.extend(blocs_en_elements(b["lignes"], corps, niveaux, p, rapport))

    return assembler(elements, args.reunir_pages)


def langues_ocr(demandees):
    """Garde les langues Tesseract réellement installées (None si Tesseract absent)."""
    import shutil
    import subprocess
    if not shutil.which("tesseract"):
        return None
    try:
        dispo = subprocess.run(["tesseract", "--list-langs"], capture_output=True, text=True, timeout=20).stdout.split()
    except Exception:
        return None
    gardees = [l for l in demandees.split("+") if l in dispo]
    return "+".join(gardees) if gardees else None


def pages_scannees(doc, pages):
    res = []
    for p in pages:
        page = doc[p]
        brut = page.get_text("text").strip()
        surface_img = sum(pymupdf.Rect(i["bbox"]).get_area() for i in page.get_image_info())
        if len(brut) < 25 and surface_img > 0.3 * page.rect.get_area():
            res.append(p)
    return res


def moteur_layout(doc, pages, sortie, args, rapport):
    """Moteur haute fidélité : pymupdf4llm + analyse de mise en page (tableaux, colonnes, encadrés)."""
    import pymupdf4llm
    dossier_img = (sortie.parent / (sortie.stem + "_images")).resolve()
    langue = langues_ocr(args.langue) if args.ocr != "non" else None
    options = dict(pages=pages, header=False, footer=False, force_text=False,
                   write_images=not args.sans_images, image_path=str(dossier_img),
                   use_ocr=bool(langue), force_ocr=(args.ocr == "force" and bool(langue)),
                   page_separators=args.marqueurs_pages, show_progress=False)
    if langue:
        options["ocr_language"] = langue
    try:
        md = pymupdf4llm.to_markdown(doc, **options)
    except TypeError:   # ancienne version sans certaines options
        for k in ("header", "footer", "force_text", "use_ocr", "force_ocr", "ocr_language"):
            options.pop(k, None)
        md = pymupdf4llm.to_markdown(doc, **options)
    if langue:
        rapport["ocr_langue"] = langue
    # chemins d'images relatifs au fichier .md
    nom = re.escape(dossier_img.name)
    md = re.sub(r"\]\(([^)\n]*?[\\/])?" + nom + r"[\\/]", "](" + dossier_img.name + "/", md)
    md = re.sub(r"!\[\]\(([^)]+)\)", lambda m: f"![Image]({Path(m.group(1)).as_posix()})", md)
    # liens hypertextes perdus : on les remet sur leur texte
    for p in pages:
        for l in doc[p].get_links():
            if not l.get("uri"):
                continue
            ancre = doc[p].get_textbox(l["from"]).strip()
            if ancre and len(ancre) < 120 and f"[{ancre}]" not in md and md.count(ancre) >= 1:
                md = md.replace(ancre, f"[{ancre}]({l['uri']})", 1)
    # pages scannées sans OCR possible : rendu PNG pour transcription visuelle
    if not langue:
        for p in pages_scannees(doc, pages):
            dossier_pages = sortie.parent / (sortie.stem + "_pages")
            dossier_pages.mkdir(parents=True, exist_ok=True)
            png = dossier_pages / f"page-{p + 1:03d}.png"
            doc[p].get_pixmap(dpi=150).save(png)
            md += f"\n\n<!-- PAGE {p + 1} SCANNÉE : à transcrire visuellement depuis {dossier_pages.name}/{png.name} (Tesseract ou langue absents) -->\n"
            rapport["pages_a_transcrire"].append(p + 1)
    return md


RE_ESPACEE = re.compile(r"\b(?:[A-ZÀ-ÖØ-Þ'’] ){3,}[A-ZÀ-ÖØ-Þ'’]\b")


def nettoyer(md, nb_pages):
    """Nettoyage commun aux deux moteurs."""
    md = re.sub(r"<!-- Start of picture text -->.*?<!-- End of picture text -->", "", md, flags=re.S)
    md = re.sub(r"(https?):-/", r"\1://", md)
    lignes, dans_code = [], False
    for l in md.split("\n"):
        if l.startswith("```"):
            dans_code = not dans_code
            lignes.append(l.rstrip())
            continue
        if not dans_code:
            l = l.rstrip()
            if re.match(r"^#{1,6} ", l):
                l = l.replace("**", "").replace("__", "")
                l = re.sub(r"\s+", " ", l).rstrip()
            l = RE_ESPACEE.sub(lambda m: m.group(0).replace(" ", ""), l)
            l = re.sub(r"^(\s*- )[¢•·●○◦©®eo»] (?=[A-ZÀ-Ý0-9])", r"\1", l)   # puces mal lues par l'OCR
            l = re.sub(r"\*\*([^*\n]+?)\s+\*\*", r"**\1**", l)
            l = re.sub(r"`\s+([,.;:)\]])", r"`\1", l)
            l = re.sub(r"([(\[])\s+`", r"\1`", l)
            if l.startswith("|"):
                l = re.sub(r"(<br>)+\s*\|", "|", l)
                cell = re.split(r"(?<!\\)\|", l)
                l = "|".join(c.strip() for c in cell)
        lignes.append(l)
    md = "\n".join(lignes)
    # blocs de code consécutifs fusionnés
    md = re.sub(r"\n```\n\s*\n?```\n", "\n", md)
    # lignes répétées (en-têtes / pieds résiduels)
    if nb_pages >= 3:
        compte = Counter(normaliser(l) for l in md.split("\n") if l.strip() and len(l) < 90
                         and not l.lstrip().startswith(("|", "```", "#", "-", "!", "<")))
        repetees = {t for t, n in compte.items() if n >= max(3, 0.4 * nb_pages)}
        md = "\n".join(l for l in md.split("\n") if normaliser(l) not in repetees or not l.strip())
    md = recoller_paragraphes(md)
    # listes compactes : pas de ligne vide entre deux éléments
    md = re.sub(r"(?m)^((?:- |\d+\. ).*)\n\n(?=(?:- |\d+\. ))", r"\1\n", md)
    md = re.sub(r"(?m)^((?:- |\d+\. ).*)\n\n(?=(?:- |\d+\. ))", r"\1\n", md)
    return re.sub(r"\n{3,}", "\n\n", md).strip() + "\n"


def recoller_paragraphes(md):
    """Recolle un paragraphe coupé (saut de page, colonne) : pas de ponctuation finale + minuscule ensuite."""
    blocs = md.split("\n\n")
    res, dans_code = [], False
    simple = lambda b: b and not re.match(r"^\s*(#|\||- |\* |\d+\. |```|!\[|<|>)", b)
    for b in blocs:
        ouvre = b.count("```") % 2 == 1
        if (not dans_code and res and simple(res[-1]) and simple(b) and "\n```" not in res[-1]
                and not res[-1].rstrip().endswith(FIN_PHRASE)
                and re.sub(r"^[*_`\[(«\s]+", "", b)[:1].islower()):
            res[-1] = joindre(res[-1].rstrip(), b.strip())
        else:
            res.append(b)
        if ouvre:
            dans_code = not dans_code
    return "\n\n".join(res)


def convertir(args):
    src = Path(args.pdf)
    doc = pymupdf.open(src)
    if doc.needs_pass:
        sys.exit("PDF protégé par mot de passe : le déverrouiller d'abord (qpdf --decrypt).")
    pages = plages(args.pages, doc.page_count)
    sortie = Path(args.sortie) if args.sortie else src.with_suffix(".md")
    sortie.parent.mkdir(parents=True, exist_ok=True)
    rapport = {"source": str(src), "pages": len(pages), "pages_ocr": [], "pages_a_transcrire": []}
    moteur = args.moteur
    if moteur == "auto":
        try:
            import pymupdf4llm  # noqa: F401
            moteur = "layout"
        except ImportError:
            moteur = "interne"
    rapport["moteur"] = moteur
    if moteur == "layout":
        md = moteur_layout(doc, pages, sortie, args, rapport)
    else:
        md = moteur_interne(doc, pages, sortie, args, rapport)
    md = nettoyer(md, len(pages))

    meta = doc.metadata or {}
    premier_h1 = re.search(r"^# (.+)$", md, re.M)
    titre = (meta.get("title") or "").strip() or (premier_h1.group(1) if premier_h1 else src.stem)
    titre = titre.replace('"', "'")
    entete = ["---", f'titre: "{titre}"']
    if (meta.get("author") or "").strip():
        entete.append(f'auteur: "{meta["author"].strip()}"')
    entete += [f'source: "{src.name}"', f"pages: {len(pages)}", f"converti_le: {date.today().isoformat()}", "---", ""]
    sortie.write_text("\n".join(entete) + md, encoding="utf-8")

    mots_src = sum(len(doc[p].get_text("text").split()) for p in pages)
    mots_md = len(re.sub(r"[#*`|>\-\[\]()!_]", " ", re.sub(r"\]\([^)]*\)", "]", md)).split())
    rapport.update({
        "sortie": str(sortie),
        "titres": len(re.findall(r"^#{1,6} ", md, re.M)),
        "tableaux": len(re.findall(r"^\|\s*:?-{3}", md, re.M)),
        "images": len(re.findall(r"^!\[", md, re.M)),
        "blocs_code": md.count("```") // 2,
        "mots_pdf": mots_src, "mots_md": mots_md,
        "couverture": round(mots_md / mots_src, 3) if mots_src > 50 else None})
    if rapport["couverture"] is not None and not 0.85 <= rapport["couverture"] <= 1.15:
        rapport["alerte"] = "Écart de volume de texte : comparer avec les pages rendues (--rendu-pages)."
    if args.rendu_pages:
        dossier_pages = sortie.parent / (sortie.stem + "_pages")
        dossier_pages.mkdir(parents=True, exist_ok=True)
        for p in plages(args.rendu_pages, doc.page_count):
            doc[p].get_pixmap(dpi=110).save(dossier_pages / f"page-{p + 1:03d}.png")
        rapport["pages_rendues"] = str(dossier_pages)
    return rapport


def blocs_en_elements(lignes, corps, niveaux, p, rapport):
    """Transforme les lignes d'un bloc en titres, listes, code et paragraphes."""
    out = []
    # 1. Code : lignes entièrement en police à chasse fixe
    if all(l["mono"] for l in lignes) and len(lignes) >= 1 and sum(len(l["texte"]) for l in lignes) > 0:
        x0 = min(l["bbox"].x0 for l in lignes)
        largeur_car = max(lignes[0]["taille"] * 0.6, 1)
        code = "\n".join(" " * int(round((l["bbox"].x0 - x0) / largeur_car)) + l["texte"].rstrip() for l in lignes)
        rapport["blocs_code"] += 1
        return [("code", code, p)]
    # 2. Titres : taille nettement supérieure au corps, ou ligne isolée en gras
    if all(l["taille"] in niveaux for l in lignes) and len(" ".join(l["texte"] for l in lignes).split()) <= 25:
        niveau = niveaux[lignes[0]["taille"]]
        rapport["titres"] += 1
        return [("titre", "#" * niveau + " " + " ".join(l["texte"].strip() for l in lignes), p)]
    if (len(lignes) == 1 and lignes[0]["gras"] and abs(lignes[0]["taille"] - corps) <= 1
            and len(lignes[0]["texte"].split()) <= 12 and not lignes[0]["texte"].rstrip().endswith((".", ",", ";"))
            and not lignes[0]["texte"].strip()[:1] in PUCES):
        rapport["titres"] += 1
        return [("titre", "#### " + lignes[0]["texte"].strip(), p)]
    # 3. Listes et paragraphes
    courant, type_courant, x_puce = "", None, None
    i = 0
    while i < len(lignes):
        l = lignes[i]
        brut = l["texte"].strip()
        enrichi = texte_enrichi(l["spans"]).strip()
        # puce seule sur sa ligne : on la colle à la ligne suivante
        if brut in PUCES and i + 1 < len(lignes):
            nxt = lignes[i + 1]
            brut = brut + " " + nxt["texte"].strip()
            enrichi = brut[:1] + " " + texte_enrichi(nxt["spans"]).strip()
            i += 1
        puce = l.get("puce") or (brut[:1] in PUCES and len(brut) > 1 and (brut[1:2] in (" ", "\t") or brut[:1] in "•●◦▪■►▶✓✔➢➤"))
        num = RE_NUM.match(brut)
        if puce or num:
            if courant:
                out.append((type_courant, courant, p))
            if puce:
                contenu = enrichi if l.get("puce") and brut[:1] not in PUCES else re.sub(r"^\**\s*[" + re.escape(PUCES) + r"]\s*\**\s*", "", enrichi)
                courant, type_courant = "- " + contenu, "liste"
            else:
                contenu = RE_NUM.sub("", enrichi, count=1) if RE_NUM.match(enrichi) else enrichi[len(num.group(0)):]
                marque = num.group(1)
                courant, type_courant = (f"{marque[:-1]}. " if marque[:-1].isdigit() else f"- {marque} ") + contenu, "liste"
            x_puce = l["bbox"].x0
        elif type_courant == "liste" and x_puce is not None and l["bbox"].x0 > x_puce + 2:
            courant = joindre(courant, enrichi)
        else:
            if type_courant == "liste":
                out.append(("liste", courant, p))
                courant, type_courant = "", None
            courant = joindre(courant, echapper(enrichi) if not courant else enrichi)
            type_courant = "para"
        i += 1
    if courant:
        out.append((type_courant, courant, p))
    return out


def assembler(elements, reunir):
    """Assemble les éléments ; recolle les paragraphes coupés par un saut de page."""
    res = []
    for typ, txt, p in elements:
        if (reunir and typ == "para" and res and res[-1][0] == "para"
                and not res[-1][1].rstrip().endswith(FIN_PHRASE) and txt[:1].islower()):
            res[-1] = ("para", joindre(res[-1][1], txt), p)
        elif typ == "titre" and res and res[-1][0] == "titre" and res[-1][2] == p and res[-1][1].split(" ")[0] == txt.split(" ")[0]:
            res[-1] = ("titre", res[-1][1] + " " + txt.split(" ", 1)[1], p)
        else:
            res.append((typ, txt, p))
    lignes = []
    for k, (typ, txt, p) in enumerate(res):
        if typ == "code":
            lignes += ["```", txt, "```", ""]
        elif typ == "liste":
            lignes.append(txt)
            suivant = res[k + 1][0] if k + 1 < len(res) else None
            if suivant != "liste":
                lignes.append("")
        else:
            lignes += [txt, ""]
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lignes))


def main():
    ap = argparse.ArgumentParser(description="PDF -> Markdown fidèle")
    ap.add_argument("pdf")
    ap.add_argument("-o", "--sortie")
    ap.add_argument("--pages", help="ex. 1-5,9 (défaut : tout)")
    ap.add_argument("--ocr", choices=["auto", "force", "non"], default="auto")
    ap.add_argument("--langue", default="fra+eng", help="langues Tesseract (défaut fra+eng)")
    ap.add_argument("--sans-images", action="store_true")
    ap.add_argument("--marqueurs-pages", action="store_true", help="insère <!-- page N -->")
    ap.add_argument("--pas-de-reunion", dest="reunir_pages", action="store_false",
                    help="ne pas recoller les paragraphes coupés entre deux pages")
    ap.add_argument("--rendu-pages", help="pages à rendre en PNG pour contrôle visuel, ex. 1,3")
    ap.add_argument("--moteur", choices=["auto", "layout", "interne"], default="auto",
                    help="layout = pymupdf4llm (meilleur sur tableaux/colonnes), interne = PyMuPDF seul")
    import contextlib
    try:
        pymupdf.set_messages(fd=2)          # messages internes de PyMuPDF vers stderr
    except Exception:
        pass
    with contextlib.redirect_stdout(sys.stderr):
        rapport = convertir(ap.parse_args())
    print(json.dumps(rapport, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
