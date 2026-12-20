import unittest
import multi

class BandNamingTests(unittest.TestCase):
    def test_aster_number_and_type_prefix(self):
        q={"sensor":"a","provider":"nasa","prefix":True,"spectralTypePrefix":True}
        name=multi.filename(q,{"id":"ASTER_SCENE"},"B01","https://example.org/ASTER_B01.tif")
        self.assertTrue(name.startswith("B1_VNIR_"))
        name=multi.filename(q,{"id":"ASTER_SCENE"},"B04","https://example.org/ASTER_B04.tif")
        self.assertTrue(name.startswith("B4_SWIR_"))
        name=multi.filename(q,{"id":"ASTER_SCENE"},"B10","https://example.org/ASTER_B10.tif")
        self.assertTrue(name.startswith("B10_TIR_"))

    def test_landsat_thermal_type(self):
        q={"sensor":"l","provider":"usgs","prefix":True,"spectralTypePrefix":True}
        name=multi.filename(q,{"id":"LC08_L1TP_SCENE"},"B10","https://example.org/LC08_B10.TIF")
        self.assertTrue(name.startswith("B10_TIR_"))
        name=multi.filename(q,{"id":"LC08_L1TP_SCENE"},"B6","https://example.org/LC08_B6.TIF")
        self.assertTrue(name.startswith("B6_SWIR_"))

    def test_hls_swir_type(self):
        q={"sensor":"l","provider":"hls","prefix":True,"spectralTypePrefix":True}
        name=multi.filename(q,{"id":"HLS.L30.T19ABC.2020123T000000.v2.0"},"B06","https://example.org/B06.tif")
        self.assertTrue(name.startswith("B6_SWIR_"))

    def test_sentinel_swir_type(self):
        q={"sensor":"s2","provider":"aws","prefix":True,"spectralTypePrefix":True}
        name=multi.filename(q,{"id":"S2A_SCENE"},"swir16","https://example.org/B11.jp2")
        self.assertTrue(name.startswith("B11_SWIR_"))
        self.assertTrue(name.endswith(".tif"))

    def test_independent_prefix_toggles(self):
        q={"sensor":"a","provider":"nasa","prefix":False,"spectralTypePrefix":True}
        name=multi.filename(q,{"id":"ASTER_SCENE"},"B01","https://example.org/ASTER_B01.tif")
        self.assertTrue(name.startswith("VNIR_"))

if __name__ == "__main__":
    unittest.main(verbosity=2)
