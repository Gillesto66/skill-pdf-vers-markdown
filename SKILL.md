---
name: pdf-vers-markdown
description: Lit un PDF (texte, mis en page ou scanné) et le transcrit fidèlement en fichier Markdown (.md) propre — titres hiérarchisés, paragraphes recollés, listes, tableaux, blocs de code, liens, images et figures extraites, pages scannées passées à l'OCR ou transcrites visuellement — puis vérifie la transcription page par page contre le rendu du PDF. À utiliser pour toute conversion PDF vers Markdown, extraction du contenu d'un PDF dans un .md, ou préparation d'un PDF pour un autre traitement (résumé, PowerPoint, base documentaire).
when_to_use: Déclencheurs typiques — transcrire un PDF, convertir PDF en Markdown, PDF vers .md, extraire le texte d'un PDF, récupérer les tableaux d'un PDF, numériser un document scanné, OCR, rendre un PDF éditable, préparer un PDF pour une présentation
---

# PDF → Markdown fidèle

Objectif : un `.md` qui contient **tout le texte du PDF, dans l'ordre de lecture, avec sa structure**, et rien d'inventé. On ne résume pas, on ne reformule pas, on ne corrige pas le fond (sauf demande explicite). Le script fait 90 % du travail ; la vérification visuelle fait les 10 % qui comptent.

## 1. Préparer
- Dépendances (une seule fois) : `pip install pymupdf pymupdf4llm`. Sous Windows, ajouter `--user` si besoin.
- OCR des pages scannées (facultatif) : Tesseract avec la langue française. Sous Windows : `winget install UB-Mannheim.TesseractOCR`, cocher « French » dans l'installateur, ajouter `C:\Program Files\Tesseract-OCR` au PATH. Sans Tesseract, les pages scannées sont rendues en images et **transcrites visuellement** (étape 4).
- PDF protégé par mot de passe : demander le mot de passe ou un PDF déverrouillé ; ne jamais tenter de contourner une protection.

## 2. Convertir
```
python scripts/pdf_vers_md.py document.pdf --rendu-pages 1,5,12
```
Le script se trouve dans le dossier de ce skill (`~/.claude/skills/pdf-vers-markdown/scripts/`). Il produit :
- `document.md` (avec un en-tête YAML : titre, auteur, source, pages, date) ;
- `document_images/` (images et figures vectorielles rendues en PNG, référencées dans le .md) ;
- `document_pages/` (pages rendues en PNG pour le contrôle, et pages scannées à transcrire) ;
- un **rapport JSON** sur la sortie standard : moteur utilisé, nombre de titres, tableaux, images, blocs de code, pages OCR, pages à transcrire, et **couverture** (mots du .md ÷ mots du PDF).

Options utiles : `-o sortie.md`, `--pages 1-20` (gros documents : traiter par tranches de 30 à 50 pages, puis concaténer), `--ocr force|non`, `--langue fra+eng`, `--marqueurs-pages` (insère `<!-- page N -->`, pratique pour citer ou relire), `--sans-images`, `--moteur interne` (léger, sans pymupdf4llm).

