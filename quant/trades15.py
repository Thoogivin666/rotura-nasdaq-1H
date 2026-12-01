"""Operaciones de 15m sobre rectas de tendencia de H1 (misma lógica que la vista 15m del dashboard, frontend/dashboard.js).

1. Fractales de H1 unidos en zigzag (máximo/mínimo que supera a los N anteriores; dos del mismo tipo seguidos se funden en el más extremo).
2. Rectas de tendencia sobre esos fractales (verde: máximos descendentes, roja: mínimos ascendentes), válidas si ninguna mecha las corta
   más de TREND_CUT_ATR ATR y pasan a menos de TREND_TOUCH_ATR ATR de al menos TREND_MIN_TOUCHES fractales.
3. Se proyectan sobre las velas de 15m: entrada al CIERRE de la primera vela de 15m que, desde el último toque de la recta hasta la vela H1
   que la mata, la cierra al otro lado (abriendo del lado de la tendencia) con rango >= factor x ATR(15m).
4. SL en el extremo del vector anterior (último mínimo del zigzag H1 en una compra, último máximo en una venta); TP a la misma distancia.
   Si SL y TP caen en la misma vela, cuenta el SL.
"""
import math

import numpy as np

TREND_TOUCH_ATR, TREND_CUT_ATR, TREND_MIN_TOUCHES, TREND_EXTEND = 0.25, 0.45, 3, 0.3
TREND_PIVOT_REACH, TREND_MAX_SPAN = 40, 800


def atr_series(velas, n):
    """ATR simple de las n velas previas a cada vela (0 donde no hay n velas previas)."""
    tr = np.empty(len(velas))
    for k, v in enumerate(velas):
        tr[k] = v["high"] - v["low"] if k == 0 else max(v["high"] - v["low"], abs(v["high"] - velas[k - 1]["close"]), abs(v["low"] - velas[k - 1]["close"]))
    atr = np.zeros(len(velas))
    if len(velas) > n:
        suma = np.concatenate(([0.0], np.cumsum(tr)))
        atr[n:] = (suma[n:-1] - suma[:len(velas) - n]) / n
    return atr


def pivotes(velas, n):
    """Zigzag de fractales: (pivotes, historial). El historial guarda, tras cada fractal, el máximo y el mínimo vigentes del zigzag."""
    piv, hist = [], []

    def push(tiempo, valor, alto):
        if piv and piv[-1]["alto"] == alto:
            if valor > piv[-1]["valor"] if alto else valor < piv[-1]["valor"]:
                piv[-1]["tiempo"], piv[-1]["valor"] = tiempo, valor
        else:
            piv.append(dict(tiempo=tiempo, valor=valor, alto=alto))
        a, b = piv[-1], piv[-2] if len(piv) > 1 else None
        hist.append((tiempo, a["valor"] if a["alto"] else (b["valor"] if b else None), (b["valor"] if b else None) if a["alto"] else a["valor"], a["alto"]))

    for i in range(n, len(velas)):
        b = velas[i]
        up = all(velas[k]["high"] < b["high"] for k in range(i - n, i))
        down = all(velas[k]["low"] > b["low"] for k in range(i - n, i))
        if up and down:
            if b["close"] >= b["open"]:
                push(b["time"], b["low"], False); push(b["time"], b["high"], True)
            else:
                push(b["time"], b["high"], True); push(b["time"], b["low"], False)
        elif up:
            push(b["time"], b["high"], True)
        elif down:
            push(b["time"], b["low"], False)
    return piv, hist


