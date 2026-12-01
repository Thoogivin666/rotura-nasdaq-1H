/* TradingView Lightweight Charts™
 * Copyright (с) 2025 TradingView, Inc. https://www.tradingview.com/
 */
(() => {
  const $ = id => document.getElementById(id);
  const data = window.TAKUMI_DATA;
  if (!window.LightweightCharts || !data) {
    $('status').textContent = 'No se pudo cargar el gráfico. Ejecuta main.py para generar la página.';
    return;
  }
  const {instruments, timeframes, series, visibleCandles} = data;
  // Las velas llegan como filas [time, open, high, low, close] (HTML más ligero); aquí se pasan a objetos.
  for (const s of Object.values(series)) s.bars = s.bars.map(r => ({time: r[0], open: r[1], high: r[2], low: r[3], close: r[4]}));
  const FINE = ['M15'];   // temporalidades de entrada
  // Valores por defecto: ruptura fuerte = rango >= config.ATR_MULTIPLIER x ATR; fractales con N = 5.
  const state = {symbol: data.symbol, timeframe: data.timeframe, factor: data.atrMultiplier, fractalN: data.fractalN || 5, trail: 0, maxPips: null, fineTf: 'H1'};   // fineTf: temporalidad de la ruptura (H1: la misma que la recta)
  const defaults = {...state};
  // Variables editables desde Config; se recuerdan en el navegador.
  try {
    const saved = JSON.parse(localStorage.getItem('takumi-config') || '{}');
    for (const k of ['factor', 'fractalN']) if (Number.isFinite(saved[k])) state[k] = saved[k];
  } catch (e) { /* sin configuración guardada */ }

  const chart = LightweightCharts.createChart($('chart'), {
    autoSize: true,
    layout: {background: {type: 'solid', color: '#e5e7eb'}, textColor: '#475569', attributionLogo: true,
      panes: {enableResize: true, separatorColor: '#94a3b8', separatorHoverColor: '#2563eb'}},
    grid: {vertLines: {color: '#d3d8df'}, horzLines: {color: '#d3d8df'}},
    timeScale: {timeVisible: true, secondsVisible: false},
    rightPriceScale: {borderColor: '#b7c0cc'},
  });
  const candles = chart.addSeries(LightweightCharts.CandlestickSeries, {
    upColor: '#38c9a0', downColor: '#ed7180', borderVisible: false,
    wickUpColor: '#38c9a0', wickDownColor: '#ed7180',
  });

  // Fractales unidos en zigzag: máximo cuando el máximo de la vela supera los máximos de las N velas anteriores; mínimo cuando
  // su mínimo es inferior a los mínimos de las N anteriores. Una sola línea recta une un máximo con un mínimo, sucesivamente:
  // si salen varios del mismo tipo seguidos, solo se queda el más extremo (el máximo más alto o el mínimo más bajo).
  const zigzag = chart.addSeries(LightweightCharts.LineSeries, {
    color: '#7c3aed', lineWidth: 1,
    lastValueVisible: false, priceLineVisible: false, crosshairMarkerVisible: false,
  });
  let fractalsVisible = true;
  const computePivots = bars => {
    const n = state.fractalN, pivots = [], hist = [];
    const push = (time, value, high) => {
      const last = pivots.at(-1);
      if (last && last.high === high) {
        if (high ? value > last.value : value < last.value) { last.time = time; last.value = value; }
      } else pivots.push({time, value, high});
      // Máximo y mínimo vigentes del zigzag tras este fractal (para saber el «vector anterior» en cada instante, sin mirar al futuro).
      const a = pivots.at(-1), b = pivots.at(-2);
      hist.push({time, hi: a.high ? a.value : b?.value, lo: a.high ? b?.value : a.value});
    };
    if (fractalsVisible) {
      for (let i = n; i < bars.length; i++) {
        let up = true, down = true;
        for (let k = i - n; k < i && (up || down); k++) {
          if (bars[k].high >= bars[i].high) up = false;
          if (bars[k].low <= bars[i].low) down = false;
        }
        const b = bars[i];
        // Una vela que es máximo y mínimo a la vez: en una alcista primero el mínimo y luego el máximo; en una bajista, al revés.
        if (up && down) { if (b.close >= b.open) { push(b.time, b.low, false); push(b.time, b.high, true); } else { push(b.time, b.high, true); push(b.time, b.low, false); } }
        else if (up) push(b.time, b.high, true);
        else if (down) push(b.time, b.low, false);
      }
    }
    pivots.hist = hist;
    return pivots;
  };
  // Dos pivotes en la misma vela comparten marca de tiempo: la serie solo admite una por vela, se queda el último.
  const setZigzag = pivots => zigzag.setData(pivots.filter((p, i) => i === pivots.length - 1 || pivots[i + 1].time !== p.time).map(({time, value}) => ({time, value})));
  const drawFractals = bars => {
    const pivots = computePivots(bars);
    setZigzag(pivots);
    drawTrendlines(bars, pivots);
  };
  // Líneas de tendencia en todo el gráfico. Una recta A→B (A y B fractales del mismo tipo: máximos para la verde, con pendiente
  // negativa; mínimos para la roja, con pendiente positiva) es válida si ninguna mecha la corta (se pasa más de TREND_CUT_ATR ATR)
  // mientras vive y pasa por al menos TREND_MIN_TOUCHES fractales (a menos de TREND_TOUCH_ATR ATR), el primero incluido. Vive hasta la
  // primera vela cuya mecha la corta; si esa vela es fuerte (cuerpo que la atraviesa y rango >= `factor` ATR) lleva flecha.
  // Por cada fractal de partida se elige la recta con más fractales tocados (a igual número, la más larga) y después se elige el
  // conjunto de rectas sin solapes con más fractales en total. Tolerancias en ATR: cada timeframe usa su volatilidad.
  const TREND_TOUCH_ATR = 0.25, TREND_CUT_ATR = 0.45, TREND_MIN_TOUCHES = 3, TREND_EXTEND = 0.3;
  const TREND_PIVOT_REACH = 40;   // apoyos B probados por cada fractal de partida
  const TREND_MAX_SPAN = 800;     // velas máximas que vive una recta
  // Las rectas se dibujan con una primitiva de la serie de velas (un solo objeto que traza cada tramo por separado): una serie de
  // líneas por recta hacía el gráfico inusable en 1H (más de mil rectas) y una sola serie de líneas uniría los tramos entre sí.
  const trendLines = {
    segs: [], dots: [], chart: null, series: null, requestUpdate: null,
    attached({chart, series, requestUpdate}) { this.chart = chart; this.series = series; this.requestUpdate = requestUpdate; },
    detached() {},
    updateAllViews() {},
    paneViews() {
      const self = this;
      return [{zOrder: () => 'top', renderer: () => ({draw: target => target.useMediaCoordinateSpace(({context: ctx}) => {
        const ts = self.chart.timeScale();
        for (const s of self.segs) {
          const x1 = ts.timeToCoordinate(s.t1), x2 = ts.timeToCoordinate(s.t2), y1 = self.series.priceToCoordinate(s.v1), y2 = self.series.priceToCoordinate(s.v2);
          if (x1 === null || x2 === null || y1 === null || y2 === null) continue;
          ctx.lineWidth = s.width || 1;
          ctx.strokeStyle = s.color; ctx.beginPath(); ctx.moveTo(x1, y1); ctx.lineTo(x2, y2); ctx.stroke();
        }
        for (const d of self.dots) {   // asas de la línea manual seleccionada
          const x = ts.timeToCoordinate(d.t), y = self.series.priceToCoordinate(d.v);
          if (x === null || y === null) continue;
          ctx.lineWidth = 2; ctx.strokeStyle = d.color; ctx.fillStyle = '#fff';
          ctx.beginPath(); ctx.arc(x, y, 6, 0, 2 * Math.PI); ctx.fill(); ctx.stroke();
        }
      })})}];
    },
    set(segs, dots = []) { this.segs = segs; this.dots = dots; if (this.requestUpdate) this.requestUpdate(); },
  };
  candles.attachPrimitive(trendLines);
  // ATR(n) de las n velas previas a cada vela (0 donde no hay n velas previas), con el rango verdadero de cada vela.
  const atrSeries = bars => {
    const n = data.atrPeriod, tr = new Float64Array(bars.length), atr = new Float64Array(bars.length);
    for (let k = 0; k < bars.length; k++) {
      const b = bars[k];
      tr[k] = k ? Math.max(b.high - b.low, Math.abs(b.high - bars[k - 1].close), Math.abs(b.low - bars[k - 1].close)) : b.high - b.low;
    }
    let sum = 0;
    for (let k = 0; k < bars.length; k++) {
      if (k >= n) atr[k] = sum / n;
      sum += tr[k];
      if (k >= n) sum -= tr[k - n];
    }
    return atr;
  };
  // Vela de ruptura fuerte: abre del lado de la tendencia (su cuerpo atraviesa la recta) y su rango es al menos `factor` veces el
  // ATR de las velas previas (selector «Ruptura fuerte»).
  const strongCross = (bars, atr, x, low, lineValue) => {
    const b = bars[x];
    if (!atr[x] || (low ? b.open < lineValue : b.open > lineValue)) return false;
    return b.high - b.low >= state.factor * atr[x] - 1e-9;
  };
  const trendlines = (bars, atr, pivots, low) => {
    const n = bars.length, idx = new Map(bars.map((b, i) => [b.time, i]));
    const pts = pivots.filter(p => p.high !== low).map(p => ({x: idx.get(p.time), v: p.value}));
    const ext = x => low ? bars[x].low : bars[x].high;
    const cands = [];
    for (let i = 0; i < pts.length; i++) {
      const A = pts[i];
      let best = null;
      for (let j = i + 1; j < Math.min(i + 1 + TREND_PIVOT_REACH, pts.length); j++) {
        const B = pts[j], slope = (B.v - A.v) / (B.x - A.x);
        if (low ? slope <= 0 : slope >= 0) continue;
        const at = x => A.v + slope * (x - A.x);
        // Muerte de la recta: primera vela cuya mecha la corta más de TREND_CUT_ATR ATR.
        let death = -1;
        const stop = Math.min(n, A.x + TREND_MAX_SPAN);
        for (let x = A.x + 1; x < stop; x++) {
          const d = ext(x) - at(x);
          if (atr[x] && (low ? d < -TREND_CUT_ATR * atr[x] : d > TREND_CUT_ATR * atr[x])) { death = x; break; }
        }
        if (death !== -1 && death <= B.x) continue;
        const lim = death !== -1 ? death : stop;
        let touches = 0, lastTouch = A.x;
        for (let k = i; k < pts.length && pts[k].x < lim; k++) {
          const p = pts[k], a = atr[p.x] || Math.abs(p.v) * 0.006;
          if (Math.abs(p.v - at(p.x)) <= TREND_TOUCH_ATR * a) { touches++; lastTouch = p.x; }
        }
        if (touches < TREND_MIN_TOUCHES) continue;
        const end = death !== -1 ? death : Math.min(n - 1, stop - 1, lastTouch + Math.max(1, Math.round((lastTouch - A.x) * TREND_EXTEND)));
        if (!best || touches > best.touches || (touches === best.touches && end - A.x > best.end - best.ax)) {
          const c = death !== -1 ? bars[death].close : 0;
          best = {ax: A.x, ay: A.v, bx: B.x, by: B.v, end, touches, at, death, lastTouch,
                  strong: death !== -1 && (low ? c < at(death) : c > at(death)) && strongCross(bars, atr, death, low, at(death))};
        }
      }
      if (best) cands.push(best);
    }
    // Nunca hay dos rectas del mismo tipo a la vez. De todas las candidatas se elige el conjunto sin solapes que suma más fractales
    // tocados (programación dinámica de intervalos con peso): una recta larga con muchos toques gana a varias cortas con pocos, y
    // varias cortas con más toques ganan a una larga con pocos.
    cands.sort((p, q) => p.end - q.end);
    const m = cands.length, ends = cands.map(c => c.end), prev = new Int32Array(m), dp = new Float64Array(m + 1);
    for (let i = 0; i < m; i++) {            // prev[i]: última candidata que acaba antes de que empiece la i (-1 si no hay)
      let lo = 0, hi = i - 1, r = -1;
      while (lo <= hi) { const mid = (lo + hi) >> 1; if (ends[mid] <= cands[i].ax) { r = mid; lo = mid + 1; } else hi = mid - 1; }
      prev[i] = r;
    }
    for (let i = 0; i < m; i++) dp[i + 1] = Math.max(dp[i], cands[i].touches + dp[prev[i] + 1]);
    const out = [];
    for (let i = m; i > 0;) {
      if (dp[i] === dp[i - 1]) i--;
      else { out.push(cands[i - 1]); i = prev[i - 1] + 1; }
    }
    out.reverse();
    return out.map(l => ({
      points: [{time: bars[l.ax].time, value: l.ay}, {time: bars[l.end].time, value: l.at(l.end)}],
      strong: l.strong ? {time: bars[l.end].time, low} : null,
      line: l,
    }));
  };

  const h1Bars = () => series[`${state.symbol}|H1`].bars;
  const barIndex = new WeakMap();
  const indexOf = (bars, t) => {
    if (!barIndex.has(bars)) barIndex.set(bars, new Map(bars.map((b, i) => [b.time, i])));
    return barIndex.get(bars).get(t);
  };
  const getLines = (bars, atr, pivots, low) => pivots.length ? trendlines(bars, atr, pivots, low) : [];

  let breakouts = [], fineOps = [];   // fineOps: operaciones de 15m, para señalarlas en la vista H1
  const isFine = () => FINE.includes(state.timeframe);
  const currentOps = () => isFine() ? breakouts : state.timeframe === 'H1' ? fineOps : [];
  const drawTrendlines = (bars, pivots) => {
    breakouts = [];
    const segs = [], atr = atrSeries(bars);
    for (const [low, color] of [[true, '#e11d2e'], [false, '#16a34a']]) {
      for (const {points: [p, q], strong} of getLines(bars, atr, pivots, low)) {
        segs.push({t1: p.time, v1: p.value, t2: q.time, v2: q.value, color, width: 1});
        if (strong) breakouts.push(strong);
      }
    }
    // Vista H1: se señalan también las operaciones de 15m (vela H1 que contiene la entrada) con su SL y TP.
    fineOps = state.timeframe === 'H1' && series[`${state.symbol}|${state.fineTf}`] ? drawFine(series[`${state.symbol}|${state.fineTf}`].bars, true) : [];
    const hora = t => Math.floor(t / 3600) * 3600;
    for (const t of fineOps) if (t.tp !== null) {
      const fin = hora(t.exit) + 4 * 3600;
      segs.push({t1: hora(t.time), v1: t.sl, t2: fin, v2: t.sl, color: '#f97316'}, {t1: hora(t.time), v1: t.tp, t2: fin, v2: t.tp, color: '#2563eb'});
    }
    trendLines.set(segs);
    drawMarkers();
  };
  // Vista de 15m: las rectas se definen en H1 (fractales, toques, muerte de la recta) y aquí se proyectan sobre las velas de 15m.
  // La flecha va en la primera vela de 15m, desde el último toque de la recta hasta la vela H1 que la mata (o hasta el final de la recta si sigue viva), que la cierra al otro lado
  // (abriendo del lado de la tendencia) con un rango >= `factor` x ATR de 15m.
  // Con `soloOperaciones` no dibuja nada (zigzag, rectas ni flechas): devuelve las operaciones, para marcarlas en la vista H1.
  const drawFine = (bars15, soloOperaciones = false) => {
    const h1 = series[`${state.symbol}|H1`].bars, t0 = bars15[0].time, tN = bars15.at(-1).time;
    const tf = soloOperaciones ? state.fineTf : state.timeframe, tfSec = timeframes.find(x => x.id === tf).seconds;   // temporalidad de entrada
    const pivots = computePivots(h1);
    if (!soloOperaciones) setZigzag(pivots.filter(p => p.time >= t0));
    const atrH = atrSeries(h1), atr15 = atrSeries(bars15);
    const h1x = t => {   // índice H1 fraccionario de un instante
      let lo = 0, hi = h1.length - 1, r = -1;
      while (lo <= hi) { const mid = (lo + hi) >> 1; if (h1[mid].time <= t) { r = mid; lo = mid + 1; } else hi = mid - 1; }
      return r < 0 ? -1 : r + Math.min(0.999, (t - h1[r].time) / 3600);
    };
    const from = t => {   // primer índice de 15m con tiempo >= t
      let lo = 0, hi = bars15.length;
      while (lo < hi) { const mid = (lo + hi) >> 1; if (bars15[mid].time < t) lo = mid + 1; else hi = mid; }
      return lo;
    };
    const segs = [], hist = pivots.hist;
    // Extremo del vector anterior a un instante: último máximo (venta) o mínimo (compra) del zigzag H1 con la vela ya cerrada.
    const previousExtreme = (t, low) => {
      let lo = 0, hi = hist.length - 1, r = -1;
      while (lo <= hi) { const mid = (lo + hi) >> 1; if (hist[mid].time + 3600 <= t) { r = mid; lo = mid + 1; } else hi = mid - 1; }
      return r < 0 ? undefined : (low ? hist[r].hi : hist[r].lo);
    };
    // Entrada al cierre de la vela de 15m que rompe; SL en el extremo del vector anterior; TP a la misma distancia (1:1).
    const trade = (k, low, entry) => {
      const b = bars15[k];
      let sl = previousExtreme(b.time, low);
      // Límite SL/TP (slider): si el extremo del vector anterior queda a más de `maxPips` pips de la entrada, el SL se acerca a esa
      // distancia y el TP queda a la misma (1:1).
      // Con el límite activado, 0 pips es literal: el SL queda a un punto (0,1 pip) de la entrada y casi todo acaba en SL.
      const maxDist = state.maxPips === null ? 0 : (state.maxPips || 0.1) / pipMult();
      if (sl !== undefined && maxDist && Math.abs(entry - sl) > maxDist && (low ? sl > entry : sl < entry)) sl = low ? entry + maxDist : entry - maxDist;
      const t = {time: b.time, low, entry, sl, tp: null, result: null, exit: null, k, exitPrice: null, path: []};
      if (sl === undefined || (low ? sl <= entry : sl >= entry)) return t;
      t.tp = entry + (entry - sl);
      // Trail TP (selector «Trail TP»): al tocar el TP original no se cierra; se sigue el mejor precio alcanzado con un margen de
      // state.trail x la distancia del TP original, y se cierra cuando el precio retrocede ese margen desde el mejor precio. Dentro de
      // una vela no se conoce el orden del precio: el stop de la vela anterior se mira primero (con hueco, se sale a la apertura) y
      // después se sube con el nuevo extremo; si la vela cierra más allá del nuevo stop, se sale en él.
      const margen = state.trail * Math.abs(t.tp - entry);
      // Si la operación está resuelta con velas de 1 s (velas1s_trail.py -> data.tickTrail) se usa ese resultado: el trail con velas de 1 s.
      const registro = margen ? (data.tickTrail || {})[`${state.symbol}|${tf}|${b.time}|${low ? 'V' : 'C'}`] : null;
      const tick = registro && Math.abs(registro.sl - sl) < 1e-9 && Math.abs(registro.entrada - entry) < 1e-9 ? registro.r[Math.round(state.trail * 100)] : null;
      if (tick) {
        const idx = Math.min(from(tick[1] - tick[1] % tfSec), bars15.length - 1);
        Object.assign(t, {result: tick[0], exit: bars15[idx].time, exitIdx: idx, exitPrice: tick[2], path: tick[3], ticks: true});
        return t;
      }
      let mejor = null;
      const salir = (j, precio) => { t.result = 'TP'; t.exit = bars15[j].time; t.exitIdx = j; t.exitPrice = precio; };
      for (let j = k + 1; j < bars15.length && !t.result; j++) {
        const c = bars15[j];
        if (mejor === null) {
          const hitSl = low ? c.high >= sl : c.low <= sl, hitTp = low ? c.low <= t.tp : c.high >= t.tp;
          if (hitSl) { t.result = 'SL'; t.exit = c.time; t.exitIdx = j; t.exitPrice = sl; break; }   // en la misma vela se toma el SL
          if (!hitTp) continue;
          if (!margen) { salir(j, t.tp); break; }
          mejor = low ? c.low : c.high;   // el trail se activa en esta vela
        } else {
          const stop = low ? mejor + margen : mejor - margen;
          if (low ? c.high >= stop : c.low <= stop) { salir(j, low ? Math.max(stop, c.open) : Math.min(stop, c.open)); break; }
          mejor = low ? Math.min(mejor, c.low) : Math.max(mejor, c.high);
        }
        const stop = low ? mejor + margen : mejor - margen;
        t.path.push([c.time, stop]);   // SL del trail vigente tras esta vela
        if (low ? c.close >= stop : c.close <= stop) salir(j, stop);
      }
      if (!t.result && mejor !== null) { t.result = 'TP'; t.exit = bars15.at(-1).time; t.exitIdx = bars15.length - 1; t.exitPrice = bars15.at(-1).close; }   // trail aún abierto
      if (!t.result) { t.result = 'abierta'; t.exit = bars15.at(-1).time; t.exitIdx = bars15.length - 1; }
      return t;
    };
    const ops = [];
    for (const [low, color] of [[true, '#e11d2e'], [false, '#16a34a']]) {
      for (const {line: l} of getLines(h1, atrH, pivots, low)) {
        const tEnd = h1[l.end].time + 3600;
        if (tEnd <= t0 || h1[l.ax].time > tN) continue;
        const i0 = from(h1[l.ax].time), i1 = from(tEnd) - 1;
        if (i1 < i0) continue;
        segs.push({t1: bars15[i0].time, v1: l.at(h1x(bars15[i0].time)), t2: bars15[i1].time, v2: l.at(h1x(bars15[i1].time)), color});
        for (let k = from(h1[Math.min(l.lastTouch + 1, h1.length - 1)].time); k <= i1; k++) {
          const b = bars15[k], x = h1x(b.time);
          if (l.death !== -1 && x >= l.death + 1) break;
          const v = l.at(x);
          if (!atr15[k]) continue;
          const crosses = low ? b.open >= v && b.close < v : b.open <= v && b.close > v;
          const entry = crosses && b.high - b.low >= state.factor * atr15[k] - 1e-9 ? b.close : null;
          if (entry !== null) { ops.push(trade(k, low, entry)); break; }
        }
      }
    }
    if (soloOperaciones) return ops;
    breakouts = ops;
    for (const t of breakouts) if (t.tp !== null) {
      // Las líneas se prolongan unas velas más allá de la salida para que se vean aunque el trade acabe enseguida.
      const end = bars15[Math.min(bars15.length - 1, t.exitIdx + 16)].time;
      segs.push({t1: t.time, v1: t.sl, t2: end, v2: t.sl, color: '#f97316'}, {t1: t.time, v1: t.tp, t2: end, v2: t.tp, color: '#2563eb'});
      // SL móvil del trail: escalones que suben (compra) o bajan (venta) con cada nuevo extremo, hasta la salida.
      for (let i = 0; i < t.path.length; i++) {
        const [ti, vi] = t.path[i], next = t.path[i + 1], tf = next ? next[0] : end;
        segs.push({t1: ti, v1: vi, t2: tf, v2: vi, color: '#a21caf'});
        if (next && next[1] !== vi) segs.push({t1: tf, v1: vi, t2: tf, v2: next[1], color: '#a21caf'});
      }
    }
    trendLines.set(segs);
    drawMarkers();
  };
  const redraw = bars => train.open ? trainRedraw() : isFine() ? drawFine(bars) : drawFractals(bars);
  $('toggle-fractals').addEventListener('click', e => {
    fractalsVisible = !fractalsVisible;
    e.currentTarget.textContent = fractalsVisible ? 'Hide' : 'Show';
    e.currentTarget.setAttribute('aria-pressed', fractalsVisible);
    redraw(current().bars);
  });
  const markers = LightweightCharts.createSeriesMarkers(candles, []);
  const current = () => series[`${state.symbol}|${state.timeframe}`];
  // Ruptura fuerte de una recta de tendencia: flecha verde hacia arriba si rompe una bajista, roja hacia abajo si rompe una alcista.
  const drawMarkers = () => {
    // En H1 las flechas de las operaciones van en la vela H1 que contiene la entrada de 15m.
    const marks = [...breakouts, ...(state.timeframe === 'H1' ? fineOps : [])].map(b => {
      const time = state.timeframe === 'H1' && b.result ? Math.floor(b.time / 3600) * 3600 : b.time;
      const m = b.low ? {time, position: 'aboveBar', shape: 'arrowDown', color: '#dc2626', size: 1.5}
                      : {time, position: 'belowBar', shape: 'arrowUp', color: '#16a34a', size: 1.5};
      return b.result ? {...m, text: b.result} : m;
    }).sort((x, y) => x.time - y.time);
    markers.setMarkers(marks);
    $('signals').textContent = breakouts.length.toLocaleString('es-ES');
    fillTradeList();
    const ops = currentOps(), count = r => ops.filter(b => b.result === r).length;
    $('trades').textContent = ops.some(b => b.result) ? `${count('TP')} / ${count('SL')}` + (count('abierta') ? ` (+${count('abierta')} abierta)` : '') : '—';
  };

  // Lista de operaciones de la vista 15m: pips con signo (±riesgo); al pulsar una fila el gráfico va a esa operación.
  const fillTradeList = () => {
    const trades = currentOps().filter(b => b.result).sort((a, b) => a.time - b.time);
    $('trade-list').hidden = !trades.length;
    const mult = pipMult(), fmt = v => (v >= 0 ? '+' : '') + v.toFixed(1).replace('.', ',');
    const pips = t => t.exitPrice === null ? 0 : (t.low ? t.entry - t.exitPrice : t.exitPrice - t.entry) * mult;
    const wins = trades.filter(t => t.result === 'TP').length, losses = trades.filter(t => t.result === 'SL').length;
    $('trade-total').textContent = `${wins} TP / ${losses} SL · ${fmt(trades.reduce((s, t) => s + pips(t), 0))} puntos` +
      (state.trail ? ` · trail con velas de 1 s en ${trades.filter(t => t.ticks && t.result === 'TP').length} de ${wins} TP` : '');
    $('trade-rows').replaceChildren(...trades.map(t => {
      const row = document.createElement('button');
      row.type = 'button';
      row.className = `trade-row ${t.result === 'TP' ? 'tp' : t.result === 'SL' ? 'sl' : ''}`;
      const iso = new Date(t.time * 1000).toISOString(), when = `${iso.slice(8, 10)}/${iso.slice(5, 7)}/${iso.slice(0, 4)} ${iso.slice(11, 16)}`;
      row.innerHTML = `<span>${when}</span><span>${t.low ? 'V' : 'C'} ${t.result}</span><b>${fmt(pips(t))}</b>`;
      row.addEventListener('click', () => chart.timeScale().setVisibleRange({from: t.time - 86400, to: Math.min(t.exit, t.time + 4 * 86400) + 12 * 3600}));
      return row;
    }));
  };

  const fit = () => {
    const {bars} = current();
    if (!bars.length) return;
    chart.timeScale().setVisibleLogicalRange({from: Math.max(0, bars.length - visibleCandles), to: bars.length + 2});
  };
  // Botón «Ajustar gráfico»: en el entrenamiento IA encuadra la recta que hay que valorar; en el histórico centra el gráfico en la fecha
  // que se está viendo (el centro de lo visible) con VISIBLE_CANDLES velas. Al abrir la página se sigue yendo a las últimas velas (fit).
  $('fit').addEventListener('click', () => {
    chart.priceScale('right').applyOptions({autoScale: true});   // si se arrastró la escala de precios, vuelve el ajuste vertical automático
    if (train.open) { if (train.cand) trainFocus(); return; }
    const {bars} = current(), range = chart.timeScale().getVisibleLogicalRange();
    if (!bars.length || !range) { fit(); return; }
    const centro = (range.from + range.to) / 2, mitad = visibleCandles / 2;
    chart.timeScale().setVisibleLogicalRange({from: centro - mitad, to: centro + mitad});
  });
  const limitRange = $('limit-range'), limitOn = $('limit-on');
  limitRange.addEventListener('input', () => { $('limit-value').textContent = `${limitRange.value} puntos`; });
  const applyLimit = () => { state.maxPips = limitOn.getAttribute('aria-pressed') === 'true' ? Number(limitRange.value) : null; render(true); };
  limitRange.addEventListener('change', applyLimit);
  limitOn.addEventListener('click', () => {
    const on = limitOn.getAttribute('aria-pressed') !== 'true';
    limitOn.setAttribute('aria-pressed', on);
    limitRange.disabled = !on;
    applyLimit();
  });
  const stamp = time => new Date(time * 1000).toISOString().replace('T', ' ').slice(0, 16) + ' UTC';
  const precision = () => instruments.find(i => i.symbol === state.symbol).precision;
  // Pips por unidad de precio: 1 / tamaño del pip del instrumento (NQ: 1 pip = 1 punto); sin él, 100 (yen) o 10000.
  const pipMult = () => { const i = instruments.find(x => x.symbol === state.symbol); return i.pip ? 1 / i.pip : i.precision === 3 ? 100 : 10000; };

  const last0 = bars => bars[bars.length - 1];
  const render = (keepView = false, range = null) => {
    const {bars} = current(), p = precision();
    candles.applyOptions({priceFormat: {type: 'price', precision: p, minMove: Math.pow(10, -p)}});
    candles.setData(bars);
    redraw(bars);
    // Al cambiar de temporalidad o instrumento se conservan las fechas que se estaban mirando (si hay velas en ese tramo).
    if (range && bars.length && range.from <= last0(bars).time && range.to >= bars[0].time) chart.timeScale().setVisibleRange(range);
    else if (!keepView) fit();
    $('limit-box').hidden = !(isFine() || state.timeframe === 'H1');
    const label = instruments.find(i => i.symbol === state.symbol).label, tf = timeframes.find(t => t.id === state.timeframe).label;
    $('title').textContent = document.title = `Proyecto Takumi · ${state.symbol} ${tf}`;
    $('instrument-select').value = state.symbol;
    $('timeframe-select').value = state.timeframe;
    const last = bars.at(-1), format = value => Number.isFinite(value) ? value.toFixed(p) : '—';
    for (const k of ['close', 'open', 'high', 'low']) $(k).textContent = last ? format(last[k]) : '—';
    $('status').textContent = last
      ? `${label} · ${bars.length.toLocaleString('es-ES')} velas ${tf} · ${stamp(bars[0].time)} → ${stamp(last.time)} · generado ${data.generated}`
      : 'Sin velas.';
  };


  // ---- Ayudantes de ratón (los usa el dibujo de la recta en el entrenamiento IA) -----------------------------------------------------
  const container = $('chart');
  const mouse = ev => { const r = container.getBoundingClientRect(); return {x: ev.clientX - r.left, y: ev.clientY - r.top}; };
  const toPoint = ({x, y}) => {   // posición del ratón -> vela H1 (la más cercana) y precio
    const bars = h1Bars(), logical = chart.timeScale().coordinateToLogical(x), price = candles.coordinateToPrice(y);
    if (logical === null || price === null) return null;
    return {t: bars[Math.max(0, Math.min(bars.length - 1, Math.round(logical)))].time, p: price};
  };

  // ---- Panel «Entrenamiento IA» -----------------------------------------------------------------------------------------------------
  // Enseña de una en una las rectas automáticas de H1 (al azar entre las que aún no tienen etiqueta). Eliges Bien / Mal / Duda / Otro;
  // si es Mal, «No existe» o dibujas tú la recta correcta (dos clics y asas para ajustarla); y pulsas «Enviar». El servidor añade la
  // etiqueta, con todas las variables de la recta, a entrenamiento/etiquetas_rectas.json (POST /api/etiquetas, ver quant/etiquetas.py).
  // Una recta se identifica por (tipo, vela A, vela B, N de fractales).
  const train = {open: false, sig: null, list: [], pivots: [], labels: new Map(), history: [], skipped: new Set(), cand: null,
                 verdict: null, correccion: '', edit: null, drawing: null, drag: null, busy: false, shownAt: 0};
  const trainKey = (tipo, t1, t2, n) => `${tipo}|${t1}|${t2}|${n}`;
  const trainMsg = (text, error = false) => { $('train-msg').textContent = text; $('train-msg').className = error ? 'error' : ''; };
  const trainDrawing = () => train.verdict === 'mal' && train.correccion === 'dibujada';
  const trainReady = () => !!train.cand && !!train.verdict && (train.verdict !== 'mal' || train.correccion === 'no_existe' || (trainDrawing() && !!train.edit));
  const trainCandidates = () => {
    const bars = h1Bars(), atr = atrSeries(bars), out = [];
    train.pivots = computePivots(bars);
    for (const low of [true, false]) for (const {points, strong, line: l} of train.pivots.length ? trendlines(bars, atr, train.pivots, low) : []) {
      const tipo = low ? 'R' : 'V';
      out.push({key: trainKey(tipo, bars[l.ax].time, bars[l.bx].time, state.fractalN), tipo, low, l, points, strong});
    }
    return out;
  };
  const trainLoad = async () => {
    const r = await fetch(`/api/etiquetas?symbol=${encodeURIComponent(state.symbol)}`);
    const body = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(body.error || `error ${r.status}`);
    train.labels = new Map(body.map(e => [trainKey(e.tipo, e.t1, e.t2, e.fractal_n), e]));
  };
  const trainUI = () => {
    const done = !train.cand;
    for (const b of $('train-verdict').querySelectorAll('button')) { b.setAttribute('aria-pressed', b.dataset.v === train.verdict); b.disabled = done; }
    $('train-mal').hidden = done || train.verdict !== 'mal';
    $('train-noexiste').setAttribute('aria-pressed', train.correccion === 'no_existe');
    $('train-dibujar').setAttribute('aria-pressed', trainDrawing());
    $('train-rehacer').hidden = !trainDrawing();
    $('train-hint').textContent = !trainDrawing() ? '' : train.edit ? 'Arrastra los puntos para ajustarla.' : train.drawing ? 'Haz clic en el segundo punto.' : 'Haz clic en el primer punto de tu recta.';
    $('train-enviar').disabled = !trainReady() || train.busy;
    $('train-nota').disabled = done;
    $('train-prev').disabled = !train.history.length;
    $('train-skip').disabled = done;
    container.style.cursor = trainDrawing() && !train.edit ? 'crosshair' : '';
  };
  const trainProgress = () => {
    const cuenta = v => train.list.filter(c => train.labels.get(c.key)?.veredicto === v).length;
    const hechas = train.list.filter(c => train.labels.has(c.key)).length;
    $('train-progress').textContent = `Enviadas ${hechas} de ${train.list.length} · bien ${cuenta('bien')} · mal ${cuenta('mal')} · duda ${cuenta('duda')} · otro ${cuenta('otro')}`;
  };
  const trainInfo = () => {
    const c = train.cand, bars = h1Bars();
    if (!c) { $('train-info').textContent = 'No quedan rectas por etiquetar con esta configuración.'; return; }
    const l = c.l, prev = train.labels.get(c.key);
    $('train-info').innerHTML = (c.low ? '<b style="color:#e11d2e">Roja</b>: soporte (mínimos ascendentes), ruptura a la baja' : '<b style="color:#16a34a">Verde</b>: resistencia (máximos descendentes), ruptura al alza') +
      `<br>${l.touches} toques · ${stamp(bars[l.ax].time).slice(0, 16)} → ${stamp(bars[l.end].time).slice(0, 16)} · ${l.death !== -1 ? 'rota' : 'sigue viva'}` +
      (prev ? `<br><i>Ya la enviaste: ${prev.veredicto}${prev.correccion ? ' (' + prev.correccion.replace('_', ' ') + ')' : ''}. Si la reenvías, sustituye a la anterior.</i>` : '');
  };
  // Recta del usuario con sus puntos ordenados por vela; se prolonga hasta el final de la recta automática para compararlas.
  const trainUserSegment = e => {
    const bars = h1Bars();
    let x1 = indexOf(bars, e.t1), x2 = indexOf(bars, e.t2), p1 = e.p1, p2 = e.p2;
    if (x1 > x2) [x1, x2, p1, p2] = [x2, x1, p2, p1];
    const end = Math.max(x2, train.cand.l.end), slope = (p2 - p1) / (x2 - x1);
    return {t1: bars[x1].time, v1: p1, t2: bars[end].time, v2: p1 + slope * (end - x1), color: '#2563eb', width: 3};
  };
  const trainDraw = () => {
    const c = train.cand, segs = [], dots = [];
    if (c) {
      const [p, q] = c.points, descartada = train.verdict === 'mal';   // con «Mal» la automática queda en gris, como referencia
      segs.push({t1: p.time, v1: p.value, t2: q.time, v2: q.value, color: descartada ? '#94a3b8' : c.low ? '#e11d2e' : '#16a34a', width: descartada ? 1 : 3});
      if (trainDrawing() && train.edit) {
        segs.push(trainUserSegment(train.edit));
        dots.push({t: train.edit.t1, v: train.edit.p1, color: '#2563eb'}, {t: train.edit.t2, v: train.edit.p2, color: '#2563eb'});
      } else if (trainDrawing() && train.drawing) dots.push({t: train.drawing.t, v: train.drawing.p, color: '#2563eb'});
    }
    trendLines.set(segs, dots);
    markers.setMarkers(c && c.strong ? [c.low ? {time: c.strong.time, position: 'aboveBar', shape: 'arrowDown', color: '#dc2626', size: 1.5}
                                                : {time: c.strong.time, position: 'belowBar', shape: 'arrowUp', color: '#16a34a', size: 1.5}] : []);
  };
  const trainRedraw = () => {
    if (train.sig !== `${state.symbol}|${state.fractalN}|${state.factor}`) trainRefresh();   // cambiaron los fractales o la ruptura fuerte
    setZigzag(train.pivots);
    trainDraw();
  };
  // Encuadra la recta a valorar (con 25 velas de margen a cada lado).
  const trainFocus = () => {
    chart.priceScale('right').applyOptions({autoScale: true});
    const c = train.cand, bars = h1Bars();
    if (c) chart.timeScale().setVisibleLogicalRange({from: Math.max(0, c.l.ax - 25), to: Math.min(bars.length + 2, c.l.end + 25)});
  };
  const trainShow = () => {
    train.verdict = null; train.correccion = ''; train.edit = null; train.drawing = null; train.shownAt = performance.now();
    $('train-nota').value = '';
    trainProgress(); trainInfo(); trainUI();
    trainFocus();
    setZigzag(train.pivots);
    trainDraw();
  };
  const trainPick = () => {
    let pending = train.list.filter(c => !train.labels.has(c.key) && !train.skipped.has(c.key));
    if (!pending.length && train.skipped.size) { train.skipped.clear(); pending = train.list.filter(c => !train.labels.has(c.key)); }
    return pending[Math.floor(Math.random() * pending.length)] || null;
  };
  // Recalcula las candidatas; si la recta que se estaba viendo sigue existiendo se conserva, si no se elige otra.
  function trainRefresh() {
    train.sig = `${state.symbol}|${state.fractalN}|${state.factor}`;
    const actual = train.cand && train.cand.key;
    train.list = trainCandidates();
    train.history = []; train.skipped.clear();
    train.cand = train.list.find(c => c.key === actual) || trainPick();
    trainShow();
  }
  const trainNext = () => { train.cand = trainPick(); trainShow(); };
  const trainEnviar = async () => {
    if (!trainReady() || train.busy) return;
    const c = train.cand, bars = h1Bars(), l = c.l, e = train.edit;
    const body = {symbol: state.symbol, timeframe: 'H1', tipo: c.tipo, t1: bars[l.ax].time, t2: bars[l.bx].time, p1: l.ay, p2: l.by, fractal_n: state.fractalN,
                  t_ultimo: bars[l.lastTouch].time, t_fin: bars[l.end].time, toques: l.touches, murio: l.death !== -1, factor: state.factor,
                  veredicto: train.verdict, correccion: train.correccion, nota: $('train-nota').value.trim(),
                  segundos: (performance.now() - train.shownAt) / 1000};
    if (trainDrawing()) {   // puntos de la recta dibujada, por orden de vela
      const [a, b] = indexOf(bars, e.t1) <= indexOf(bars, e.t2) ? [[e.t1, e.p1], [e.t2, e.p2]] : [[e.t2, e.p2], [e.t1, e.p1]];
      Object.assign(body, {c_t1: a[0], c_p1: a[1], c_t2: b[0], c_p2: b[1]});
    }
    train.busy = true; trainUI(); trainMsg('Enviando…');
    try {
      const r = await fetch('/api/etiquetas', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)});
      const res = await r.json().catch(() => ({}));
      if (!r.ok) throw new Error(res.error || `error ${r.status}`);
      train.labels.set(c.key, {tipo: c.tipo, t1: body.t1, t2: body.t2, fractal_n: body.fractal_n, veredicto: body.veredicto, correccion: body.correccion});
      train.history.push(c);
      train.busy = false;
      trainNext();
      trainMsg(`Enviada. ${res.total} etiquetas en ${res.fichero}.`);
    } catch (err) {
      train.busy = false; trainUI();
      trainMsg(`No se pudo enviar: ${err.message}. ¿Está en marcha el servidor (python main.py)?`, true);
    }
  };
  const trainChoose = v => {
    if (!train.open || !train.cand) return;
    train.verdict = v;
    if (v !== 'mal') { train.correccion = ''; train.edit = null; train.drawing = null; }
    trainUI(); trainDraw();
  };
  for (const b of $('train-verdict').querySelectorAll('button')) b.addEventListener('click', () => trainChoose(b.dataset.v));
  $('train-noexiste').addEventListener('click', () => { train.correccion = 'no_existe'; train.edit = null; train.drawing = null; trainUI(); trainDraw(); });
  const trainStartDraw = () => { train.correccion = 'dibujada'; train.edit = null; train.drawing = null; trainUI(); trainDraw(); };
  $('train-dibujar').addEventListener('click', trainStartDraw);
  $('train-rehacer').addEventListener('click', trainStartDraw);
  $('train-enviar').addEventListener('click', trainEnviar);
  $('train-skip').addEventListener('click', () => { if (train.cand) { train.skipped.add(train.cand.key); trainNext(); trainMsg(''); } });
  $('train-prev').addEventListener('click', () => { if (train.history.length) { train.cand = train.history.pop(); trainShow(); trainMsg(''); } });

  // Dibujar la recta correcta: dos clics y después asas para ajustarla (dos clics, como en cualquier herramienta de dibujo).
  const trainHandle = ({x, y}) => {
    const ts = chart.timeScale();
    for (const which of [1, 2]) {
      const cx = ts.timeToCoordinate(train.edit[`t${which}`]), cy = candles.priceToCoordinate(train.edit[`p${which}`]);
      if (cx !== null && cy !== null && Math.hypot(x - cx, y - cy) <= 10) return which;
    }
    return null;
  };
  container.addEventListener('mousedown', ev => {
    if (!train.open || !trainDrawing() || ev.button !== 0) return;
    const m = mouse(ev), bars = h1Bars();
    if (!train.edit) {
      const pt = toPoint(m);
      if (!pt) return;
      ev.stopPropagation();
      if (!train.drawing) { train.drawing = pt; trainUI(); trainDraw(); return; }
      if (indexOf(bars, pt.t) === indexOf(bars, train.drawing.t)) return;   // los dos puntos deben estar en velas distintas
      train.edit = {t1: train.drawing.t, p1: train.drawing.p, t2: pt.t, p2: pt.p}; train.drawing = null;
      trainUI(); trainDraw();
      return;
    }
    const which = trainHandle(m);
    if (which) { train.drag = which; chart.applyOptions({handleScroll: false, handleScale: false}); ev.stopPropagation(); }
  }, true);
  const trainApplyDrag = ev => {
    const pt = train.drag && train.edit ? toPoint(mouse(ev)) : null;
    if (!pt) return;
    const otro = train.drag === 1 ? 2 : 1, bars = h1Bars();
    if (indexOf(bars, pt.t) === indexOf(bars, train.edit[`t${otro}`])) return;   // nunca en la misma vela que el otro punto
    train.edit[`t${train.drag}`] = pt.t; train.edit[`p${train.drag}`] = pt.p;
  };
  let trainPendingDrag = false;
  window.addEventListener('mousemove', ev => {
    if (!train.drag || trainPendingDrag) return;
    trainPendingDrag = true;
    requestAnimationFrame(() => { trainPendingDrag = false; if (train.drag) { trainApplyDrag(ev); trainDraw(); } });
  });
  window.addEventListener('mouseup', ev => {
    if (!train.drag) return;
    trainApplyDrag(ev);
    train.drag = null;
    chart.applyOptions({handleScroll: true, handleScale: true});
    trainDraw();
  });
  // Atajos: 1-4 eligen veredicto, Intro envía, Esc deshace el dibujo.
  window.addEventListener('keydown', ev => {
    if (!train.open || /INPUT|SELECT|TEXTAREA|BUTTON/.test(document.activeElement.tagName) || ev.ctrlKey || ev.metaKey || ev.altKey) return;
    if (ev.key === 'Enter') { ev.preventDefault(); trainEnviar(); }
    else if (ev.key === 'Escape') { train.correccion = ''; train.edit = null; train.drawing = null; trainUI(); trainDraw(); }
    else if (['1', '2', '3', '4'].includes(ev.key)) trainChoose(['bien', 'mal', 'duda', 'otro'][Number(ev.key) - 1]);
  });
  const trainStart = async () => {
    // Las rectas se enseñan en H1, con las automáticas y los fractales visibles.
    state.timeframe = 'H1'; fractalsVisible = true;
    $('toggle-fractals').textContent = 'Hide'; $('toggle-fractals').setAttribute('aria-pressed', true);
    try { await trainLoad(); } catch (e) {
      alert(`No se pueden cargar las etiquetas (${e.message}).\nAbre el panel con el servidor en marcha (python main.py o python servidor.py): el entrenamiento guarda en un fichero JSON a través de él.`);
      return;
    }
    $('train-panel').hidden = false; $('trade-list').hidden = true; trainMsg('');
    train.open = true; train.cand = null; train.sig = null;
    render(true);   // dibuja las velas H1 y, por redraw, calcula las rectas y deja el panel listo
  };

  // Selectores de la cabecera.
  const fill =(id, items, value, label, set) => {
    const select = $(id);
    for (const item of items) select.append(new Option(label(item), value(item)));
    select.addEventListener('change', () => { const range = chart.timeScale().getVisibleRange(); set(select.value); render(false, range); });
  };
  fill('instrument-select', instruments, i => i.symbol, i => i.symbol === 'NQ' ? 'Nasdaq' : `${i.symbol.slice(0, 3)}/${i.symbol.slice(3)}`, v => { state.symbol = v; });
  fill('timeframe-select', timeframes, t => t.id, t => t.label, v => { state.timeframe = v; });
  // Panel Config y menú de la ruptura fuerte: ambos editan las mismas variables.
  const controls = [
    {key: 'factor', id: 'cfg-atr', show: v => v.toFixed(1), toInput: v => v, fromInput: v => v},
    {key: 'fractalN', id: 'cfg-fractal', show: v => v, toInput: v => v, fromInput: v => v},
  ];
  const atrSelect = $('atr-select');
  const refreshControls = () => {
    for (const c of controls) { $(c.id).value = c.toInput(state[c.key]); $(`${c.id}-value`).textContent = c.show(state[c.key]); }
    const options = [...new Set([0.5, 0.8, 1, 1.2, 1.5, 2, 2.5, 3, state.factor])].sort((a, b) => a - b);
    atrSelect.replaceChildren(...options.map(v => new Option(`≥ ${String(v).replace('.', ',')} × ATR(${data.atrPeriod})`, v)));
    atrSelect.value = state.factor;
    try { localStorage.setItem('takumi-config', JSON.stringify(Object.fromEntries(controls.map(c => [c.key, state[c.key]])))); } catch (e) { /* sin almacenamiento */ }
  };
  for (const c of controls) $(c.id).addEventListener('input', () => { state[c.key] = c.fromInput(Number($(c.id).value)); refreshControls(); render(true); });
  atrSelect.addEventListener('change', () => { state.factor = Number(atrSelect.value); refreshControls(); render(true); });
  $('cfg-reset').addEventListener('click', () => { Object.assign(state, Object.fromEntries(controls.map(c => [c.key, defaults[c.key]]))); refreshControls(); render(true); });
  $('open-config').addEventListener('click', () => $('config').showModal());
  refreshControls();
  render();
  if (location.hash === '#entrenamiento') trainStart();   // pestaña «Entrenamiento IA» del panel principal
})();
