"""Configuración de Sistema Nasdaq (futuro NQ de Yahoo Finance)."""
import os
from datetime import date
from pathlib import Path

# Conexión a MySQL. Se configura con variables de entorno (la contraseña no se guarda en el código).
def _cargar_env(archivo):
    """Carga las líneas CLAVE=valor de un .env en os.environ (sin pisar las variables ya definidas)."""
    if not archivo.is_file():
        return
    for linea in archivo.read_text(encoding="utf-8").splitlines():
        linea = linea.strip()
        if linea and not linea.startswith("#") and "=" in linea:
            clave, _, valor = linea.partition("=")
            os.environ.setdefault(clave.strip(), valor.strip().strip("'\""))


_cargar_env(Path(__file__).resolve().parent / ".env")


def _env(nombre, defecto):
    """Variable TAKUMI_DB_<nombre>; si no existe, MYSQL_<nombre>; si tampoco, el valor por defecto."""
    return os.environ.get(f"TAKUMI_DB_{nombre}", os.environ.get(f"MYSQL_{nombre}", defecto))


DB = dict(host=_env("HOST", "localhost"), port=int(_env("PORT", "3306")), user=_env("USER", "root"),
          password=_env("PASSWORD", ""), database=_env("NAME", "sistema_nasdaq"))

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
SIGNALS_DIR = BASE_DIR / "signals"
FRONTEND_DIR = BASE_DIR / "frontend"

# Instrumentos del dashboard (vector). `precision` = decimales del precio: los pares con yen llevan 3, el resto 5.
INSTRUMENTS = [
    # Futuro del Nasdaq 100 (E-mini NQ) de Yahoo Finance: solo ~730 días en 1h y ~60 en 15m (el histórico crece al ir descargando).
    # `pip` = tamaño de un pip en unidades de precio (NQ: 1 pip = 1 punto). Sin él, 0,0001 (0,01 en pares con yen).
    {"symbol": "NQ", "label": "Nasdaq 100 (futuros)", "precision": 2, "fuente": "yahoo", "yahoo": "NQ=F", "pip": 1},
    # Divisas (desactivadas, solo Nasdaq). Para reactivarlas, añadir de nuevo p. ej.:
    # {"symbol": "EURUSD", "label": "Euro / Dólar", "precision": 5, "fuente": "dukascopy"},
]

# Fuente de las velas de 1 hora: "dukascopy" (histórico largo, con volumen de ticks) o "yahoo" (solo ~730 días, sin volumen).
FUENTE = "yahoo"
HISTORICO_DESDE = date(2016, 1, 1)
_DIAS_HISTORICO = (date.today() - HISTORICO_DESDE).days + 30

# Temporalidades del dashboard (vector). Todas se construyen con las velas de 1 hora de la fuente: H4 y D1 se agregan por
# tramos desde el cierre de Nueva York (17:00) (las velas diarias de Yahoo traen open == close salvo el último año).
# `history_days` = días de histórico que se conservan (desde HISTORICO_DESDE).
TIMEFRAMES = [
    {"id": "H1", "label": "1H", "seconds": 3600, "history_days": _DIAS_HISTORICO},
    {"id": "H4", "label": "4H", "seconds": 14400, "history_days": _DIAS_HISTORICO},
    {"id": "D1", "label": "1D", "seconds": 86400, "history_days": _DIAS_HISTORICO},
]

# Rotura_Nasdaq_1h: la recta y su rotura se buscan en H1; no se usan velas de 15m (ni se descargan).
TF_FINAS = []
TIMEFRAMES_VISTA = TIMEFRAMES + TF_FINAS

# Temporalidades en las que se calculan señales (H4 y D1 se siguen descargando y mostrando, pero no se usan).
TF_SENALES = ["H1"]

# Selección inicial al abrir el dashboard.
SYMBOL = "NQ"
TIMEFRAME = "H1"

# Únicas temporalidades que se pueden elegir en el dashboard.
TF_SELECCIONABLES = ["H1"]

# Días de histórico que se piden a Yahoo: su límite para velas de 1 hora (no puede ser mayor).
DOWNLOAD_DAYS = 729

# Los datos de un instrumento solo se vuelven a bajar si faltan o tienen más de estos segundos (1 hora).
CACHE_MAX_AGE_SECONDS = 3600

# Media móvil simple del cierre que marca la tendencia: con el cierre por debajo es un filtro bajista.
MA_PERIOD = 200

# Cierre de la vela alcista: debe quedar por debajo de este porcentaje del cuerpo de la bajista anterior
# (0 = su cierre, 1 = su apertura). BODY_PERCENT es el valor inicial y el de los CSV; el slider del dashboard
# lo mueve entre BODY_MIN y BODY_MAX.
BODY_PERCENT = 0.5
BODY_MIN = 0.01
BODY_MAX = 1

# ATR: N = nº de velas con las que se calcula el rango medio (ATR). Una vela bajista es de «alto rango» si su
# rango >= ATR_MULTIPLIER x ATR (punto rojo en el gráfico); minimum_test exige que la vela anterior lo sea.
ATR_PERIOD = 14
ATR_MULTIPLIER = 1.2

# N de los fractales (máximo/mínimo mayor/menor que las N velas anteriores). Valor inicial del dashboard y del sumario (sumario.py).
FRACTAL_N = 5

# Velas que se muestran al abrir el gráfico o al pulsar «Ajustar gráfico».
VISIBLE_CANDLES = 200

TIMEFRAME_SECONDS = {t["id"]: t["seconds"] for t in TIMEFRAMES_VISTA}
HISTORY_DAYS = {t["id"]: t["history_days"] for t in TIMEFRAMES_VISTA}


def precision(symbol: str = SYMBOL) -> int:
    return next(i["precision"] for i in INSTRUMENTS if i["symbol"] == symbol)


def pip_mult(symbol: str = SYMBOL) -> float:
    """Pips por unidad de precio: 1 / tamaño del pip (NQ: 1; pares con yen: 100; resto: 10000)."""
    inst = next(i for i in INSTRUMENTS if i["symbol"] == symbol)
    return 1 / inst["pip"] if inst.get("pip") else (100 if inst["precision"] == 3 else 10000)


def fuente(symbol: str = SYMBOL) -> str:
    """Fuente de datos del instrumento: la suya propia si la define, si no FUENTE."""
    return next((i.get("fuente") for i in INSTRUMENTS if i["symbol"] == symbol), None) or FUENTE


def yahoo_ticker(symbol: str = SYMBOL) -> str:
    """Símbolo de Yahoo Finance: el definido en el instrumento; un par de divisas de 6 letras lleva el sufijo «=X»."""
    propio = next((i.get("yahoo") for i in INSTRUMENTS if i["symbol"] == symbol), None)
    if propio:
        return propio
    return f"{symbol}=X" if len(symbol) == 6 and symbol.isalpha() else symbol


def data_file(symbol: str = SYMBOL, timeframe: str = TIMEFRAME) -> Path:
    return DATA_DIR / f"{symbol}_{timeframe}.csv"


def signals_file(indicator: str, symbol: str = SYMBOL, timeframe: str = TIMEFRAME) -> Path:
    return SIGNALS_DIR / f"{indicator}_{symbol}_{timeframe}.csv"
