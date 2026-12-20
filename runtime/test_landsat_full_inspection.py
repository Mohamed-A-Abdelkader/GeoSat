"""Offline full-inspection tests for the Landsat search-to-download path.

These tests use deterministic STAC/M2M fixtures; they do not claim a live
USGS account or live data download was tested.
"""
from unittest.mock import patch
from pathlib import Path
import shutil
import tempfile
import numpy as np
import rasterio as rio
from rasterio.transform import from_origin
from shapely.geometry import box, mapping
import core
import usgs
import hyperion


class FakeResponse:
    def __init__(self, payload, status=200):
        self._payload = payload
        self.status_code = status
        self.headers = {}

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")

    def json(self):
        return self._payload


def _stac_item(scene_id, platform=None, cloud=5, assets=None):
    props = {'datetime': '2024-06-15T10:00:00Z', 'eo:cloud_cover': cloud}
    if platform is not None:
        props['platform'] = platform
    return {
        'type': 'Feature', 'id': scene_id, 'collection': 'landsat-c2l1',
        'geometry': mapping(box(30, 25, 31, 26)), 'properties': props,
        'assets': assets or {},
    }


def test_mission_resolution():
    assert usgs.matches_mission(_stac_item('LC08_L1TP_190036_20240615_20240620_02_T1'), '8', 'l1')
    assert usgs.matches_mission(_stac_item('generic-item', 'LANDSAT_8'), '8', 'l1')
    assert usgs.matches_mission(_stac_item('LE07_L1TP_190036_20030615_20200915_02_T1'), '7', 'l1')
    assert usgs.matches_mission(_stac_item('LM05_L1GS_190036_20100615'), '5', 'mss')
    assert usgs.matches_mission(_stac_item('LT05_L1TP_190036_20000615'), '5', 'l1')
    assert not usgs.matches_mission(_stac_item('LC09_L1TP_190036_20240615'), '8', 'l1')


def test_usgs_search_falls_back_to_scene_ids_and_paginates():
    first = {
        'type': 'FeatureCollection', 'numberMatched': 2,
        'features': [_stac_item('LE07_L1TP_190036_20030615')],
        'links': [{'rel': 'next', 'href': '/stac-server/search?page=2', 'method': 'POST',
                   'body': {'collections': ['landsat-c2l1'], 'datetime': '2024-01-01/2024-12-31', 'limit': 100}}],
    }
    second = {
        'type': 'FeatureCollection', 'numberMatched': 2,
        'features': [_stac_item('LC08_L1TP_190036_20240615')], 'links': [],
    }
    with patch.object(usgs.requests, 'post', side_effect=[FakeResponse(first), FakeResponse(second)]) as post:
        results = usgs.search('30,25,31,26', ('2024-01-01', '2024-12-31'), 1, '8', product='l1')
    assert [x['id'] for x in results] == ['LC08_L1TP_190036_20240615']
    assert results.diagnostics['pagesRead'] == 2
    assert results.diagnostics['missionMatched'] == 1
    assert 'query' not in post.call_args_list[0].kwargs['json']


def test_landsat_asset_mapping_includes_thermal_and_pan():
    raw = _stac_item('LE07_L1TP_TEST', 'landsat-7', assets={
        'thermal_vcid_1': {'href': 'https://landsatlook.usgs.gov/data/LE07_L1TP_TEST_B6_VCID_1.TIF'},
        'thermal_vcid_2': {'href': 'https://landsatlook.usgs.gov/data/LE07_L1TP_TEST_B6_VCID_2.TIF'},
        'pan': {'href': 'https://landsatlook.usgs.gov/data/LE07_L1TP_TEST_B8.TIF'},
        'red': {'href': 'https://landsatlook.usgs.gov/data/LE07_L1TP_TEST_B3.TIF'},
        'mtl': {'href': 'https://landsatlook.usgs.gov/data/LE07_L1TP_TEST_MTL.txt'},
    })
    bands, metadata = core.files(raw, 'l')
    assert {'B6_VCID_1', 'B6_VCID_2', 'B8', 'B3'} <= set(bands)
    assert 'mtl' in metadata

    raw8 = _stac_item('LC08_L1TP_TEST', 'landsat-8', assets={
        'blue': {'href': 'https://landsatlook.usgs.gov/data/LC08_L1TP_TEST_B2.TIF'},
        'pan': {'href': 'https://landsatlook.usgs.gov/data/LC08_L1TP_TEST_B8.TIF'},
        'cirrus': {'href': 'https://landsatlook.usgs.gov/data/LC08_L1TP_TEST_B9.TIF'},
        'thermal1': {'href': 'https://landsatlook.usgs.gov/data/LC08_L1TP_TEST_B10.TIF'},
        'thermal2': {'href': 'https://landsatlook.usgs.gov/data/LC08_L1TP_TEST_B11.TIF'},
    })
    bands8, _ = core.files(raw8, 'l')
    assert {'B2', 'B8', 'B9', 'B10', 'B11'} <= set(bands8)


