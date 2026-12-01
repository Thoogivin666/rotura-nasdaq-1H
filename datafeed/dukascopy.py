"""Descarga de velas de 1 hora de Dukascopy (histórico desde config.HISTORICO_DESDE, con volumen de ticks).

Mismo formato que datafeed.yahoo.descargar_horarias: marcas de tiempo = apertura de la vela, segundos UTC. Precio BID.
"""
import logging
from datetime import datetime, time, timedelta, timezone

import config

TRAMO_DIAS = 120   # la descarga se parte en tramos para no pedir años de golpe


def _instrumento(symbol):
    """Código de Dukascopy de un par de 6 letras (EURUSD -> «EUR-USD»)."""
    import dukascopy_python.instruments as instrumentos
    return getattr(instrumentos, f"I_{symbol[:3]}_{symbol[3:]}")


def descargar_horarias(symbol, dias=None, desde=None):
    """Velas de 1 hora de Dukascopy, de más antigua a más reciente.

    Con `desde` (segundos UTC) solo se piden las posteriores a esa marca; con `dias` los últimos `dias` días; si no, todo el
    histórico desde config.HISTORICO_DESDE."""
    return _descargar(symbol, 1, "HOUR", dias, desde)


def descargar_minutos(symbol, minutos, dias, desde=None):
    """Velas de `minutos` minutos de Dukascopy (precio BID): las posteriores a `desde` (segundos UTC) o los últimos `dias` días."""
    return _descargar(symbol, minutos, "MINUTE", None if desde else dias, desde)


def descargar_m15(symbol, desde=None):
    """Velas de 15 minutos de Dukascopy (precio BID): las posteriores a `desde` (segundos UTC) o los últimos config.M15_DIAS días."""
    return _descargar(symbol, 15, "MINUTE", None if desde else config.M15_DIAS, desde)


def _descargar(symbol, intervalo, unidad, dias, desde):
    import dukascopy_python as dukascopy
    logging.getLogger("dukascopy").setLevel(logging.WARNING)   # la librería registra cada petición
    ahora = datetime.now(timezone.utc)
    if desde is not None:
        inicio = datetime.fromtimestamp(desde, timezone.utc)
    elif dias is not None:
        inicio = ahora - timedelta(days=dias)
    else:
        inicio = datetime.combine(config.HISTORICO_DESDE, time.min, timezone.utc)
    instrumento, decimales = _instrumento(symbol), config.precision(symbol)
    velas = {}
    while inicio < ahora:
        fin = min(inicio + timedelta(days=TRAMO_DIAS), ahora)
        for c in dukascopy.fetch_candles(instrumento, intervalo, getattr(dukascopy.TimeUnit, unidad), dukascopy.OfferSide.BID, inicio, fin):
            if any(v != v for v in (c.open, c.high, c.low, c.close)):   # NaN
                continue
            marca = int(c.timestamp.timestamp())
            velas[marca] = dict(time=marca, open=round(c.open, decimales), high=round(c.high, decimales),
                                low=round(c.low, decimales), close=round(c.close, decimales), volume=float(c.volume))
        inicio = fin
    if not velas:
        raise RuntimeError(f"Dukascopy no devolvió velas para {symbol}.")
    return [velas[k] for k in sorted(velas)]
