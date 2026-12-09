# PDF vers Markdown — skill pour Claude Code

> Un PDF (texte, mis en page ou scanné) transcrit fidèlement en Markdown : titres, tableaux, images, OCR, puis vérification page par page.

Lit un PDF (texte, mis en page ou scanné) et le transcrit fidèlement en fichier Markdown (.md) propre — titres hiérarchisés, paragraphes recollés, listes, tableaux, blocs de code, liens, images et figures extraites, pages scannées passées à l'OCR ou transcrites visuellement — puis vérifie la transcription page par page contre le rendu du PDF. À utiliser pour toute conversion PDF vers Markdown, extraction du contenu d'un PDF dans un .md, ou préparation d'un PDF pour un autre traitement (résumé, PowerPoint, base documentaire).

Une skill est un dossier avec un fichier `SKILL.md` que Claude Code charge tout seul quand votre demande correspond à sa description (ou quand vous tapez `/pdf-vers-markdown`). Celle-ci fait partie des skills que j'utilise tous les jours ; elles sont présentées dans mon manuel gratuit **« Claude Code, l'atelier bien réglé »**, dans la [Bibliothèque de mon portfolio](https://gillesportefolio.vercel.app/bibliotheques).

## Installer

Le dossier de la skill doit s'appeler `pdf-vers-markdown` :

```powershell
# Windows (PowerShell)
git clone https://github.com/Gillesto66/skill-pdf-vers-markdown "$env:USERPROFILE\.claude\skills\pdf-vers-markdown"
```

```bash
# macOS / Linux
git clone https://github.com/Gillesto66/skill-pdf-vers-markdown ~/.claude/skills/pdf-vers-markdown
```

Dans une session déjà ouverte, tapez `/reload-skills` ; sinon redémarrez Claude Code. `/skills` doit maintenant lister `pdf-vers-markdown`.

Pour un seul projet, clonez-la plutôt dans `.claude/skills/pdf-vers-markdown` à la racine du projet (et versionnez-la avec lui).

## Dépendances

`pip install pymupdf pymupdf4llm` ; OCR facultatif : Tesseract avec la langue française. PyMuPDF est sous licence AGPL (libre pour un usage interne).

## Exemple de demande

```
Transcris rapport-annuel.pdf en Markdown, avec les tableaux, et dis-moi ce que tu n'as pas pu lire.
```

## Contenu

```
  SKILL.md
  scripts/pdf_vers_md.py
  README.md
  LICENSE
```

## Licence

MIT, © 2026 Gilles MEDENOU. Signalez un problème ou proposez une amélioration dans les *issues* du dépôt.
