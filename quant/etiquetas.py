"""Etiquetas del panel «Entrenamiento IA»: veredicto humano sobre cada recta de tendencia de H1, con todas sus variables.

Cada vez que se pulsa «Enviar» en el dashboard se guarda una entrada en entrenamiento/etiquetas_rectas.json con:
  - la identificación de la recta automática, tu veredicto (bien / mal / duda / otro), la corrección (no existe / recta dibujada) y la nota;
  - las variables de la recta (geometría, toques, ATR, contexto, ruptura, operación simulada) calculadas aquí con las velas de MySQL;
  - las variables de la recta que dibujaste, si la hay, y su diferencia con la automática;
  - lo que ocurrió después (solo para analizar: usa datos posteriores a la recta, no son entradas válidas de un modelo en tiempo real).
Reenviar una recta ya etiquetada sustituye su entrada anterior.
"""
import json
import math
import os
import threading
import time
from datetime import datetime, timezone

import numpy as np

import config
from quant import trades15

RUTA = config.BASE_DIR / "entrenamiento" / "etiquetas_rectas.json"
VERSION = 1
VEREDICTOS = ("bien", "mal", "duda", "otro")
CORRECCIONES = ("", "no_existe", "dibujada")
_cerrojo = threading.Lock()
_cache = {}   # (symbol, fractal_n) -> (instante, series calculadas)


def utc(t):
    return None if t is None else datetime.fromtimestamp(int(t), timezone.utc).strftime("%Y-%m-%d %H:%M")


def clave(e):
    return f"{e['tipo']}|{e['t1']}|{e['t2']}|{e['fractal_n']}"


# --- validación ----------------------------------------------------------------------------------------------------------------------

def validar(d):
    """Etiqueta normalizada a partir del JSON recibido del panel; ValueError si algo no cuadra."""
    def num(k, entero=False):
        v = d.get(k)
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
            raise ValueError(f"{k}: número no válido")
        return int(v) if entero else float(v)

    if d.get("symbol") not in [i["symbol"] for i in config.INSTRUMENTS]:
        raise ValueError("symbol: instrumento desconocido")
    if d.get("timeframe") not in config.TF_SENALES:
        raise ValueError("timeframe: no válido")
    if d.get("tipo") not in ("R", "V"):
        raise ValueError("tipo: debe ser R o V")
    if d.get("veredicto") not in VEREDICTOS:
        raise ValueError("veredicto: no válido")
    correccion = d.get("correccion") or ""
    if correccion not in CORRECCIONES or (correccion and d["veredicto"] != "mal"):
        raise ValueError("correccion: no válida")
    if d["veredicto"] == "mal" and not correccion:
        raise ValueError("una recta «mal» necesita decir si no existe o dibujarla")
    nota = d.get("nota") or ""
    if not isinstance(nota, str) or len(nota) > 500:
        raise ValueError("nota: texto de hasta 500 caracteres")
    e = dict(symbol=d["symbol"], timeframe=d["timeframe"], tipo=d["tipo"], veredicto=d["veredicto"], correccion=correccion, nota=nota.strip(),
             t1=num("t1", True), t2=num("t2", True), p1=num("p1"), p2=num("p2"), fractal_n=num("fractal_n", True),
             t_ultimo=num("t_ultimo", True), t_fin=num("t_fin", True), toques=num("toques", True), murio=bool(d.get("murio")),
             factor=num("factor"), segundos=min(max(num("segundos"), 0.0), 36000.0))
    if correccion == "dibujada":
        e.update(c_t1=num("c_t1", True), c_p1=num("c_p1"), c_t2=num("c_t2", True), c_p2=num("c_p2"))
        if e["c_t1"] == e["c_t2"]:
            raise ValueError("la recta dibujada necesita dos puntos en velas distintas")
    return e


# --- variables de una recta ----------------------------------------------------------------------------------------------------------

def _series(velas, fractal_n):
    """Arrays de las velas y el zigzag de fractales (se calculan una vez y se reutilizan unos segundos)."""
    t = np.array([v["time"] for v in velas])
    piv, hist = trades15.pivotes(velas, fractal_n)
    idx = {int(x): i for i, x in enumerate(t)}
    return dict(velas=velas, t=t, idx=idx, o=np.array([v["open"] for v in velas]), h=np.array([v["high"] for v in velas]),
                l=np.array([v["low"] for v in velas]), c=np.array([v["close"] for v in velas]), atr=trades15.atr_series(velas, config.ATR_PERIOD),
                piv=piv, hist=hist, hist_t=np.array([x[0] for x in hist]), n=len(velas))


