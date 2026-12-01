"""SL, TP y trail TP resueltos con velas de 1 segundo.

Se bajan las velas de 1 s (datafeed.velas1s) desde la vela de 15m en que se toca por primera vez el SL o el TP y se avanza vela a vela
hasta que se resuelve (antes de esa vela no se ha tocado ni uno ni otro: no hace falta más precisión):
- SL: la primera vela cuyo mínimo (compra) o máximo (venta) toca el SL; si en la misma vela se toca también el TP, cuenta el SL.
- TP sin trail: la primera vela que toca el TP.
- Trail TP (margen = pct % de la distancia del TP original): al tocar el TP no se cierra; el SL sigue al mejor precio con ese margen
  (compra: máximo - margen; venta: mínimo + margen). Se mira primero el stop de la vela anterior (con hueco se sale a la apertura), después
  se sube con el nuevo extremo y, si la vela cierra más allá del nuevo stop, se sale en él (misma regla que quant/trades15.simular).
Con velas de 1 s esa suposición sobre el orden del precio dentro de la vela casi no influye (ver comparación con ticks).

El resultado de cada operación para cada margen se guarda en data/trail_1s.json, que leen el dashboard y el sumario.
"""
import json
import time

import numpy as np

import config
from datafeed import velas1s

ARCHIVO = config.DATA_DIR / "trail_1s.json"
PORCENTAJES = list(range(5, 55, 5))
TRAMOS_H = [4, 8, 16, 32, 64, 128]   # horas que se piden cada vez hasta resolver todos los márgenes
MAX_DIAS = 30


def clave(symbol, tf, tiempo, venta):
    return f"{symbol}|{tf}|{int(tiempo)}|{'V' if venta else 'C'}"


def evaluar(t, o, h, l, c, venta, sl, tp, margen, tramo=900):
    """Resuelve una operación con las velas (t, o, h, l, c) desde su entrada.

    Devuelve None si aún no se puede decidir (faltan velas) o (resultado, tiempo_salida, precio_salida, camino): resultado 'SL' o 'TP';
    camino = [[inicio de tramo de `tramo` segundos, SL del trail al final del tramo], ...]. Para una venta se invierten los precios."""
    if venta:
        o, h, l, c, sl, tp = -o, -l, -h, -c, -sl, -tp
    i_sl, i_tp = np.flatnonzero(l <= sl), np.flatnonzero(h >= tp)
    i_sl, i_tp = (i_sl[0] if len(i_sl) else None), (i_tp[0] if len(i_tp) else None)
    signo = -1.0 if venta else 1.0
    if i_sl is not None and (i_tp is None or i_sl <= i_tp):   # en la misma vela cuenta el SL
        return "SL", float(t[i_sl]), signo * sl, []
    if i_tp is None:
        return None
    if not margen:
        return "TP", float(t[i_tp]), signo * tp, []
    mejor = np.maximum.accumulate(h[i_tp:])
    stop = mejor - margen
    golpe_previo = np.r_[False, l[i_tp + 1:] <= stop[:-1]]   # el stop de la vela anterior se mira primero
    golpe_cierre = c[i_tp:] <= stop                          # y después, con el nuevo extremo, el cierre
    golpes = np.flatnonzero(golpe_previo | golpe_cierre)
    if not len(golpes):
        return None
    j = int(golpes[0])
    px = min(stop[j - 1], o[i_tp + j]) if golpe_previo[j] else stop[j]
    tt, ss = t[i_tp:i_tp + j + 1], stop[:j + 1]
    cubo = (tt // tramo).astype(np.int64)
    ultimos = np.flatnonzero(np.r_[cubo[1:] != cubo[:-1], True])
    camino = [[int(cubo[i] * tramo), float(signo * ss[i])] for i in ultimos]
    return "TP", float(tt[j]), float(signo * px), camino


def resolver(symbol, op, porcentajes=PORCENTAJES, tramo=900, escala=1.0):
    """{pct: [resultado, tiempo_salida, precio_salida, camino]} de la operación `op` (dict de trades15.simular) para cada margen.

    Baja las velas de 1 s por tramos crecientes, hasta resolver todos los márgenes, desde la vela fina (15m o 5m) en que el modelo de velas toca por
    primera vez el SL o el TP (op["salida"]): hasta ahí no hace falta más precisión, porque ni el SL ni el TP se han tocado.
    `escala` multiplica los precios de las velas de 1 s (la serie de Dukascopy no está en la misma escala que las velas H1 de MySQL)."""
    inicio = op["salida"]
    limite = min(time.time(), inicio + MAX_DIAS * 86400)
    dist = abs(op["tp"] - op["entrada"])
    res, pendientes, hasta = {}, set(porcentajes), inicio
    cols = [np.empty(0)] * 5
    for h in TRAMOS_H:
        if not pendientes or hasta >= limite:
            break
        nuevo = min(hasta + h * 3600, limite)
        parte = velas1s.velas_1s(symbol, hasta, nuevo)
        parte = (parte[0],) + tuple(x * escala for x in parte[1:])
        cols, hasta = [np.concatenate([a, b]) for a, b in zip(cols, parte)], nuevo
        for pct in sorted(pendientes):
            r = evaluar(*cols, op["venta"], op["sl"], op["tp"], pct / 100 * dist, tramo)
            if r is not None:
                res[pct] = list(r)
                pendientes.discard(pct)
    for pct in pendientes:   # el trail sigue abierto al acabar los datos: se marca con la última vela si el TP llegó a tocarse
        t, o, h, l, c = cols
        if len(c) and (np.any(l <= op["tp"]) if op["venta"] else np.any(h >= op["tp"])):
            res[pct] = ["TP", float(t[-1]), float(c[-1]), []]
    return res


def cargar():
    return json.loads(ARCHIVO.read_text(encoding="utf-8")) if ARCHIVO.is_file() else {}


def guardar(datos):
    ARCHIVO.write_text(json.dumps(datos, separators=(",", ":")), encoding="utf-8")