def test_usgs_search_returns_scene_with_incomplete_assets_for_review():
    area = mapping(box(30, 25, 31, 26))
    raw = _stac_item('LC08_L1TP_TEST', None, 5, {
        'blue': {'href': 'https://landsatlook.usgs.gov/data/LC08_L1TP_TEST_B2.TIF'},
        'pan': {'href': 'https://landsatlook.usgs.gov/data/LC08_L1TP_TEST_B8.TIF'},
    })
    q = {'area': area, 'start': '2024-01-01', 'end': '2024-12-31', 'cloud': 30,
         'limit': 50, 'mode': 'all', 'groups': ['vnir', 'swir', 'tir', 'pan', 'cirrus'],
         'ls': '8', 'sensor': 'l', 'product': 'l1', 'provider': 'usgs'}
    with patch.object(usgs, 'search', return_value=[raw]):
        rows, count, diagnostics = core.search(q, include_diagnostics=True)
    assert len(rows) == 1, 'A scene must remain visible even when some selected bands are absent.'
    assert 'B8' in rows[0]['bands']
    assert rows[0]['missing'], 'Missing bands should be reported, not used to hide the scene.'
    assert diagnostics['returned'] == 1


def test_cloud_filter_has_diagnostic_reason():
    area = mapping(box(30, 25, 31, 26))
    raw = _stac_item('LC08_L1TP_CLOUDY', 'landsat-8', 85, {
        f'b{i}': {'href': f'https://landsatlook.usgs.gov/data/LC08_L1TP_CLOUDY_B{i}.TIF'}
        for i in range(1, 12)
    })
    q = {'area': area, 'start': '2024-01-01', 'end': '2024-12-31', 'cloud': 10,
         'limit': 50, 'mode': 'all', 'groups': ['vnir', 'swir', 'tir', 'pan', 'cirrus'],
         'ls': '8', 'sensor': 'l', 'product': 'l1', 'provider': 'usgs'}
    with patch.object(usgs, 'search', return_value=[raw]):
        rows, count, diagnostics = core.search(q, include_diagnostics=True)
    assert rows == []
    assert diagnostics['cloudFiltered'] == 1


def test_hyperion_product_mapping_and_metadata_aliases():
    assert hyperion._is_spectral_product('EO1H_L1GST_TIF', 'M2M')
    assert hyperion._is_spectral_product('EO1H_L1T', 'EarthExplorer')
    assert not hyperion._is_spectral_product('EO1H_BROWSE_L1T', 'M2M')
    options = hyperion._normalize_options([{
        'id': 101, 'entityId': 'scene-1', 'productName': 'EO1H_L1GST_TIF',
        'downloadSystem': 'M2M', 'available': 'true', 'filesize': '2.5 GB'
    }])
    assert options[0]['spectral'] and options[0]['available']
    assert options[0]['sizeBytes'] == int(2.5 * 1000**3)
    assert hyperion._scene_date({'metadata': [{'fieldName': 'Acquisition Date', 'value': '2012-04-02T00:00:00Z'}]}) == '2012-04-02'
    assert hyperion._scene_date({'acquisition_date': '2007/08/09'}) == '2007-08-09'
    footprint = hyperion._footprint_from_bounds({'upperLeft': {'longitude': 30, 'latitude': 26},
                                                 'lowerRight': {'longitude': 31, 'latitude': 25}})
    assert footprint is not None and footprint.area > 0





