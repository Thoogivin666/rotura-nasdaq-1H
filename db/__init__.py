"""Almacén MySQL de Takumi: velas, señales y marca de última descarga por instrumento.

La conexión se configura en config.DB (variables de entorno TAKUMI_DB_*). La base de datos y las tablas se crean
solas la primera vez que se usa.
"""
import json
import time
from datetime import datetime, timezone
from contextlib import contextmanager

import pymysql

import config

TABLAS = [
    """CREATE TABLE IF NOT EXISTS candles (
        symbol VARCHAR(16) NOT NULL, timeframe VARCHAR(4) NOT NULL, time BIGINT NOT NULL, time_utc DATETIME NOT NULL,
        open DOUBLE NOT NULL, high DOUBLE NOT NULL, low DOUBLE NOT NULL, close DOUBLE NOT NULL, volume DOUBLE NOT NULL,
        PRIMARY KEY (symbol, timeframe, time), KEY idx_candles_time (time), KEY idx_candles_time_utc (time_utc)) ENGINE=InnoDB""",
    """CREATE TABLE IF NOT EXISTS signals (
        symbol VARCHAR(16) NOT NULL, timeframe VARCHAR(4) NOT NULL, indicator VARCHAR(32) NOT NULL, timestamp BIGINT NOT NULL,
        time_utc DATETIME NOT NULL, open DOUBLE, high DOUBLE, low DOUBLE, close DOUBLE,
        prev_open DOUBLE, prev_close DOUBLE, prev_low DOUBLE, en_curso BOOLEAN NOT NULL,
        tp DOUBLE, sl DOUBLE, resultado VARCHAR(2) NOT NULL DEFAULT '',
        PRIMARY KEY (symbol, timeframe, indicator, timestamp), KEY idx_signals_timestamp (timestamp),
        KEY idx_signals_time_utc (time_utc)) ENGINE=InnoDB""",
    """CREATE TABLE IF NOT EXISTS downloads (
        symbol VARCHAR(16) NOT NULL PRIMARY KEY, downloaded_at BIGINT NOT NULL, downloaded_utc DATETIME NOT NULL,
        KEY idx_downloads_at (downloaded_at)) ENGINE=InnoDB""",
]

_listo = False


