# Entrega de ejemplo: Atlántida Hoteles

Es la entrega del proyecto final (laboratorio L12) hecha sobre el caso del libro, para que veas
una entrega completa que pasa el comprobador del kit. No es un proyecto que copiar: el tuyo es tu
propio caso, con tus datos.

## Qué hay

- `entrega.yml`: dónde está cada pieza y las cuatro preguntas (P1–P4), una por objetivo, con su
  trazabilidad, su respuesta y su evidencia.
- `proyecto.yml` y `docs/definicion.md`: la ficha del laboratorio L0 y el enlace al documento de
  definición de Atlántida.
- `definicion/definicion.yml`: la definición de Atlántida, que `make ejemplo` copia de tu clon de
  la plataforma.
- `documento/` y `transparencias/`: los dos PDF del libro, que `make ejemplo` descarga.
- `resultados/evaluacion.yml`: la acción que propone el ejemplo (A8) y su evaluación, ilustrativa.
- `fuentes/LEEME.md`: de dónde salen los datos originales, con su licencia.

El código (carga, transformación y orquestación) es el de tu clon de la plataforma: en
`entrega.yml` son piezas externas, que el kit no comprueba.

`sinteticos: null`: el ejemplo no trae datos sintéticos propios, así que no hay un
`verdad.json` con el que comparar; la evaluación se juzga por su método y sus comprobaciones.

## Requisitos

- El kit del L12, en `laboratorios/l12-kit` de tu proyecto, y el del L0 a su lado.
- Tu clon de la plataforma (`atlantida-bi`), con su definición en `platform/definicion/`.
- `uv`, `git`, `make` y `curl`.

## Cómo reproducirlo

```bash
# en laboratorios/l12-kit/
make ejemplo
make comprobar ENTREGA=../../../ejemplo-atlantida
```

## Cifras de control

Del año base, en la cadena completa (extracto del libro): 492 744 noches vendidas y un ingreso de
habitaciones de 50 387 685,25 €. Si tu almacén da otras cifras para el año base, revisa la carga
antes de medir nada.
