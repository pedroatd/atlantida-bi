# documento/

Aquí va el **documento** de tu proyecto: `proyecto.pdf` y su fuente.

- El PDF es lo que se lee: cuenta el proyecto de principio a fin (qué preguntas responde, con qué
  datos, cómo los has procesado y qué has encontrado), con portada, índice, secciones numeradas y
  páginas numeradas. Lo que debe llevar cada apartado lo detalla el guion de la entrega.
- A su lado, la **fuente** con la que lo generas (Quarto, LaTeX, Word…): `proyecto.qmd`,
  `proyecto.tex`, `proyecto.docx`… Sin ella, `make comprobar` da un AVISO.
- Los dos, en seguimiento de git (`git add documento/`). Si tu `.gitignore` ignora los PDF, añade
  este con `git add -f documento/proyecto.pdf`.

`make comprobar SOLO=documentos` mira que haya un PDF de verdad (que empiece por `%PDF-`: un `.docx`
renombrado no vale) y su fuente al lado. Este `LEEME.md` no cuenta como fuente; cuando tengas el
documento, puedes quitarlo.