def _redondeo(x, d=4):
    return None if x is None or (isinstance(x, float) and not math.isfinite(x)) else round(float(x), d)


def describir_recta(S, ax, ay, bx, by, bajo, factor):
    """Variables de la recta A(ax, ay) -> B(bx, by) sobre las velas S. bajo=True: soporte (roja, ruptura a la baja); False: resistencia."""
    n, atr, h, l, c, o, t = S["n"], S["atr"], S["h"], S["l"], S["c"], S["o"], S["t"]
    pend = (by - ay) / (bx - ax)
    recta = lambda x: ay + pend * (x - ax)
    ext = l if bajo else h
    stop = min(n, ax + trades15.TREND_MAX_SPAN)
    xs = np.arange(ax + 1, stop)
    d = ext[ax + 1:stop] - (ay + pend * (xs - ax)) if stop > ax + 1 else np.array([])
    a = atr[ax + 1:stop]
    corte = (a > 0) & ((d < -trades15.TREND_CUT_ATR * a) if bajo else (d > trades15.TREND_CUT_ATR * a)) if len(d) else np.array([], bool)
    muerte = int(xs[np.argmax(corte)]) if corte.any() else -1
    lim = muerte if muerte != -1 else stop
    # Toques: fractales del mismo tipo (mínimos en la roja, máximos en la verde) a menos de TREND_TOUCH_ATR ATR de la recta.
    pts = [(S["idx"][int(p["tiempo"])], p["valor"]) for p in S["piv"] if p["alto"] != bajo and int(p["tiempo"]) in S["idx"]]
    toques, ultimo = [], ax
    for px, pv in pts:
        if px < ax or px >= lim:
            continue
        tol = atr[px] or abs(pv) * 0.006
        dist = pv - recta(px)
        if abs(dist) <= trades15.TREND_TOUCH_ATR * tol:
            toques.append(dict(t=utc(t[px]), x=px, precio=pv, dist_atr=_redondeo(dist / atr[px] if atr[px] else None)))
            ultimo = px
    fin = muerte if muerte != -1 else min(n - 1, stop - 1, ultimo + max(1, math.floor((ultimo - ax) * trades15.TREND_EXTEND + 0.5)))
    x_fin = max(fin, bx)
    vida = np.arange(ax, x_fin + 1)
    atr_vida = atr[ax:x_fin + 1]
    atr_vida = atr_vida[atr_vida > 0]
    separ = np.diff([p["x"] for p in toques]) if len(toques) > 1 else np.array([])
    # Comportamiento de las velas mientras vive la recta (sin contar la que la mata).
    hasta = (muerte if muerte != -1 else x_fin + 1)
    xs_v = np.arange(bx + 1, hasta)
    if len(xs_v):
        recta_v = ay + pend * (xs_v - ax)
        a_v = np.where(atr[xs_v] > 0, atr[xs_v], np.nan)
        pen = ((recta_v - l[xs_v]) if bajo else (h[xs_v] - recta_v)) / a_v   # >0: la mecha pasa al otro lado de la recta
        cerr = (c[xs_v] < recta_v) if bajo else (c[xs_v] > recta_v)
        cerca = np.abs((l[xs_v] if bajo else h[xs_v]) - recta_v) / a_v
        violaciones = dict(cierres_al_otro_lado=int(cerr.sum()), max_penetracion_mecha_atr=_redondeo(np.nanmax(pen)),
                           velas_rozando_025atr=int((cerca <= 0.25).sum()), velas_en_vida=int(len(xs_v)))
    else:
        violaciones = dict(cierres_al_otro_lado=0, max_penetracion_mecha_atr=None, velas_rozando_025atr=0, velas_en_vida=0)
    # Zigzag de fractales mientras vive.
    en_vida = [p for p in S["piv"] if ax <= S["idx"].get(int(p["tiempo"]), -1) <= x_fin]
    amplitudes = [abs(q["valor"] - p["valor"]) / atr[ax] for p, q in zip(en_vida, en_vida[1:]) if atr[ax]]
    # Contexto previo y de tendencia general (SMA del cierre, config.MA_PERIOD).
    per = config.MA_PERIOD
    sma = lambda x: float(c[x - per + 1:x + 1].mean()) if x >= per - 1 else None
    s_fin, s_prev = sma(x_fin), sma(x_fin - 50) if x_fin >= 50 else None
    previas = slice(max(0, ax - 50), ax + 1)
    ctx = dict(
        sma_periodo=per, cierre_vs_sma_atr=_redondeo((c[x_fin] - s_fin) / atr[x_fin] if s_fin and atr[x_fin] else None),
        sma_pendiente_50velas_atr=_redondeo((s_fin - s_prev) / atr[x_fin] if s_fin and s_prev and atr[x_fin] else None),
        cambio_50velas_previas_a_A_atr=_redondeo((c[ax] - c[max(0, ax - 50)]) / atr[ax] if atr[ax] else None),
        rango_50velas_previas_a_A_atr=_redondeo((h[previas].max() - l[previas].min()) / atr[ax] if atr[ax] else None),
        atr_relativo_a_media100=_redondeo(atr[x_fin] / atr[max(0, x_fin - 100):x_fin + 1][atr[max(0, x_fin - 100):x_fin + 1] > 0].mean()
                                          if (atr[max(0, x_fin - 100):x_fin + 1] > 0).any() else None))
    return dict(
        t1=utc(t[ax]), p1=ay, t2=utc(t[bx]), p2=by, idx_a=ax, idx_b=bx, bajista=bool(bajo), tipo="R" if bajo else "V",
        ruptura_esperada="abajo (venta)" if bajo else "arriba (compra)",
        murio=muerte != -1, t_muerte=utc(t[muerte]) if muerte != -1 else None, t_ultimo_toque=utc(t[ultimo]), t_fin=utc(t[fin]),
        velas_a_b=bx - ax, velas_a_ultimo_toque=ultimo - ax, velas_vida=fin - ax, horas_vida=(fin - ax),
        pendiente_precio_por_vela=_redondeo(pend), pendiente_atr_por_vela=_redondeo(pend / atr[ax] if atr[ax] else None),
        pendiente_pct_por_100velas=_redondeo(pend * 100 / ay * 100 if ay else None),
        altura_a_b_atr=_redondeo(abs(by - ay) / atr[ax] if atr[ax] else None),
        n_toques=len(toques), toques=toques,
        toques_por_100_velas=_redondeo(len(toques) * 100 / max(1, ultimo - ax)),
        dist_toques_atr_media=_redondeo(np.mean([abs(p["dist_atr"]) for p in toques if p["dist_atr"] is not None])) if toques else None,
        separacion_toques_velas=dict(min=int(separ.min()), media=_redondeo(separ.mean(), 1), max=int(separ.max())) if len(separ) else None,
        atr_en_A=_redondeo(atr[ax]), atr_medio_vida=_redondeo(atr_vida.mean()) if len(atr_vida) else None, atr_al_final=_redondeo(atr[x_fin]),
        violaciones=violaciones,
        zigzag=dict(pivotes_en_vida=len(en_vida), amplitud_media_atr=_redondeo(np.mean(amplitudes)) if amplitudes else None),
        contexto=ctx,
        momento=dict(hora_utc_fin=int(t[fin] // 3600 % 24), dia_semana_fin=int((t[fin] // 86400 + 3) % 7),   # 0 = lunes
                     mes_fin=int(datetime.fromtimestamp(int(t[fin]), timezone.utc).month), anyo_fin=int(datetime.fromtimestamp(int(t[fin]), timezone.utc).year)),
        _muerte=muerte, _ultimo=ultimo, _fin=fin, _pend=pend,
    )


def _operacion(S, ax, ay, pend, muerte, ultimo, fin, bajo, factor):
    """Ruptura y operación simulada de la recta, igual que quant.trades15.operaciones con la entrada en las mismas velas de H1."""
    venta, atr, o, h, l, c, t = bajo, S["atr"], S["o"], S["h"], S["l"], S["c"], S["t"]
    k = None
    for j in range(min(ultimo + 1, S["n"] - 1), fin + 1):
        if muerte != -1 and j >= muerte + 1:
            break
        v = ay + pend * (j - ax)
        if not atr[j]:
            continue
        cruza = (o[j] >= v and c[j] < v) if venta else (o[j] <= v and c[j] > v)
        if cruza and h[j] - l[j] >= factor * atr[j] - 1e-9:
            k = j
            break
    if k is None:
        return None, None
    r = np.searchsorted(S["hist_t"], t[k] - 3600, side="right") - 1
    sl = None if r < 0 else (S["hist"][r][1] if venta else S["hist"][r][2])
    op = trades15.simular(S["velas"], k, venta, sl)
    rango = h[k] - l[k]
    ruptura = dict(t=utc(t[k]), idx=k, es_vela_que_mata=k == muerte, rango_atr=_redondeo(rango / atr[k]), cuerpo_sobre_rango=_redondeo(abs(c[k] - o[k]) / rango if rango else None),
                   cierre_vs_recta_atr=_redondeo((c[k] - (ay + pend * (k - ax))) / atr[k]), velas_desde_ultimo_toque=k - ultimo,
                   hora_utc=int(t[k] // 3600 % 24), dia_semana=int((t[k] // 86400 + 3) % 7))
    if op["tp"] is None:
        return ruptura, dict(valida=False, motivo="sin SL válido (extremo del vector anterior no está al otro lado)")
    pts = 0.0 if op["salida_px"] is None else (op["entrada"] - op["salida_px"] if venta else op["salida_px"] - op["entrada"])
    return ruptura, dict(valida=True, entrada=op["entrada"], sl=op["sl"], tp=op["tp"], riesgo_puntos=_redondeo(abs(op["entrada"] - op["sl"])),
                         riesgo_atr=_redondeo(abs(op["entrada"] - op["sl"]) / atr[k]), resultado=op["resultado"], puntos=_redondeo(pts),
                         salida=utc(op["salida"]), velas_hasta_salida=None if op["salida"] is None else int((op["salida"] - t[k]) // 3600))


def _posterior(S, x0, ay, pend, ax, bajo):
    """Recorrido del precio tras la recta (a favor de la ruptura) en ATR, a varios horizontes. Solo para analizar."""
    if x0 >= S["n"] - 1 or not S["atr"][x0]:
        return None
    base, a = S["c"][x0], S["atr"][x0]
    out = {}
    for hor in (6, 12, 24, 48, 120):
        seg = slice(x0 + 1, min(S["n"], x0 + 1 + hor))
        if seg.start >= S["n"]:
            continue
        fav = (base - S["l"][seg].min()) if bajo else (S["h"][seg].max() - base)
        contra = (S["h"][seg].max() - base) if bajo else (base - S["l"][seg].min())
        out[f"{hor}_velas"] = dict(max_a_favor_atr=_redondeo(fav / a), max_en_contra_atr=_redondeo(contra / a),
                                  cambio_cierre_a_favor_atr=_redondeo(((base - S["c"][seg][-1]) if bajo else (S["c"][seg][-1] - base)) / a))
    return out


def variables(velas, e):
    """Todas las variables de la etiqueta `e` (ya validada) calculadas con las velas H1 `velas`. Un dict; nunca lanza por falta de datos."""
    clave_cache = (e["symbol"], e["fractal_n"])
    ahora = time.monotonic()
    hit = _cache.get(clave_cache)
    if hit and ahora - hit[0] < 60 and hit[1]["n"] == len(velas) and hit[1]["t"][-1] == velas[-1]["time"]:
        S = hit[1]
    else:
        S = _series(velas, e["fractal_n"])
        _cache[clave_cache] = (ahora, S)
    ax, bx = S["idx"].get(e["t1"]), S["idx"].get(e["t2"])
    if ax is None or bx is None or bx <= ax:
        return dict(error="las velas de la recta no están en la base de datos (¿dashboard.html desactualizado? ejecuta main.py)")
    bajo = e["tipo"] == "R"
    auto = describir_recta(S, ax, e["p1"], bx, e["p2"], bajo, e["factor"])
    muerte, ultimo, fin, pend = auto.pop("_muerte"), auto.pop("_ultimo"), auto.pop("_fin"), auto.pop("_pend")
    ruptura, operacion = _operacion(S, ax, e["p1"], pend, muerte, ultimo, fin, bajo, e["factor"])
    ref = ruptura["idx"] if ruptura else (muerte if muerte != -1 else fin)
    out = dict(recta_auto=auto, coincide_con_panel=dict(toques=auto["n_toques"] == e["toques"], t_fin=auto["t_fin"] == utc(e["t_fin"]), murio=auto["murio"] == e["murio"]),
               ruptura=ruptura, operacion_simulada=operacion, despues=_posterior(S, ref, e["p1"], pend, ax, bajo))
    if e["correccion"] == "dibujada":
        cx1, cx2 = S["idx"].get(e["c_t1"]), S["idx"].get(e["c_t2"])
        if cx1 is not None and cx2 is not None:
            if cx1 > cx2:
                cx1, cx2, cp1, cp2 = cx2, cx1, e["c_p2"], e["c_p1"]
            else:
                cp1, cp2 = e["c_p1"], e["c_p2"]
            usuario = describir_recta(S, cx1, cp1, cx2, cp2, cp2 > cp1, e["factor"])
            for k in ("_muerte", "_ultimo", "_fin", "_pend"):
                usuario.pop(k)
            a_ax = S["atr"][ax] or 1.0
            ref_x = [ax, bx, fin]
            usuario["diferencia_con_auto_atr"] = {f"en_{nombre}": _redondeo(((cp1 + (cp2 - cp1) / (cx2 - cx1) * (x - cx1)) - (e["p1"] + pend * (x - ax))) / a_ax)
                                                  for nombre, x in zip(("A", "B", "fin"), ref_x)}
            usuario["mismo_tipo_que_auto"] = usuario["tipo"] == e["tipo"]
            out["recta_usuario"] = usuario
        else:
            out["recta_usuario"] = dict(error="los puntos dibujados no coinciden con velas guardadas")
    return out


def _limpio(x):
    """Tipos de numpy a tipos de Python y NaN/inf a null, para que el JSON sea válido."""
    if isinstance(x, dict):
        return {k: _limpio(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [_limpio(v) for v in x]
    if isinstance(x, np.generic):
        x = x.item()
    return None if isinstance(x, float) and not math.isfinite(x) else x


# --- fichero JSON --------------------------------------------------------------------------------------------------------------------

def _leer():
    if not RUTA.is_file():
        return dict(version=VERSION, etiquetas=[])
    with RUTA.open(encoding="utf-8") as f:
        return json.load(f)


def cargar(symbol=None):
    """Identificación y veredicto de cada recta etiquetada (para que el panel no repita las ya vistas)."""
    with _cerrojo:
        datos = _leer()
    return [dict(tipo=x["tipo"], t1=x["t1"], t2=x["t2"], fractal_n=x["fractal_n"], veredicto=x["veredicto"], correccion=x["correccion"])
            for x in datos["etiquetas"] if symbol is None or x["symbol"] == symbol]


def guardar(e, velas):
    """Añade la etiqueta `e` (validada) al fichero, con sus variables; sustituye la anterior de la misma recta. Devuelve el nº de etiquetas."""
    var = variables(velas, e)
    ahora = datetime.now(timezone.utc)
    with _cerrojo:
        datos = _leer()
        previas = [x for x in datos["etiquetas"] if clave(x) == clave(e) and x["symbol"] == e["symbol"]]
        registro = dict(
            id=f"{e['symbol']}|{clave(e)}", symbol=e["symbol"], timeframe=e["timeframe"], tipo=e["tipo"], t1=e["t1"], t2=e["t2"], fractal_n=e["fractal_n"],
            enviado_utc=ahora.strftime("%Y-%m-%d %H:%M:%S"), envios=(previas[0].get("envios", 1) + 1) if previas else 1,
            veredicto=e["veredicto"], correccion=e["correccion"], nota=e["nota"], segundos_en_decidir=round(e["segundos"], 1),
            recta_usuario_puntos=dict(t1=e["c_t1"], p1=e["c_p1"], t2=e["c_t2"], p2=e["c_p2"]) if e["correccion"] == "dibujada" else None,
            parametros=dict(factor_ruptura_atr=e["factor"], fractal_n=e["fractal_n"], atr_periodo=config.ATR_PERIOD, toque_atr=trades15.TREND_TOUCH_ATR,
                            corte_atr=trades15.TREND_CUT_ATR, toques_minimos=trades15.TREND_MIN_TOUCHES, extension=trades15.TREND_EXTEND,
                            alcance_pivotes=trades15.TREND_PIVOT_REACH, vida_maxima_velas=trades15.TREND_MAX_SPAN, historico_desde=config.HISTORICO_DESDE.isoformat()),
            **var)
        datos["etiquetas"] = [x for x in datos["etiquetas"] if not (clave(x) == clave(e) and x["symbol"] == e["symbol"])] + [registro]
        datos["version"] = VERSION
        RUTA.parent.mkdir(exist_ok=True)
        tmp = RUTA.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(_limpio(datos), ensure_ascii=False, indent=1, allow_nan=False), encoding="utf-8")
        os.replace(tmp, RUTA)
        return len(datos["etiquetas"])
