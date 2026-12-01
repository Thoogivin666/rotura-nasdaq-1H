"""Estadísticas de una serie de operaciones: equity, drawdown y ratios. Todo en pips.

Cada operación es un dict con `pips` (resultado con signo), `entrada_t` y `salida_t` (segundos UTC). El equity se construye
por orden de salida. Sharpe y Sortino se calculan sobre el resultado diario (días laborables, con 0 los días sin cierres)
y se anualizan con 252 días; `sharpe_op` es el ratio por operación (media / desviación), sin anualizar.
"""
import math
from datetime import datetime, timedelta, timezone

DIAS_ANIO = 252


def _racha(valores, objetivo):
    mejor = actual = 0
    for v in valores:
        actual = actual + 1 if v == objetivo else 0
        mejor = max(mejor, actual)
    return mejor


def _media(xs):
    return sum(xs) / len(xs) if xs else 0.0


def _desv(xs):
    if len(xs) < 2:
        return 0.0
    m = _media(xs)
    return math.sqrt(sum((x - m) ** 2 for x in xs) / (len(xs) - 1))


def _dia(t):
    return datetime.fromtimestamp(t, timezone.utc).date()


def resultado_diario(ops):
    """Pips cerrados por día laborable, desde el primer al último cierre (0 los días sin operaciones)."""
    por_dia = {}
    for o in ops:
        d = _dia(o["salida_t"])
        por_dia[d] = por_dia.get(d, 0.0) + o["pips"]
    if not por_dia:
        return []
    dia, fin, serie = min(por_dia), max(por_dia), []
    while dia <= fin:
        if dia.weekday() < 5 or dia in por_dia:
            serie.append(por_dia.get(dia, 0.0))
        dia += timedelta(days=1)
    return serie


def curvas(ops):
    """(equity, drawdown): listas de [t, valor] por orden de salida, empezando en 0."""
    if not ops:
        return [], []
    orden = sorted(ops, key=lambda o: o["salida_t"])
    eq, pico, equity, dd = 0.0, 0.0, [[min(o["entrada_t"] for o in ops), 0.0]], [[min(o["entrada_t"] for o in ops), 0.0]]
    for o in orden:
        eq += o["pips"]
        pico = max(pico, eq)
        equity.append([o["salida_t"], round(eq, 2)])
        dd.append([o["salida_t"], round(eq - pico, 2)])
    return equity, dd


def metricas(ops):
    """Diccionario de métricas de las operaciones `ops` (lista vacía -> n = 0)."""
    n = len(ops)
    if not n:
        return dict(n=0)
    orden = sorted(ops, key=lambda o: o["salida_t"])
    pips = [o["pips"] for o in orden]
    ganadas, perdidas = [p for p in pips if p > 0], [p for p in pips if p < 0]
    bruto_g, bruto_p = sum(ganadas), -sum(perdidas)
    equity, dd = curvas(ops)
    max_dd = -min(v for _, v in dd)
    # Duración del peor drawdown: desde el último máximo hasta recuperarlo (o hasta el final).
    pico_t, dd_dias, peor_dias = equity[0][0], 0.0, 0.0
    pico_v = 0.0
    for (t, v) in equity:
        if v >= pico_v:
            peor_dias = max(peor_dias, (t - pico_t) / 86400)
            pico_v, pico_t = v, t
    peor_dias = max(peor_dias, (equity[-1][0] - pico_t) / 86400)
    diario = resultado_diario(ops)
    media_d, desv_d = _media(diario), _desv(diario)
    bajista = math.sqrt(_media([min(x, 0.0) ** 2 for x in diario]))
    anios = max((orden[-1]["salida_t"] - min(o["entrada_t"] for o in ops)) / (365.25 * 86400), 1 / 365.25)
    total = sum(pips)
    wr = len(ganadas) / n
    return dict(
        n=n, ganadas=len(ganadas), perdidas=len(perdidas), abiertas=0,
        win_rate=wr, ratio_wl=len(ganadas) / len(perdidas) if perdidas else None,
        pips_total=total, pips_medio=total / n,
        ganancia_media=_media(ganadas), perdida_media=_media(perdidas),
        payoff=(_media(ganadas) / -_media(perdidas)) if perdidas and ganadas else None,
        profit_factor=bruto_g / bruto_p if bruto_p else None,
        esperanza_r=wr - (1 - wr),   # cada operación arriesga 1R y el TP es 1:1
        mejor=max(pips), peor=min(pips),
        racha_ganadoras=_racha([p > 0 for p in pips], True), racha_perdedoras=_racha([p > 0 for p in pips], False),
        max_dd=max_dd, max_dd_dias=peor_dias,
        recuperacion=total / max_dd if max_dd else None,
        calmar=(total / anios) / max_dd if max_dd else None,
        sharpe=(media_d / desv_d * math.sqrt(DIAS_ANIO)) if desv_d else None,
        sortino=(media_d / bajista * math.sqrt(DIAS_ANIO)) if bajista else None,
        sharpe_op=(_media(pips) / _desv(pips)) if _desv(pips) else None,
        desv_op=_desv(pips),
        duracion_media_h=_media([(o["salida_t"] - o["entrada_t"]) / 3600 for o in ops]),
        ops_mes=n / (anios * 12),
        desde=min(o["entrada_t"] for o in ops), hasta=orden[-1]["salida_t"],
    )
