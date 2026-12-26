# En seguimiento

Lista de emisoras que quieres vigilar aunque no las tengas. Código: `intelligence/watchlist.py`. Se ve al final de Portafolio; se agrega por
símbolo, con «Seguir» en la ficha de una acción o con la estrella del buscador de Técnico. No recomienda comprar.

* **Cierre y día**: último cierre guardado y su cambio contra la sesión anterior. Si entre los dos hay más de cinco días, no hay cifra.
* **Desde el máximo**: igual que en [`rango-de-precio.md`](rango-de-precio.md), con el cierre como precio.
* **Desde que la sigues**: último cierre contra el cierre vigente el día en que la agregaste, solo precio, sin dividendos. Aparece a partir de
  la siguiente sesión. Si el cierre de ese día es más de una semana anterior, no hay cifra.
* **Actualización**: al empezar a seguirla se traen sus cierres si están atrasados; después se descargan con los de tu cartera, una vez por
  sesión, al abrir Portafolio. Respeta los interruptores de Ajustes; si la descarga falla, la emisora se sigue igual. Si un cierre tiene más de una
  semana se dice cuál. Una emisora que la app no conoce se busca primero en Técnico, que carga su historial.
