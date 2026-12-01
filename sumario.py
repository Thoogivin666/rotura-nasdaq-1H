"""Sumario de las operaciones (rotura en 1H): equity, drawdown, ratios e histograma, en una página HTML independiente.

    python sumario.py [--fractal N] [--factor F] [--abrir]

Calcula las operaciones con las velas guardadas en MySQL (no descarga nada: ejecuta antes main.py si quieres datos nuevos) y escribe
en informes/:
    operaciones_15m.csv   una fila por operación (par, entrada, salida, SL, TP, resultado, pips...)
    sumario.html          página sin dependencias; filtros por par y por tipo (compra/venta)
"""
import argparse
import csv
import json
from datetime import datetime, timezone

import config
import db
from quant import stats, trades15, trail_1s

CARPETA = config.BASE_DIR / "informes"
HISTOGRAMA_PIPS = 25   # ancho de cada barra del histograma


def utc(t):
    return datetime.fromtimestamp(t, timezone.utc).strftime("%Y-%m-%d %H:%M")


def calcular(fractal_n, factor, trail=0.0, limite_pips=None, tf="H1"):
    """Operaciones de todos los instrumentos con pips con signo: ±distancia al SL (TP 1:1)."""
    todas = []
    ticks = trail_1s.cargar() if trail > 0 else {}   # resultados con velas de 1 s (velas1s_trail.py); sin ellos se usa el modelo de velas
    for i in config.INSTRUMENTS:
        symbol = i["symbol"]
        mult = config.pip_mult(symbol)
        for o in trades15.operaciones(db.cargar_velas(symbol, "H1"), db.cargar_velas(symbol, tf), fractal_n, config.ATR_PERIOD, factor, trail,
                                       None if limite_pips is None else (limite_pips or 0.1) / mult):
            reg = ticks.get(trail_1s.clave(symbol, tf, o["time"], o["venta"]))
            e = reg["r"].get(str(round(trail * 100))) if reg and abs(reg["sl"] - o["sl"]) < 1e-9 and abs(reg["entrada"] - o["entrada"]) < 1e-9 else None
            if e:
                o.update(resultado=e[0], salida=int(e[1]), salida_px=e[2])
            riesgo = abs(o["entrada"] - o["sl"]) * mult
            pips = 0.0 if o["salida_px"] is None else (o["entrada"] - o["salida_px"] if o["venta"] else o["salida_px"] - o["entrada"]) * mult
            todas.append(dict(par=symbol, tipo="venta" if o["venta"] else "compra", entrada_t=o["time"], salida_t=o["salida"],
                              entrada=o["entrada"], sl=o["sl"], tp=o["tp"], resultado=o["resultado"], pips=pips, riesgo=riesgo))
    todas.sort(key=lambda o: o["entrada_t"])
    return todas


def escribir_csv(ops, destino):
    with destino.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["par", "tipo", "entrada_utc", "salida_utc", "entrada", "sl", "tp", "resultado", "pips", "riesgo_pips", "duracion_horas"])
        for o in ops:
            w.writerow([o["par"], o["tipo"], utc(o["entrada_t"]), utc(o["salida_t"]), o["entrada"], o["sl"], round(o["tp"], 5), o["resultado"],
                        round(o["pips"], 1), round(o["riesgo"], 1), round((o["salida_t"] - o["entrada_t"]) / 3600, 1)])


def grupos(ops):
    """Métricas y curvas por (par, tipo); 'todos' agrupa. Las abiertas se dejan fuera del cálculo y se cuentan aparte."""
    resultado = {}
    for par in ["todos"] + [i["symbol"] for i in config.INSTRUMENTS]:
        for tipo in ("todos", "compra", "venta"):
            sel = [o for o in ops if (par == "todos" or o["par"] == par) and (tipo == "todos" or o["tipo"] == tipo)]
            cerradas = [o for o in sel if o["resultado"] != "abierta"]
            equity, dd = stats.curvas(cerradas)
            m = stats.metricas(cerradas)
            if m["n"]:
                m["abiertas"] = len(sel) - len(cerradas)
            resultado[f"{par}|{tipo}"] = dict(metricas=m, equity=equity, drawdown=dd, pips=[round(o["pips"], 1) for o in cerradas])
    return resultado


def main():
    opciones = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    opciones.add_argument("--tf", default="H1", choices=["H1"], help="temporalidad de entrada (por defecto H1: la ruptura se busca en las mismas velas que la recta)")
    opciones.add_argument("--fractal", type=int, default=config.FRACTAL_N, help=f"N de los fractales (por defecto {config.FRACTAL_N})")
    opciones.add_argument("--factor", type=float, default=config.ATR_MULTIPLIER, help=f"rango mínimo de la vela de ruptura en ATR (por defecto {config.ATR_MULTIPLIER})")
    opciones.add_argument("--trail", type=int, default=0, choices=range(0, 55, 5), metavar="{0,5,...,50}",
                          help="trail TP: al llegar al TP original no se cierra, se sigue el precio con este %% de la distancia del TP (0 = desactivado)")
    opciones.add_argument("--limite", type=int, default=None, choices=range(0, 505, 5), metavar="{0,5,...,500}",
                          help="límite SL/TP: distancia máxima del SL (y del TP, 1:1) a la entrada, en pips (0 = a 0,1 pip de la entrada; sin la opción, sin límite)")
    opciones.add_argument("--abrir", action="store_true", help="abrir el sumario en Edge")
    args = opciones.parse_args()

    db.abrir()
    ops = calcular(args.fractal, args.factor, args.trail / 100, args.limite, args.tf)
    CARPETA.mkdir(exist_ok=True)
    sufijo = "" if args.tf == "H1" else f"_{args.tf.lower().replace('m', '')}m"   # H1: sumario.html y operaciones_60m.csv; M15: sumario_15m.html y operaciones_15m.csv
    escribir_csv(ops, CARPETA / f"operaciones_{config.TIMEFRAME_SECONDS[args.tf] // 60}m.csv")
    datos = dict(grupos=grupos(ops), pares=[i["symbol"] for i in config.INSTRUMENTS], ancho_bin=HISTOGRAMA_PIPS,
                 parametros=dict(tf=config.TIMEFRAME_SECONDS[args.tf] // 60, fractal=args.fractal, factor=args.factor, atr=config.ATR_PERIOD, trail=args.trail, limite=args.limite),
                 generado=datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
                 operaciones=[dict(par=o["par"], tipo=o["tipo"], entrada=utc(o["entrada_t"]), salida=utc(o["salida_t"]), px=o["entrada"], sl=o["sl"],
                                   tp=o["tp"], resultado=o["resultado"], pips=round(o["pips"], 1)) for o in ops])
    pagina = (config.BASE_DIR / "informes" / "plantilla.html").read_text(encoding="utf-8")
    codigo = json.dumps(datos, allow_nan=False, separators=(",", ":")).replace("<", "\\u003c")
    destino = CARPETA / f"sumario{sufijo}.html"
    destino.write_text(pagina.replace("/*DATOS*/null", codigo), encoding="utf-8")
    m = datos["grupos"]["todos|todos"]["metricas"]
    print(f"{m['n']} operaciones: {m['ganadas']} TP / {m['perdidas']} SL, {m['pips_total']:+.1f} pips, drawdown máx. {m['max_dd']:.1f} pips")
    print(f"Sumario: {destino}\nOperaciones: {CARPETA / f'operaciones_{config.TIMEFRAME_SECONDS[args.tf] // 60}m.csv'}")
    if args.abrir:
        from utils.browser import open_in_edge
        open_in_edge(destino.resolve().as_uri())


if __name__ == "__main__":
    main()
