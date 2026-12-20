from pathlib import Path

ROOT=Path(__file__).parent
JS=(ROOT/"ui"/"app.js").read_text(encoding="utf-8")
HTML=(ROOT/"ui"/"index.html").read_text(encoding="utf-8")
CMD_PATH=ROOT.parent/"Start_GeoSat.cmd"
if not CMD_PATH.exists(): CMD_PATH=ROOT/"Start_GeoSat.cmd"
CMD=CMD_PATH.read_text(encoding="utf-8")
APP=(ROOT/"app.py").read_text(encoding="utf-8")


def test_manual_date_entry_uses_text_fields_and_validates_dates():
    assert 'data-date-field="1"' in JS
    assert 'geo-calendar-popup' in JS
    assert 'calendarPosition' in JS
    assert 'function parseDateInput(value)' in JS
    assert 'DD-MMM-YYYY' in JS
    assert 'function commitDateField(id)' in JS
    assert 'hyperionEnd=end' in JS


def test_open_result_limit_and_remove_speed_setting_from_search_options():
    assert 'max="50000"' in JS
    assert 'Assumed internet speed (Mbps)' not in JS
    assert 'سرعة الإنترنت المفترضة' not in JS
    assert 'id="hyperionSpeed"' not in JS


def test_project_last_download_label_is_locale_dynamic():
    assert "'⏱ __LAST_DOWNLOAD__'" in JS
    assert "T('آخر تحميل','Last download')" in JS
    assert 'esc(displayProjectName)' in JS


def test_search_is_background_cancellable_and_fresh():
    assert "api('hyperionSearchStart'" in JS
    assert "api('hyperionSearchStatus'" in JS
    assert "api('hyperionSearchStop'" in JS
    assert "fingerprint" in JS
    assert "hyperionSearchStart" in APP
    assert "hyperionSearchStop" in APP
    assert "hyperion_search_cancel" in APP


def test_version_and_cmd_launcher():
    assert '<small>1.0.14</small>' in HTML
    assert 'GeoSat Desktop 1.0.14' in HTML
    assert 'pythonw.exe' in CMD
    assert 'GEOSAT_READY_FILE' in CMD
    assert 'timeout /t 1' in CMD
    assert 'ready_file=os.environ.get' in APP
    assert '-X faulthandler' not in CMD
    assert 'pause' in CMD.lower()  # failure paths only
    assert 'exit /b 0' in CMD.split(':ready',1)[-1]
    assert 'ERROR:' in CMD
    assert "applicationVersion':'1.0.14'" in APP


def test_language_switch_and_project_generated_label_are_dynamic():
    assert "document.documentElement.dir=ar?'rtl':'ltr'" in JS
    assert "document.documentElement.lang=ar?'ar':'en'" in JS
    assert "const displayProjectName=" in JS
    assert "esc(displayProjectName)" in JS
    assert "await remember('⏱ __LAST_DOWNLOAD__')" in JS


def test_mission_aware_date_ranges_cover_legacy_and_aster_products():
    assert "hyperSensor==='hyperion'?'2017-03-13'" in JS
    assert "return '2008-04-22'" in JS
    assert "['AST_09T','AST_05'].includes(q.product)" in JS
    assert "if(q.ls==='any')return '1972-07-25'" in JS
    assert "'7':'2024-01-19'" in JS