def rectas(velas, atr, piv, bajo):
    """Rectas de tendencia de un tipo (bajo=True: roja, sobre mínimos; bajo=False: verde, sobre máximos) sin solapes."""
    n = len(velas)
    idx = {v["time"]: i for i, v in enumerate(velas)}
    pts = [(idx[p["tiempo"]], p["valor"]) for p in piv if p["alto"] != bajo]
    ext = np.array([v["low"] if bajo else v["high"] for v in velas])
    cands = []
    for i, (ax, ay) in enumerate(pts):
        best = None
        for j in range(i + 1, min(i + 1 + TREND_PIVOT_REACH, len(pts))):
            bx, by = pts[j]
            pend = (by - ay) / (bx - ax)
            if (pend <= 0) if bajo else (pend >= 0):
                continue
            stop = min(n, ax + TREND_MAX_SPAN)
            xs = np.arange(ax + 1, stop)
            d = ext[ax + 1:stop] - (ay + pend * (xs - ax))
            a = atr[ax + 1:stop]
            corte = (a > 0) & ((d < -TREND_CUT_ATR * a) if bajo else (d > TREND_CUT_ATR * a))
            death = int(xs[np.argmax(corte)]) if corte.any() else -1
            if death != -1 and death <= bx:
                continue
            lim = death if death != -1 else stop
            toques, ultimo = 0, ax
            for k in range(i, len(pts)):
                px, pv = pts[k]
                if px >= lim:
                    break
                tol = atr[px] or abs(pv) * 0.006
                if abs(pv - (ay + pend * (px - ax))) <= TREND_TOUCH_ATR * tol:
                    toques += 1
                    ultimo = px
            if toques < TREND_MIN_TOUCHES:
                continue
            fin = death if death != -1 else min(n - 1, stop - 1, ultimo + max(1, math.floor((ultimo - ax) * TREND_EXTEND + 0.5)))
            if best is None or toques > best["toques"] or (toques == best["toques"] and fin - ax > best["fin"] - best["ax"]):
                best = dict(ax=ax, ay=ay, pend=pend, fin=fin, toques=toques, death=death, ultimo=ultimo)
        if best:
            cands.append(best)
    # Conjunto de rectas sin solapes con más fractales tocados (programación dinámica de intervalos con peso).
    cands.sort(key=lambda c: c["fin"])
    m = len(cands)
    fines = [c["fin"] for c in cands]
    prev = [-1] * m
    for i in range(m):
        lo, hi, r = 0, i - 1, -1
        while lo <= hi:
            mid = (lo + hi) >> 1
            if fines[mid] <= cands[i]["ax"]:
                r, lo = mid, mid + 1
            else:
                hi = mid - 1
        prev[i] = r
    dp = [0.0] * (m + 1)
    for i in range(m):
        dp[i + 1] = max(dp[i], cands[i]["toques"] + dp[prev[i] + 1])
    out, i = [], m
    while i > 0:
        if dp[i] == dp[i - 1]:
            i -= 1
        else:
            out.append(cands[i - 1])
            i = prev[i - 1] + 1
    return out[::-1]


def operaciones(h1, m15, fractal_n=5, periodo_atr=14, factor=1.2, trail=0.0, limite=None, h1_en_curso=False):
    """Operaciones de 15m (lista de dicts, por orden de entrada) con las rectas de `h1`. `h1` y `m15` son listas de velas.

    `trail` (0 = desactivado, p. ej. 0.10 = 10 %) y `limite` (distancia máxima del SL a la entrada, en unidades de precio; None = sin límite): ver simular."""
    t0, tn = m15[0]["time"], m15[-1]["time"]
    atr_h, atr15 = atr_series(h1, periodo_atr), atr_series(m15, periodo_atr)
    piv, hist = pivotes(h1, fractal_n)
    tiempos_h1 = np.array([v["time"] for v in h1])
    tiempos15 = np.array([v["time"] for v in m15])
    hist_t = np.array([h[0] for h in hist])

    def h1x(t):   # índice H1 fraccionario de un instante
        r = int(np.searchsorted(tiempos_h1, t, side="right")) - 1
        return -1 if r < 0 else r + min(0.999, (t - h1[r]["time"]) / 3600)

    def extremo_previo(t, venta):   # extremo del vector anterior, con la vela H1 ya cerrada
        r = int(np.searchsorted(hist_t, t - 3600, side="right")) - 1
        if r < 0:
            return None
        base = hist[r][1] if venta else hist[r][2]
        if not h1_en_curso:
            return base
        # Variante: también cuenta la H1 en curso (la que contiene la entrada) si, con lo que lleva, ya es un fractal.
        ini = int(t) // 3600 * 3600
        c = int(np.searchsorted(tiempos_h1, ini, side="left"))
        if c < fractal_n or c >= len(h1) or h1[c]["time"] != ini:
            return base
        k0, k1 = int(np.searchsorted(tiempos15, ini, side="left")), int(np.searchsorted(tiempos15, t, side="right"))
        tramo = m15[k0:k1]
        if not tramo:
            return base
        if venta:
            parcial = max(v["high"] for v in tramo)
            if not all(h1[k]["high"] < parcial for k in range(c - fractal_n, c)):
                return base
            return parcial if not hist[r][3] else max(base, parcial)
        parcial = min(v["low"] for v in tramo)
        if not all(h1[k]["low"] > parcial for k in range(c - fractal_n, c)):
            return base
        return parcial if hist[r][3] else min(base, parcial)

    ops = []
    for venta in (True, False):
        for l in rectas(h1, atr_h, piv, venta):
            t_fin = h1[l["fin"]]["time"] + 3600
            if t_fin <= t0 or h1[l["ax"]]["time"] > tn:
                continue
            i0 = int(np.searchsorted(tiempos15, h1[l["ax"]]["time"], side="left"))
            i1 = int(np.searchsorted(tiempos15, t_fin, side="left")) - 1
            if i1 < i0:
                continue
            k0 = int(np.searchsorted(tiempos15, h1[min(l["ultimo"] + 1, len(h1) - 1)]["time"], side="left"))
            for k in range(k0, i1 + 1):
                b = m15[k]
                x = h1x(b["time"])
                if l["death"] != -1 and x >= l["death"] + 1:
                    break
                v = l["ay"] + l["pend"] * (x - l["ax"])
                if not atr15[k]:
                    continue
                cruza = (b["open"] >= v and b["close"] < v) if venta else (b["open"] <= v and b["close"] > v)
                if cruza and b["high"] - b["low"] >= factor * atr15[k] - 1e-9:
                    ops.append(simular(m15, k, venta, extremo_previo(b["time"], venta), trail, limite))
                    break
    ops.sort(key=lambda o: o["time"])
    return [o for o in ops if o["resultado"] is not None]


