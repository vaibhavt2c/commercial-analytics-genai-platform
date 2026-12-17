from pathlib import Path

from streamlit.testing.v1 import AppTest


def test_landing_feature_opens_analytics_and_theme_toggle(local_database):
    app_path = Path(__file__).resolve().parents[1] / "app.py"
    app = AppTest.from_file(str(app_path), default_timeout=30).run()

    assert app.session_state["active_page"] == "Welcome"
    assert not app.exception

    spend_feature = next(button for button in app.button if button.label.startswith("Open spend analytics"))
    spend_feature.click().run()
    assert app.session_state["active_page"] == "Spend Intelligence"
    assert any(title.value == "Spend intelligence" for title in app.title)

    app.toggle[0].set_value(True).run()
    assert app.session_state["dark_mode"] is True
    assert not app.exception


def test_data_quality_page_renders_without_source_database_configuration(local_database):
    app_path = Path(__file__).resolve().parents[1] / "app.py"
    app = AppTest.from_file(str(app_path), default_timeout=30)
    app.session_state["active_page"] = "Data Quality"

    app.run()

    assert any(title.value == "Data quality & ingestion" for title in app.title)
    assert not app.exception
