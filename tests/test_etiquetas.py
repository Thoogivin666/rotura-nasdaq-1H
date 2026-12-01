import unittest

from quant import etiquetas

BASE = dict(symbol="NQ", timeframe="H1", tipo="R", t1=1, t2=2, p1=10.0, p2=11.0, fractal_n=5, t_ultimo=2, t_fin=3, toques=3, murio=True,
            factor=1.2, segundos=4.0, veredicto="bien")


class ValidarTests(unittest.TestCase):
    def test_bien_valido(self):
        e = etiquetas.validar(dict(BASE))
        self.assertEqual((e["veredicto"], e["correccion"]), ("bien", ""))

    def test_mal_exige_correccion(self):
        with self.assertRaises(ValueError):
            etiquetas.validar(dict(BASE, veredicto="mal"))

    def test_correccion_solo_con_mal(self):
        with self.assertRaises(ValueError):
            etiquetas.validar(dict(BASE, correccion="no_existe"))

    def test_recta_dibujada_necesita_dos_velas_distintas(self):
        mal = dict(BASE, veredicto="mal", correccion="dibujada", c_t1=5, c_p1=1.0, c_t2=5, c_p2=2.0)
        with self.assertRaises(ValueError):
            etiquetas.validar(mal)
        self.assertEqual(etiquetas.validar(dict(mal, c_t2=6))["c_t2"], 6)

    def test_rechaza_valores_raros(self):
        for campo, valor in (("symbol", "XXX"), ("tipo", "Z"), ("veredicto", "quizá"), ("p1", float("nan")), ("t1", True), ("nota", "x" * 501)):
            with self.assertRaises(ValueError, msg=campo):
                etiquetas.validar(dict(BASE, **{campo: valor}))


if __name__ == "__main__":
    unittest.main()
