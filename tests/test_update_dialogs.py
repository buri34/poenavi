import pytest

pytest.importorskip("PySide6")
from PySide6.QtGui import QPalette
from PySide6.QtWidgets import QApplication, QDialog

from src.ui.dialog_theme import POENAVI_DIALOG_THEME, POETORE_DIALOG_THEME
from src.ui.update_dialogs import UpdateProgressDialog


@pytest.fixture(scope="module", autouse=True)
def app():
    return QApplication.instance() or QApplication([])


def test_update_progress_dialog_has_explicit_readable_theme(app):
    dialog = UpdateProgressDialog("5.2.4")
    dialog.show()
    app.processEvents()

    assert dialog.property("dialogTheme") == POENAVI_DIALOG_THEME.name
    assert dialog.palette().color(QPalette.Window).name() == (
        POENAVI_DIALOG_THEME.background.lower()
    )
    assert dialog.label.palette().color(QPalette.WindowText).name() == (
        POENAVI_DIALOG_THEME.text.lower()
    )

    dialog.close()


def test_update_progress_dialog_uses_parent_theme(app):
    parent = QDialog()
    parent.setProperty("dialogTheme", POETORE_DIALOG_THEME.name)

    dialog = UpdateProgressDialog("5.2.4", parent)

    assert dialog.property("dialogTheme") == POETORE_DIALOG_THEME.name


def test_update_progress_text_fits_after_large_download_update(app):
    dialog = UpdateProgressDialog("5.2.4")
    dialog.set_progress(225 * 1024 * 1024, 251.9 * 1024 * 1024)
    dialog.show()
    app.processEvents()

    assert dialog.minimumWidth() >= 360
    assert dialog.label.sizeHint().width() <= dialog.label.width()
    assert dialog.label.geometry().top() >= dialog.layout().contentsMargins().top()
    assert dialog.label.geometry().bottom() < dialog.progress.geometry().top()

    dialog.close()
