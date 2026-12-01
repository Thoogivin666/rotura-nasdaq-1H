"""Guardado de señales en MySQL (tabla `signals`, una fila por señal)."""
import time
from datetime import datetime, timezone

import config
import db
from quant import minimum_test


def guardar(indicador, velas, indices, symbol=config.SYMBOL, timeframe=config.TIMEFRAME):
    """Guarda las señales de un indicador (índices de `velas`) y devuelve el nombre de la tabla.

    `en_curso` es True si la vela aún no ha cerrado: su señal puede cambiar. Las señales anteriores de ese
    indicador, símbolo y temporalidad se sustituyen.
    """
    ahora, duracion = time.time(), config.TIMEFRAME_SECONDS[timeframe]
    filas = []
    for i in indices:
        v, p = velas[i], velas[i - 1]
        filas.append(dict(symbol=symbol, timeframe=timeframe, indicator=indicador,
                          time_utc=datetime.fromtimestamp(v["time"], timezone.utc).strftime("%Y-%m-%d %H:%M:%S"), timestamp=v["time"],
                          open=v["open"], high=v["high"], low=v["low"], close=v["close"],
                          prev_open=p["open"], prev_close=p["close"], prev_low=p["low"], en_curso=v["time"] + duracion > ahora,
                          tp=p["open"], sl=minimum_test.nivel_stop(velas, i)[0], resultado=minimum_test.resultado(velas, i) or ""))
    db.guardar_senales(filas, symbol, timeframe, indicador)
    return f"{config.DB['database']}.signals"
