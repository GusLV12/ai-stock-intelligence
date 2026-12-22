"""El trabajador de LightGBM contra un «boosting» por hojas escrito aquí desde cero: mismos árboles y puntajes."""

import pytest

from . import worker
from .features import FEATURES
from .test_worker import preparar, requiere_worker


def _mejor_corte(filas, x, resto, minimo, l2):
    total, n = sum(resto[i] for i in filas), len(filas)
    base, mejor = total**2 / (n + l2), (1e-12, None)
    for j in range(len(FEATURES)):
        orden = sorted(filas, key=lambda i: x[i][j])
        izquierda = 0.0
        for k in range(n - minimo):
            izquierda += resto[orden[k]]
            a, b = x[orden[k]][j], x[orden[k + 1]][j]
            if a == b or k + 1 < minimo:
                continue
            ganancia = izquierda**2 / (k + 1 + l2) + (total - izquierda) ** 2 / (n - k - 1 + l2) - base
            if ganancia > mejor[0] + 1e-12:
                mejor = (ganancia, (j, (a + b) / 2))
    return mejor


def _arbol(x, resto, hojas, minimo, l2):
    """Lista de hojas (camino, valor). Siempre divide la hoja con más ganancia."""
    nodos = [(list(range(len(x))), [])]
    cortes = [_mejor_corte(nodos[0][0], x, resto, minimo, l2)]
    while len(nodos) < hojas:
        k = max(range(len(nodos)), key=lambda i: cortes[i][0])
        if cortes[k][1] is None:
            break
        j, corte = cortes[k][1]
        filas, camino = nodos[k]
        nodos[k] = ([i for i in filas if x[i][j] <= corte], [*camino, (j, corte, True)])
        nodos.append(([i for i in filas if x[i][j] > corte], [*camino, (j, corte, False)]))
        cortes[k] = _mejor_corte(nodos[k][0], x, resto, minimo, l2)
        cortes.append(_mejor_corte(nodos[-1][0], x, resto, minimo, l2))
    return [(camino, sum(resto[i] for i in filas) / (len(filas) + l2)) for filas, camino in nodos]


def _valor(arbol, fila):
    for camino, valor in arbol:
        if all((fila[j] <= corte) == izquierda for j, corte, izquierda in camino):
            return valor
    raise AssertionError("fila sin hoja")


@requiere_worker
def test_lightgbm_coincide_con_un_calculo_aparte():
    seg = preparar()
    # Sin muestreo de factores no hay azar y el árbol queda determinado por los datos.
    res = worker.lightgbm_scores(
        seg["train"], seg["valid"], {"test": seg["test"]}, seed=1,
        params={"feature_fraction": 1.0, "learning_rate": 0.5},
    )  # fmt: skip
    p, arboles = res["params"], res["best_iteration"]
    assert 1 <= arboles <= 40
    usable = [r for r in seg["train"] if r["y_excess"] is not None]
    x, y = [[r["x"][k] for k in FEATURES] for r in usable], [r["y_excess"] for r in usable]
    prueba = [[r["x"][k] for k in FEATURES] for r in seg["test"]]
    media = sum(y) / len(y)
    ajuste, puntos = [media] * len(y), [media] * len(prueba)
    for _ in range(arboles):
        resto = [a - b for a, b in zip(y, ajuste, strict=True)]
        arbol = _arbol(x, resto, p["num_leaves"], p["min_data_in_leaf"], p["lambda_l2"])
        ajuste = [a + p["learning_rate"] * _valor(arbol, f) for a, f in zip(ajuste, x, strict=True)]
        puntos = [a + p["learning_rate"] * _valor(arbol, f) for a, f in zip(puntos, prueba, strict=True)]
    assert puntos == pytest.approx(res["predictions"]["test"], abs=1e-8)
