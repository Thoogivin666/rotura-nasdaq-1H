"""Baja velas de 1 s de Dukascopy y resuelve el trail TP (5 %, 10 %, 15 %...) de las operaciones del histórico.

    python velas1s_trail.py [--fractal 5 6] [--factor F] [--pct 5 10 15] [--limite N]

Resultados en data/trail_1s.json (los leen el sumario y el dashboard). Se puede interrumpir y volver a lanzar: las horas ya bajadas
están en data/velas1s/ y las operaciones ya resueltas se saltan.

Las velas H1 de MySQL de NQ y el índice Nasdaq 100 de Dukascopy (USATECH) no están en la misma escala (la razón entre ambas es constante dentro
de una hora y cambia con los años). Para cada operación se calcula esa razón con la vela H1 en que se toca el SL/TP y se aplica a las velas de 1 s.
"""
import argparse
import sys
import time

import config
import db
from datafeed import velas1s
from quant import trades15, trail_1s


def escala(symbol, h1_por_t, inicio):
    """Razón entre el precio de MySQL y el de Dukascopy en la hora `inicio` (o la primera siguiente con datos)."""
    for k in range(0, 48):
        hora = inicio // 3600 * 3600 + k * 3600
        v = h1_por_t.get(hora)
        if v is None:
            continue
        t, o, h, l, c = velas1s._hora(symbol, hora)
        if len(c):
            return v["close"] / c[-1]
    return None


def main():
    a = argparse.ArgumentParser()
    a.add_argument("--symbol", default="NQ")
    a.add_argument("--fractal", type=int, nargs="+", default=[5, 6])
    a.add_argument("--factor", type=float, default=config.ATR_MULTIPLIER)
    a.add_argument("--pct", type=int, nargs="+", default=[5, 10, 15])
    a.add_argument("--limite", type=int, default=None, help="solo las N primeras operaciones (para probar)")
    a = a.parse_args()
    h1 = db.cargar_velas(a.symbol, "H1")
    por_t = {v["time"]: v for v in h1}
    datos = trail_1s.cargar()
    ops = {}
    for n in a.fractal:
        for o in trades15.operaciones(h1, h1, n, config.ATR_PERIOD, a.factor):
            if o["resultado"] in ("TP", "SL"):
                ops[(o["time"], o["venta"], o["sl"])] = o
    ops = sorted(ops.values(), key=lambda o: o["time"])[:a.limite]
    print(f"{len(ops)} operaciones, márgenes {a.pct} %", flush=True)
    t0 = time.time()
    for i, o in enumerate(ops, 1):
        k = trail_1s.clave(a.symbol, "H1", o["time"], o["venta"])
        reg = datos.get(k)
        if reg and abs(reg["sl"] - o["sl"]) < 1e-9 and all(str(p) in reg["r"] for p in a.pct):
            continue
        r = escala(a.symbol, por_t, o["salida"])
        if r is None:
            print(f"[{i}/{len(ops)}] {k}: sin datos de 1 s para calcular la escala; se salta", flush=True)
            continue
        res = trail_1s.resolver(a.symbol, o, a.pct, escala=r)
        datos[k] = dict(sl=o["sl"], entrada=o["entrada"], escala=round(r, 6), r={**(reg["r"] if reg and abs(reg["sl"] - o["sl"]) < 1e-9 else {}), **{str(p): v for p, v in res.items()}})
        trail_1s.guardar(datos)
        print(f"[{i}/{len(ops)}] {k} escala {r:.4f} {o['resultado']} -> " + " ".join(f"{p}%:{res[p][0] if p in res else '?'}" for p in a.pct) + f"  ({time.time() - t0:.0f}s)", flush=True)


if __name__ == "__main__":
    sys.exit(main())
