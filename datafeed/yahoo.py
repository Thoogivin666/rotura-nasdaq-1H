"""Descarga de velas de Yahoo Finance y almacenamiento en MySQL (ver db/)."""
import csv
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import config
import db


def descargar_horarias(symbol, dias=config.DOWNLOAD_DAYS, desde=None, intervalo="1h"):
    """Velas de Yahoo (1 hora por defecto; "15m" para las finas), de más antigua a más reciente. Marcas de tiempo: apertura
    de la vela, segundos UTC.

    Con `desde` (segundos UTC) solo se piden las velas posteriores a esa marca; si no, los últimos `dias` días."""
    import yfinance as yf
    ticker = config.yahoo_ticker(symbol)
    if desde is not None:
        datos = yf.Ticker(ticker).history(start=datetime.fromtimestamp(desde, timezone.utc), interval=intervalo, auto_adjust=False)
    else:
        datos = yf.Ticker(ticker).history(period=f"{dias}d", interval=intervalo, auto_adjust=False)
    if datos.empty:
        raise RuntimeError(f"Yahoo Finance no devolvió velas para {ticker}.")
    decimales = config.precision(symbol)   # quita el ruido de decimales de Yahoo (float32)
    velas = []
    for marca, fila in datos.iterrows():
        if any(v != v for v in (fila["Open"], fila["High"], fila["Low"], fila["Close"])):   # NaN
            continue
        velas.append(dict(time=int(marca.to_pydatetime().astimezone(timezone.utc).timestamp()),
                          open=round(float(fila["Open"]), decimales), high=round(float(fila["High"]), decimales),
                          low=round(float(fila["Low"]), decimales), close=round(float(fila["Close"]), decimales),
                          volume=float(fila["Volume"])))
    velas.sort(key=lambda v: v["time"])
    return velas


NUEVA_YORK = ZoneInfo("America/New_York")
HORA_CIERRE = 17   # el día de forex empieza a las 17:00 de Nueva York (22:00 UTC en invierno, 21:00 UTC en verano)


def inicio_de_dia(marca):
    """Inicio (segundos UTC) del día de forex que contiene `marca`: las 17:00 de Nueva York anteriores."""
    local = datetime.fromtimestamp(marca, NUEVA_YORK)
    dia = local.date() if local.hour >= HORA_CIERRE else local.date() - timedelta(days=1)
    return int(datetime(dia.year, dia.month, dia.day, HORA_CIERRE, tzinfo=NUEVA_YORK).timestamp())


def agregar(velas, segundos):
    """Agrupa velas de 1 hora en velas de `segundos` de duración, alineadas al cierre de Nueva York (17:00).

    Así el domingo por la noche entra en la vela del lunes y no se crea una vela de domingo de una sola hora.
    """
    tramos = {}
    for v in velas:
        dia = inicio_de_dia(v["time"])
        inicio = dia + (v["time"] - dia) // segundos * segundos
        t = tramos.get(inicio)
        if t is None:
            tramos[inicio] = dict(v, time=inicio)
        else:
            t["high"], t["low"] = max(t["high"], v["high"]), min(t["low"], v["low"])
            t["close"], t["volume"] = v["close"], t["volume"] + v["volume"]
    return [tramos[k] for k in sorted(tramos)]


def fin_de_semana(marca):
    """True si la marca cae con el mercado cerrado: del viernes 17:00 al domingo 17:00 de Nueva York."""
    local = datetime.fromtimestamp(marca, NUEVA_YORK)
    return (local.weekday() == 4 and local.hour >= HORA_CIERRE) or local.weekday() == 5 or (local.weekday() == 6 and local.hour < HORA_CIERRE)


def construir(horarias, timeframe):
    """Velas de la temporalidad `timeframe` a partir de las horarias, recortadas a sus días de histórico.

    Se descartan las velas con el mercado cerrado (Yahoo a veces trae una vela plana el viernes tras el cierre).
    """
    horarias = [v for v in horarias if not fin_de_semana(v["time"])]
    segundos = config.TIMEFRAME_SECONDS[timeframe]
    velas = horarias if segundos == 3600 else agregar(horarias, segundos)
    corte = velas[-1]["time"] - config.HISTORY_DAYS[timeframe] * 86400
    return [v for v in velas if v["time"] > corte]


def horarias_de_la_fuente(symbol, desde=None):
    """Velas de 1 hora de la fuente configurada (config.FUENTE): Dukascopy desde config.HISTORICO_DESDE, o Yahoo (~730 días)."""
    if config.fuente(symbol) == "dukascopy":
        from datafeed import dukascopy
        return dukascopy.descargar_horarias(symbol, desde=desde)
    return descargar_horarias(symbol, desde=desde)


