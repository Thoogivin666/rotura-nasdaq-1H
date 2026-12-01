"""Proyecto Takumi: descarga las velas de todos los instrumentos y temporalidades, calcula los indicadores, guarda las señales y abre el dashboard.

    python main.py                 descarga solo lo que falta o está caducado, calcula, guarda señales y arranca el servidor con el panel principal en Edge
                                   (gráfico y sumario de operaciones; sigue en marcha hasta Ctrl+C)
    python main.py --forzar        descarga todos los instrumentos aunque los datos estén al día
    python main.py --sin-descarga  usa las velas ya guardadas en MySQL
    python main.py --no-abrir      genera todo sin abrir el navegador
"""
import argparse
import json
from datetime import datetime, timezone

import config
import db
import signals
from datafeed import yahoo
from quant import minimum_test, trail_1s


def generar_dashboard(series):
    """Escribe frontend/dashboard.html con todas las series (instrumento x temporalidad) incrustadas.

    El dashboard calcula en el navegador los fractales, las rectas de tendencia y las rupturas fuertes: aquí solo van las velas.
    """
    datos = {f"{symbol}|{tf}": dict(bars=[[v["time"], v["open"], v["high"], v["low"], v["close"]] for v in velas])
             for (symbol, tf), velas in series.items()}
    payload = dict(instruments=config.INSTRUMENTS, timeframes=[t for t in config.TIMEFRAMES_VISTA if t["id"] in config.TF_SELECCIONABLES], symbol=config.SYMBOL, timeframe=config.TIMEFRAME,
                   atrPeriod=config.ATR_PERIOD, fractalN=config.FRACTAL_N, tickTrail=trail_1s.cargar(), atrMultiplier=config.ATR_MULTIPLIER,
                   visibleCandles=config.VISIBLE_CANDLES, series=datos,
                   generated=datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"))
    pagina = (config.FRONTEND_DIR / "index.html").read_text(encoding="utf-8")
    codigo = json.dumps(payload, allow_nan=False, separators=(",", ":")).replace("<", "\\u003c")
    pagina = pagina.replace("</head>", f"<script>window.TAKUMI_DATA = {codigo};</script></head>")
    destino = config.FRONTEND_DIR / "dashboard.html"
    destino.write_text(pagina, encoding="utf-8")
    return destino


def main():
    opciones = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    opciones.add_argument("--sin-descarga", action="store_true", help="usar las velas ya guardadas")
    opciones.add_argument("--forzar", action="store_true", help="descargar todo aunque los datos guardados estén al día")
    opciones.add_argument("--no-abrir", action="store_true", help="no abrir el navegador")
    args = opciones.parse_args()

    db.abrir()
    series = yahoo.cargar_todo() if args.sin_descarga else yahoo.obtener_todo(forzar=args.forzar)
    indices_por_serie = {}
    for (symbol, tf), velas in series.items():
        if tf not in config.TF_SENALES:
            continue
        indices = indices_por_serie[(symbol, tf)] = minimum_test.minimum_test(velas, config.ATR_PERIOD, config.ATR_MULTIPLIER, config.BODY_PERCENT)
        archivo = signals.guardar(minimum_test.NOMBRE, velas, indices, symbol, tf)
        print(f"{symbol} {tf}: {len(velas)} velas, {len(indices)} señales minimum_test -> {archivo}")
    pagina = generar_dashboard(series)
    print(f"Dashboard: {pagina}")
    if not args.no_abrir:
        import servidor
        servidor.servir()   # panel principal en http://127.0.0.1:8765 (bloquea hasta Ctrl+C)


if __name__ == "__main__":
    main()
