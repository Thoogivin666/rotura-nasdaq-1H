// Indicador de NinjaTrader 8: escribe en un archivo todas las velas CERRADAS del gráfico donde se aplica.
// Formato (el mismo que la exportación de NinjaTrader, lo lee importar_ninja.py): yyyyMMdd HHmmss;Open;High;Low;Close;Volume
// La hora es UTC y la marca es el FIN de la vela (importar_ninja.py resta la duración para guardar la apertura).
// Se exporta el histórico que carga el gráfico; al llegar a tiempo real se cierra el archivo (no se escriben velas en curso).
#region Using declarations
using System;
using System.ComponentModel.DataAnnotations;
using System.Globalization;
using System.IO;
using NinjaTrader.Core;
#endregion

namespace NinjaTrader.NinjaScript.Indicators
{
	public class ExportarVelas : Indicator
	{
		private StreamWriter escritor;
		private long escritas;

		[NinjaScriptProperty]
		[Display(Name = "Archivo de salida", GroupName = "Parametros", Order = 0)]
		public string Ruta { get; set; }

		protected override void OnStateChange()
		{
			if (State == State.SetDefaults)
			{
				Name = "ExportarVelas";
				Description = "Exporta las velas cerradas del gráfico a un archivo de texto (UTC, fin de vela).";
				Calculate = Calculate.OnBarClose;
				IsOverlay = true;
				DisplayInDataBox = false;
				PaintPriceMarkers = false;
				IsSuspendedWhileInactive = false;
				Ruta = @"C:\sistema nasdaq\data\NQ_15m.txt";
			}
			else if (State == State.DataLoaded)
			{
				string carpeta = Path.GetDirectoryName(Ruta);
				if (!string.IsNullOrEmpty(carpeta))
					Directory.CreateDirectory(carpeta);
				escritor = new StreamWriter(Ruta, false);   // sobrescribe el archivo en cada carga
				escritas = 0;
			}
			else if (State == State.Realtime || State == State.Terminated)
			{
				Cerrar();
			}
		}

		protected override void OnBarUpdate()
		{
			if (escritor == null || State != State.Historical)
				return;
			// Time[0] es el fin de la vela en la zona horaria configurada en NinjaTrader: se pasa a UTC.
			DateTime fin = TimeZoneInfo.ConvertTimeToUtc(DateTime.SpecifyKind(Time[0], DateTimeKind.Unspecified), Globals.GeneralOptions.TimeZoneInfo);
			escritor.WriteLine(string.Join(";",
				fin.ToString("yyyyMMdd HHmmss", CultureInfo.InvariantCulture),
				Open[0].ToString("0.00", CultureInfo.InvariantCulture),
				High[0].ToString("0.00", CultureInfo.InvariantCulture),
				Low[0].ToString("0.00", CultureInfo.InvariantCulture),
				Close[0].ToString("0.00", CultureInfo.InvariantCulture),
				Volume[0].ToString("0", CultureInfo.InvariantCulture)));
			escritas++;
		}

		private void Cerrar()
		{
			if (escritor == null)
				return;
			escritor.Flush();
			escritor.Close();
			escritor = null;
			Print("ExportarVelas: " + escritas + " velas escritas en " + Ruta);
		}
	}
}
