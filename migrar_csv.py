"""Migra a MySQL las velas de los CSV antiguos de data/ (se ejecuta una sola vez).

    python migrar_csv.py
"""
import db


def main():
    db.abrir()
    resumen = db.importar_csv()
    for (symbol, tf), n in resumen.items():
        print(f"{symbol} {tf}: {n} velas importadas")
    if not resumen:
        print("No hay CSV en data/ que importar.")


if __name__ == "__main__":
    main()