Moteurs : `layout` (pymupdf4llm, choisi automatiquement s'il est installé) est le meilleur sur les tableaux, les colonnes et les encadrés. `interne` (PyMuPDF seul) est plus léger et sert de secours.

**Sans le script** (environnement où il n'est pas disponible) : extraire le texte avec ce qui existe (`pdftotext -layout`, `pypdf`, ou lecture directe du PDF), puis appliquer les étapes 3 à 5 à la main. Les règles de sortie restent les mêmes.

## 3. Lire le rapport, puis contrôler visuellement
1. **Couverture** entre 0,9 et 1,1 : normal. En dessous de 0,85 : du texte manque (images de texte, encadrés, pages scannées) → contrôler ces pages. Au-dessus de 1,15 : doublons possibles (texte d'images, en-têtes non retirés).
2. Rendre et **regarder** (outil Read sur les PNG de `document_pages/`) au minimum : la première page, chaque page qui contient un tableau, une figure, des formules ou plusieurs colonnes, et un échantillon d'une page sur dix. Pour un document court (≤ 10 pages), contrôler toutes les pages.
3. Comparer chaque page rendue avec la section correspondante du `.md` et corriger directement dans le `.md`.

## 4. Corrections à faire systématiquement
| Point | Règle |
|---|---|
| Titres | Un seul `#` (titre du document), puis `##`, `###`… sans sauter de niveau. Un numéro de section reste dans le titre (`## 2.1 Méthode`). Supprimer les faux titres (numéros d'étape isolés, étiquettes décoratives). |
| Paragraphes | Un paragraphe = un bloc. Recoller les phrases coupées par un saut de page ou de colonne ; supprimer les césures (`infor-mation`). |
| En-têtes, pieds, numéros de page | Supprimés. Garder une seule fois une information utile (ex. référence du document) dans l'en-tête YAML. |
| Listes | `-` pour les puces, `1.` pour les listes numérotées, indentation de 2 espaces pour les sous-niveaux. Retirer les puces parasites de l'OCR (`¢`, `e`, `©`). |
| Tableaux | Tableau Markdown avec une ligne d'en-tête et sa ligne de séparation `---`. Si le tableau a des cellules fusionnées ou du texte long, le reconstruire depuis l'image de la page ; s'il reste illisible en Markdown, utiliser un tableau HTML simple. Une cellule vide dans le PDF reste vide : ne jamais la remplir par déduction. |
| Chiffres | Recopiés à l'identique (séparateurs, unités, signes, décimales). C'est le point le plus contrôlé. |
| Formules | En LaTeX : `$...$` en ligne, `$$...$$` en bloc, vérifiées sur l'image. |
| Notes de bas de page | Appel `[^1]` dans le texte, note `[^1]: …` en fin de section ou de document. |
| Figures | `![Légende réelle de la figure](document_images/…)` ; si pas de légende, une description courte et factuelle. Une figure purement décorative (fond, filet) est supprimée. |
| Code, commandes | Bloc ` ``` ` avec l'indentation d'origine. |
| Liens | `[texte](url)` ; vérifier qu'aucune URL n'a été tronquée (`https:-/` → `https://`). |
| Mise en avant | `**gras**` et `_italique_` seulement là où le PDF les montre ; pas de gras décoratif ajouté. |
| OCR | Vérifier les confusions classiques : `l/1/I`, `O/0`, `rn/m`, accents perdus (`a` pour `à`), guillemets, espaces avant `: ; ? !`. |

## 5. Pages scannées sans OCR (transcription visuelle)
Le `.md` contient `<!-- PAGE N SCANNÉE : à transcrire visuellement depuis document_pages/page-00N.png -->`. Pour chaque marqueur :
1. Lire l'image avec l'outil Read (zoomer en recadrant si le texte est petit : `pymupdf` `get_pixmap(dpi=200, clip=…)`).
2. Transcrire mot à mot, dans l'ordre de lecture, avec la même structure Markdown.
3. Ce qui est illisible devient `[illisible]` ; un mot incertain est suivi de `[?]`. **Ne jamais deviner un chiffre.**
4. Remplacer le marqueur par la transcription.

## 6. Livrer
- Le `.md` final et son dossier `_images/` (à garder ensemble : les chemins sont relatifs).
- En 3 à 5 lignes : nombre de pages, ce qui a été vérifié visuellement, les points incertains restants (avec la page), et ce qui n'a pas pu être transcrit.
- Ne pas laisser de marqueur `<!-- PAGE … SCANNÉE -->` ni de `[?]` sans le signaler.

## À savoir
- PyMuPDF et pymupdf4llm sont sous licence AGPL : libres pour un usage interne. Pour les intégrer dans un logiciel vendu, une licence commerciale Artifex est nécessaire.
- Un PDF « imprimé en image » depuis un scanner ou un téléphone donne de meilleurs résultats d'OCR à 300 dpi et bien redressé ; signaler à l'utilisateur une page floue plutôt que d'en inventer le contenu.
- Pour transformer ensuite le `.md` en présentation, enchaîner avec le skill `markdown-vers-powerpoint`.