def simular(m15, k, venta, sl, trail=0.0, limite=None):
    """Entra al cierre de la vela k; TP a la misma distancia del SL. resultado: 'TP', 'SL' o 'abierta' (None si no hay SL válido).

    Con `trail` > 0, al tocar el TP original no se cierra: se sigue el mejor precio con un margen de trail x la distancia del TP
    original y se sale cuando el precio retrocede ese margen. Dentro de una vela no se conoce el orden del precio: se mira primero el
    stop de la vela anterior (con hueco se sale a la apertura) y después se sube con el nuevo extremo; si la vela cierra más allá del
    nuevo stop, se sale en él. En la misma vela que SL y TP cuenta el SL. `salida_px` es el precio de salida."""
    b = m15[k]
    entrada = b["close"]
    op = dict(time=b["time"], venta=venta, entrada=entrada, sl=sl, tp=None, resultado=None, salida=None, salida_px=None)
    if sl is None or (sl <= entrada if venta else sl >= entrada):
        return op
    if limite is not None and abs(entrada - sl) > limite:   # límite SL/TP: el SL se acerca a esa distancia y el TP queda a la misma
        sl = op["sl"] = entrada + limite if venta else entrada - limite
    op["tp"] = tp = entrada + (entrada - sl)
    margen = trail * abs(tp - entrada)
    mejor = None

    def cerrar(j, resultado, precio):
        op["resultado"], op["salida"], op["salida_px"] = resultado, m15[j]["time"], precio
        return op

    for j in range(k + 1, len(m15)):
        c = m15[j]
        if mejor is None:
            toca_sl = c["high"] >= sl if venta else c["low"] <= sl
            toca_tp = c["low"] <= tp if venta else c["high"] >= tp
            if toca_sl:
                return cerrar(j, "SL", sl)
            if not toca_tp:
                continue
            if not margen:
                return cerrar(j, "TP", tp)
            mejor = c["low"] if venta else c["high"]   # el trail se activa en esta vela
        else:
            stop = mejor + margen if venta else mejor - margen
            if (c["high"] >= stop) if venta else (c["low"] <= stop):
                return cerrar(j, "TP", max(stop, c["open"]) if venta else min(stop, c["open"]))
            mejor = min(mejor, c["low"]) if venta else max(mejor, c["high"])
        stop = mejor + margen if venta else mejor - margen
        if (c["close"] >= stop) if venta else (c["close"] <= stop):
            return cerrar(j, "TP", stop)
    if mejor is not None:   # trail aún abierto
        return cerrar(len(m15) - 1, "TP", m15[-1]["close"])
    op["resultado"], op["salida"] = "abierta", m15[-1]["time"]
    return op