def test_group_unavailable_on_mission_does_not_hide_scene():
    area = mapping(box(30, 25, 31, 26))
    assets = {f'b{i}': {'href': f'https://landsatlook.usgs.gov/data/LE07_L1TP_GROUP_TEST_B{i}.TIF'}
              for i in range(1, 8)}
    assets['pan'] = {'href': 'https://landsatlook.usgs.gov/data/LE07_L1TP_GROUP_TEST_B8.TIF'}
    raw = _stac_item('LE07_L1TP_GROUP_TEST', 'landsat-7', 4, assets)
    q = {'area': area, 'start': '2002-01-01', 'end': '2003-12-31', 'cloud': 10,
         'limit': 50, 'mode': 'groups', 'groups': ['vnir', 'swir', 'tir', 'pan', 'cirrus'],
         'ls': 'any', 'sensor': 'l', 'product': 'l1', 'provider': 'usgs'}
    with patch.object(usgs, 'search', return_value=[raw]):
        rows, _, _ = core.search(q, include_diagnostics=True)
    assert len(rows) == 1
    assert 'group:cirrus' in rows[0]['missing']
    assert any('cirrus' in flag for flag in rows[0]['flags'])

def test_landsat_search_to_verified_geotiff_download():
    area_geom = box(30, 25, 31, 26)
    area = mapping(area_geom)
    raw = _stac_item('LC08_L1TP_DOWNLOAD_TEST', 'landsat-8', 2, {
        'pan': {'href': 'https://landsatlook.usgs.gov/data/LC08_L1TP_DOWNLOAD_TEST_B8.TIF'}
    })
    q = {'area': area, 'start': '2024-01-01', 'end': '2024-12-31', 'cloud': 10,
         'limit': 50, 'mode': 'groups', 'groups': ['pan'], 'ls': '8',
         'sensor': 'l', 'product': 'l1', 'provider': 'usgs', 'merge': False,
         'prefix': True, 'quality_level': 'disabled', 'envi': ''}
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        source = root / 'source_pan.tif'
        with rio.open(source, 'w', driver='GTiff', width=10, height=10, count=1,
                      dtype='uint16', crs='EPSG:4326',
                      transform=from_origin(30, 26, .1, .1), nodata=0) as ds:
            ds.write(np.arange(100, dtype='uint16').reshape(10, 10), 1)
        with patch.object(usgs, 'search', return_value=[raw]):
            rows, _, diag = core.search(q, include_diagnostics=True)
        assert len(rows) == 1 and rows[0]['need'] == ['B8'] and not rows[0]['missing']
        def fake_fetch(url, destination, token, tick):
            shutil.copyfile(source, destination)
            tick(destination.stat().st_size, destination.stat().st_size)
        with patch.object(core, 'fetch', side_effect=fake_fetch):
            state = {}
            core.run(q, rows, root / 'output', '', state)
        outputs = [p for p in (root / 'output' / 'Scene_01').iterdir() if p.suffix.casefold() in ('.tif','.tiff')]
        assert len(outputs) == 1 and state.get('errors', 0) == 0
        with rio.open(outputs[0]) as ds:
            assert ds.crs and ds.count == 1 and ds.width == 10 and ds.height == 10
            assert ds.read(1)[0, 1] == 1
        assert (root / 'output' / 'Scene_01' / 'Metadata' / 'catalog.json').is_file()
        assert state.get('downloaded_files') == 1

def test_post_105_ui_fixes_are_present():
    root = Path(__file__).resolve().parent
    app_js = (root / 'ui' / 'app.js').read_text(encoding='utf-8')
    css = (root / 'ui' / 'style.css').read_text(encoding='utf-8')
    html = (root / 'ui' / 'index.html').read_text(encoding='utf-8')
    assert 'More search & naming options' not in app_js
    assert app_js.count('class="search-options-inline"') >= 2
    assert 'searchDiagnostics=result.diagnostics||null' in app_js
    assert 'noMatchingScenesMessage(searchDiagnostics)' in app_js
    assert "toLocaleDateString(ar?'ar-EG':'en-US'" in app_js
    assert 'class="modal-close"' in app_js
    assert 'padding-top:48px' not in css
    assert '#modal{position:relative;padding:18px 22px 22px}' in css
    assert '<small>1.0.14</small>' in html

def run():
    for test in (test_mission_resolution, test_usgs_search_falls_back_to_scene_ids_and_paginates,
                 test_landsat_asset_mapping_includes_thermal_and_pan,
                 test_usgs_search_returns_scene_with_incomplete_assets_for_review,
                 test_cloud_filter_has_diagnostic_reason,
                 test_group_unavailable_on_mission_does_not_hide_scene,
                 test_landsat_search_to_verified_geotiff_download,
                 test_hyperion_product_mapping_and_metadata_aliases,
                 test_post_105_ui_fixes_are_present):
        test()
    return 9


if __name__ == '__main__':
    print(f'PASS: {run()} Landsat/Hyperion full-inspection fixture tests')
