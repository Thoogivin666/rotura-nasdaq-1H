import unittest

from quant.minimum_test import atr_previo, minimum_test, nivel_apertura, nivel_stop, resultado


def vela(o, h, l, c):
    return dict(open=o, high=h, low=l, close=c)


BAJISTA = vela(10, 10.5, 8, 9)   # cierra en 9, mínimo 8


class MinimumTestTests(unittest.TestCase):
    def test_cumple_todas_las_condiciones(self):
        self.assertEqual(minimum_test([BAJISTA, vela(8.8, 9.6, 7.5, 9.4)]), [1])

    def test_anterior_alcista_no_da_senal(self):
        self.assertEqual(minimum_test([vela(8, 10, 7, 9), vela(8.8, 9.6, 6.5, 9.4)]), [])

    def test_abrir_en_o_sobre_el_cierre_anterior_no_da_senal(self):
        self.assertEqual(minimum_test([BAJISTA, vela(9, 9.6, 7.5, 9.4)]), [])
        self.assertEqual(minimum_test([BAJISTA, vela(9.2, 9.6, 7.5, 9.4)]), [])

    def test_minimo_no_supera_al_de_la_anterior_no_da_senal(self):
        self.assertEqual(minimum_test([BAJISTA, vela(8.8, 9.6, 8, 9.4)]), [])

    def test_cierre_no_supera_al_de_la_anterior_no_da_senal(self):
        self.assertEqual(minimum_test([BAJISTA, vela(8.8, 9.6, 7.5, 9)]), [])
        self.assertEqual(minimum_test([BAJISTA, vela(8.8, 9.6, 7.5, 8.9)]), [])

    def test_cierre_en_o_sobre_el_50_por_ciento_del_cuerpo_no_da_senal(self):
        self.assertEqual(minimum_test([BAJISTA, vela(8.8, 10.6, 7.5, 9.5)]), [])   # justo en el 50% (9,5)
        self.assertEqual(minimum_test([BAJISTA, vela(8.8, 10.6, 7.5, 9.7)]), [])
        self.assertEqual(minimum_test([BAJISTA, vela(8.8, 10.6, 7.5, 10)]), [])
        self.assertEqual(minimum_test([BAJISTA, vela(8.8, 10.6, 7.5, 10.3)]), [])

    def test_la_primera_vela_nunca_es_senal(self):
        self.assertEqual(minimum_test([BAJISTA]), [])

    def test_el_porcentaje_del_cuerpo_se_puede_cambiar(self):
        velas = [BAJISTA, vela(8.8, 9.9, 7.5, 9.7)]   # cierra al 70% del cuerpo (9 -> 10)
        self.assertEqual(minimum_test(velas), [])
        self.assertEqual(minimum_test(velas, cuerpo=0.75), [1])
        self.assertEqual(minimum_test(velas, cuerpo=0.25), [])


class AtrTests(unittest.TestCase):
    # Dos velas de relleno con rango 1 y la bajista (rango 2,5) + la señal.
    RELLENO = [vela(10, 10.5, 9.5, 10), vela(10, 10.5, 9.5, 10)]

    def test_atr_es_la_media_del_rango_verdadero_previo(self):
        self.assertEqual(atr_previo(self.RELLENO + [BAJISTA], 2, 2), 1)
        self.assertIsNone(atr_previo(self.RELLENO + [BAJISTA], 2, 3))

    def test_rango_de_la_bajista_debe_ser_al_menos_1_2_atr(self):
        senal = vela(8.8, 9.6, 7.5, 9.4)
        velas = self.RELLENO + [BAJISTA, senal]          # rango 2,5 >= 1,2 x ATR 1
        self.assertEqual(minimum_test(velas, 2, 1.2), [3])
        self.assertEqual(minimum_test(velas, 2, 2.6), [])  # 2,5 < 2,6 x 1
        self.assertEqual(minimum_test(velas, 3, 1.2), [])  # sin 3 velas previas no hay ATR

    def test_sin_periodo_no_se_filtra(self):
        self.assertEqual(minimum_test(self.RELLENO + [BAJISTA, vela(8.8, 9.6, 7.5, 9.4)]), [3])


class NivelAperturaTests(unittest.TestCase):
    SENAL = vela(8.8, 9.6, 7.5, 9.4)   # tras BAJISTA: el nivel es la apertura de BAJISTA (10)

    def test_sin_cruce_queda_abierto(self):
        velas = [BAJISTA, self.SENAL, vela(9.4, 9.9, 9, 9.5)]
        self.assertEqual(nivel_apertura(velas, 1), (10, None))

    def test_cruce_en_la_primera_vela_posterior_que_toca_el_nivel(self):
        velas = [BAJISTA, self.SENAL, vela(9.4, 9.9, 9, 9.5), vela(9.5, 10.2, 9.4, 10.1)]
        self.assertEqual(nivel_apertura(velas, 1), (10, 3))

    def test_la_propia_vela_de_la_senal_no_cuenta(self):
        velas = [BAJISTA, vela(8.8, 10.5, 7.5, 9.4)]
        self.assertEqual(nivel_apertura(velas, 1), (10, None))


class StopYResultadoTests(unittest.TestCase):
    # BAJISTA abre en 10; la señal tiene mínimo 7,5 y cierra en 9,4.
    SENAL = vela(8.8, 9.6, 7.5, 9.4)

    def test_el_sl_es_el_minimo_de_la_vela_de_la_senal_aunque_la_siguiente_baje_mas(self):
        velas = [BAJISTA, self.SENAL, vela(9, 9.2, 7.2, 7.6), vela(7.6, 8, 7.0, 7.5)]
        self.assertEqual(nivel_stop(velas, 1), (7.5, 2))   # la propia vela siguiente ya lo toca

    def test_el_sl_es_el_minimo_de_la_vela_de_la_senal(self):
        velas = [BAJISTA, self.SENAL, vela(9.4, 9.9, 9, 9.5), vela(9.5, 9.6, 7.4, 8)]
        self.assertEqual(nivel_stop(velas, 1), (7.5, 3))

    def test_el_factor_aleja_el_sl_del_cierre(self):
        velas = [BAJISTA, self.SENAL, vela(9.4, 9.9, 7.4, 8), vela(8, 8, 5.4, 6)]
        sl, cruce = nivel_stop(velas, 1, 2)   # cierre 9,4; mínimo 7,5 -> distancia 1,9 -> SL 5,6
        self.assertAlmostEqual(sl, 5.6)
        self.assertEqual(cruce, 3)

    def test_resultado_tp_si_toca_primero_la_apertura_de_la_bajista(self):
        velas = [BAJISTA, self.SENAL, vela(9.4, 10.2, 9.3, 10.1), vela(10, 10, 7, 8)]
        self.assertEqual(resultado(velas, 1), "TP")

    def test_resultado_sl_si_toca_primero_el_minimo(self):
        velas = [BAJISTA, self.SENAL, vela(9, 9.2, 7.4, 7.6), vela(8, 10.5, 7, 10)]
        self.assertEqual(resultado(velas, 1), "SL")

    def test_misma_vela_cuenta_como_sl(self):
        velas = [BAJISTA, self.SENAL, vela(9, 9.2, 8, 9), vela(8, 10.5, 7, 10)]
        self.assertEqual(resultado(velas, 1), "SL")

    def test_sin_toques_no_hay_resultado(self):
        self.assertIsNone(resultado([BAJISTA, self.SENAL, vela(9.4, 9.9, 9, 9.5)], 1))


if __name__ == "__main__":
    unittest.main()