def _utc(marca):
    """Segundos UTC -> 'YYYY-MM-DD HH:MM:SS' (la columna legible que acompaña a cada timestamp)."""
    return datetime.fromtimestamp(marca, timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def _parametros(con_base=True):
    p = dict(config.DB, charset="utf8mb4", autocommit=False)
    if not con_base:
        p.pop("database")
    return p


def _preparar():
    """Crea la base de datos y las tablas si no existen (una vez por ejecución)."""
    global _listo
    if _listo:
        return
    base = config.DB["database"]
    if not base.replace("_", "").isalnum():
        raise ValueError(f"Nombre de base de datos no válido: {base!r}")
    con = pymysql.connect(**_parametros(con_base=False))
    try:
        with con.cursor() as cur:
            cur.execute(f"CREATE DATABASE IF NOT EXISTS `{base}` CHARACTER SET utf8mb4")
        con.commit()
    finally:
        con.close()
    with conexion() as cur:
        for sql in TABLAS:
            cur.execute(sql)
    _listo = True


@contextmanager
def conexion():
    """Cursor dentro de una transacción: confirma al salir y deshace si hay error."""
    con = pymysql.connect(**_parametros())
    try:
        with con.cursor() as cur:
            yield cur
        con.commit()
    except Exception:
        con.rollback()
        raise
    finally:
        con.close()


def abrir():
    """Comprueba la conexión y deja la base lista. Lanza una excepción clara si MySQL no responde o rechaza las credenciales."""
    try:
        _preparar()
    except pymysql.err.OperationalError as error:
        raise RuntimeError(f"No se pudo conectar a MySQL en {config.DB['host']}:{config.DB['port']} como "
                           f"{config.DB['user']!r} ({error}). Revisa las variables TAKUMI_DB_*.") from error


# --- velas ---------------------------------------------------------------------------------------------

def guardar_velas(velas, symbol, timeframe):
    """Inserta o actualiza las velas (clave symbol+timeframe+time); no borra el histórico ya guardado.

    La primera vela de una serie agregada (H4/D1) puede venir incompleta si la ventana de Yahoo la corta: si ya hay
    datos anteriores o iguales a ella, se omite para no pisar una vela completa con una parcial.
    """
    if not velas:
        return
    abrir()
    with conexion() as cur:
        if config.TIMEFRAME_SECONDS[timeframe] > 3600:
            cur.execute("SELECT 1 FROM candles WHERE symbol=%s AND timeframe=%s AND time<=%s LIMIT 1",
                        (symbol, timeframe, velas[0]["time"]))
            if cur.fetchone():
                velas = velas[1:]
        cur.executemany(
            """INSERT INTO candles (symbol, timeframe, time, time_utc, open, high, low, close, volume)
               VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
               ON DUPLICATE KEY UPDATE open=VALUES(open), high=VALUES(high), low=VALUES(low),
                                       close=VALUES(close), volume=VALUES(volume)""",
            [(symbol, timeframe, v["time"], _utc(v["time"]), v["open"], v["high"], v["low"], v["close"], v["volume"])
             for v in velas])


def cargar_velas(symbol, timeframe, vacio_ok=False):
    """Velas guardadas de más antigua a más reciente, recortadas a los días de histórico de la temporalidad.

    Con Dukascopy se ignoran las velas sin volumen: son restos planos de festivos de una descarga antigua de Yahoo.
    """
    abrir()
    solo_con_volumen = "AND volume>0 " if config.fuente(symbol) == "dukascopy" else ""
    with conexion() as cur:
        cur.execute("SELECT MAX(time) FROM candles WHERE symbol=%s AND timeframe=%s", (symbol, timeframe))
        ultima = cur.fetchone()[0]
        if ultima is None:
            if vacio_ok:
                return []
            raise LookupError(f"No hay velas de {symbol} {timeframe} en la base de datos. Ejecuta main.py sin --sin-descarga.")
        cur.execute("SELECT time, open, high, low, close, volume FROM candles "
                    f"WHERE symbol=%s AND timeframe=%s AND time>%s {solo_con_volumen}ORDER BY time",
                    (symbol, timeframe, ultima - config.HISTORY_DAYS[timeframe] * 86400))
        return [dict(time=int(t), open=o, high=h, low=l, close=c, volume=v) for t, o, h, l, c, v in cur.fetchall()]


def marcar_descarga(symbol):
    abrir()
    with conexion() as cur:
        ahora = int(time.time())
        cur.execute("INSERT INTO downloads (symbol, downloaded_at, downloaded_utc) VALUES (%s, %s, %s) "
                    "ON DUPLICATE KEY UPDATE downloaded_at=VALUES(downloaded_at), downloaded_utc=VALUES(downloaded_utc)",
                    (symbol, ahora, _utc(ahora)))


def segundos_desde_descarga(symbol):
    """Segundos desde la última descarga del instrumento; None si nunca se ha descargado."""
    abrir()
    with conexion() as cur:
        cur.execute("SELECT downloaded_at FROM downloads WHERE symbol=%s", (symbol,))
        fila = cur.fetchone()
    return None if fila is None else time.time() - fila[0]


def tiene_velas(symbol):
    """True si hay velas guardadas de todas las temporalidades del instrumento."""
    abrir()
    with conexion() as cur:
        cur.execute("SELECT COUNT(DISTINCT timeframe) FROM candles WHERE symbol=%s", (symbol,))
        return cur.fetchone()[0] >= len(config.TIMEFRAMES_VISTA)


# --- señales -------------------------------------------------------------------------------------------

CAMPOS_SENAL = ["symbol", "timeframe", "indicator", "timestamp", "time_utc", "open", "high", "low", "close",
                "prev_open", "prev_close", "prev_low", "en_curso", "tp", "sl", "resultado"]


def guardar_senales(filas, symbol, timeframe, indicador):
    """Sustituye todas las señales de (symbol, timeframe, indicador) por `filas` (dicts con CAMPOS_SENAL), en una transacción."""
    abrir()
    with conexion() as cur:
        cur.execute("DELETE FROM signals WHERE symbol=%s AND timeframe=%s AND indicator=%s", (symbol, timeframe, indicador))
        cur.executemany(f"INSERT INTO signals ({', '.join(CAMPOS_SENAL)}) VALUES ({', '.join(['%s'] * len(CAMPOS_SENAL))})",
                        [tuple(f[c] for c in CAMPOS_SENAL) for f in filas])


# --- migración desde los CSV -------------------------------------------------------------------------------

def importar_csv():
    """Copia a MySQL las velas de data/*.csv (una sola vez al migrar). Devuelve el nº de velas por serie."""
    from datafeed import yahoo
    resumen = {}
    for i in config.INSTRUMENTS:
        for t in config.TIMEFRAMES:
            if config.data_file(i["symbol"], t["id"]).is_file():
                velas = yahoo.cargar_csv(i["symbol"], t["id"])
                guardar_velas(velas, i["symbol"], t["id"])
                resumen[(i["symbol"], t["id"])] = len(velas)
    return resumen
