"""Importa a MySQL velas exportadas desde NinjaTrader 8 (Historical Data > Export).

    python importar_ninja.py data/NQ_60m.txt                      # H1, NQ: solo rellena hacia atrás (antes de lo que ya hay)
    python importar_ninja.py data/NQ_60m.txt --tf H1
    python importar_ninja.py data/NQ_15m.txt --simular            # no escribe nada, solo cuenta
    python importar_ninja.py data/NQ_15m.txt --sobrescribir       # también pisa las velas que ya existen

Formato de NinjaTrader: «yyyyMMdd HHmmss;Open;High;Low;Close;Volume», hora UTC y marca de FIN de barra. Aquí se guarda la
marca de APERTURA (fin - duración), como el resto de velas del proyecto.
"""
import argparse
import calendar
import sys
from datetime import datetime

import config
import db


def leer(ruta, segundos):
    velas = []
    with open(ruta, encoding="utf-8-sig") as f:
        for n, linea in enumerate(f, 1):
            linea = linea.strip()
            if not linea:
                continue
            sep = ";" if ";" in linea else "\t" if "\t" in linea else ","
            campos = [c.strip() for c in linea.split(sep)]
            try:
                fin = datetime.strptime(campos[0], "%Y%m%d %H%M%S")
                o, h, l, c = (float(x) for x in campos[1:5])
                vol = float(campos[5]) if len(campos) > 5 else 0.0
            except (ValueError, IndexError):
                if n == 1:   # cabecera
                    continue
                raise SystemExit(f"Línea {n} no reconocida: {linea!r}")
            velas.append(dict(time=calendar.timegm(fin.timetuple()) - segundos, open=o, high=h, low=l, close=c, volume=vol))
    velas.sort(key=lambda v: v["time"])
    return velas


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("archivo")
    ap.add_argument("--symbol", default=config.SYMBOL)
    ap.add_argument("--tf", default="H1", choices=["H1"])
    ap.add_argument("--sobrescribir", action="store_true", help="pisa también las velas que ya existen")
    ap.add_argument("--simular", action="store_true", help="no escribe en la base de datos")
    a = ap.parse_args()

    segundos = config.TIMEFRAME_SECONDS[a.tf]
    velas = leer(a.archivo, segundos)
    if not velas:
        sys.exit("El archivo no tiene velas.")
    print(f"Archivo: {len(velas)} velas, {datetime.utcfromtimestamp(velas[0]['time'])} -> {datetime.utcfromtimestamp(velas[-1]['time'])} UTC")

    db.abrir()
    with db.conexion() as cur:
        cur.execute("SELECT MIN(time), MAX(time), COUNT(*) FROM candles WHERE symbol=%s AND timeframe=%s", (a.symbol, a.tf))
        primera, ultima, n = cur.fetchone()
    if n and not a.sobrescribir:
        velas = [v for v in velas if v["time"] < primera]
        print(f"Ya hay {n} velas desde {datetime.utcfromtimestamp(primera)} UTC: solo se añaden las anteriores ({len(velas)}).")
    if a.simular or not velas:
        print("Simulación: no se escribe nada." if a.simular else "Nada que importar.")
        return
    db.guardar_velas(velas, a.symbol, a.tf)
    print(f"Importadas {len(velas)} velas {a.symbol} {a.tf}.")


if __name__ == "__main__":
    main()
