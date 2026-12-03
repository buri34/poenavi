from PySide6.QtCore import QPoint, QRect

from src.poetore.ui import PoetoreWindow, _UniqueRollSlider
from src.poetore.window_position import PlacementContext


def test_auto_hide_preserves_full_result_geometry_and_passive_behavior(qapp, monkeypatch):
    window = PoetoreWindow()
    monkeypatch.setattr(window, "_start_outside_click_listener", lambda: None)
    activations = []
    monkeypatch.setattr(window, "activateWindow", lambda: activations.append(True))
    context = PlacementContext(QRect(0, 0, 1920, 1080), QPoint(960, 540))
    try:
        window.show_at_context(context)
        qapp.processEvents()
        operating_size = window.size()
        assert operating_size.width() >= 600
        assert activations == [True]
        window._capture_auto_hide = True
        window.show_at_context(context, activate=False)
        qapp.processEvents()
        assert window.size() == operating_size
        assert window.mod_filter_tree.isVisible()
        assert window.price_list.isVisible()
        assert window._passive_hotkey_display
        assert activations == [True]
    finally:
        window.close()


def test_slider_bound_text_has_opaque_contrasting_surface(qapp):
    slider = _UniqueRollSlider((1, 100), 50, 1, False)
    slider.resize(200, 24)
    slider.setSearchValues(1, None)
    image = slider.grab().toImage()
    track = slider.rect().adjusted(0, 3, -1, -3)
    right_label_start = track.right() - slider.fontMetrics().horizontalAdvance("100") - 8
    backing = image.pixelColor(right_label_start + 2, track.center().y())
    fill = image.pixelColor(right_label_start - 2, track.center().y())
    assert backing.name() == "#151a19"
    assert fill.value() > 160
    glyph_colors = {image.pixelColor(x, y).name()
                    for x in range(right_label_start + 4, track.right() - 3)
                    for y in range(track.top() + 3, track.bottom() - 2)}
    assert "#edf3ee" in glyph_colors
