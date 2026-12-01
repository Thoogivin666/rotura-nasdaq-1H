"""Indicador minimum_test.

Hay señal en una vela cuando se cumplen a la vez estas cinco condiciones:

1. La vela anterior es bajista (cierra por debajo de su apertura).
2. La vela actual abre por debajo del cierre de la vela anterior.
3. La vela actual tiene un mínimo por debajo del mínimo de la vela anterior.
4. La vela actual cierra por encima del cierre de la vela anterior.
5. La vela actual cierra por debajo del 50% del cuerpo de la vela anterior (el punto medio entre su apertura y su cierre);
   el porcentaje es el parámetro `cuerpo` (0 = cierre de la bajista, 1 = su apertura).

6. (Opcional, ver config.ATR_PERIOD y config.ATR_MULTIPLIER) El rango de la vela anterior es al menos 1,2 veces
   el ATR: la media del rango verdadero de las N velas previas a ella.

La vela actual puede estar todavía en curso: entonces la señal se evalúa con lo que lleva hasta ahora
(su mínimo y su cierre provisional) y puede cambiar hasta que cierre.
"""

NOMBRE = "minimum_test"


def fraccion_cuerpo(anterior, actual):
    """Dónde cierra la vela actual dentro del cuerpo de la bajista anterior: 0 = en su cierre, 1 = en su apertura."""
    return (actual["close"] - anterior["close"]) / (anterior["open"] - anterior["close"])


def es_señal(anterior, actual, cuerpo=0.5):
    return (anterior["close"] < anterior["open"]
            and actual["open"] < anterior["close"]
            and actual["low"] < anterior["low"]
            and anterior["close"] < actual["close"]
            and fraccion_cuerpo(anterior, actual) < cuerpo)


def primer_cruce(velas, i, precio):
    """Índice de la primera vela posterior a la `i` cuyo rango (mínimo-máximo) contiene el precio; None si ninguna."""
    return next((j for j in range(i + 1, len(velas)) if velas[j]["low"] <= precio <= velas[j]["high"]), None)


def nivel_apertura(velas, i):
    """Take profit de la señal en la vela `i`: la apertura de la vela anterior (bajista).

    Devuelve (precio, indice_de_cruce). El cruce es la primera vela posterior a la de la señal que toca el precio
    (la propia vela de la señal no cuenta); es None si ninguna lo ha tocado todavía.
    """
    precio = velas[i - 1]["open"]
    return precio, primer_cruce(velas, i, precio)


def nivel_stop(velas, i, factor=1.0):
    """Stop loss de la señal en la vela `i`: por debajo del cierre de la vela alcista a `factor` veces la distancia
    hasta su mínimo (factor 1 = el mínimo de la vela alcista, 2 = el doble de distancia, de 1 a 2).

    Devuelve (precio, indice_de_cruce). El cruce es la primera vela posterior a la de la señal cuyo mínimo llega
    al stop (también si abre con hueco por debajo); None si ninguna.
    """
    cierre, minimo = velas[i]["close"], velas[i]["low"]
    precio = cierre - factor * (cierre - minimo)
    return precio, next((j for j in range(i + 1, len(velas)) if velas[j]["low"] <= precio), None)


def resultado(velas, i, factor=1.0):
    """'TP' si el take profit se toca antes que el stop, 'SL' si el stop se toca antes o en la misma vela
    (no se puede saber el orden dentro de una vela: se toma el caso desfavorable), None si ninguno se ha tocado aún."""
    tp, sl = nivel_apertura(velas, i)[1], nivel_stop(velas, i, factor)[1]
    if tp is None and sl is None:
        return None
    return "SL" if sl is not None and (tp is None or sl <= tp) else "TP"


def rango_verdadero(velas, j):
    """Rango verdadero de la vela j (la primera vela usa solo máximo - mínimo)."""
    v = velas[j]
    if j == 0:
        return v["high"] - v["low"]
    cierre = velas[j - 1]["close"]
    return max(v["high"] - v["low"], abs(v["high"] - cierre), abs(v["low"] - cierre))


def atr_previo(velas, j, periodo):
    """ATR simple: media del rango verdadero de las `periodo` velas anteriores a la vela j (sin incluirla).

    Es None si no hay `periodo` velas previas.
    """
    if j < periodo or periodo < 1:
        return None
    return sum(rango_verdadero(velas, k) for k in range(j - periodo, j)) / periodo


def es_bajista_alto_rango(velas, j, periodo_atr, factor_atr):
    """True si la vela j es bajista y su rango (máximo - mínimo) es al menos `factor_atr` veces el ATR de las N velas previas."""
    v = velas[j]
    if v["close"] >= v["open"]:
        return False
    atr = atr_previo(velas, j, periodo_atr)
    return atr is not None and v["high"] - v["low"] >= factor_atr * atr


def razon_rango(velas, j, periodo_atr):
    """Rango de la vela j dividido por su ATR previo; None si no es bajista o no hay ATR válido."""
    v = velas[j]
    if v["close"] >= v["open"]:
        return None
    atr = atr_previo(velas, j, periodo_atr)
    return (v["high"] - v["low"]) / atr if atr else None


def bajistas_alto_rango(velas, periodo_atr, factor_atr):
    """Índices de todas las velas bajistas de alto rango."""
    return [j for j in range(len(velas)) if es_bajista_alto_rango(velas, j, periodo_atr, factor_atr)]


def minimum_test(velas, periodo_atr=None, factor_atr=1.2, cuerpo=0.5):
    """Índices de las velas con señal. `velas` son dicts con open, high, low y close, de más antigua a más reciente.

    Con `periodo_atr` (N) se exige además que la vela bajista anterior sea de alto rango (ver es_bajista_alto_rango).
    """
    return [i for i in range(1, len(velas))
            if es_señal(velas[i - 1], velas[i], cuerpo)
            and (periodo_atr is None or es_bajista_alto_rango(velas, i - 1, periodo_atr, factor_atr))]
