# Rotura_Nasdaq_1h

Variante de Sistema Nasdaq en la que la recta de tendencia **y su rotura se buscan en velas de 1 hora**. No usa velas de 15m: no se descargan ni se muestran.
Comparte la base de datos MySQL (`sistema_nasdaq`) y el `.env` con el proyecto original.

**Solo opera el Nasdaq 100 (futuro NQ).** Las divisas (GBPUSD, EURUSD, USDJPY) se han quitado de `INSTRUMENTS` en [config.py](config.py); para reactivar alguna, vuelve a añadirla ahí. En NQ 1 pip = 1 punto, así que todos los resultados del sumario están en puntos (1 punto = 20 $ en NQ, 2 $ en MNQ). El desplegable «Instrumento» del dashboard muestra «Nasdaq».

## Uso

```bash
pip install -r requirements.txt
python main.py                  # descarga lo que falta, calcula señales y arranca el servidor (puerto 8767)
python main.py --sin-descarga   # usa las velas ya guardadas en MySQL
python main.py --no-abrir       # genera todo sin abrir el navegador
python sumario.py [--fractal N] [--factor F] [--trail P] [--limite PIPS] [--abrir]
                                # operaciones con rotura en 1H -> informes/sumario.html y informes/operaciones_60m.csv
python importar_ninja.py data/NQ_60m.txt   # importa velas H1 de NinjaTrader (UTC, marca de fin de barra)
```

## Lógica de las operaciones ([quant/trades15.py](quant/trades15.py))

1. Fractales de H1 en zigzag y rectas de tendencia sobre ellos.
2. Entrada al **cierre de la vela H1** que, desde el último toque de la recta hasta la vela que la mata, la cierra al otro lado (abriendo del lado de la tendencia) con rango >= factor x ATR(H1). Esa vela puede ser la que mata la recta.
3. SL en el extremo del vector anterior; TP a la misma distancia (1:1). Si SL y TP caen en la misma vela cuenta el SL.
4. Trail TP opcional (modelo de velas H1).

La configuración está en [config.py](config.py).

## Entrenamiento IA (panel del dashboard)

El botón **Entrenamiento IA** del dashboard (H1) enseña de una en una, al azar, las rectas que dibuja el algoritmo. Eliges **Bien / Mal / Duda / Otro** (teclas 1-4); con *Mal* eliges **No existe** o **La dibujo yo** (dos clics y asas para ajustarla); puedes añadir una nota y pulsas **Enviar** (Intro). Hace falta el servidor en marcha (`python main.py` o `python servidor.py`).

Cada envío se guarda en [entrenamiento/etiquetas_rectas.json](entrenamiento/etiquetas_rectas.json) ([quant/etiquetas.py](quant/etiquetas.py)) con el veredicto, la nota, el tiempo que tardaste y todas las variables de la recta calculadas con las velas de MySQL: geometría y pendiente (en ATR), toques y su distancia a la recta, ATR, violaciones, zigzag, contexto (SMA200, tendencia previa), hora y día, la ruptura, la operación simulada (entrada, SL, TP, resultado) y, solo para analizar, lo que hizo el precio después. Si dibujas tú la recta se guardan las mismas variables de la tuya y su diferencia con la automática. Reenviar una recta sustituye su entrada anterior.
