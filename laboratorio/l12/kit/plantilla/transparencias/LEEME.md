# transparencias/

Aquí van las **transparencias** con las que presentas tu proyecto: `presentacion.pdf` y su
original.

- Las transparencias **cuentan** el proyecto, no lo documentan: piensa en una reunión con la
  dirección de tu organización. El titular de cada diapositiva es la conclusión, una idea por
  diapositiva y cifras con unidad y periodo (estructura orientativa en el guion de la entrega).
- A su lado, el **original** (Quarto, Beamer, PowerPoint, Impress…): `presentacion.qmd`,
  `presentacion.pptx`… Sin él, `make comprobar` da un AVISO.
- Los dos, en seguimiento de git (`git add transparencias/`).

`make comprobar SOLO=documentos` mira que haya un PDF de verdad (que empiece por `%PDF-`) y su
original al lado. Este `LEEME.md` no cuenta como original; cuando tengas las transparencias,
puedes quitarlo.
