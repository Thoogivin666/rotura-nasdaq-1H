"""Velas de 1 segundo (precio BID) de Dukascopy, guardadas en data/velas1s/<SIMBOLO>/<hora>.npz (un fichero por hora UTC cerrada).

Se piden solo los tramos que hacen falta: para cada operación se bajan las velas desde que se toca el SL o el TP hasta que se cierra
(quant/trail_1s.py). Las horas ya bajadas se leen del disco. Los segundos sin operaciones no tienen vela.
"""
import logging
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

import numpy as np

import config

CARPETA = config.DATA_DIR / "velas1s"
log = logging.getLogger(__name__)
HILOS = 2   # peticiones simultáneas a Dukascopy (con más responde 429: demasiadas peticiones)


INSTRUMENTOS_ESPECIALES = {"NQ": "I_USATECH_IDX_USD"}   # NQ: índice Nasdaq 100 (CFD) de Dukascopy; el resto son pares de divisas XXXYYY


def _instrumento(symbol):
    import dukascopy_python.instruments as instrumentos
    if symbol in INSTRUMENTOS_ESPECIALES:
        return getattr(instrumentos, INSTRUMENTOS_ESPECIALES[symbol])
    return getattr(instrumentos, f"I_{symbol[:3]}_{symbol[3:]}")


def _hora(symbol, inicio):
    """Arrays (t, open, high, low, close) de la hora que empieza en `inicio` (segundos UTC, múltiplo de 3600)."""
    archivo = CARPETA / symbol / f"{inicio}.npz"
    if archivo.is_file():
        d = np.load(archivo)
        return d["t"], d["o"], d["h"], d["l"], d["c"]
    import dukascopy_python as dukascopy
    logging.getLogger("dukascopy").setLevel(logging.WARNING)
    a = datetime.fromtimestamp(inicio, timezone.utc)
    for intento in range(8):   # Dukascopy corta a veces la conexión: se reintenta con espera creciente
        try:
            velas = list(dukascopy.fetch_candles(_instrumento(symbol), 1, dukascopy.TimeUnit.SECOND, dukascopy.OfferSide.BID, a, a + timedelta(hours=1)))
            break
        except Exception as error:
            if intento == 7:
                raise
            log.warning("velas 1s %s %s: %s; reintento %d", symbol, a, error, intento + 1)
            time.sleep(5 * (intento + 1))
    velas = [v for v in velas if not any(x != x for x in (v.open, v.high, v.low, v.close))]
    arr = [np.array(x, dtype=np.float64) for x in (
        [v.timestamp.timestamp() for v in velas], [v.open for v in velas], [v.high for v in velas], [v.low for v in velas], [v.close for v in velas])]
    if inicio + 3600 <= time.time() - 600:   # la hora ya está cerrada: se guarda (también vacía, p. ej. fin de semana)
        archivo.parent.mkdir(parents=True, exist_ok=True)
        np.savez_compressed(archivo, t=arr[0], o=arr[1], h=arr[2], l=arr[3], c=arr[4])
    return tuple(arr)


def velas_1s(symbol, desde, hasta):
    """Velas de 1 s entre `desde` y `hasta` (segundos UTC), de más antigua a más reciente: (t, open, high, low, close)."""
    horas = list(range(int(desde) // 3600 * 3600, int(hasta), 3600))
    with ThreadPoolExecutor(HILOS) as pool:   # cada hora es una petición independiente: se piden en paralelo
        partes = list(pool.map(lambda h: _hora(symbol, h), horas))
    if not partes:
        return tuple(np.empty(0) for _ in range(5))
    cols = [np.concatenate([p[i] for p in partes]) for i in range(5)]
    sel = (cols[0] >= desde) & (cols[0] < hasta)
    return tuple(c[sel] for c in cols)
