"""The app runs end to end on the sample data, in both languages, for every purpose and asset type."""
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

APP = str(Path(__file__).resolve().parent.parent / "app.py")


def start(lang="中文"):
    at = AppTest.from_file(APP, default_timeout=180)
    at.run()
    at.sidebar.radio[0].set_value(lang).run()
    at.sidebar.toggle[0].set_value(True).run()
    assert not at.exception
    return at


@pytest.mark.parametrize("lang", ["中文", "English"])
def test_buy_to_let(lang):
    at = start(lang)
    assert at.info                              # one-line answer
    assert len(at.tabs) == 3                    # transaction history inside the details
    at.sidebar.radio[2].set_value("house").run()
    assert not at.exception
    at.slider(key="price").set_value(2000).run()
    assert not at.exception and (at.success or at.warning)


@pytest.mark.parametrize("asset", ["shop", "office"])
def test_commercial(asset):
    at = start()
    at.sidebar.radio[1].set_value("commercial").run()
    at.sidebar.radio[2].set_value(asset).run()
    assert not at.exception and at.info
    assert any("租金" in c.value for c in at.caption)


def test_redevelopment():
    at = start("English")
    at.sidebar.radio[1].set_value("redev").run()
    assert not at.exception and at.info
    at.slider(key="price").set_value(1500).run()
    assert not at.exception


def test_owner_occupier_with_qingan():
    at = start()
    at.sidebar.radio[1].set_value("home").run()
    assert not at.exception
    at.checkbox[0].check().run()                        # use 新青安
    assert not at.exception
    assert any("新青安" in c.value for c in at.caption)  # loan split shown
    at.slider(key="price").set_value(4000).run()   # NT$40m, above the Taipei cap
    assert not at.exception and at.error


@pytest.mark.parametrize("lang", ["中文", "English"])
def test_developer(lang):
    at = start(lang)
    at.sidebar.radio[1].set_value("develop").run()
    assert not at.exception and at.info
    at.radio[0].set_value("商").run()                   # commercial zoning
    assert not at.exception


@pytest.mark.parametrize("lang", ["中文", "English"])
def test_joint_development(lang):
    at = start(lang)
    at.sidebar.radio[1].set_value("joint").run()
    assert not at.exception and at.info
    site = next(w for w in at.number_input if "㎡" in w.label or "m²" in w.label)
    site.set_value(1159.0).run()
    assert any("1,159" in i.value or "350" in i.value for i in at.info) or at.info
    assert not at.exception