def descargar_fina(symbol, tf, completa=False):
    """Descarga las velas de la temporalidad fina `tf` (dict de config.TF_FINAS: 15m) de Dukascopy y las guarda en MySQL.
    Devuelve {(symbol, id): velas}.

    Como con las horarias, si ya hay velas guardadas solo se piden las nuevas (con 2 días de solape)."""
    from datafeed import dukascopy
    guardadas = [] if completa else db.cargar_velas(symbol, tf["id"], vacio_ok=True)
    if config.fuente(symbol) == "yahoo":
        # Yahoo solo da ~60 días de 15m: se piden siempre los últimos 58 (solapan con lo guardado) y el histórico se acumula en MySQL
        desde = min(guardadas[-1]["time"] - 2 * 86400, int(datetime.now(timezone.utc).timestamp()) - 58 * 86400) if guardadas else None
        nuevas = descargar_horarias(symbol, dias=58, desde=desde, intervalo=f"{tf['seconds'] // 60}m") if guardadas else descargar_horarias(symbol, dias=58, intervalo=f"{tf['seconds'] // 60}m")
        nuevas = [v for v in nuevas if not fin_de_semana(v["time"])]
        db.guardar_velas(nuevas, symbol, tf["id"])
        return {(symbol, tf["id"]): db.cargar_velas(symbol, tf["id"])}
    if guardadas and guardadas[0]["time"] > guardadas[-1]["time"] - (tf["history_days"] - 7) * 86400:
        guardadas = []   # lo guardado cubre menos días que history_days (se ha ampliado el histórico): se baja todo de nuevo
    nuevas = dukascopy.descargar_minutos(symbol, tf["seconds"] // 60, tf["history_days"], desde=guardadas[-1]["time"] - 2 * 86400 if guardadas else None)
    nuevas = [v for v in nuevas if not fin_de_semana(v["time"])]
    db.guardar_velas(nuevas, symbol, tf["id"])
    return {(symbol, tf["id"]): db.cargar_velas(symbol, tf["id"])}


def descargar_instrumento(symbol, completa=False):
    """Descarga un instrumento y guarda sus velas en MySQL (una serie por temporalidad). Devuelve {(symbol, tf): velas}.

    Si ya hay velas horarias guardadas, solo se descargan las nuevas (con 2 días de solape para rehacer la última
    vela abierta) y se fusionan con las guardadas antes de reconstruir H4 y D1. Con `completa=True` se baja todo."""
    guardadas = [] if completa else db.cargar_velas(symbol, "H1")
    if guardadas:
        nuevas = horarias_de_la_fuente(symbol, desde=guardadas[-1]["time"] - 2 * 86400)
        fusion = {v["time"]: v for v in guardadas}
        fusion.update({v["time"]: v for v in nuevas})
        horarias = [fusion[k] for k in sorted(fusion)]
    else:
        horarias = horarias_de_la_fuente(symbol)
    series = {}
    for tf in config.TIMEFRAMES:
        velas = construir(horarias, tf["id"])
        db.guardar_velas(velas, symbol, tf["id"])
        series[(symbol, tf["id"])] = velas
    for tf in config.TF_FINAS:
        series.update(descargar_fina(symbol, tf, completa))
    db.marcar_descarga(symbol)
    return series


def descargar_todo():
    """Descarga todos los instrumentos. Devuelve {(symbol, tf): velas}."""
    series = {}
    for instrumento in config.INSTRUMENTS:
        series.update(descargar_instrumento(instrumento["symbol"]))
    return series


def necesita_descarga(symbol):
    """True si faltan velas del instrumento o la última descarga tiene más de config.CACHE_MAX_AGE_SECONDS."""
    if not db.tiene_velas(symbol):
        return True
    edad = db.segundos_desde_descarga(symbol)
    return edad is None or edad > config.CACHE_MAX_AGE_SECONDS


def obtener_todo(forzar=False):
    """Descarga solo los instrumentos que lo necesitan (sin datos o caducados) y lee el resto del CSV.

    Si una descarga falla pero hay datos guardados, avisa y usa los guardados.
    """
    series = {}
    for instrumento in config.INSTRUMENTS:
        symbol = instrumento["symbol"]
        if forzar or necesita_descarga(symbol):
            try:
                series.update(descargar_instrumento(symbol, completa=forzar))
                print(f"{symbol}: descargado ({config.fuente(symbol)})")
                continue
            except Exception as error:
                print(f"{symbol}: falló la descarga ({error}); se usan los datos guardados")
        else:
            print(f"{symbol}: datos guardados al día, no se descarga")
        for t in config.TIMEFRAMES_VISTA:
            series[(symbol, t["id"])] = cargar(symbol, t["id"])
    return series


def cargar_todo():
    return {(i["symbol"], t["id"]): cargar(i["symbol"], t["id"]) for i in config.INSTRUMENTS for t in config.TIMEFRAMES_VISTA}


def cargar(symbol=config.SYMBOL, timeframe=config.TIMEFRAME):
    """Lee las velas guardadas en MySQL."""
    return db.cargar_velas(symbol, timeframe)


def cargar_csv(symbol, timeframe):
    """Lee las velas de un CSV antiguo de data/ (solo para migrarlas a MySQL con migrar_csv.py)."""
    archivo = config.data_file(symbol, timeframe)
    if not archivo.is_file():
        raise FileNotFoundError(f"No hay datos guardados en {archivo}. Ejecuta main.py sin --sin-descarga.")
    with archivo.open(newline="", encoding="utf-8") as f:
        return [dict(time=int(r["time"]), **{k: float(r[k]) for k in ("open", "high", "low", "close", "volume")}) for r in csv.DictReader(f)]
