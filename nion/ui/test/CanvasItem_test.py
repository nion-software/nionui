# standard libraries
import contextlib
import logging
import threading
import time
import typing
import unittest
import warnings
import weakref

# third party libraries
# None

# local libraries
from nion.ui import CanvasItem
from nion.ui import DrawingContext
from nion.ui import TestUI
from nion.ui import UserInterface
from nion.utils import Geometry


class _TestCanvasItemComposer(CanvasItem.BaseComposer):
    def __init__(self, canvas_item: CanvasItem.AbstractCanvasItem, layout_sizing: CanvasItem.Sizing,
                 cache: CanvasItem.ComposerCache, repaint_delay: float = 0.0) -> None:
        super().__init__(canvas_item, layout_sizing, cache)
        self.__repaint_delay = repaint_delay

    def _repaint(self, drawing_context: DrawingContext.DrawingContext, canvas_rect: Geometry.IntRect, composer_cache: CanvasItem.ComposerCache) -> None:
        time.sleep(self.__repaint_delay)


class _TestCanvasItem(CanvasItem.AbstractCanvasItem):
    def __init__(self) -> None:
        super(_TestCanvasItem, self).__init__()
        self.wants_mouse_events = True
        self._mouse_released = False
        self.key: typing.Optional[UserInterface.Key] = None
        self.repaint_delay = 0.0

    def mouse_pressed(self, x: int, y: int, modifiers: UserInterface.KeyboardModifiers) -> bool:
        return True

    def mouse_released(self, x: int, y: int, modifiers: UserInterface.KeyboardModifiers) -> bool:
        self._mouse_released = True
        return True

    def key_pressed(self, key: UserInterface.Key) -> bool:
        self.key = key
        return True

    def key_released(self, key: UserInterface.Key) -> bool:
        self.key_r = key
        return True

    def _get_composer(self, composer_cache: CanvasItem.ComposerCache) -> typing.Optional[CanvasItem.BaseComposer]:
        return _TestCanvasItemComposer(self, self.layout_sizing, composer_cache, self.repaint_delay)


class _TestCanvasItemComposition(CanvasItem.CanvasItemComposition):
    def __init__(self) -> None:
        super().__init__()
        self.mouse_inside = False
        self.mouse_pos: typing.Optional[Geometry.IntPoint] = None
        self.mouse_pressed_pos: typing.Optional[Geometry.IntPoint] = None
        self.drag_inside = False
        self.drag_pos: typing.Optional[Geometry.IntPoint] = None

    def mouse_entered(self) -> bool:
        self.mouse_inside = True
        return True

    def mouse_exited(self) -> bool:
        self.mouse_inside = False
        self.mouse_pos = None
        return True

    def mouse_position_changed(self, x: int, y: int, modifiers: UserInterface.KeyboardModifiers) -> bool:
        self.mouse_pos = Geometry.IntPoint(y=y, x=x)
        return True

    def mouse_pressed(self, x: int, y: int, modifiers: UserInterface.KeyboardModifiers) -> bool:
        self.mouse_pressed_pos = Geometry.IntPoint(y=y, x=x)
        return True

    def mouse_released(self, x: int, y: int, modifiers: UserInterface.KeyboardModifiers) -> bool:
        self.mouse_pressed_pos = None
        return True

    def drag_enter(self, mime_data: UserInterface.MimeData) -> str:
        self.drag_inside = True
        return "ignore"

    def drag_leave(self) -> str:
        self.drag_inside = False
        self.drag_pos = None
        return "ignore"

    def drag_move(self, mime_data: UserInterface.MimeData, x: int, y: int) -> str:
        self.drag_pos = Geometry.IntPoint(y=y, x=x)
        return "ignore"

    def drop(self, mime_data: UserInterface.MimeData, x: int, y: int) -> str:
        return "copy"


class _TestDoubleClickCanvasItem(CanvasItem.AbstractCanvasItem):
    """A canvas item used to test whether mouse_released after a double click is routed based on grab_mouse."""

    def __init__(self, grab_mouse_on_double_click: bool) -> None:
        super().__init__()
        self.wants_mouse_events = True
        self.__grab_mouse_on_double_click = grab_mouse_on_double_click
        self.mouse_pressed_count = 0
        self.mouse_released_count = 0
        self.mouse_double_clicked_count = 0

    def mouse_pressed(self, x: int, y: int, modifiers: UserInterface.KeyboardModifiers) -> bool:
        self.mouse_pressed_count += 1
        return True

    def mouse_released(self, x: int, y: int, modifiers: UserInterface.KeyboardModifiers) -> bool:
        self.mouse_released_count += 1
        return True

    def mouse_double_clicked(self, x: int, y: int, modifiers: UserInterface.KeyboardModifiers) -> bool:
        self.mouse_double_clicked_count += 1
        if self.__grab_mouse_on_double_click:
            self.grab_mouse()
        return True

    def _get_composer(self, composer_cache: CanvasItem.ComposerCache) -> typing.Optional[CanvasItem.BaseComposer]:
        return _TestCanvasItemComposer(self, self.layout_sizing, composer_cache)


class _FocusableCanvasItem(_TestCanvasItem):
    """A canvas item which can take the focus but does not act on the keys it receives."""

    def __init__(self) -> None:
        super().__init__()
        self.focusable = True

    def key_pressed(self, key: UserInterface.Key) -> bool:
        self.key = key
        return False


def _tab_key() -> UserInterface.Key:
    return TestUI.Key(str(), "tab", CanvasItem.KeyboardModifiers())


def _backtab_key() -> UserInterface.Key:
    return TestUI.Key(str(), "backtab", CanvasItem.KeyboardModifiers(shift=True))


def _send_key(canvas_widget: UserInterface.CanvasWidget, key: UserInterface.Key) -> bool:
    on_key_pressed = canvas_widget.on_key_pressed
    assert callable(on_key_pressed)
    return on_key_pressed(key)


class TestCanvasItemClass(unittest.TestCase):

    def setUp(self) -> None:
        CanvasItem._threaded_rendering_enabled = False

    def tearDown(self) -> None:
        pass

    def simulate_drag(self, canvas_widget: UserInterface.CanvasWidget, p1: Geometry.IntPointTuple, p2: Geometry.IntPointTuple, modifiers: typing.Optional[UserInterface.KeyboardModifiers] = None) -> None:
        modifiers = typing.cast(UserInterface.KeyboardModifiers, CanvasItem.KeyboardModifiers()) if not modifiers else modifiers
        if callable(canvas_widget.on_mouse_pressed):
            canvas_widget.on_mouse_pressed(p1[1], p1[0], modifiers)
        if callable(canvas_widget.on_mouse_position_changed):
            canvas_widget.on_mouse_position_changed(p1[1], p1[0], modifiers)
            midp = Geometry.FloatPoint.make(Geometry.midpoint(Geometry.IntPoint.make(p1).to_float_point(), Geometry.IntPoint.make(p2).to_float_point())).to_int_point()
            canvas_widget.on_mouse_position_changed(midp[1], midp[0], modifiers)
            canvas_widget.on_mouse_position_changed(p2[1], p2[0], modifiers)
        if callable(canvas_widget.on_mouse_released):
            canvas_widget.on_mouse_released(p2[1], p2[0], modifiers)

    def test_drag_inside_bounds(self) -> None:
        ui = TestUI.UserInterface()
        canvas_widget = ui.create_canvas_widget()
        with contextlib.closing(canvas_widget):
            canvas_item = _TestCanvasItem()
            canvas_widget.canvas_item.add_canvas_item(canvas_item)
            canvas_widget.canvas_item.layout_immediate(Geometry.IntSize(w=100, h=100))
            self.simulate_drag(canvas_widget, (50, 50), (30, 50))
            self.assertTrue(canvas_item._mouse_released)

    def test_drag_outside_bounds(self) -> None:
        ui = TestUI.UserInterface()
        canvas_widget = ui.create_canvas_widget()
        with contextlib.closing(canvas_widget):
            canvas_item = _TestCanvasItem()
            canvas_widget.canvas_item.add_canvas_item(canvas_item)
            canvas_widget.canvas_item.layout_immediate(Geometry.IntSize(w=100, h=100))
            self.simulate_drag(canvas_widget, (50, 50), (-30, 50))
            self.assertTrue(canvas_item._mouse_released)

    def test_drag_within_composition(self) -> None:
        ui = TestUI.UserInterface()
        canvas_widget = ui.create_canvas_widget()
        with contextlib.closing(canvas_widget):
            canvas_item = _TestCanvasItem()
            container = CanvasItem.CanvasItemComposition()
            container.add_canvas_item(canvas_item)
            canvas_widget.canvas_item.add_canvas_item(container)
            canvas_widget.canvas_item.layout_immediate(Geometry.IntSize(w=100, h=100))
            self.simulate_drag(canvas_widget, (50, 50), (30, 50))
            self.assertTrue(canvas_item._mouse_released)

    def test_drag_within_composition_but_outside_bounds(self) -> None:
        ui = TestUI.UserInterface()
        canvas_widget = ui.create_canvas_widget()
        with contextlib.closing(canvas_widget):
            canvas_item = _TestCanvasItem()
            container = CanvasItem.CanvasItemComposition()
            container.add_canvas_item(canvas_item)
            canvas_widget.canvas_item.add_canvas_item(container)
            canvas_widget.canvas_item.layout_immediate(Geometry.IntSize(w=100, h=100))
            self.simulate_drag(canvas_widget, (50, 50), (-30, 50))
            self.assertTrue(canvas_item._mouse_released)

    def test_mouse_released_after_double_click_is_not_routed_by_default(self) -> None:
        # the mouse released event following a double click has no matching mouse pressed event of its own. by
        # default (no grab_mouse call), a canvas item should not receive that extra release, preserving the
        # invariant that mouse_released is only called after a matching mouse_pressed.
        ui = TestUI.UserInterface()
        canvas_widget = ui.create_canvas_widget()
        with contextlib.closing(canvas_widget):
            canvas_item = _TestDoubleClickCanvasItem(grab_mouse_on_double_click=False)
            canvas_widget.canvas_item.add_canvas_item(canvas_item)
            canvas_widget.canvas_item.layout_immediate(Geometry.IntSize(w=100, h=100))
            modifiers = typing.cast(UserInterface.KeyboardModifiers, CanvasItem.KeyboardModifiers())
            assert callable(canvas_widget.on_mouse_pressed)
            assert callable(canvas_widget.on_mouse_released)
            assert callable(canvas_widget.on_mouse_double_clicked)
            canvas_widget.on_mouse_pressed(50, 50, modifiers)
            canvas_widget.on_mouse_released(50, 50, modifiers)
            canvas_widget.on_mouse_double_clicked(50, 50, modifiers)
            canvas_widget.on_mouse_released(50, 50, modifiers)  # the trailing release following the double click
            self.assertEqual(1, canvas_item.mouse_pressed_count)
            self.assertEqual(1, canvas_item.mouse_double_clicked_count)
            self.assertEqual(1, canvas_item.mouse_released_count)  # only the first (matching) release

    def test_mouse_released_after_double_click_is_routed_when_mouse_is_grabbed(self) -> None:
        # a canvas item that calls grab_mouse() from within mouse_double_clicked (e.g. because it started a drag
        # operation there) should receive the trailing release.
        ui = TestUI.UserInterface()
        canvas_widget = ui.create_canvas_widget()
        with contextlib.closing(canvas_widget):
            canvas_item = _TestDoubleClickCanvasItem(grab_mouse_on_double_click=True)
            canvas_widget.canvas_item.add_canvas_item(canvas_item)
            canvas_widget.canvas_item.layout_immediate(Geometry.IntSize(w=100, h=100))
            modifiers = typing.cast(UserInterface.KeyboardModifiers, CanvasItem.KeyboardModifiers())
            assert callable(canvas_widget.on_mouse_pressed)
            assert callable(canvas_widget.on_mouse_released)
            assert callable(canvas_widget.on_mouse_double_clicked)
            canvas_widget.on_mouse_pressed(50, 50, modifiers)
            canvas_widget.on_mouse_released(50, 50, modifiers)
            canvas_widget.on_mouse_double_clicked(50, 50, modifiers)
            canvas_widget.on_mouse_released(50, 50, modifiers)  # the trailing release following the double click
            self.assertEqual(1, canvas_item.mouse_pressed_count)
            self.assertEqual(1, canvas_item.mouse_double_clicked_count)
            self.assertEqual(2, canvas_item.mouse_released_count)  # matching release plus the grabbed one

    def test_layout_uses_minimum_aspect_ratio(self) -> None:
        # test row layout
        canvas_item = CanvasItem.CanvasItemComposition()
        canvas_item.layout = CanvasItem.CanvasItemRowLayout()
        canvas_item.add_canvas_item(CanvasItem.BackgroundCanvasItem("#F00"))
        canvas_item.canvas_items[0].update_sizing(canvas_item.canvas_items[0].sizing.with_minimum_aspect_ratio(2.0))
        canvas_item.update_layout(Geometry.IntPoint(x=0, y=0), Geometry.IntSize(width=640, height=480))
        self.assertEqual(canvas_item.canvas_items[0].canvas_origin, Geometry.IntPoint(x=0, y=80))
        self.assertEqual(canvas_item.canvas_items[0].canvas_size, Geometry.IntSize(width=640, height=320))

    def test_layout_uses_maximum_aspect_ratio(self) -> None:
        # test row layout
        canvas_item = CanvasItem.CanvasItemComposition()
        canvas_item.layout = CanvasItem.CanvasItemRowLayout()
        canvas_item.add_canvas_item(CanvasItem.BackgroundCanvasItem("#F00"))
        canvas_item.canvas_items[0].update_sizing(canvas_item.canvas_items[0].sizing.with_maximum_aspect_ratio(1.0))
        canvas_item.update_layout(Geometry.IntPoint(x=0, y=0), Geometry.IntSize(width=640, height=480))
        self.assertEqual(canvas_item.canvas_items[0].canvas_origin, Geometry.IntPoint(x=80, y=0))
        self.assertEqual(canvas_item.canvas_items[0].canvas_size, Geometry.IntSize(width=480, height=480))

    def test_composition_layout_uses_preferred_aspect_ratio(self) -> None:
        # test row layout
        canvas_item = CanvasItem.CanvasItemComposition()
        canvas_item.layout = CanvasItem.CanvasItemRowLayout()
        child_canvas = CanvasItem.CanvasItemComposition()
        child_canvas.add_canvas_item(CanvasItem.BackgroundCanvasItem("#F00"))
        canvas_item.add_canvas_item(child_canvas)
        child_canvas.update_sizing(child_canvas.sizing.with_preferred_aspect_ratio(1.0))
        canvas_item.update_layout(Geometry.IntPoint(x=0, y=0), Geometry.IntSize(width=640, height=480))
        self.assertEqual(canvas_item.canvas_items[0].canvas_origin, Geometry.IntPoint(x=80, y=0))
        self.assertEqual(canvas_item.canvas_items[0].canvas_size, Geometry.IntSize(width=480, height=480))

    def test_layout_when_child_sizing_changed(self) -> None:
        canvas_item = CanvasItem.CanvasItemComposition()
        canvas_item.layout = CanvasItem.CanvasItemColumnLayout()
        child_canvas = CanvasItem.CanvasItemComposition()
        child_canvas.layout = CanvasItem.CanvasItemRowLayout()
        cc_canvas = CanvasItem.EmptyCanvasItem()
        cc_canvas.update_sizing(child_canvas.sizing.with_minimum_height(0).with_preferred_height(0))
        child_canvas.add_canvas_item(cc_canvas)
        canvas_item.add_stretch()
        canvas_item.add_canvas_item(child_canvas)
        canvas_item.update_layout(Geometry.IntPoint(x=0, y=0), Geometry.IntSize(width=640, height=480))
        canvas_origin = child_canvas.canvas_origin
        assert canvas_origin
        self.assertEqual(240, canvas_origin.y)
        cc_canvas.update_sizing(child_canvas.sizing.with_maximum_height(8))
        canvas_item.update_layout(Geometry.IntPoint(x=0, y=0), Geometry.IntSize(width=640, height=480))
        canvas_origin = child_canvas.canvas_origin
        assert canvas_origin
        self.assertEqual(472, canvas_origin.y)

    def test_composition_layout_sizing_includes_margins_but_not_spacing(self) -> None:
        # test row layout
        canvas_item = CanvasItem.CanvasItemComposition()
        canvas_item.layout.margins = Geometry.Margins(top=4, bottom=6, left=8, right=10)
        canvas_item.add_canvas_item(CanvasItem.BackgroundCanvasItem("#F00"))
        canvas_item.canvas_items[0].update_sizing(canvas_item.canvas_items[0].sizing.with_minimum_width(16).with_maximum_height(24))
        self.assertEqual(canvas_item.layout_sizing.minimum_width, 16 + 8 + 10)
        self.assertEqual(canvas_item.layout_sizing.maximum_height, 24 + 4 + 6)

    def test_row_layout_sizing_includes_margins_and_spacing(self) -> None:
        # test row layout
        canvas_item = CanvasItem.CanvasItemComposition()
        canvas_item.layout = CanvasItem.CanvasItemRowLayout(spacing=7, margins=Geometry.Margins(top=4, bottom=6, left=8, right=10))
        canvas_item.add_canvas_item(CanvasItem.BackgroundCanvasItem("#F00"))
        canvas_item.add_canvas_item(CanvasItem.BackgroundCanvasItem("#0F0"))
        canvas_item.add_canvas_item(CanvasItem.BackgroundCanvasItem("#00F"))
        canvas_item.canvas_items[0].update_sizing(canvas_item.canvas_items[0].sizing.with_minimum_width(16).with_maximum_height(12))
        canvas_item.canvas_items[1].update_sizing(canvas_item.canvas_items[1].sizing.with_minimum_width(32).with_maximum_height(24))
        canvas_item.canvas_items[2].update_sizing(canvas_item.canvas_items[2].sizing.with_minimum_width(48).with_maximum_height(36))
        self.assertEqual(canvas_item.layout_sizing.minimum_width, 16 + 32 + 48 + 2 * 7 + 8 + 10)  # includes margins and spacing
        self.assertEqual(canvas_item.layout_sizing.maximum_height, 36 + 4 + 6)  # includes margins only

    def test_column_layout_sizing_includes_margins_and_spacing(self) -> None:
        # test row layout
        canvas_item = CanvasItem.CanvasItemComposition()
        canvas_item.layout = CanvasItem.CanvasItemColumnLayout(spacing=7, margins=Geometry.Margins(top=4, bottom=6, left=8, right=10))
        canvas_item.add_canvas_item(CanvasItem.BackgroundCanvasItem("#F00"))
        canvas_item.add_canvas_item(CanvasItem.BackgroundCanvasItem("#0F0"))
        canvas_item.add_canvas_item(CanvasItem.BackgroundCanvasItem("#00F"))
        canvas_item.canvas_items[0].update_sizing(canvas_item.canvas_items[0].sizing.with_minimum_width(16).with_maximum_height(12))
        canvas_item.canvas_items[1].update_sizing(canvas_item.canvas_items[1].sizing.with_minimum_width(32).with_maximum_height(24))
        canvas_item.canvas_items[2].update_sizing(canvas_item.canvas_items[2].sizing.with_minimum_width(48).with_maximum_height(36))
        self.assertEqual(canvas_item.layout_sizing.minimum_width, 48 + 8 + 10)  # includes margins only
        self.assertEqual(canvas_item.layout_sizing.maximum_height, 12 + 24 + 36 + 2 * 7 + 4 + 6)  # includes margins and spacing

    def test_grid_layout_sizing_includes_margins_and_spacing(self) -> None:
        # test row layout
        canvas_item = CanvasItem.CanvasItemComposition()
        canvas_item.layout = CanvasItem.CanvasItemGridLayout(Geometry.IntSize(2, 2), spacing=7, margins=Geometry.Margins(top=4, bottom=6, left=8, right=10))
        canvas_item.add_canvas_item(CanvasItem.BackgroundCanvasItem("#F00"), Geometry.IntPoint(x=0, y=0))
        canvas_item.add_canvas_item(CanvasItem.BackgroundCanvasItem("#0F0"), Geometry.IntPoint(x=1, y=0))
        canvas_item.add_canvas_item(CanvasItem.BackgroundCanvasItem("#00F"), Geometry.IntPoint(x=0, y=1))
        #canvas_item.add_canvas_item(CanvasItem.BackgroundCanvasItem("#888"), Geometry.IntPoint(x=1, y=1))
        canvas_item.canvas_items[0].update_sizing(canvas_item.canvas_items[0].sizing.with_minimum_width(16).with_maximum_height(12))
        canvas_item.canvas_items[1].update_sizing(canvas_item.canvas_items[1].sizing.with_minimum_width(32).with_maximum_height(24))
        canvas_item.canvas_items[2].update_sizing(canvas_item.canvas_items[2].sizing.with_minimum_width(48).with_maximum_height(36))
        self.assertEqual(canvas_item.layout_sizing.minimum_width, 32 + 48 + 1 * 7 + 8 + 10)  # includes margins only
        self.assertEqual(canvas_item.layout_sizing.maximum_height, 24 + 36 + 1 * 7 + 4 + 6)  # includes margins and spacing

    def test_layout_splits_evening_between_two_items(self) -> None:
        # test row layout
        canvas_item = CanvasItem.CanvasItemComposition()
        canvas_item.layout = CanvasItem.CanvasItemRowLayout()
        canvas_item.add_canvas_item(CanvasItem.BackgroundCanvasItem("#F00"))
        canvas_item.add_canvas_item(CanvasItem.BackgroundCanvasItem("#0F0"))
        canvas_item.update_layout(Geometry.IntPoint(x=0, y=0), Geometry.IntSize(width=640, height=480))
        self.assertEqual(canvas_item.canvas_items[0].canvas_origin, Geometry.IntPoint(x=0, y=0))
        self.assertEqual(canvas_item.canvas_items[0].canvas_size, Geometry.IntSize(width=320, height=480))
        self.assertEqual(canvas_item.canvas_items[1].canvas_origin, Geometry.IntPoint(x=320, y=0))
        self.assertEqual(canvas_item.canvas_items[1].canvas_size, Geometry.IntSize(width=320, height=480))
        # test column layout
        canvas_item = CanvasItem.CanvasItemComposition()
        canvas_item.layout = CanvasItem.CanvasItemColumnLayout()
        canvas_item.add_canvas_item(CanvasItem.BackgroundCanvasItem("#F00"))
        canvas_item.add_canvas_item(CanvasItem.BackgroundCanvasItem("#0F0"))
        canvas_item.update_layout(Geometry.IntPoint(x=0, y=0), Geometry.IntSize(width=640, height=480))
        self.assertEqual(canvas_item.canvas_items[0].canvas_origin, Geometry.IntPoint(x=0, y=0))
        self.assertEqual(canvas_item.canvas_items[0].canvas_size, Geometry.IntSize(width=640, height=240))
        self.assertEqual(canvas_item.canvas_items[1].canvas_origin, Geometry.IntPoint(x=0, y=240))
        self.assertEqual(canvas_item.canvas_items[1].canvas_size, Geometry.IntSize(width=640, height=240))

    def test_layout_splits_evening_between_three_items_with_spacing_and_margins(self) -> None:
        # test row layout
        canvas_item = CanvasItem.CanvasItemComposition()
        canvas_item.layout = CanvasItem.CanvasItemRowLayout(spacing=10, margins=Geometry.Margins(top=3, left=5, bottom=7, right=11))
        canvas_item.add_canvas_item(CanvasItem.BackgroundCanvasItem("#F00"))
        canvas_item.add_canvas_item(CanvasItem.BackgroundCanvasItem("#0F0"))
        canvas_item.add_canvas_item(CanvasItem.BackgroundCanvasItem("#00F"))
        canvas_item.update_layout(Geometry.IntPoint(x=0, y=0), Geometry.IntSize(width=640, height=480))
        self.assertEqual(canvas_item.canvas_items[0].canvas_origin, Geometry.IntPoint(x=5, y=3))
        self.assertEqual(canvas_item.canvas_items[0].canvas_size, Geometry.IntSize(width=201, height=470))
        self.assertEqual(canvas_item.canvas_items[1].canvas_origin, Geometry.IntPoint(x=216, y=3))
        self.assertEqual(canvas_item.canvas_items[1].canvas_size, Geometry.IntSize(width=201, height=470))
        self.assertEqual(canvas_item.canvas_items[2].canvas_origin, Geometry.IntPoint(x=427, y=3))
        self.assertEqual(canvas_item.canvas_items[2].canvas_size, Geometry.IntSize(width=202, height=470))
        # test column layout
        canvas_item = CanvasItem.CanvasItemComposition()
        canvas_item.layout = CanvasItem.CanvasItemColumnLayout(spacing=10, margins=Geometry.Margins(top=3, left=5, bottom=7, right=11))
        canvas_item.add_canvas_item(CanvasItem.BackgroundCanvasItem("#F00"))
        canvas_item.add_canvas_item(CanvasItem.BackgroundCanvasItem("#0F0"))
        canvas_item.add_canvas_item(CanvasItem.BackgroundCanvasItem("#00F"))
        canvas_item.update_layout(Geometry.IntPoint(x=0, y=0), Geometry.IntSize(width=640, height=480))
        self.assertEqual(canvas_item.canvas_items[0].canvas_origin, Geometry.IntPoint(x=5, y=3))
        self.assertEqual(canvas_item.canvas_items[0].canvas_size, Geometry.IntSize(width=624, height=150))
        self.assertEqual(canvas_item.canvas_items[1].canvas_origin, Geometry.IntPoint(x=5, y=163))
        self.assertEqual(canvas_item.canvas_items[1].canvas_size, Geometry.IntSize(width=624, height=150))
        self.assertEqual(canvas_item.canvas_items[2].canvas_origin, Geometry.IntPoint(x=5, y=323))
        self.assertEqual(canvas_item.canvas_items[2].canvas_size, Geometry.IntSize(width=624, height=150))

    def test_layout_splits_two_with_first_one_minimum_size(self) -> None:
        # test row layout
        canvas_item = CanvasItem.CanvasItemComposition()
        canvas_item.layout = CanvasItem.CanvasItemRowLayout()
        canvas_item.add_canvas_item(CanvasItem.BackgroundCanvasItem("#F00"))
        canvas_item.add_canvas_item(CanvasItem.BackgroundCanvasItem("#0F0"))
        canvas_item.canvas_items[0].update_sizing(canvas_item.canvas_items[0].sizing.with_minimum_width(500))
        canvas_item.update_layout(Geometry.IntPoint(x=0, y=0), Geometry.IntSize(width=640, height=480))
        self.assertEqual(canvas_item.canvas_items[0].canvas_origin, Geometry.IntPoint(x=0, y=0))
        self.assertEqual(canvas_item.canvas_items[0].canvas_size, Geometry.IntSize(width=500, height=480))
        self.assertEqual(canvas_item.canvas_items[1].canvas_origin, Geometry.IntPoint(x=500, y=0))
        self.assertEqual(canvas_item.canvas_items[1].canvas_size, Geometry.IntSize(width=140, height=480))
        # test column layout
        canvas_item = CanvasItem.CanvasItemComposition()
        canvas_item.layout = CanvasItem.CanvasItemColumnLayout()
        canvas_item.add_canvas_item(CanvasItem.BackgroundCanvasItem("#F00"))
        canvas_item.add_canvas_item(CanvasItem.BackgroundCanvasItem("#0F0"))
        canvas_item.canvas_items[0].update_sizing(canvas_item.canvas_items[0].sizing.with_minimum_height(300))
        canvas_item.update_layout(Geometry.IntPoint(x=0, y=0), Geometry.IntSize(width=640, height=480))
        self.assertEqual(canvas_item.canvas_items[0].canvas_origin, Geometry.IntPoint(x=0, y=0))
        self.assertEqual(canvas_item.canvas_items[0].canvas_size, Geometry.IntSize(width=640, height=300))
        self.assertEqual(canvas_item.canvas_items[1].canvas_origin, Geometry.IntPoint(x=0, y=300))
        self.assertEqual(canvas_item.canvas_items[1].canvas_size, Geometry.IntSize(width=640, height=180))

    def test_layout_splits_two_with_second_one_minimum_size(self) -> None:
        # test row layout
        canvas_item = CanvasItem.CanvasItemComposition()
        canvas_item.layout = CanvasItem.CanvasItemRowLayout()
        canvas_item.add_canvas_item(CanvasItem.BackgroundCanvasItem("#F00"))
        canvas_item.add_canvas_item(CanvasItem.BackgroundCanvasItem("#0F0"))
        canvas_item.canvas_items[1].update_sizing(canvas_item.canvas_items[1].sizing.with_minimum_width(500))
        canvas_item.update_layout(Geometry.IntPoint(x=0, y=0), Geometry.IntSize(width=640, height=480))
        self.assertEqual(canvas_item.canvas_items[0].canvas_origin, Geometry.IntPoint(x=0, y=0))
        self.assertEqual(canvas_item.canvas_items[0].canvas_size, Geometry.IntSize(width=140, height=480))
        self.assertEqual(canvas_item.canvas_items[1].canvas_origin, Geometry.IntPoint(x=140, y=0))
        self.assertEqual(canvas_item.canvas_items[1].canvas_size, Geometry.IntSize(width=500, height=480))
        # test column layout
        canvas_item = CanvasItem.CanvasItemComposition()
        canvas_item.layout = CanvasItem.CanvasItemColumnLayout()
        canvas_item.add_canvas_item(CanvasItem.BackgroundCanvasItem("#F00"))
        canvas_item.add_canvas_item(CanvasItem.BackgroundCanvasItem("#0F0"))
        canvas_item.canvas_items[1].update_sizing(canvas_item.canvas_items[1].sizing.with_minimum_height(300))
        canvas_item.update_layout(Geometry.IntPoint(x=0, y=0), Geometry.IntSize(width=640, height=480))
        self.assertEqual(canvas_item.canvas_items[0].canvas_origin, Geometry.IntPoint(x=0, y=0))
        self.assertEqual(canvas_item.canvas_items[0].canvas_size, Geometry.IntSize(width=640, height=180))
        self.assertEqual(canvas_item.canvas_items[1].canvas_origin, Geometry.IntPoint(x=0, y=180))
        self.assertEqual(canvas_item.canvas_items[1].canvas_size, Geometry.IntSize(width=640, height=300))

    def test_layout_splits_two_with_first_one_maximum_size(self) -> None:
        # test row layout
        canvas_item = CanvasItem.CanvasItemComposition()
        canvas_item.layout = CanvasItem.CanvasItemRowLayout()
        canvas_item.add_canvas_item(CanvasItem.BackgroundCanvasItem("#F00"))
        canvas_item.add_canvas_item(CanvasItem.BackgroundCanvasItem("#0F0"))
        canvas_item.canvas_items[0].update_sizing(canvas_item.canvas_items[0].sizing.with_maximum_width(100))
        canvas_item.update_layout(Geometry.IntPoint(x=0, y=0), Geometry.IntSize(width=640, height=480))
        self.assertEqual(canvas_item.canvas_items[0].canvas_origin, Geometry.IntPoint(x=0, y=0))
        self.assertEqual(canvas_item.canvas_items[0].canvas_size, Geometry.IntSize(width=100, height=480))
        self.assertEqual(canvas_item.canvas_items[1].canvas_origin, Geometry.IntPoint(x=100, y=0))
        self.assertEqual(canvas_item.canvas_items[1].canvas_size, Geometry.IntSize(width=540, height=480))

    def test_layout_splits_two_with_second_one_maximum_size(self) -> None:
        # test row layout
        canvas_item = CanvasItem.CanvasItemComposition()
        canvas_item.layout = CanvasItem.CanvasItemRowLayout()
        canvas_item.add_canvas_item(CanvasItem.BackgroundCanvasItem("#F00"))
        canvas_item.add_canvas_item(CanvasItem.BackgroundCanvasItem("#0F0"))
        canvas_item.canvas_items[1].update_sizing(canvas_item.canvas_items[1].sizing.with_maximum_width(100))
        canvas_item.update_layout(Geometry.IntPoint(x=0, y=0), Geometry.IntSize(width=640, height=480))
        self.assertEqual(canvas_item.canvas_items[0].canvas_origin, Geometry.IntPoint(x=0, y=0))
        self.assertEqual(canvas_item.canvas_items[0].canvas_size, Geometry.IntSize(width=540, height=480))
        self.assertEqual(canvas_item.canvas_items[1].canvas_origin, Geometry.IntPoint(x=540, y=0))
        self.assertEqual(canvas_item.canvas_items[1].canvas_size, Geometry.IntSize(width=100, height=480))

    def disabled_test_layout_splits_three_with_maximum_making_room_for_minimized_item(self) -> None:
        # this should work, but the particular solver has trouble in this specific case because it reaches
        # the minimum value of 230 on the first pass before it processes the maximum value of 100 and it
        # should be able to go back and raise the 230 to 270 once it sees it has extra space.
        # test row layout
        canvas_item = CanvasItem.CanvasItemComposition()
        canvas_item.layout = CanvasItem.CanvasItemRowLayout()
        canvas_item.add_canvas_item(CanvasItem.BackgroundCanvasItem("#F00"))
        canvas_item.add_canvas_item(CanvasItem.BackgroundCanvasItem("#0F0"))
        canvas_item.add_canvas_item(CanvasItem.BackgroundCanvasItem("#00F"))
        canvas_item.canvas_items[0].update_sizing(canvas_item.canvas_items[0].sizing.with_minimum_width(230))
        canvas_item.canvas_items[1].update_sizing(canvas_item.canvas_items[1].sizing.with_maximum_width(100))
        canvas_item.update_layout(Geometry.IntPoint(x=0, y=0), Geometry.IntSize(width=640, height=480))
        for i, child_canvas_item in enumerate(canvas_item.canvas_items):
            print("{} {} {}".format(i, child_canvas_item.canvas_origin, child_canvas_item.canvas_size))
        self.assertEqual(canvas_item.canvas_items[0].canvas_origin, Geometry.IntPoint(x=0, y=0))
        self.assertEqual(canvas_item.canvas_items[0].canvas_size, Geometry.IntSize(width=270, height=480))
        self.assertEqual(canvas_item.canvas_items[1].canvas_origin, Geometry.IntPoint(x=270, y=0))
        self.assertEqual(canvas_item.canvas_items[1].canvas_size, Geometry.IntSize(width=100, height=480))
        self.assertEqual(canvas_item.canvas_items[2].canvas_origin, Geometry.IntPoint(x=370, y=0))
        self.assertEqual(canvas_item.canvas_items[2].canvas_size, Geometry.IntSize(width=270, height=480))

    def test_column_with_child_with_fixed_size_does_not_expand_child_horizontally(self) -> None:
        canvas_item = CanvasItem.CanvasItemComposition()
        canvas_item.layout = CanvasItem.CanvasItemColumnLayout()
        background_canvas_item = CanvasItem.BackgroundCanvasItem("#F00")
        background_canvas_item.update_sizing(background_canvas_item.sizing.with_fixed_size(Geometry.IntSize(height=20, width=30)))
        canvas_item.add_canvas_item(background_canvas_item)
        canvas_item.add_stretch()
        canvas_item.update_layout(Geometry.IntPoint(x=0, y=0), Geometry.IntSize(width=640, height=480))
        self.assertEqual(background_canvas_item.canvas_bounds, Geometry.IntRect.from_tlbr(0, 0, 20, 30))

    def test_column_with_fixed_size_child_centers_horizontally_by_default(self) -> None:
        canvas_item = CanvasItem.CanvasItemComposition()
        canvas_item.layout = CanvasItem.CanvasItemColumnLayout()
        canvas_item.add_stretch()
        background_canvas_item = CanvasItem.BackgroundCanvasItem("#F00")
        background_canvas_item.update_sizing(background_canvas_item.sizing.with_fixed_size(Geometry.IntSize(height=20, width=30)))
        canvas_item.add_canvas_item(background_canvas_item)
        canvas_item.add_stretch()
        canvas_item.update_layout(Geometry.IntPoint(x=0, y=0), Geometry.IntSize(width=640, height=480))
        self.assertEqual(background_canvas_item.canvas_rect, Geometry.IntRect.from_tlbr(230, 305, 250, 335))

    def test_column_with_fixed_size_child_aligns_start(self) -> None:
        canvas_item = CanvasItem.CanvasItemComposition()
        canvas_item.layout = CanvasItem.CanvasItemColumnLayout(alignment="start")
        canvas_item.add_stretch()
        background_canvas_item = CanvasItem.BackgroundCanvasItem("#F00")
        background_canvas_item.update_sizing(background_canvas_item.sizing.with_fixed_size(Geometry.IntSize(height=20, width=30)))
        canvas_item.add_canvas_item(background_canvas_item)
        canvas_item.add_stretch()
        canvas_item.update_layout(Geometry.IntPoint(x=0, y=0), Geometry.IntSize(width=640, height=480))
        self.assertEqual(background_canvas_item.canvas_rect, Geometry.IntRect.from_tlbr(230, 0, 250, 30))

    def test_column_with_fixed_size_child_aligns_end(self) -> None:
        canvas_item = CanvasItem.CanvasItemComposition()
        canvas_item.layout = CanvasItem.CanvasItemColumnLayout(alignment="end")
        canvas_item.add_stretch()
        background_canvas_item = CanvasItem.BackgroundCanvasItem("#F00")
        background_canvas_item.update_sizing(background_canvas_item.sizing.with_fixed_size(Geometry.IntSize(height=20, width=30)))
        canvas_item.add_canvas_item(background_canvas_item)
        canvas_item.add_stretch()
        canvas_item.update_layout(Geometry.IntPoint(x=0, y=0), Geometry.IntSize(width=640, height=480))
        self.assertEqual(background_canvas_item.canvas_rect, Geometry.IntRect.from_tlbr(230, 610, 250, 640))

    def test_row_with_fixed_size_child_centers_horizontally_by_default(self) -> None:
        canvas_item = CanvasItem.CanvasItemComposition()
        canvas_item.layout = CanvasItem.CanvasItemRowLayout()
        canvas_item.add_stretch()
        background_canvas_item = CanvasItem.BackgroundCanvasItem("#F00")
        background_canvas_item.update_sizing(background_canvas_item.sizing.with_fixed_size(Geometry.IntSize(height=20, width=30)))
        canvas_item.add_canvas_item(background_canvas_item)
        canvas_item.add_stretch()
        canvas_item.update_layout(Geometry.IntPoint(x=0, y=0), Geometry.IntSize(width=640, height=480))
        self.assertEqual(background_canvas_item.canvas_rect, Geometry.IntRect.from_tlbr(230, 305, 250, 335))

    def test_row_with_fixed_size_child_aligns_start(self) -> None:
        canvas_item = CanvasItem.CanvasItemComposition()
        canvas_item.layout = CanvasItem.CanvasItemRowLayout(alignment="start")
        canvas_item.add_stretch()
        background_canvas_item = CanvasItem.BackgroundCanvasItem("#F00")
        background_canvas_item.update_sizing(background_canvas_item.sizing.with_fixed_size(Geometry.IntSize(height=20, width=30)))
        canvas_item.add_canvas_item(background_canvas_item)
        canvas_item.add_stretch()
        canvas_item.update_layout(Geometry.IntPoint(x=0, y=0), Geometry.IntSize(width=640, height=480))
        self.assertEqual(background_canvas_item.canvas_rect, Geometry.IntRect.from_tlbr(0, 305, 20, 335))

    def test_row_with_fixed_size_child_aligns_end(self) -> None:
        canvas_item = CanvasItem.CanvasItemComposition()
        canvas_item.layout = CanvasItem.CanvasItemRowLayout(alignment="end")
        canvas_item.add_stretch()
        background_canvas_item = CanvasItem.BackgroundCanvasItem("#F00")
        background_canvas_item.update_sizing(background_canvas_item.sizing.with_fixed_size(Geometry.IntSize(height=20, width=30)))
        canvas_item.add_canvas_item(background_canvas_item)
        canvas_item.add_stretch()
        canvas_item.update_layout(Geometry.IntPoint(x=0, y=0), Geometry.IntSize(width=640, height=480))
        self.assertEqual(background_canvas_item.canvas_rect, Geometry.IntRect.from_tlbr(460, 305, 480, 335))

    def test_row_layout_with_stretch_inside_column_layout_results_in_correct_vertical_positions(self) -> None:
        canvas_item = CanvasItem.CanvasItemComposition()
        canvas_item.layout = CanvasItem.CanvasItemColumnLayout()
        row = CanvasItem.CanvasItemComposition()
        row.layout = CanvasItem.CanvasItemRowLayout()
        row.add_canvas_item(CanvasItem.BackgroundCanvasItem("#F00"))
        row.add_stretch()
        canvas_item.add_canvas_item(row)
        canvas_item.add_canvas_item(CanvasItem.BackgroundCanvasItem("#F00"))
        canvas_item.add_stretch()
        row.canvas_items[0].update_sizing(row.canvas_items[0].sizing.with_fixed_size(Geometry.IntSize(height=20, width=30)))
        canvas_item.canvas_items[1].update_sizing(canvas_item.canvas_items[1].sizing.with_fixed_size(Geometry.IntSize(height=20, width=30)))
        canvas_item.update_layout(Geometry.IntPoint(x=0, y=0), Geometry.IntSize(width=640, height=480))
        self.assertEqual(row.canvas_items[0].canvas_rect, Geometry.IntRect.from_tlbr(0, 0, 20, 30))
        self.assertEqual(canvas_item.canvas_items[1].canvas_rect, Geometry.IntRect.from_tlbr(20, 305, 40, 335))

    def test_row_layout_with_stretch_inside_column_layout_results_in_correct_row_height(self) -> None:
        canvas_item = CanvasItem.CanvasItemComposition()
        canvas_item.layout = CanvasItem.CanvasItemColumnLayout()
        row = CanvasItem.CanvasItemComposition()
        row.layout = CanvasItem.CanvasItemRowLayout()
        row.add_canvas_item(CanvasItem.BackgroundCanvasItem("#F00"))
        row.add_stretch()
        canvas_item.add_canvas_item(row)
        canvas_item.add_canvas_item(CanvasItem.BackgroundCanvasItem("#F00"))
        row.canvas_items[0].update_sizing(row.canvas_items[0].sizing.with_fixed_size(Geometry.IntSize(height=20, width=30)))
        canvas_item.canvas_items[1].update_sizing(canvas_item.canvas_items[1].sizing.with_fixed_size(Geometry.IntSize(height=20, width=30)))
        canvas_item.update_layout(Geometry.IntPoint(x=0, y=0), Geometry.IntSize(width=640, height=480))
        self.assertEqual(row.canvas_items[0].canvas_rect, Geometry.IntRect.from_tlbr(0, 0, 20, 30))
        self.assertEqual(canvas_item.canvas_items[1].canvas_rect, Geometry.IntRect.from_tlbr(20, 305, 40, 335))

    def test_row_layout_with_stretch_on_each_side_centers_content(self) -> None:
        canvas_item = CanvasItem.CanvasItemComposition()
        canvas_item.layout = CanvasItem.CanvasItemColumnLayout()
        row = CanvasItem.CanvasItemComposition()
        row.layout = CanvasItem.CanvasItemRowLayout()
        row.add_stretch()
        content_item = CanvasItem.BackgroundCanvasItem("#F00")
        content_item.update_sizing(content_item.sizing.with_fixed_size(Geometry.IntSize(height=20, width=30)))
        row.add_canvas_item(content_item)
        row.add_stretch()
        canvas_item.add_canvas_item(row)
        canvas_item.update_layout(Geometry.IntPoint(x=0, y=0), Geometry.IntSize(width=640, height=480))
        self.assertEqual(content_item.canvas_rect, Geometry.IntRect.from_tlbr(0, 305, 20, 335))

    def test_grid_layout_2x2_works(self) -> None:
        # test row layout
        canvas_item = CanvasItem.CanvasItemComposition()
        canvas_item.layout = CanvasItem.CanvasItemGridLayout(Geometry.IntSize(2, 2))
        canvas_item.add_canvas_item(CanvasItem.BackgroundCanvasItem("#F00"), Geometry.IntPoint(x=0, y=0))
        canvas_item.add_canvas_item(CanvasItem.BackgroundCanvasItem("#0F0"), Geometry.IntPoint(x=1, y=0))
        canvas_item.add_canvas_item(CanvasItem.BackgroundCanvasItem("#888"), Geometry.IntPoint(x=0, y=1))
        canvas_item.add_canvas_item(CanvasItem.BackgroundCanvasItem("#00F"), Geometry.IntPoint(x=1, y=1))
        canvas_item.update_layout(Geometry.IntPoint(x=0, y=0), Geometry.IntSize(width=640, height=480))
        self.assertEqual(canvas_item.canvas_items[0].canvas_origin, Geometry.IntPoint(x=0, y=0))
        self.assertEqual(canvas_item.canvas_items[0].canvas_size, Geometry.IntSize(width=320, height=240))
        self.assertEqual(canvas_item.canvas_items[1].canvas_origin, Geometry.IntPoint(x=320, y=0))
        self.assertEqual(canvas_item.canvas_items[1].canvas_size, Geometry.IntSize(width=320, height=240))
        self.assertEqual(canvas_item.canvas_items[2].canvas_origin, Geometry.IntPoint(x=0, y=240))
        self.assertEqual(canvas_item.canvas_items[2].canvas_size, Geometry.IntSize(width=320, height=240))
        self.assertEqual(canvas_item.canvas_items[3].canvas_origin, Geometry.IntPoint(x=320, y=240))
        self.assertEqual(canvas_item.canvas_items[3].canvas_size, Geometry.IntSize(width=320, height=240))

    def test_grid_layout_splits_with_one_min_size_specified(self) -> None:
        # test row layout
        canvas_item = CanvasItem.CanvasItemComposition()
        canvas_item.layout = CanvasItem.CanvasItemGridLayout(Geometry.IntSize(2, 2))
        canvas_item.add_canvas_item(CanvasItem.BackgroundCanvasItem("#F00"), Geometry.IntPoint(x=0, y=0))
        canvas_item.add_canvas_item(CanvasItem.BackgroundCanvasItem("#0F0"), Geometry.IntPoint(x=1, y=0))
        canvas_item.add_canvas_item(CanvasItem.BackgroundCanvasItem("#888"), Geometry.IntPoint(x=0, y=1))
        canvas_item.add_canvas_item(CanvasItem.BackgroundCanvasItem("#00F"), Geometry.IntPoint(x=1, y=1))
        canvas_item.canvas_items[1].update_sizing(canvas_item.canvas_items[1].sizing.with_minimum_height(300))
        canvas_item.canvas_items[1].update_sizing(canvas_item.canvas_items[1].sizing.with_minimum_width(500))
        canvas_item.update_layout(Geometry.IntPoint(x=0, y=0), Geometry.IntSize(width=640, height=480))
        self.assertEqual(canvas_item.canvas_items[0].canvas_origin, Geometry.IntPoint(x=0, y=0))
        self.assertEqual(canvas_item.canvas_items[0].canvas_size, Geometry.IntSize(width=140, height=300))
        self.assertEqual(canvas_item.canvas_items[1].canvas_origin, Geometry.IntPoint(x=140, y=0))
        self.assertEqual(canvas_item.canvas_items[1].canvas_size, Geometry.IntSize(width=500, height=300))
        self.assertEqual(canvas_item.canvas_items[2].canvas_origin, Geometry.IntPoint(x=0, y=300))
        self.assertEqual(canvas_item.canvas_items[2].canvas_size, Geometry.IntSize(width=140, height=180))
        self.assertEqual(canvas_item.canvas_items[3].canvas_origin, Geometry.IntPoint(x=140, y=300))
        self.assertEqual(canvas_item.canvas_items[3].canvas_size, Geometry.IntSize(width=500, height=180))

    def test_grid_layout_within_column_layout(self) -> None:
        # test row layout
        canvas_item = CanvasItem.CanvasItemComposition()
        canvas_item.layout = CanvasItem.CanvasItemRowLayout()
        grid_canvas = CanvasItem.CanvasItemComposition()
        grid_canvas.layout = CanvasItem.CanvasItemGridLayout(Geometry.IntSize(2, 2))
        grid_canvas.add_canvas_item(CanvasItem.BackgroundCanvasItem("#F00"), Geometry.IntPoint(x=0, y=0))
        grid_canvas.add_canvas_item(CanvasItem.BackgroundCanvasItem("#0F0"), Geometry.IntPoint(x=1, y=0))
        grid_canvas.add_canvas_item(CanvasItem.BackgroundCanvasItem("#888"), Geometry.IntPoint(x=0, y=1))
        grid_canvas.add_canvas_item(CanvasItem.BackgroundCanvasItem("#00F"), Geometry.IntPoint(x=1, y=1))
        background = CanvasItem.BackgroundCanvasItem("#F00")
        canvas_item.add_canvas_item(background)
        canvas_item.add_canvas_item(grid_canvas)
        canvas_item.update_layout(Geometry.IntPoint(x=0, y=0), Geometry.IntSize(width=640, height=480))
        self.assertEqual(background.canvas_origin, Geometry.IntPoint(x=0, y=0))
        self.assertEqual(background.canvas_size, Geometry.IntSize(width=320, height=480))
        self.assertEqual(grid_canvas.canvas_origin, Geometry.IntPoint(x=320, y=0))
        self.assertEqual(grid_canvas.canvas_size, Geometry.IntSize(width=320, height=480))
        self.assertEqual(grid_canvas.canvas_items[0].canvas_origin, Geometry.IntPoint(x=0, y=0))
        self.assertEqual(grid_canvas.canvas_items[0].canvas_size, Geometry.IntSize(width=160, height=240))
        self.assertEqual(grid_canvas.canvas_items[1].canvas_origin, Geometry.IntPoint(x=160, y=0))
        self.assertEqual(grid_canvas.canvas_items[1].canvas_size, Geometry.IntSize(width=160, height=240))
        self.assertEqual(grid_canvas.canvas_items[2].canvas_origin, Geometry.IntPoint(x=0, y=240))
        self.assertEqual(grid_canvas.canvas_items[2].canvas_size, Geometry.IntSize(width=160, height=240))
        self.assertEqual(grid_canvas.canvas_items[3].canvas_origin, Geometry.IntPoint(x=160, y=240))
        self.assertEqual(grid_canvas.canvas_items[3].canvas_size, Geometry.IntSize(width=160, height=240))

    def test_focusing_the_widget_focuses_the_first_focusable_item(self) -> None:
        # a widget tabbed into is given the focus without being told which item is to have it. the first item which
        # can take the focus should get it, so that the keys reach the content rather than stopping at the widget.
        ui = TestUI.UserInterface()
        canvas_widget = ui.create_canvas_widget()
        with contextlib.closing(canvas_widget):
            canvas_item = canvas_widget.canvas_item
            canvas_item.layout = CanvasItem.CanvasItemRowLayout()
            container = CanvasItem.CanvasItemComposition()
            unfocusable_item = _TestCanvasItem()
            focusable_item = _TestCanvasItem()
            focusable_item.focusable = True
            later_focusable_item = _TestCanvasItem()
            later_focusable_item.focusable = True
            container.add_canvas_item(unfocusable_item)
            container.add_canvas_item(focusable_item)
            canvas_item.add_canvas_item(container)
            canvas_item.add_canvas_item(later_focusable_item)
            canvas_item.update_layout(Geometry.IntPoint(x=0, y=0), Geometry.IntSize(width=640, height=480))
            self.assertIsNone(canvas_item.focused_item)
            # give the widget the focus, the way tabbing into it does.
            canvas_widget.focused = True
            self.assertEqual(focusable_item, canvas_item.focused_item)
            self.assertTrue(focusable_item.focused)

    def test_focusing_the_widget_returns_to_the_item_focused_last(self) -> None:
        # once an item inside has held the focus, coming back to the widget returns the focus to that item rather
        # than to the first one.
        ui = TestUI.UserInterface()
        canvas_widget = ui.create_canvas_widget()
        with contextlib.closing(canvas_widget):
            canvas_item = canvas_widget.canvas_item
            canvas_item.layout = CanvasItem.CanvasItemRowLayout()
            first_item = _TestCanvasItem()
            second_item = _TestCanvasItem()
            first_item.focusable = True
            second_item.focusable = True
            canvas_item.add_canvas_item(first_item)
            canvas_item.add_canvas_item(second_item)
            canvas_item.update_layout(Geometry.IntPoint(x=0, y=0), Geometry.IntSize(width=640, height=480))
            second_item.request_focus()
            self.assertEqual(second_item, canvas_item.focused_item)
            canvas_widget.focused = False
            self.assertIsNone(canvas_item.focused_item)
            canvas_widget.focused = True
            self.assertEqual(second_item, canvas_item.focused_item)

    def test_focusing_the_widget_focuses_through_a_threaded_canvas_item(self) -> None:
        # a threaded canvas item is a focus scope boundary: it holds the focus on behalf of its content and passes
        # it on to the item within. tabbing into the widget should reach that item rather than stopping short.
        ui = TestUI.UserInterface()
        canvas_widget = ui.create_canvas_widget()
        with contextlib.closing(canvas_widget):
            canvas_item = canvas_widget.canvas_item
            content_item = _TestCanvasItem()
            content_item.focusable = True
            threaded_canvas_item = CanvasItem.ThreadedCanvasItem(content_item)
            canvas_item.add_canvas_item(threaded_canvas_item)
            canvas_item.update_layout(Geometry.IntPoint(x=0, y=0), Geometry.IntSize(width=640, height=480))
            canvas_widget.focused = True
            # the boundary is what the container outside focuses; the item within is what ends up focused.
            self.assertEqual(threaded_canvas_item, canvas_item.focused_item)
            self.assertEqual(content_item, threaded_canvas_item.focused_item)
            self.assertTrue(content_item.focused)

    def test_a_threaded_canvas_item_with_nothing_focusable_does_not_take_the_focus(self) -> None:
        # a scope with nothing inside it which can take the focus should be passed over, not given a focus it has
        # nowhere to put.
        ui = TestUI.UserInterface()
        canvas_widget = ui.create_canvas_widget()
        with contextlib.closing(canvas_widget):
            canvas_item = canvas_widget.canvas_item
            canvas_item.layout = CanvasItem.CanvasItemRowLayout()
            threaded_canvas_item = CanvasItem.ThreadedCanvasItem(_TestCanvasItem())
            focusable_item = _TestCanvasItem()
            focusable_item.focusable = True
            canvas_item.add_canvas_item(threaded_canvas_item)
            canvas_item.add_canvas_item(focusable_item)
            canvas_item.update_layout(Geometry.IntPoint(x=0, y=0), Geometry.IntSize(width=640, height=480))
            canvas_widget.focused = True
            self.assertEqual(focusable_item, canvas_item.focused_item)

    def test_slider_only_steps_on_the_track_and_still_drags_from_the_thumb(self) -> None:
        with contextlib.closing(CanvasItem.SliderCanvasItem()) as slider:
            slider.update_layout_immediate(Geometry.IntPoint(), Geometry.IntSize(width=100, height=20))
            slider.value = 0.5
            modifiers = typing.cast(UserInterface.KeyboardModifiers, CanvasItem.KeyboardModifiers())

            # Above, below, and beyond the ends of the track.
            for x, y in ((25, 5), (75, 15), (1, 10), (99, 10)):
                with self.subTest(x=x, y=y):
                    self.assertFalse(slider.mouse_pressed(x, y, modifiers))
                    self.assertEqual(slider.value, 0.5)

            self.assertTrue(slider.mouse_pressed(25, 10, modifiers))
            self.assertAlmostEqual(slider.value, 0.4)
            self.assertTrue(slider.mouse_pressed(75, 10, modifiers))
            self.assertAlmostEqual(slider.value, 0.5)

            # The thumb extends above the track and can be grabbed there.
            self.assertTrue(slider.mouse_pressed(50, 5, modifiers))
            slider.mouse_position_changed(75, 5, modifiers)
            self.assertTrue(slider.mouse_released(75, 5, modifiers))
            self.assertGreater(slider.value, 0.5)

    def test_a_check_box_or_slider_drawn_among_other_content_does_not_take_the_focus_from_it(self) -> None:
        # these items are drawn both as controls of their own and as part of other content; only whatever draws
        # them knows which, so they are not focusable until they are told to be, and until then the focus, and the
        # keys, stay with the content around them.
        check_box_canvas_item = CanvasItem.CheckBoxCanvasItem()
        slider_canvas_item = CanvasItem.SliderCanvasItem()
        self.assertFalse(check_box_canvas_item.focusable)
        self.assertFalse(slider_canvas_item.focusable)

        ui = TestUI.UserInterface()
        canvas_widget = ui.create_canvas_widget()
        with contextlib.closing(canvas_widget):
            canvas_item = canvas_widget.canvas_item
            canvas_item.layout = CanvasItem.CanvasItemRowLayout()
            content_item = _FocusableCanvasItem()
            canvas_item.add_canvas_item(content_item)
            canvas_item.add_canvas_item(check_box_canvas_item)
            canvas_item.add_canvas_item(slider_canvas_item)
            canvas_item.update_layout(Geometry.IntPoint(x=0, y=0), Geometry.IntSize(width=640, height=480))
            canvas_widget.focused = True
            self.assertEqual(content_item, canvas_item.focused_item)
            self.assertFalse(_send_key(canvas_widget, _tab_key()))
            self.assertEqual(content_item, canvas_item.focused_item)

    def test_an_item_which_does_not_take_the_focus_on_a_click_is_still_reached_by_tab(self) -> None:
        # a control operated by the click itself has no use for the focus at that moment, and taking it would move
        # the focus away from wherever the user was working. walking the focus to it is how it is reached instead.
        ui = TestUI.UserInterface()
        canvas_widget = ui.create_canvas_widget()
        with contextlib.closing(canvas_widget):
            canvas_item = canvas_widget.canvas_item
            canvas_item.layout = CanvasItem.CanvasItemRowLayout()
            settled_into_item = _FocusableCanvasItem()
            clicked_item = _FocusableCanvasItem()
            clicked_item.takes_focus_on_click = False
            canvas_item.add_canvas_item(settled_into_item)
            canvas_item.add_canvas_item(clicked_item)
            canvas_item.update_layout(Geometry.IntPoint(x=0, y=0), Geometry.IntSize(width=640, height=480))
            modifiers = CanvasItem.KeyboardModifiers()
            # clicking the item which is settled into moves the focus to it, as usual.
            canvas_widget.simulate_mouse_click(160, 240, modifiers)
            self.assertEqual(settled_into_item, canvas_item.focused_item)
            # clicking the other one operates it without taking the focus away from where it was.
            canvas_widget.simulate_mouse_click(160 + 320, 240, modifiers)
            self.assertEqual(settled_into_item, canvas_item.focused_item)
            # but tab still walks the focus onto it.
            self.assertTrue(_send_key(canvas_widget, _tab_key()))
            self.assertEqual(clicked_item, canvas_item.focused_item)

    def test_tab_moves_the_focus_to_the_next_item_and_backtab_to_the_previous_one(self) -> None:
        # the tab key walks the focus through the items which can take it, in the order they appear, and backtab
        # walks back.
        ui = TestUI.UserInterface()
        canvas_widget = ui.create_canvas_widget()
        with contextlib.closing(canvas_widget):
            canvas_item = canvas_widget.canvas_item
            canvas_item.layout = CanvasItem.CanvasItemRowLayout()
            first_item = _FocusableCanvasItem()
            # an item nested in a plain composition is still part of the walk; the composition is not.
            container = CanvasItem.CanvasItemComposition()
            second_item = _FocusableCanvasItem()
            container.add_canvas_item(_TestCanvasItem())
            container.add_canvas_item(second_item)
            third_item = _FocusableCanvasItem()
            canvas_item.add_canvas_item(first_item)
            canvas_item.add_canvas_item(container)
            canvas_item.add_canvas_item(third_item)
            canvas_item.update_layout(Geometry.IntPoint(x=0, y=0), Geometry.IntSize(width=640, height=480))
            canvas_widget.focused = True
            self.assertEqual(first_item, canvas_item.focused_item)
            self.assertTrue(_send_key(canvas_widget, _tab_key()))
            self.assertEqual(second_item, canvas_item.focused_item)
            self.assertTrue(_send_key(canvas_widget, _tab_key()))
            self.assertEqual(third_item, canvas_item.focused_item)
            self.assertTrue(_send_key(canvas_widget, _backtab_key()))
            self.assertEqual(second_item, canvas_item.focused_item)

    def test_tab_past_the_last_item_leaves_the_key_unhandled_and_the_focus_alone(self) -> None:
        # the content of a canvas widget is only part of a window, so the focus moving past its last item is for
        # whatever is drawn beside it to handle; the key is left unhandled to say so.
        ui = TestUI.UserInterface()
        canvas_widget = ui.create_canvas_widget()
        with contextlib.closing(canvas_widget):
            canvas_item = canvas_widget.canvas_item
            canvas_item.layout = CanvasItem.CanvasItemRowLayout()
            first_item = _FocusableCanvasItem()
            last_item = _FocusableCanvasItem()
            canvas_item.add_canvas_item(first_item)
            canvas_item.add_canvas_item(last_item)
            canvas_item.update_layout(Geometry.IntPoint(x=0, y=0), Geometry.IntSize(width=640, height=480))
            last_item.request_focus()
            self.assertFalse(_send_key(canvas_widget, _tab_key()))
            self.assertEqual(last_item, canvas_item.focused_item)
            first_item.request_focus()
            self.assertFalse(_send_key(canvas_widget, _backtab_key()))
            self.assertEqual(first_item, canvas_item.focused_item)

    def test_tab_comes_back_around_when_the_hierarchy_holds_everything_which_can_be_focused(self) -> None:
        # a canvas widget drawing an entire window has nowhere to hand the focus on to, so it comes back around to
        # its first item instead of stopping at its last one.
        ui = TestUI.UserInterface()
        canvas_widget = ui.create_canvas_widget()
        with contextlib.closing(canvas_widget):
            canvas_item = canvas_widget.canvas_item
            canvas_item.layout = CanvasItem.CanvasItemRowLayout()
            typing.cast(CanvasItem.RootCanvasItem, canvas_item).focus_chain_wraps = True
            first_item = _FocusableCanvasItem()
            last_item = _FocusableCanvasItem()
            canvas_item.add_canvas_item(first_item)
            canvas_item.add_canvas_item(last_item)
            canvas_item.update_layout(Geometry.IntPoint(x=0, y=0), Geometry.IntSize(width=640, height=480))
            last_item.request_focus()
            self.assertTrue(_send_key(canvas_widget, _tab_key()))
            self.assertEqual(first_item, canvas_item.focused_item)
            self.assertTrue(_send_key(canvas_widget, _backtab_key()))
            self.assertEqual(last_item, canvas_item.focused_item)

    def test_tab_resumes_at_the_first_item_when_nothing_is_focused(self) -> None:
        # after the focus has been given up, tab starts the walk over rather than having nowhere to start from.
        ui = TestUI.UserInterface()
        canvas_widget = ui.create_canvas_widget()
        with contextlib.closing(canvas_widget):
            canvas_item = canvas_widget.canvas_item
            canvas_item.layout = CanvasItem.CanvasItemRowLayout()
            first_item = _FocusableCanvasItem()
            last_item = _FocusableCanvasItem()
            canvas_item.add_canvas_item(first_item)
            canvas_item.add_canvas_item(last_item)
            canvas_item.update_layout(Geometry.IntPoint(x=0, y=0), Geometry.IntSize(width=640, height=480))
            last_item.request_focus()
            last_item.clear_focus()
            self.assertIsNone(canvas_item.focused_item)
            self.assertTrue(_send_key(canvas_widget, _tab_key()))
            self.assertEqual(first_item, canvas_item.focused_item)

    def test_an_item_which_uses_tab_itself_keeps_the_focus(self) -> None:
        # only a key the focused item did not use moves the focus, so an item which acts on tab is not walked past.
        ui = TestUI.UserInterface()
        canvas_widget = ui.create_canvas_widget()
        with contextlib.closing(canvas_widget):
            canvas_item = canvas_widget.canvas_item
            canvas_item.layout = CanvasItem.CanvasItemRowLayout()
            # a _TestCanvasItem acts on every key it receives, tab included.
            tab_handling_item = _TestCanvasItem()
            tab_handling_item.focusable = True
            other_item = _FocusableCanvasItem()
            canvas_item.add_canvas_item(tab_handling_item)
            canvas_item.add_canvas_item(other_item)
            canvas_item.update_layout(Geometry.IntPoint(x=0, y=0), Geometry.IntSize(width=640, height=480))
            canvas_widget.focused = True
            self.assertTrue(_send_key(canvas_widget, _tab_key()))
            self.assertEqual(tab_handling_item, canvas_item.focused_item)

    def test_tab_walks_the_content_of_a_threaded_canvas_item_before_leaving_it(self) -> None:
        # a threaded canvas item is a focus scope of its own: tab walks the items within it, and only once past the
        # last of them does the focus leave it for the item beside it.
        ui = TestUI.UserInterface()
        canvas_widget = ui.create_canvas_widget()
        with contextlib.closing(canvas_widget):
            canvas_item = canvas_widget.canvas_item
            canvas_item.layout = CanvasItem.CanvasItemRowLayout()
            content = CanvasItem.CanvasItemComposition()
            first_content_item = _FocusableCanvasItem()
            second_content_item = _FocusableCanvasItem()
            content.add_canvas_item(first_content_item)
            content.add_canvas_item(second_content_item)
            threaded_canvas_item = CanvasItem.ThreadedCanvasItem(content)
            outside_item = _FocusableCanvasItem()
            canvas_item.add_canvas_item(threaded_canvas_item)
            canvas_item.add_canvas_item(outside_item)
            canvas_item.update_layout(Geometry.IntPoint(x=0, y=0), Geometry.IntSize(width=640, height=480))
            canvas_widget.focused = True
            self.assertEqual(first_content_item, threaded_canvas_item.focused_item)
            self.assertTrue(_send_key(canvas_widget, _tab_key()))
            self.assertEqual(second_content_item, threaded_canvas_item.focused_item)
            self.assertEqual(threaded_canvas_item, canvas_item.focused_item)
            self.assertTrue(_send_key(canvas_widget, _tab_key()))
            self.assertEqual(outside_item, canvas_item.focused_item)

    def test_focus_changed_messages_sent_when_focus_changes(self) -> None:
        # setup canvas
        ui = TestUI.UserInterface()
        canvas_widget = ui.create_canvas_widget()
        with contextlib.closing(canvas_widget):
            canvas_item = canvas_widget.canvas_item
            canvas_item.layout = CanvasItem.CanvasItemRowLayout()
            canvas_item1 = _TestCanvasItem()
            canvas_item2 = _TestCanvasItem()
            canvas_item1.focusable = True
            canvas_item2.focusable = True
            focus_changed_set = set()

            def focus_changed1(focused: bool) -> None:
                focus_changed_set.add(canvas_item1)

            def focus_changed2(focused: bool) -> None:
                focus_changed_set.add(canvas_item2)
            canvas_item1.on_focus_changed = focus_changed1
            canvas_item2.on_focus_changed = focus_changed2
            canvas_item.add_canvas_item(canvas_item1)
            canvas_item.add_canvas_item(canvas_item2)
            canvas_item.update_layout(Geometry.IntPoint(x=0, y=0), Geometry.IntSize(width=640, height=480))
            # check assumptions
            self.assertIsNone(canvas_item.focused_item)
            self.assertFalse(canvas_item1.focused)
            self.assertFalse(canvas_item2.focused)
            # click in item 1 and check that focus was updated and changed
            modifiers = CanvasItem.KeyboardModifiers()
            canvas_item.canvas_widget.simulate_mouse_click(160, 240, modifiers)
            self.assertTrue(canvas_item1.focused)
            self.assertTrue(canvas_item1 in focus_changed_set)
            self.assertFalse(canvas_item2.focused)
            self.assertFalse(canvas_item2 in focus_changed_set)
            self.assertEqual(canvas_item.focused_item, canvas_item1)
            # click in item 2 and check that focus was updated and changed
            focus_changed_set.clear()
            canvas_item.canvas_widget.simulate_mouse_click(160 + 320, 240, modifiers)
            self.assertFalse(canvas_item1.focused)
            self.assertTrue(canvas_item1 in focus_changed_set)
            self.assertTrue(canvas_item2.focused)
            self.assertTrue(canvas_item2 in focus_changed_set)
            self.assertEqual(canvas_item.focused_item, canvas_item2)

    def test_root_canvas_item_loses_focus_too_when_canvas_widget_loses_focus(self) -> None:
        # setup canvas
        ui = TestUI.UserInterface()
        canvas_widget = ui.create_canvas_widget()
        with contextlib.closing(canvas_widget):
            canvas_item = canvas_widget.canvas_item
            canvas_item.focusable = True
            canvas_item.wants_mouse_events = True
            canvas_item.update_layout(Geometry.IntPoint(x=0, y=0), Geometry.IntSize(width=640, height=480))
            # check assumptions
            modifiers = CanvasItem.KeyboardModifiers()
            self.assertIsNone(canvas_item.focused_item)
            self.assertFalse(canvas_item.focused)
            canvas_item.canvas_widget.simulate_mouse_click(320, 240, modifiers)
            self.assertTrue(canvas_item.focused)
            self.assertEqual(canvas_item.focused_item, canvas_item)  # refers to itself??
            # become unfocused
            if callable(canvas_item.canvas_widget.on_focus_changed):
                canvas_item.canvas_widget.on_focus_changed(False)
            self.assertFalse(canvas_item.focused)
            self.assertIsNone(canvas_item.focused_item)

    def test_removing_focused_item_releases_it_even_after_focus_is_lost(self) -> None:
        # regression test: when a canvas item is focused and then loses focus entirely (not to a different
        # canvas item, e.g. when the window loses focus), the root canvas item remembers it as the "last
        # focused item" so that focus can be restored later. removing (and closing) that canvas item should
        # not leave it referenced by a dangling root canvas item reference.
        ui = TestUI.UserInterface()
        canvas_widget = ui.create_canvas_widget()
        with contextlib.closing(canvas_widget):
            canvas_item = canvas_widget.canvas_item
            canvas_item.layout = CanvasItem.CanvasItemRowLayout()
            canvas_item1 = _TestCanvasItem()
            canvas_item1.focusable = True
            canvas_item.add_canvas_item(canvas_item1)
            canvas_item.update_layout(Geometry.IntPoint(x=0, y=0), Geometry.IntSize(width=640, height=480))
            # request focus directly (rather than simulating a mouse click) to focus canvas_item1 without also
            # exercising unrelated mouse tracking/hover state.
            modifiers = CanvasItem.KeyboardModifiers()
            canvas_item1._request_focus(Geometry.IntPoint(x=5, y=5), modifiers)
            self.assertTrue(canvas_item1.focused)
            self.assertEqual(canvas_item.focused_item, canvas_item1)
            canvas_item1_ref = weakref.ref(canvas_item1)
            del canvas_item1
            # simulate the window losing focus entirely, without a new item taking focus
            if callable(canvas_item.canvas_widget.on_focus_changed):
                canvas_item.canvas_widget.on_focus_changed(False)
            self.assertIsNone(canvas_item.focused_item)
            # remove (and close) the previously (but no longer) focused canvas item
            canvas_item.remove_canvas_item(canvas_item.canvas_items[0])
            # it should be fully released, not kept alive by a dangling reference to it as the "last focused" item
            self.assertIsNone(canvas_item1_ref())

    def test_removing_hovered_item_releases_mouse_tracking_reference(self) -> None:
        # regression test: clicking on a canvas item causes the root canvas item to track it as the current
        # mouse tracking (hover) item, in order to send it mouse_entered/mouse_exited/mouse_position_changed
        # messages. if the mouse never moves away from the item afterward, that tracking reference is never
        # cleared through the normal hover-exit path. removing (and closing) that canvas item should not leave
        # it referenced by a dangling root canvas item reference.
        ui = TestUI.UserInterface()
        canvas_widget = ui.create_canvas_widget()
        with contextlib.closing(canvas_widget):
            canvas_item = canvas_widget.canvas_item
            canvas_item.layout = CanvasItem.CanvasItemRowLayout()
            canvas_item1 = _TestCanvasItem()
            canvas_item1.wants_mouse_events = True
            canvas_item.add_canvas_item(canvas_item1)
            canvas_item.update_layout(Geometry.IntPoint(x=0, y=0), Geometry.IntSize(width=640, height=480))
            # clicking on canvas_item1 makes it the root canvas item's mouse tracking (hover) item.
            modifiers = CanvasItem.KeyboardModifiers()
            canvas_item.canvas_widget.simulate_mouse_click(160, 240, modifiers)
            canvas_item1_ref = weakref.ref(canvas_item1)
            del canvas_item1
            # remove (and close) the previously hovered canvas item without moving the mouse away from it first
            canvas_item.remove_canvas_item(canvas_item.canvas_items[0])
            # it should be fully released, not kept alive by a dangling reference to it as the mouse tracking item
            self.assertIsNone(canvas_item1_ref())

    def test_keys_go_to_focused_item(self) -> None:
        # setup canvas
        ui = TestUI.UserInterface()
        canvas_widget = ui.create_canvas_widget()
        with contextlib.closing(canvas_widget):
            canvas_item = canvas_widget.canvas_item
            canvas_item.layout = CanvasItem.CanvasItemRowLayout()
            canvas_item1 = _TestCanvasItem()
            canvas_item2 = _TestCanvasItem()
            canvas_item1.focusable = True
            canvas_item2.focusable = True
            canvas_item.add_canvas_item(canvas_item1)
            canvas_item.add_canvas_item(canvas_item2)
            canvas_item.update_layout(Geometry.IntPoint(x=0, y=0), Geometry.IntSize(width=640, height=480))
            # click in item 1, then 2 and check key goes to 2nd item
            modifiers = CanvasItem.KeyboardModifiers()
            canvas_item.canvas_widget.simulate_mouse_click(160, 240, modifiers)
            canvas_item.canvas_widget.simulate_mouse_click(160 + 320, 240, modifiers)
            # check assumptions
            self.assertFalse(canvas_item1.focused)
            self.assertTrue(canvas_item2.focused)
            # key should go to 2nd item
            if callable(canvas_item.canvas_widget.on_key_pressed):
                canvas_item.canvas_widget.on_key_pressed(TestUI.Key("a", "a", CanvasItem.KeyboardModifiers()))
            # check result
            self.assertIsNone(canvas_item1.key)
            self.assertEqual(canvas_item2.key.text if canvas_item2.key else None, 'a')
            # now back to first item
            canvas_item1.key = None
            canvas_item2.key = None
            canvas_item.canvas_widget.simulate_mouse_click(160, 240, modifiers)
            if callable(canvas_item.canvas_widget.on_key_pressed):
                canvas_item.canvas_widget.on_key_pressed(TestUI.Key("a", "a", CanvasItem.KeyboardModifiers()))
            self.assertEqual(typing.cast(UserInterface.Key, canvas_item1.key).text if canvas_item1.key else None, 'a')  # unknown type error, need cast
            self.assertIsNone(canvas_item2.key)

    def test_request_focus_on_non_focusable_item_focuses_nearest_focusable_ancestor(self) -> None:
        # calling request_focus directly on a non-focusable canvas item (for instance, a plain
        # wrapping composition with no key handling of its own, nested inside a focusable container)
        # should not silently make that non-focusable item the focused item; instead focus (and
        # subsequent key presses) should go to the nearest focusable ancestor, matching the behavior
        # of mouse-driven focus requests.
        class FocusableCanvasItemComposition(CanvasItem.CanvasItemComposition):
            def __init__(self) -> None:
                super().__init__()
                self.key: typing.Optional[UserInterface.Key] = None

            def key_pressed(self, key: UserInterface.Key) -> bool:
                self.key = key
                return True

        ui = TestUI.UserInterface()
        canvas_widget = ui.create_canvas_widget()
        with contextlib.closing(canvas_widget):
            canvas_item = canvas_widget.canvas_item
            canvas_item.layout = CanvasItem.CanvasItemRowLayout()
            focusable_container = FocusableCanvasItemComposition()
            focusable_container.focusable = True
            wrapping_composition = CanvasItem.CanvasItemComposition()
            focusable_container.add_canvas_item(wrapping_composition)
            canvas_item.add_canvas_item(focusable_container)
            canvas_item.update_layout(Geometry.IntPoint(x=0, y=0), Geometry.IntSize(width=640, height=480))
            # check assumptions
            self.assertIsNone(canvas_item.focused_item)
            self.assertFalse(focusable_container.focused)
            # request focus on the non-focusable wrapping composition, not its focusable container
            wrapping_composition.request_focus()
            # focus should have been given to the focusable ancestor, not the wrapping composition
            self.assertTrue(focusable_container.focused)
            self.assertEqual(canvas_item.focused_item, focusable_container)
            # and key presses should be routed to the focusable container
            if callable(canvas_item.canvas_widget.on_key_pressed):
                canvas_item.canvas_widget.on_key_pressed(TestUI.Key("a", "a", CanvasItem.KeyboardModifiers()))
            self.assertEqual(focusable_container.key.text if focusable_container.key else None, 'a')

    def test_composition_layout_sizing_has_infinite_maximum_if_first_child_is_finite_and_one_is_infinite(self) -> None:
        composition = CanvasItem.CanvasItemComposition()
        composition.add_canvas_item(CanvasItem.BackgroundCanvasItem("#F00"))
        composition.add_canvas_item(CanvasItem.BackgroundCanvasItem("#0F0"))
        composition.canvas_items[0].update_sizing(composition.canvas_items[0].sizing.with_maximum_height(40).with_minimum_height(40))
        composition.update_layout(Geometry.IntPoint(x=0, y=0), Geometry.IntSize(width=640, height=480))
        self.assertEqual(composition.layout_sizing.minimum_height, 40)
        self.assertIsNone(composition.layout_sizing.maximum_height)

    def test_composition_layout_sizing_has_infinite_maximum_if_last_child_is_finite_and_one_is_infinite(self) -> None:
        composition = CanvasItem.CanvasItemComposition()
        composition.add_canvas_item(CanvasItem.BackgroundCanvasItem("#F00"))
        composition.add_canvas_item(CanvasItem.BackgroundCanvasItem("#0F0"))
        composition.canvas_items[1].update_sizing(composition.canvas_items[1].sizing.with_maximum_height(40).with_minimum_height(40))
        composition.update_layout(Geometry.IntPoint(x=0, y=0), Geometry.IntSize(width=640, height=480))
        self.assertEqual(composition.layout_sizing.minimum_height, 40)
        self.assertIsNone(composition.layout_sizing.maximum_height)

    def test_column_layout_sizing_has_infinite_maximum_if_one_child_is_finite_and_one_is_infinite(self) -> None:
        composition = CanvasItem.CanvasItemComposition()
        composition.layout = CanvasItem.CanvasItemColumnLayout()
        composition.add_canvas_item(CanvasItem.BackgroundCanvasItem("#F00"))
        composition.add_canvas_item(CanvasItem.BackgroundCanvasItem("#0F0"))
        composition.canvas_items[0].update_sizing(composition.canvas_items[0].sizing.with_maximum_height(40).with_minimum_height(40))
        composition.update_layout(Geometry.IntPoint(x=0, y=0), Geometry.IntSize(width=640, height=480))
        self.assertEqual(composition.layout_sizing.minimum_height, 40)
        self.assertIsNone(composition.layout_sizing.maximum_height)

    def test_grid_layout_sizing_has_infinite_maximum_if_one_child_is_finite_and_one_is_infinite(self) -> None:
        grid_canvas = CanvasItem.CanvasItemComposition()
        grid_canvas.layout = CanvasItem.CanvasItemGridLayout(Geometry.IntSize(2, 2))
        grid_canvas.add_canvas_item(CanvasItem.BackgroundCanvasItem("#F00"), Geometry.IntPoint(x=0, y=0))
        grid_canvas.add_canvas_item(CanvasItem.BackgroundCanvasItem("#0F0"), Geometry.IntPoint(x=1, y=0))
        grid_canvas.add_canvas_item(CanvasItem.BackgroundCanvasItem("#888"), Geometry.IntPoint(x=0, y=1))
        grid_canvas.add_canvas_item(CanvasItem.BackgroundCanvasItem("#00F"), Geometry.IntPoint(x=1, y=1))
        grid_canvas.canvas_items[0].update_sizing(
            grid_canvas.canvas_items[0].sizing.with_maximum_height(40).with_minimum_height(40).with_maximum_width(
                40).with_minimum_width(40))
        grid_canvas.update_layout(Geometry.IntPoint(x=0, y=0), Geometry.IntSize(width=640, height=480))
        self.assertEqual(grid_canvas.layout_sizing.minimum_height, 40)
        self.assertIsNone(grid_canvas.layout_sizing.maximum_height)
        self.assertEqual(grid_canvas.layout_sizing.minimum_width, 40)
        self.assertIsNone(grid_canvas.layout_sizing.maximum_width)

    def test_height_constraint_inside_layout_with_another_height_constraint_results_in_proper_layout(self) -> None:
        # test row layout
        canvas_item = CanvasItem.CanvasItemComposition()
        canvas_item.layout = CanvasItem.CanvasItemColumnLayout()
        canvas_item.add_canvas_item(CanvasItem.BackgroundCanvasItem("#F00"))
        canvas_item.canvas_items[0].update_sizing(canvas_item.canvas_items[0].sizing.with_minimum_height(10).with_maximum_height(10))
        composition = CanvasItem.CanvasItemComposition()
        composition.layout = CanvasItem.CanvasItemColumnLayout()
        composition.add_canvas_item(CanvasItem.BackgroundCanvasItem("#F00"))
        composition.add_canvas_item(CanvasItem.BackgroundCanvasItem("#0F0"))
        composition.canvas_items[1].update_sizing(composition.canvas_items[1].sizing.with_minimum_height(40).with_maximum_height(40))
        canvas_item.add_canvas_item(composition)
        canvas_item.update_layout(Geometry.IntPoint(x=0, y=0), Geometry.IntSize(width=640, height=480))
        self.assertEqual(canvas_item.canvas_items[0].canvas_origin, Geometry.IntPoint(x=0, y=0))
        self.assertEqual(canvas_item.canvas_items[0].canvas_size, Geometry.IntSize(width=640, height=10))
        self.assertEqual(canvas_item.canvas_items[1].canvas_origin, Geometry.IntPoint(x=0, y=10))
        self.assertEqual(canvas_item.canvas_items[1].canvas_size, Geometry.IntSize(width=640, height=470))

    def test_grid_layout_2x2_canvas_item_at_point(self) -> None:
        # test row layout
        canvas_item = CanvasItem.CanvasItemComposition()
        canvas_item.layout = CanvasItem.CanvasItemGridLayout(Geometry.IntSize(2, 2), spacing=20, margins=Geometry.Margins(top=10, bottom=10, left=10, right=10))
        canvas_item.add_canvas_item(CanvasItem.BackgroundCanvasItem("#F00"), Geometry.IntPoint(x=0, y=0))
        canvas_item.add_canvas_item(CanvasItem.BackgroundCanvasItem("#0F0"), Geometry.IntPoint(x=1, y=0))
        canvas_item.add_canvas_item(CanvasItem.BackgroundCanvasItem("#888"), Geometry.IntPoint(x=0, y=1))
        canvas_item.add_canvas_item(CanvasItem.BackgroundCanvasItem("#00F"), Geometry.IntPoint(x=1, y=1))
        canvas_item.update_layout(Geometry.IntPoint(x=0, y=0), Geometry.IntSize(width=640, height=480))
        self.assertEqual(canvas_item.canvas_item_at_point(5, 5), canvas_item)
        self.assertEqual(canvas_item.canvas_item_at_point(20, 20), canvas_item.canvas_items[0])
        self.assertEqual(canvas_item.canvas_item_at_point(320, 20), canvas_item)
        self.assertEqual(canvas_item.canvas_item_at_point(340, 20), canvas_item.canvas_items[1])
        self.assertEqual(canvas_item.canvas_item_at_point(320, 240), canvas_item)
        self.assertEqual(canvas_item.canvas_item_at_point(300, 260), canvas_item.canvas_items[2])
        self.assertEqual(canvas_item.canvas_item_at_point(340, 260), canvas_item.canvas_items[3])

    def test_grid_layout_2x2_canvas_item_scroll_area_with_content_and_scroll_bars_inside_column_lays_out_properly(self) -> None:
        # test row layout
        column = CanvasItem.CanvasItemComposition()
        column.layout = CanvasItem.CanvasItemColumnLayout()
        content = CanvasItem.BackgroundCanvasItem("#F00")
        content.update_sizing(content.sizing.with_fixed_size(Geometry.IntSize(width=250, height=60)))
        scroll_area_canvas_item = CanvasItem.ScrollAreaCanvasItem(content)
        scroll_area_canvas_item.auto_resize_contents = True
        right_canvas_item = CanvasItem.ScrollBarCanvasItem(scroll_area_canvas_item)
        bottom_canvas_item = CanvasItem.ScrollBarCanvasItem(scroll_area_canvas_item, CanvasItem.Orientation.Horizontal)
        bottom_canvas_item.update_sizing(bottom_canvas_item.sizing.with_fixed_height(20))
        canvas_item = CanvasItem.CanvasItemComposition()
        canvas_item.layout = CanvasItem.CanvasItemGridLayout(Geometry.IntSize(width=2, height=2))
        canvas_item.add_canvas_item(scroll_area_canvas_item, Geometry.IntPoint(x=0, y=0))
        canvas_item.add_canvas_item(right_canvas_item, Geometry.IntPoint(x=1, y=0))
        canvas_item.add_canvas_item(bottom_canvas_item, Geometry.IntPoint(x=0, y=1))
        column.add_canvas_item(canvas_item)
        column.update_layout(Geometry.IntPoint(x=0, y=0), Geometry.IntSize(width=200, height=100))
        self.assertEqual(scroll_area_canvas_item.canvas_rect, Geometry.IntRect.from_tlbr(0, 0, 80, 184))
        self.assertEqual(right_canvas_item.canvas_rect, Geometry.IntRect.from_tlbr(0, 184, 80, 200))
        self.assertEqual(bottom_canvas_item.canvas_rect, Geometry.IntRect.from_tlbr(80, 0, 100, 184))

    def test_item_in_column_layout_with_preferred_less_than_min_expands(self) -> None:
        column = CanvasItem.CanvasItemComposition()
        column.layout = CanvasItem.CanvasItemColumnLayout()
        column.add_spacing(20)
        item = CanvasItem.EmptyCanvasItem()
        item.update_sizing(item.sizing.with_preferred_height(10).with_minimum_height(20))
        column.add_canvas_item(item)
        column.add_spacing(20)
        column.update_layout(Geometry.IntPoint(x=0, y=0), Geometry.IntSize(width=30, height=100))
        self.assertEqual(column.canvas_items[0].canvas_rect, Geometry.IntRect.from_tlbr(0, 15, 20, 15))
        self.assertEqual(column.canvas_items[1].canvas_rect, Geometry.IntRect.from_tlbr(20, 0, 80, 30))
        self.assertEqual(column.canvas_items[2].canvas_rect, Geometry.IntRect.from_tlbr(80, 15, 100, 15))

    def test_mouse_tracking_on_topmost_non_overlapped_canvas_item(self) -> None:
        ui = TestUI.UserInterface()
        # test row layout
        canvas_widget = ui.create_canvas_widget()
        with contextlib.closing(canvas_widget):
            canvas_item = canvas_widget.canvas_item
            container_canvas_item = CanvasItem.CanvasItemComposition()
            test_canvas_item = _TestCanvasItemComposition()
            test_canvas_item.wants_mouse_events = True
            container_canvas_item.add_canvas_item(test_canvas_item)
            canvas_item.add_canvas_item(container_canvas_item)
            canvas_item.update_layout(Geometry.IntPoint(x=0, y=0), Geometry.IntSize(width=640, height=480))
            modifiers = CanvasItem.KeyboardModifiers()
            # check assumptions
            self.assertFalse(test_canvas_item.mouse_inside)
            # run test
            if callable(canvas_item.canvas_widget.on_mouse_entered):
                canvas_item.canvas_widget.on_mouse_entered()
            if callable(canvas_item.canvas_widget.on_mouse_position_changed):
                canvas_item.canvas_widget.on_mouse_position_changed(320, 240, modifiers)
            self.assertTrue(test_canvas_item.mouse_inside)
            self.assertEqual(test_canvas_item.mouse_pos, Geometry.IntPoint(x=320, y=240))
            if callable(canvas_item.canvas_widget.on_mouse_exited):
                canvas_item.canvas_widget.on_mouse_exited()
            self.assertFalse(test_canvas_item.mouse_inside)

    def test_mouse_tracking_on_container_with_non_overlapped_canvas_item(self) -> None:
        ui = TestUI.UserInterface()
        # test row layout
        canvas_widget = ui.create_canvas_widget()
        with contextlib.closing(canvas_widget):
            canvas_item = canvas_widget.canvas_item
            test_canvas_item = _TestCanvasItemComposition()
            test_canvas_item.wants_mouse_events = True
            test_canvas_item.add_canvas_item(CanvasItem.BackgroundCanvasItem("#00F"))
            canvas_item.add_canvas_item(test_canvas_item)
            canvas_item.update_layout(Geometry.IntPoint(x=0, y=0), Geometry.IntSize(width=640, height=480))
            modifiers = CanvasItem.KeyboardModifiers()
            # check assumptions
            self.assertFalse(test_canvas_item.mouse_inside)
            # run test
            if callable(canvas_item.canvas_widget.on_mouse_entered):
                canvas_item.canvas_widget.on_mouse_entered()
            if callable(canvas_item.canvas_widget.on_mouse_position_changed):
                canvas_item.canvas_widget.on_mouse_position_changed(320, 240, modifiers)
            self.assertTrue(test_canvas_item.mouse_inside)
            self.assertEqual(test_canvas_item.mouse_pos, Geometry.IntPoint(x=320, y=240))
            if callable(canvas_item.canvas_widget.on_mouse_exited):
                canvas_item.canvas_widget.on_mouse_exited()
            self.assertFalse(test_canvas_item.mouse_inside)

    def test_mouse_tracking_on_container_with_two_overlapped_canvas_items(self) -> None:
        # tests case where container contains a mouse tracking canvas item with a non-mouse
        # tracking canvas item overlayed.
        ui = TestUI.UserInterface()
        # test row layout
        canvas_widget = ui.create_canvas_widget()
        with contextlib.closing(canvas_widget):
            canvas_item = canvas_widget.canvas_item
            test_canvas_item = _TestCanvasItemComposition()
            test_canvas_item.wants_mouse_events = True
            test_canvas_item.add_canvas_item(CanvasItem.BackgroundCanvasItem("#00F"))
            canvas_item.add_canvas_item(test_canvas_item)
            canvas_item.add_canvas_item(CanvasItem.BackgroundCanvasItem("#0F0"))
            canvas_item.update_layout(Geometry.IntPoint(x=0, y=0), Geometry.IntSize(width=640, height=480))
            modifiers = CanvasItem.KeyboardModifiers()
            # check assumptions
            self.assertFalse(test_canvas_item.mouse_inside)
            # run test
            if callable(canvas_item.canvas_widget.on_mouse_entered):
                canvas_item.canvas_widget.on_mouse_entered()
            if callable(canvas_item.canvas_widget.on_mouse_position_changed):
                canvas_item.canvas_widget.on_mouse_position_changed(320, 240, modifiers)
            self.assertTrue(test_canvas_item.mouse_inside)
            self.assertEqual(test_canvas_item.mouse_pos, Geometry.IntPoint(x=320, y=240))
            if callable(canvas_item.canvas_widget.on_mouse_exited):
                canvas_item.canvas_widget.on_mouse_exited()
            self.assertFalse(test_canvas_item.mouse_inside)

    def test_drag_tracking_on_topmost_non_overlapped_canvas_item(self) -> None:
        ui = TestUI.UserInterface()
        canvas_widget = ui.create_canvas_widget()
        with contextlib.closing(canvas_widget):
            canvas_item = canvas_widget.canvas_item
            container_canvas_item = CanvasItem.CanvasItemComposition()
            test_canvas_item = _TestCanvasItemComposition()
            test_canvas_item.wants_drag_events = True
            container_canvas_item.add_canvas_item(test_canvas_item)
            canvas_item.add_canvas_item(container_canvas_item)
            canvas_item.update_layout(Geometry.IntPoint(x=0, y=0), Geometry.IntSize(width=640, height=480))
            # check assumptions
            self.assertFalse(test_canvas_item.drag_inside)
            # run test
            if callable(canvas_item.canvas_widget.on_drag_enter):
                self.assertEqual(canvas_item.canvas_widget.on_drag_enter(TestUI.MimeData()), "accept")
            if callable(canvas_item.canvas_widget.on_drag_move):
                canvas_item.canvas_widget.on_drag_move(TestUI.MimeData(), 320, 240)
            self.assertTrue(test_canvas_item.drag_inside)
            self.assertEqual(test_canvas_item.drag_pos, Geometry.IntPoint(x=320, y=240))
            if callable(canvas_item.canvas_widget.on_drop):
                self.assertEqual(canvas_item.canvas_widget.on_drop(TestUI.MimeData(), 320, 240), "copy")
            self.assertFalse(test_canvas_item.drag_inside)

    def test_drag_tracking_from_one_item_to_another(self) -> None:
        ui = TestUI.UserInterface()
        modifiers = CanvasItem.KeyboardModifiers()
        canvas_widget = ui.create_canvas_widget()
        with contextlib.closing(canvas_widget):
            canvas_item = canvas_widget.canvas_item
            container_canvas_item = CanvasItem.CanvasItemComposition()
            container_canvas_item.layout = CanvasItem.CanvasItemRowLayout()
            test_canvas_item1 = _TestCanvasItemComposition()
            test_canvas_item1.wants_mouse_events = True
            test_canvas_item1.wants_drag_events = True
            container_canvas_item.add_canvas_item(test_canvas_item1)
            canvas_item.add_canvas_item(container_canvas_item)
            test_canvas_item2 = _TestCanvasItemComposition()
            test_canvas_item2.wants_mouse_events = True
            container_canvas_item.add_canvas_item(test_canvas_item2)
            canvas_item.update_layout(Geometry.IntPoint(x=0, y=0), Geometry.IntSize(width=640, height=480))
            # check assumptions
            if callable(canvas_item.canvas_widget.on_mouse_entered):
                canvas_item.canvas_widget.on_mouse_entered()
            if callable(canvas_item.canvas_widget.on_mouse_position_changed):
                canvas_item.canvas_widget.on_mouse_position_changed(160, 160, modifiers)
            if callable(canvas_item.canvas_widget.on_mouse_pressed):
                canvas_item.canvas_widget.on_mouse_pressed(160, 160, modifiers)
            self.assertEqual(test_canvas_item1.mouse_pressed_pos, (160, 160))
            if callable(canvas_item.canvas_widget.on_mouse_released):
                canvas_item.canvas_widget.on_mouse_released(160, 160, modifiers)
            self.assertIsNone(test_canvas_item1.mouse_pressed_pos)
            # now the drag. start in the right item, press mouse, move to left item
            # release mouse; press mouse again in left pane and verify it is in the left pane
            if callable(canvas_item.canvas_widget.on_mouse_position_changed):
                canvas_item.canvas_widget.on_mouse_position_changed(480, 160, modifiers)
            if callable(canvas_item.canvas_widget.on_mouse_pressed):
                canvas_item.canvas_widget.on_mouse_pressed(480, 160, modifiers)
            if callable(canvas_item.canvas_widget.on_mouse_position_changed):
                canvas_item.canvas_widget.on_mouse_position_changed(160, 160, modifiers)
            if callable(canvas_item.canvas_widget.on_mouse_released):
                canvas_item.canvas_widget.on_mouse_released(160, 160, modifiers)
            # immediate mouse press after mouse release
            if callable(canvas_item.canvas_widget.on_mouse_pressed):
                canvas_item.canvas_widget.on_mouse_pressed(160, 160, modifiers)
            self.assertEqual(test_canvas_item1.mouse_pressed_pos, (160, 160))
            self.assertIsNone(test_canvas_item2.mouse_pressed_pos)
            if callable(canvas_item.canvas_widget.on_mouse_released):
                canvas_item.canvas_widget.on_mouse_released(160, 160, modifiers)

    def test_mouse_tracking_after_drag_from_one_item_to_another(self) -> None:
        ui = TestUI.UserInterface()
        modifiers = CanvasItem.KeyboardModifiers()
        canvas_widget = ui.create_canvas_widget()
        with contextlib.closing(canvas_widget):
            canvas_item = canvas_widget.canvas_item
            container_canvas_item = CanvasItem.CanvasItemComposition()
            container_canvas_item.layout = CanvasItem.CanvasItemRowLayout()
            test_canvas_item1 = _TestCanvasItemComposition()
            test_canvas_item1.wants_mouse_events = True
            test_canvas_item1.wants_drag_events = True
            container_canvas_item.add_canvas_item(test_canvas_item1)
            canvas_item.add_canvas_item(container_canvas_item)
            test_canvas_item2 = _TestCanvasItemComposition()
            test_canvas_item2.wants_mouse_events = True
            container_canvas_item.add_canvas_item(test_canvas_item2)
            canvas_item.update_layout(Geometry.IntPoint(x=0, y=0), Geometry.IntSize(width=640, height=480))
            # check assumptions
            if callable(canvas_item.canvas_widget.on_mouse_entered):
                canvas_item.canvas_widget.on_mouse_entered()
            if callable(canvas_item.canvas_widget.on_mouse_position_changed):
                canvas_item.canvas_widget.on_mouse_position_changed(160, 160, modifiers)
            self.assertTrue(test_canvas_item1.mouse_inside)
            self.assertFalse(test_canvas_item2.mouse_inside)
            self.assertEqual(test_canvas_item1.mouse_pos, (160, 160))
            self.assertEqual(test_canvas_item2.mouse_pos, None)
            if callable(canvas_item.canvas_widget.on_mouse_position_changed):
                canvas_item.canvas_widget.on_mouse_position_changed(480, 160, modifiers)
            self.assertFalse(test_canvas_item1.mouse_inside)
            self.assertTrue(test_canvas_item2.mouse_inside)
            self.assertEqual(test_canvas_item1.mouse_pos, None)
            self.assertEqual(test_canvas_item2.mouse_pos, (160, 160))  # relative pos
            # now the drag. start in the right item, press mouse, move to left item
            # release mouse; press mouse again in left pane and verify it is in the left pane
            if callable(canvas_item.canvas_widget.on_mouse_position_changed):
                canvas_item.canvas_widget.on_mouse_position_changed(480, 160, modifiers)
            if callable(canvas_item.canvas_widget.on_mouse_pressed):
                canvas_item.canvas_widget.on_mouse_pressed(480, 160, modifiers)
            if callable(canvas_item.canvas_widget.on_mouse_position_changed):
                canvas_item.canvas_widget.on_mouse_position_changed(160, 160, modifiers)
            if callable(canvas_item.canvas_widget.on_mouse_released):
                canvas_item.canvas_widget.on_mouse_released(160, 160, modifiers)
            # check mouse tracking
            self.assertTrue(test_canvas_item1.mouse_inside)
            self.assertFalse(test_canvas_item2.mouse_inside)
            self.assertEqual(test_canvas_item1.mouse_pos, (160, 160))
            self.assertEqual(test_canvas_item2.mouse_pos, None)

    def test_layout_splitter_within_splitter(self) -> None:
        canvas_item = CanvasItem.CanvasItemComposition()
        splitter_outer = CanvasItem.SplitterCanvasItem("horizontal")
        splitter_inner = CanvasItem.SplitterCanvasItem("horizontal")
        canvas_item1 = _TestCanvasItem()
        canvas_item2 = _TestCanvasItem()
        canvas_item3 = _TestCanvasItem()
        splitter_inner.add_canvas_item(canvas_item2)
        splitter_inner.add_canvas_item(canvas_item3)
        splitter_outer.add_canvas_item(canvas_item1)
        splitter_outer.add_canvas_item(splitter_inner)
        canvas_item.add_canvas_item(splitter_outer)
        canvas_item.update_layout(Geometry.IntPoint(x=0, y=0), Geometry.IntSize(width=640, height=480))
        self.assertEqual(canvas_item1.canvas_rect, Geometry.IntRect.from_tlbr(0, 0, 480, 320))
        self.assertEqual(canvas_item2.canvas_rect, Geometry.IntRect.from_tlbr(0, 0, 480, 160))
        self.assertEqual(canvas_item3.canvas_rect, Geometry.IntRect.from_tlbr(0, 160, 480, 320))

    def test_dragging_splitter_resizes_children(self) -> None:
        # setup canvas
        ui = TestUI.UserInterface()
        canvas_widget = ui.create_canvas_widget()
        with contextlib.closing(canvas_widget):
            canvas_item = canvas_widget.canvas_item
            splitter = CanvasItem.SplitterCanvasItem("horizontal")
            canvas_item1 = _TestCanvasItem()
            canvas_item2 = _TestCanvasItem()
            splitter.add_canvas_item(canvas_item1)
            splitter.add_canvas_item(canvas_item2)
            canvas_item.add_canvas_item(splitter)
            canvas_item.update_layout(Geometry.IntPoint(x=0, y=0), Geometry.IntSize(width=640, height=480))
            # check assumptions
            self.assertAlmostEqual(splitter.splits[0], 0.5)
            self.assertEqual(canvas_item1.canvas_rect, Geometry.IntRect(origin=Geometry.IntPoint(x=0, y=0), size=Geometry.IntSize(width=320, height=480)))
            self.assertEqual(canvas_item2.canvas_rect, Geometry.IntRect(origin=Geometry.IntPoint(x=320, y=0), size=Geometry.IntSize(width=320, height=480)))
            # drag splitter
            self.simulate_drag(canvas_widget, Geometry.IntPoint(x=320, y=240), Geometry.IntPoint(x=480, y=240))
            canvas_item.update_layout(Geometry.IntPoint(x=0, y=0), Geometry.IntSize(width=640, height=480))
            self.assertAlmostEqual(splitter.splits[0], 0.75)
            self.assertEqual(canvas_item1.canvas_rect, Geometry.IntRect(origin=Geometry.IntPoint(x=0, y=0), size=Geometry.IntSize(width=480, height=480)))
            self.assertEqual(canvas_item2.canvas_rect, Geometry.IntRect(origin=Geometry.IntPoint(x=480, y=0), size=Geometry.IntSize(width=160, height=480)))

    def test_setting_splitter_initial_values_results_in_correct_layout(self) -> None:
        # setup canvas
        canvas_item = CanvasItem.CanvasItemComposition()
        splitter = CanvasItem.SplitterCanvasItem("horizontal")
        canvas_item1 = _TestCanvasItem()
        canvas_item2 = _TestCanvasItem()
        splitter.add_canvas_item(canvas_item1)
        splitter.add_canvas_item(canvas_item2)
        splitter.splits = [0.4, 0.6]
        canvas_item.add_canvas_item(splitter)
        canvas_item.update_layout(Geometry.IntPoint(x=0, y=0), Geometry.IntSize(width=640, height=480))
        # check layout
        self.assertAlmostEqual(splitter.splits[0], 0.4)
        self.assertEqual(canvas_item1.canvas_rect, Geometry.IntRect(origin=Geometry.IntPoint(x=0, y=0), size=Geometry.IntSize(width=256, height=480)))
        self.assertEqual(canvas_item2.canvas_rect, Geometry.IntRect(origin=Geometry.IntPoint(x=256, y=0), size=Geometry.IntSize(width=640-256, height=480)))

    def test_splitter_drops_sizing_of_removed_child(self) -> None:
        splitter = CanvasItem.SplitterCanvasItem("horizontal")
        splitter.add_canvas_item(_TestCanvasItem())
        second_canvas_item = splitter.add_canvas_item(_TestCanvasItem())
        splitter.add_canvas_item(_TestCanvasItem())
        splitter.splits = [0.2, 0.3, 0.5]
        splitter.remove_canvas_item(second_canvas_item)
        # a splitter without a layout is 640px wide. the first and last children keep their preferred 128px and 320px,
        # and each gains half of the middle child's 192px.
        self.assertEqual([0.35, 0.65], [round(split, 6) for split in splitter.splits])
        splitter.close()

    def test_setting_splitter_values_after_adding_item_results_in_correct_layout(self) -> None:
        # setup canvas
        canvas_item = CanvasItem.CanvasItemComposition()
        splitter = CanvasItem.SplitterCanvasItem("horizontal")
        canvas_item1 = _TestCanvasItem()
        canvas_item2 = _TestCanvasItem()
        splitter.add_canvas_item(canvas_item1)
        splitter.splits = [1.0]
        canvas_item.add_canvas_item(splitter)
        canvas_item.update_layout(Geometry.IntPoint(x=0, y=0), Geometry.IntSize(width=640, height=480))
        splitter.add_canvas_item(canvas_item2)
        splitter.splits = [0.4, 0.6]
        canvas_item.update_layout(Geometry.IntPoint(x=0, y=0), Geometry.IntSize(width=640, height=480))
        canvas_item.update_layout(Geometry.IntPoint(x=0, y=0), Geometry.IntSize(width=640, height=480))
        # check layout
        self.assertAlmostEqual(splitter.splits[0], 0.4)
        self.assertEqual(canvas_item1.canvas_rect, Geometry.IntRect(origin=Geometry.IntPoint(x=0, y=0), size=Geometry.IntSize(width=256, height=480)))
        self.assertEqual(canvas_item2.canvas_rect, Geometry.IntRect(origin=Geometry.IntPoint(x=256, y=0), size=Geometry.IntSize(width=640-256, height=480)))

    def test_resizing_splitter_in_splitter_results_in_correct_layout(self) -> None:
        # setup canvas
        canvas_item = CanvasItem.CanvasItemComposition()
        splitter = CanvasItem.SplitterCanvasItem("horizontal")
        splitter_in = CanvasItem.SplitterCanvasItem("vertical")
        canvas_item1 = _TestCanvasItem()
        canvas_item2 = _TestCanvasItem()
        canvas_item3 = _TestCanvasItem()
        splitter_in.add_canvas_item(canvas_item1)
        splitter_in.add_canvas_item(canvas_item3)
        splitter.add_canvas_item(splitter_in)
        splitter.add_canvas_item(canvas_item2)
        splitter_in.splits = [0.5, 0.5]
        splitter.splits = [0.5, 0.5]
        canvas_item.add_canvas_item(splitter)
        canvas_item.update_layout(Geometry.IntPoint(x=0, y=0), Geometry.IntSize(width=640, height=480))
        self.assertEqual(canvas_item1.canvas_rect, Geometry.IntRect(origin=Geometry.IntPoint(x=0, y=0), size=Geometry.IntSize(width=320, height=240)))
        self.assertEqual(canvas_item2.canvas_rect, Geometry.IntRect(origin=Geometry.IntPoint(x=320, y=0), size=Geometry.IntSize(width=320, height=480)))
        self.assertEqual(canvas_item3.canvas_rect, Geometry.IntRect(origin=Geometry.IntPoint(x=0, y=240), size=Geometry.IntSize(width=320, height=240)))
        canvas_item.update_layout(Geometry.IntPoint(x=0, y=0), Geometry.IntSize(width=640, height=640))
        self.assertEqual(canvas_item1.canvas_rect, Geometry.IntRect(origin=Geometry.IntPoint(x=0, y=0), size=Geometry.IntSize(width=320, height=320)))
        self.assertEqual(canvas_item2.canvas_rect, Geometry.IntRect(origin=Geometry.IntPoint(x=320, y=0), size=Geometry.IntSize(width=320, height=640)))
        self.assertEqual(canvas_item3.canvas_rect, Geometry.IntRect(origin=Geometry.IntPoint(x=0, y=320), size=Geometry.IntSize(width=320, height=320)))

    def test_splitters_within_splitter_result_in_correct_origins(self) -> None:
        # setup canvas
        canvas_item = CanvasItem.CanvasItemComposition()
        splitter = CanvasItem.SplitterCanvasItem("horizontal")
        splitter_l = CanvasItem.SplitterCanvasItem("vertical")
        splitter_r = CanvasItem.SplitterCanvasItem("vertical")
        canvas_item1 = _TestCanvasItem()
        canvas_item2 = _TestCanvasItem()
        canvas_item3 = _TestCanvasItem()
        canvas_item4 = _TestCanvasItem()
        splitter_l.add_canvas_item(canvas_item1)
        splitter_l.add_canvas_item(canvas_item2)
        splitter_r.add_canvas_item(canvas_item3)
        splitter_r.add_canvas_item(canvas_item4)
        splitter.add_canvas_item(splitter_l)
        splitter.add_canvas_item(splitter_r)
        splitter_l.splits = [0.5, 0.5]
        splitter_r.splits = [0.5, 0.5]
        splitter.splits = [0.5, 0.5]
        canvas_item.add_canvas_item(splitter)
        canvas_item.update_layout(Geometry.IntPoint(x=0, y=0), Geometry.IntSize(width=200, height=200))
        self.assertEqual(canvas_item1.canvas_rect, Geometry.IntRect(origin=Geometry.IntPoint(x=0, y=0), size=Geometry.IntSize(width=100, height=100)))
        self.assertEqual(canvas_item2.canvas_rect, Geometry.IntRect(origin=Geometry.IntPoint(x=0, y=100), size=Geometry.IntSize(width=100, height=100)))
        self.assertEqual(canvas_item3.canvas_rect, Geometry.IntRect(origin=Geometry.IntPoint(x=0, y=0), size=Geometry.IntSize(width=100, height=100)))
        self.assertEqual(canvas_item4.canvas_rect, Geometry.IntRect(origin=Geometry.IntPoint(x=0, y=100), size=Geometry.IntSize(width=100, height=100)))

    def test_dragging_splitter_enforces_minimum_size(self) -> None:
        # setup canvas
        ui = TestUI.UserInterface()
        canvas_widget = ui.create_canvas_widget()
        with contextlib.closing(canvas_widget):
            canvas_item = canvas_widget.canvas_item
            splitter = CanvasItem.SplitterCanvasItem("horizontal")
            canvas_item1 = _TestCanvasItem()
            canvas_item2 = _TestCanvasItem()
            splitter.add_canvas_item(canvas_item1)
            splitter.add_canvas_item(canvas_item2)
            canvas_item.add_canvas_item(splitter)
            canvas_item.update_layout(Geometry.IntPoint(x=0, y=0), Geometry.IntSize(width=640, height=480))
            # check assumptions
            self.assertAlmostEqual(splitter.splits[0], 0.5)
            self.assertEqual(canvas_item1.canvas_rect, Geometry.IntRect(origin=Geometry.IntPoint(x=0, y=0), size=Geometry.IntSize(width=320, height=480)))
            self.assertEqual(canvas_item2.canvas_rect, Geometry.IntRect(origin=Geometry.IntPoint(x=320, y=0), size=Geometry.IntSize(width=320, height=480)))
            # drag the splitter past the minimum, but not far enough past it to collapse the first item
            self.simulate_drag(canvas_widget, Geometry.IntPoint(x=320, y=240), Geometry.IntPoint(x=40, y=240))
            canvas_item.refresh_layout_immediate()
            self.assertEqual(canvas_item1.canvas_rect, Geometry.IntRect(origin=Geometry.IntPoint(x=0, y=0), size=Geometry.IntSize(width=64, height=480)))
            self.assertEqual(canvas_item2.canvas_rect, Geometry.IntRect(origin=Geometry.IntPoint(x=64, y=0), size=Geometry.IntSize(width=576, height=480)))

    def test_dragging_splitter_to_the_end_collapses_the_child(self) -> None:
        ui = TestUI.UserInterface()
        canvas_widget = ui.create_canvas_widget()
        with contextlib.closing(canvas_widget):
            canvas_item = canvas_widget.canvas_item
            splitter = CanvasItem.SplitterCanvasItem("horizontal")
            canvas_item1 = _TestCanvasItem()
            canvas_item2 = _TestCanvasItem()
            splitter.add_canvas_item(canvas_item1)
            splitter.add_canvas_item(canvas_item2)
            canvas_item.add_canvas_item(splitter)
            canvas_item.update_layout(Geometry.IntPoint(x=0, y=0), Geometry.IntSize(width=640, height=480))
            # dragging well past the minimum collapses the first item and gives all of the space to the second
            self.simulate_drag(canvas_widget, Geometry.IntPoint(x=320, y=240), Geometry.IntPoint(x=0, y=240))
            canvas_item.refresh_layout_immediate()
            self.assertEqual(Geometry.IntSize(width=0, height=480), canvas_item1.canvas_rect.size if canvas_item1.canvas_rect else None)
            self.assertEqual(Geometry.IntSize(width=640, height=480), canvas_item2.canvas_rect.size if canvas_item2.canvas_rect else None)

    def test_dragging_splitter_does_not_collapse_when_collapsible_is_false(self) -> None:
        ui = TestUI.UserInterface()
        canvas_widget = ui.create_canvas_widget()
        with contextlib.closing(canvas_widget):
            canvas_item = canvas_widget.canvas_item
            splitter = CanvasItem.SplitterCanvasItem("horizontal")
            splitter.collapsible = False
            canvas_item1 = _TestCanvasItem()
            canvas_item2 = _TestCanvasItem()
            splitter.add_canvas_item(canvas_item1)
            splitter.add_canvas_item(canvas_item2)
            canvas_item.add_canvas_item(splitter)
            canvas_item.update_layout(Geometry.IntPoint(x=0, y=0), Geometry.IntSize(width=640, height=480))
            self.simulate_drag(canvas_widget, Geometry.IntPoint(x=320, y=240), Geometry.IntPoint(x=0, y=240))
            canvas_item.refresh_layout_immediate()
            self.assertEqual(64, canvas_item1.canvas_rect.width if canvas_item1.canvas_rect else None)

    def test_splitter_uses_the_minimum_size_declared_by_its_children(self) -> None:
        ui = TestUI.UserInterface()
        canvas_widget = ui.create_canvas_widget()
        with contextlib.closing(canvas_widget):
            canvas_item = canvas_widget.canvas_item
            splitter = CanvasItem.SplitterCanvasItem("horizontal")
            splitter.collapsible = False
            canvas_item1 = _TestCanvasItem()
            # a child that declares its own minimum overrides the splitter default of a tenth of the splitter
            canvas_item1.update_sizing(canvas_item1.sizing.with_minimum_width(150))
            canvas_item2 = _TestCanvasItem()
            splitter.add_canvas_item(canvas_item1)
            splitter.add_canvas_item(canvas_item2)
            canvas_item.add_canvas_item(splitter)
            canvas_item.update_layout(Geometry.IntPoint(x=0, y=0), Geometry.IntSize(width=640, height=480))
            self.simulate_drag(canvas_widget, Geometry.IntPoint(x=320, y=240), Geometry.IntPoint(x=0, y=240))
            canvas_item.refresh_layout_immediate()
            self.assertEqual(150, canvas_item1.canvas_rect.width if canvas_item1.canvas_rect else None)

    def test_nested_splitter_does_not_overlap_its_neighbor(self) -> None:
        for orientation in ("horizontal", "vertical"):
            with self.subTest(orientation=orientation):
                is_vertical = orientation == "vertical"
                ui = TestUI.UserInterface()
                canvas_widget = ui.create_canvas_widget()
                with contextlib.closing(canvas_widget):
                    canvas_item = canvas_widget.canvas_item
                    splitter = CanvasItem.SplitterCanvasItem(orientation)
                    splitter.collapsible = False
                    nested_splitter = CanvasItem.SplitterCanvasItem(orientation)
                    canvas_item1 = _TestCanvasItem()
                    canvas_item1.update_sizing(canvas_item1.sizing.with_minimum_height(150) if is_vertical else canvas_item1.sizing.with_minimum_width(150))
                    canvas_item2 = _TestCanvasItem()
                    canvas_item2.update_sizing(canvas_item2.sizing.with_minimum_height(150) if is_vertical else canvas_item2.sizing.with_minimum_width(150))
                    canvas_item3 = _TestCanvasItem()
                    nested_splitter.add_canvas_item(canvas_item1)
                    nested_splitter.add_canvas_item(canvas_item2)
                    splitter.add_canvas_item(nested_splitter)
                    splitter.add_canvas_item(canvas_item3)
                    canvas_item.add_canvas_item(splitter)
                    canvas_item.update_layout(Geometry.IntPoint(x=0, y=0), Geometry.IntSize(width=640, height=480))
                    self.simulate_drag(canvas_widget, Geometry.IntPoint(x=320, y=240), Geometry.IntPoint(x=320, y=0) if is_vertical else Geometry.IntPoint(x=0, y=240))
                    canvas_item.refresh_layout_immediate()
                    # the nested splitter starts at the origin, so its children's rects are in the same coordinates as canvas_item3's.
                    assert canvas_item2.canvas_rect and canvas_item3.canvas_rect
                    if is_vertical:
                        self.assertLessEqual(canvas_item2.canvas_rect.bottom, canvas_item3.canvas_rect.top)
                    else:
                        self.assertLessEqual(canvas_item2.canvas_rect.right, canvas_item3.canvas_rect.left)

    def test_root_opaque_item_is_drawn_where_it_moves(self) -> None:
        ui = TestUI.UserInterface()
        # the root opaque layer draws its own section only when it renders on a thread.
        CanvasItem._threaded_rendering_enabled = True
        canvas_widget = ui.create_canvas_widget()
        section_rects = typing.cast(TestUI.CanvasWidgetBehavior, canvas_widget._behavior).section_rects
        with contextlib.closing(canvas_widget):
            canvas_item = canvas_widget.canvas_item
            splitter = CanvasItem.SplitterCanvasItem("vertical")
            splitter.collapsible = False
            nested_splitter = CanvasItem.SplitterCanvasItem("vertical")
            row = CanvasItem.CanvasItemComposition()
            row.update_sizing(row.sizing.with_minimum_height(50))
            layer = CanvasItem.LayerCanvasItem()
            layer.is_root_opaque = True
            row.add_canvas_item(layer)
            nested_splitter.add_canvas_item(_TestCanvasItem())
            nested_splitter.add_canvas_item(row)
            splitter.add_canvas_item(nested_splitter)
            splitter.add_canvas_item(_TestCanvasItem())
            canvas_item.add_canvas_item(splitter)
            canvas_item.update_layout(Geometry.IntPoint(x=0, y=0), Geometry.IntSize(width=640, height=480))
            # the row is held at its minimum height, so dragging the outer divider up moves it up without resizing it.
            nested_splitter.splits = [0.9, 0.1]
            canvas_item.refresh_layout_immediate()

            def layer_rect() -> Geometry.IntRect:
                return Geometry.IntRect(origin=layer.map_to_base_container(Geometry.IntPoint()), size=layer.canvas_size or Geometry.IntSize())

            def wait_for_section_at_layer() -> None:
                deadline = time.perf_counter() + 5.0
                while list(section_rects.values()) != [layer_rect()] and time.perf_counter() < deadline:
                    time.sleep(0.01)

            wait_for_section_at_layer()
            self.simulate_drag(canvas_widget, Geometry.IntPoint(x=320, y=240), Geometry.IntPoint(x=320, y=180))
            canvas_item.refresh_layout_immediate()
            wait_for_section_at_layer()
            self.assertEqual([layer_rect()], list(section_rects.values()))

    def test_squeezed_splitter_shrinks_children_in_proportion(self) -> None:
        for orientation in ("horizontal", "vertical"):
            with self.subTest(orientation=orientation):
                is_vertical = orientation == "vertical"
                ui = TestUI.UserInterface()
                canvas_widget = ui.create_canvas_widget()
                with contextlib.closing(canvas_widget):
                    canvas_item = canvas_widget.canvas_item
                    splitter = CanvasItem.SplitterCanvasItem(orientation)
                    nested_splitter = CanvasItem.SplitterCanvasItem(orientation)
                    canvas_item1 = _TestCanvasItem()
                    canvas_item1.update_sizing(canvas_item1.sizing.with_minimum_height(100) if is_vertical else canvas_item1.sizing.with_minimum_width(100))
                    canvas_item2 = _TestCanvasItem()
                    canvas_item2.update_sizing(canvas_item2.sizing.with_minimum_height(100) if is_vertical else canvas_item2.sizing.with_minimum_width(100))
                    canvas_item3 = _TestCanvasItem()
                    nested_splitter.add_canvas_item(canvas_item1)
                    nested_splitter.add_canvas_item(canvas_item2)
                    splitter.add_canvas_item(nested_splitter)
                    splitter.add_canvas_item(canvas_item3)
                    canvas_item.add_canvas_item(splitter)
                    canvas_item.update_layout(Geometry.IntPoint(x=0, y=0), Geometry.IntSize(width=640, height=640))
                    # the nested children need 200 and the third child a tenth of 150, more than the 150 available.
                    canvas_item.update_layout(Geometry.IntPoint(x=0, y=0), Geometry.IntSize(width=480, height=150) if is_vertical else Geometry.IntSize(width=150, height=480))
                    expected_spans = [(0, 69), (69, 70), (139, 11)]
                    for canvas_item_n, (start, length) in zip((canvas_item1, canvas_item2, canvas_item3), expected_spans):
                        expected_rect = Geometry.IntRect.from_tlhw(start, 0, length, 480) if is_vertical else Geometry.IntRect.from_tlhw(0, start, 480, length)
                        self.assertEqual(expected_rect, canvas_item_n.canvas_rect)

    def test_dragging_squeezed_splitter_keeps_both_children(self) -> None:
        ui = TestUI.UserInterface()
        canvas_widget = ui.create_canvas_widget()
        with contextlib.closing(canvas_widget):
            canvas_item = canvas_widget.canvas_item
            splitter = CanvasItem.SplitterCanvasItem("horizontal")
            splitter.collapsible = False
            nested_splitter = CanvasItem.SplitterCanvasItem("horizontal")
            canvas_item1 = _TestCanvasItem()
            canvas_item1.update_sizing(canvas_item1.sizing.with_minimum_width(100))
            canvas_item2 = _TestCanvasItem()
            canvas_item2.update_sizing(canvas_item2.sizing.with_minimum_width(100))
            canvas_item3 = _TestCanvasItem()
            nested_splitter.add_canvas_item(canvas_item1)
            nested_splitter.add_canvas_item(canvas_item2)
            splitter.add_canvas_item(nested_splitter)
            splitter.add_canvas_item(canvas_item3)
            canvas_item.add_canvas_item(splitter)
            canvas_item.update_layout(Geometry.IntPoint(x=0, y=0), Geometry.IntSize(width=640, height=480))
            canvas_item.update_layout(Geometry.IntPoint(x=0, y=0), Geometry.IntSize(width=150, height=480))
            self.simulate_drag(canvas_widget, Geometry.IntPoint(x=139, y=240), Geometry.IntPoint(x=144, y=240))
            canvas_item.refresh_layout_immediate()
            self.assertEqual(Geometry.IntRect.from_tlhw(0, 140, 480, 10), canvas_item3.canvas_rect)

    def test_resizing_splitter_keeps_relative_sizes(self) -> None:
        # setup canvas
        canvas_item = CanvasItem.CanvasItemComposition()
        splitter = CanvasItem.SplitterCanvasItem("horizontal")
        canvas_item1 = _TestCanvasItem()
        canvas_item2 = _TestCanvasItem()
        splitter.add_canvas_item(canvas_item1)
        splitter.add_canvas_item(canvas_item2)
        canvas_item.add_canvas_item(splitter)
        canvas_item.update_layout(Geometry.IntPoint(x=0, y=0), Geometry.IntSize(width=640, height=480))
        # check assumptions
        self.assertAlmostEqual(splitter.splits[0], 0.5)
        self.assertEqual(canvas_item1.canvas_rect, Geometry.IntRect(origin=Geometry.IntPoint(x=0, y=0), size=Geometry.IntSize(width=320, height=480)))
        self.assertEqual(canvas_item2.canvas_rect, Geometry.IntRect(origin=Geometry.IntPoint(x=320, y=0), size=Geometry.IntSize(width=320, height=480)))
        # update layout
        canvas_item.update_layout(Geometry.IntPoint(x=0, y=0), Geometry.IntSize(width=720, height=480))
        self.assertEqual(canvas_item1.canvas_rect, Geometry.IntRect(origin=Geometry.IntPoint(x=0, y=0), size=Geometry.IntSize(width=360, height=480)))
        self.assertEqual(canvas_item2.canvas_rect, Geometry.IntRect(origin=Geometry.IntPoint(x=360, y=0), size=Geometry.IntSize(width=360, height=480)))

    def test_resizing_splitter_slowly_keeps_relative_sizes(self) -> None:
        # setup canvas
        canvas_item = CanvasItem.CanvasItemComposition()
        splitter = CanvasItem.SplitterCanvasItem("horizontal")
        canvas_item1 = _TestCanvasItem()
        canvas_item2 = _TestCanvasItem()
        splitter.add_canvas_item(canvas_item1)
        splitter.add_canvas_item(canvas_item2)
        canvas_item.add_canvas_item(splitter)
        canvas_item.update_layout(Geometry.IntPoint(x=0, y=0), Geometry.IntSize(width=640, height=480))
        # check assumptions
        self.assertAlmostEqual(splitter.splits[0], 0.5)
        self.assertEqual(canvas_item1.canvas_rect, Geometry.IntRect(origin=Geometry.IntPoint(x=0, y=0), size=Geometry.IntSize(width=320, height=480)))
        self.assertEqual(canvas_item2.canvas_rect, Geometry.IntRect(origin=Geometry.IntPoint(x=320, y=0), size=Geometry.IntSize(width=320, height=480)))
        # update layout
        for w in range(640, 801, 4):
            canvas_item.update_layout(Geometry.IntPoint(x=0, y=0), Geometry.IntSize(width=w, height=480))
        self.assertEqual(canvas_item1.canvas_rect, Geometry.IntRect(origin=Geometry.IntPoint(x=0, y=0), size=Geometry.IntSize(width=400, height=480)))
        self.assertEqual(canvas_item2.canvas_rect, Geometry.IntRect(origin=Geometry.IntPoint(x=400, y=0), size=Geometry.IntSize(width=400, height=480)))

    def test_dragging_splitter_with_three_children_resizes_third_child(self) -> None:
        # setup canvas
        ui = TestUI.UserInterface()
        canvas_widget = ui.create_canvas_widget()
        with contextlib.closing(canvas_widget):
            canvas_item = canvas_widget.canvas_item
            splitter = CanvasItem.SplitterCanvasItem("horizontal")
            canvas_item1 = _TestCanvasItem()
            canvas_item2 = _TestCanvasItem()
            canvas_item3 = _TestCanvasItem()
            splitter.add_canvas_item(canvas_item1)
            splitter.add_canvas_item(canvas_item2)
            splitter.add_canvas_item(canvas_item3)
            canvas_item.add_canvas_item(splitter)
            canvas_item.update_layout(Geometry.IntPoint(x=0, y=0), Geometry.IntSize(width=640, height=480))
            # check assumptions
            self.assertAlmostEqual(splitter.splits[0], 213.0 / 640.0)
            self.assertAlmostEqual(splitter.splits[1], 213.0 / 640.0)
            self.assertEqual(canvas_item1.canvas_rect, Geometry.IntRect(origin=Geometry.IntPoint(x=0, y=0), size=Geometry.IntSize(width=213, height=480)))
            self.assertEqual(canvas_item2.canvas_rect, Geometry.IntRect(origin=Geometry.IntPoint(x=213, y=0), size=Geometry.IntSize(width=213, height=480)))
            self.assertEqual(canvas_item3.canvas_rect, Geometry.IntRect(origin=Geometry.IntPoint(x=426, y=0), size=Geometry.IntSize(width=214, height=480)))
            # drag splitter
            self.simulate_drag(canvas_widget, Geometry.IntPoint(x=426, y=240), Geometry.IntPoint(x=500, y=240))
            canvas_item.update_layout(Geometry.IntPoint(x=0, y=0), Geometry.IntSize(width=640, height=480))
            self.assertEqual(canvas_item1.canvas_rect, Geometry.IntRect(origin=Geometry.IntPoint(x=0, y=0), size=Geometry.IntSize(width=213, height=480)))
            self.assertEqual(canvas_item2.canvas_rect, Geometry.IntRect(origin=Geometry.IntPoint(x=213, y=0), size=Geometry.IntSize(width=500 - 213, height=480)))
            self.assertEqual(canvas_item3.canvas_rect, Geometry.IntRect(origin=Geometry.IntPoint(x=500, y=0), size=Geometry.IntSize(width=140, height=480)))

    def test_dragging_splitter_with_three_children_resizes_third_child_after_second(self) -> None:
        # setup canvas
        ui = TestUI.UserInterface()
        canvas_widget = ui.create_canvas_widget()
        with contextlib.closing(canvas_widget):
            canvas_item = canvas_widget.canvas_item
            splitter = CanvasItem.SplitterCanvasItem("horizontal")
            canvas_item1 = _TestCanvasItem()
            canvas_item2 = _TestCanvasItem()
            canvas_item3 = _TestCanvasItem()
            splitter.add_canvas_item(canvas_item1)
            splitter.add_canvas_item(canvas_item2)
            splitter.add_canvas_item(canvas_item3)
            canvas_item.add_canvas_item(splitter)
            canvas_item.update_layout(Geometry.IntPoint(x=0, y=0), Geometry.IntSize(width=640, height=480))
            # check assumptions
            self.assertAlmostEqual(splitter.splits[0], 213.0 / 640.0)
            self.assertAlmostEqual(splitter.splits[1], 213.0 / 640.0)
            self.assertEqual(canvas_item1.canvas_rect, Geometry.IntRect(origin=Geometry.IntPoint(x=0, y=0), size=Geometry.IntSize(width=213, height=480)))
            self.assertEqual(canvas_item2.canvas_rect, Geometry.IntRect(origin=Geometry.IntPoint(x=213, y=0), size=Geometry.IntSize(width=213, height=480)))
            self.assertEqual(canvas_item3.canvas_rect, Geometry.IntRect(origin=Geometry.IntPoint(x=426, y=0), size=Geometry.IntSize(width=214, height=480)))
            # drag splitters
            self.simulate_drag(canvas_widget, Geometry.IntPoint(x=213, y=240), Geometry.IntPoint(x=220, y=240), modifiers=CanvasItem.KeyboardModifiers(shift=True))
            canvas_item.refresh_layout_immediate()
            self.simulate_drag(canvas_widget, Geometry.IntPoint(x=426, y=240), Geometry.IntPoint(x=500, y=240), modifiers=CanvasItem.KeyboardModifiers(shift=True))
            canvas_item.refresh_layout_immediate()
            self.assertEqual(canvas_item1.canvas_rect, Geometry.IntRect(origin=Geometry.IntPoint(x=0, y=0), size=Geometry.IntSize(width=220, height=480)))
            self.assertEqual(canvas_item2.canvas_rect, Geometry.IntRect(origin=Geometry.IntPoint(x=220, y=0), size=Geometry.IntSize(width=500 - 220, height=480)))
            self.assertEqual(canvas_item3.canvas_rect, Geometry.IntRect(origin=Geometry.IntPoint(x=500, y=0), size=Geometry.IntSize(width=140, height=480)))

    def test_dragging_splitter_with_three_children_should_only_resize_the_two_items_involved(self) -> None:
        # problem occurred when resizing to minimum; it pulled space from uninvolved item
        # setup canvas
        ui = TestUI.UserInterface()
        canvas_widget = ui.create_canvas_widget()
        with contextlib.closing(canvas_widget):
            canvas_item = canvas_widget.canvas_item
            splitter = CanvasItem.SplitterCanvasItem("horizontal")
            canvas_item1 = _TestCanvasItem()
            canvas_item2 = _TestCanvasItem()
            canvas_item3 = _TestCanvasItem()
            splitter.add_canvas_item(canvas_item1)
            splitter.add_canvas_item(canvas_item2)
            splitter.add_canvas_item(canvas_item3)
            canvas_item.add_canvas_item(splitter)
            canvas_item.update_layout(Geometry.IntPoint(x=0, y=0), Geometry.IntSize(width=640, height=480))
            # check assumptions
            self.assertAlmostEqual(splitter.splits[0], 213.0 / 640.0)
            self.assertAlmostEqual(splitter.splits[1], 213.0 / 640.0)
            self.assertEqual(canvas_item1.canvas_rect, Geometry.IntRect(origin=Geometry.IntPoint(x=0, y=0), size=Geometry.IntSize(width=213, height=480)))
            self.assertEqual(canvas_item2.canvas_rect, Geometry.IntRect(origin=Geometry.IntPoint(x=213, y=0), size=Geometry.IntSize(width=213, height=480)))
            self.assertEqual(canvas_item3.canvas_rect, Geometry.IntRect(origin=Geometry.IntPoint(x=426, y=0), size=Geometry.IntSize(width=214, height=480)))
            # drag splitter to just past the minimum size of the first item, which is not far enough to collapse it
            self.simulate_drag(canvas_widget, Geometry.IntPoint(x=213, y=240), Geometry.IntPoint(x=40, y=240))
            canvas_item.refresh_layout_immediate()
            self.assertEqual(canvas_item1.canvas_rect, Geometry.IntRect(origin=Geometry.IntPoint(x=0, y=0), size=Geometry.IntSize(width=64, height=480)))
            self.assertEqual(canvas_item2.canvas_rect, Geometry.IntRect(origin=Geometry.IntPoint(x=64, y=0), size=Geometry.IntSize(width=640 - 64 - 214, height=480)))
            self.assertEqual(canvas_item3.canvas_rect, Geometry.IntRect(origin=Geometry.IntPoint(x=640 - 214, y=0), size=Geometry.IntSize(width=214, height=480)))

    def test_dragging_splitter_with_three_children_snaps_to_thirds(self) -> None:
        # problem occurred when resizing to minimum; it pulled space from uninvolved item
        # setup canvas
        ui = TestUI.UserInterface()
        canvas_widget = ui.create_canvas_widget()
        with contextlib.closing(canvas_widget):
            canvas_item = canvas_widget.canvas_item
            splitter = CanvasItem.SplitterCanvasItem("horizontal")
            canvas_item1 = _TestCanvasItem()
            canvas_item2 = _TestCanvasItem()
            canvas_item3 = _TestCanvasItem()
            splitter.add_canvas_item(canvas_item1)
            splitter.add_canvas_item(canvas_item2)
            splitter.add_canvas_item(canvas_item3)
            canvas_item.add_canvas_item(splitter)
            canvas_item.update_layout(Geometry.IntPoint(x=0, y=0), Geometry.IntSize(width=640, height=480))
            # check assumptions
            self.assertAlmostEqual(splitter.splits[0], 213.0 / 640.0)
            self.assertAlmostEqual(splitter.splits[1], 213.0 / 640.0)
            self.assertEqual(canvas_item1.canvas_rect, Geometry.IntRect(origin=Geometry.IntPoint(x=0, y=0), size=Geometry.IntSize(width=213, height=480)))
            self.assertEqual(canvas_item2.canvas_rect, Geometry.IntRect(origin=Geometry.IntPoint(x=213, y=0), size=Geometry.IntSize(width=213, height=480)))
            self.assertEqual(canvas_item3.canvas_rect, Geometry.IntRect(origin=Geometry.IntPoint(x=426, y=0), size=Geometry.IntSize(width=214, height=480)))
            # drag splitter away, then back
            self.simulate_drag(canvas_widget, Geometry.IntPoint(x=213, y=240), Geometry.IntPoint(x=240, y=240), modifiers=CanvasItem.KeyboardModifiers(shift=True))
            canvas_item.refresh_layout_immediate()
            self.simulate_drag(canvas_widget, Geometry.IntPoint(x=240, y=240), Geometry.IntPoint(x=218, y=240))
            canvas_item.refresh_layout_immediate()
            self.assertAlmostEqual(splitter.splits[0], 213.0 / 640.0)
            self.assertAlmostEqual(splitter.splits[1], 213.0 / 640.0)
            self.assertEqual(canvas_item1.canvas_rect, Geometry.IntRect(origin=Geometry.IntPoint(x=0, y=0), size=Geometry.IntSize(width=213, height=480)))
            self.assertEqual(canvas_item2.canvas_rect, Geometry.IntRect(origin=Geometry.IntPoint(x=213, y=0), size=Geometry.IntSize(width=213, height=480)))
            self.assertEqual(canvas_item3.canvas_rect, Geometry.IntRect(origin=Geometry.IntPoint(x=426, y=0), size=Geometry.IntSize(width=214, height=480)))

    def test_dragging_splitter_snaps_to_half(self) -> None:
        # problem occurred when resizing to minimum; it pulled space from uninvolved item
        # setup canvas
        ui = TestUI.UserInterface()
        canvas_widget = ui.create_canvas_widget()
        with contextlib.closing(canvas_widget):
            canvas_item = canvas_widget.canvas_item
            splitter = CanvasItem.SplitterCanvasItem("horizontal")
            canvas_item1 = _TestCanvasItem()
            canvas_item2 = _TestCanvasItem()
            splitter.add_canvas_item(canvas_item1)
            splitter.add_canvas_item(canvas_item2)
            canvas_item.add_canvas_item(splitter)
            canvas_item.update_layout(Geometry.IntPoint(x=0, y=0), Geometry.IntSize(width=640, height=480))
            # check assumptions
            self.assertAlmostEqual(splitter.splits[0], 320.0 / 640.0)
            self.assertEqual(canvas_item1.canvas_rect, Geometry.IntRect(origin=Geometry.IntPoint(x=0, y=0), size=Geometry.IntSize(width=320, height=480)))
            self.assertEqual(canvas_item2.canvas_rect, Geometry.IntRect(origin=Geometry.IntPoint(x=320, y=0), size=Geometry.IntSize(width=320, height=480)))
            # drag splitter away, then back
            self.simulate_drag(canvas_widget, Geometry.IntPoint(x=320, y=240), Geometry.IntPoint(x=300, y=240))
            canvas_item.refresh_layout_immediate()
            self.assertAlmostEqual(splitter.splits[0], 300.0 / 640.0)
            self.simulate_drag(canvas_widget, Geometry.IntPoint(x=300, y=240), Geometry.IntPoint(x=316, y=240))
            canvas_item.refresh_layout_immediate()
            self.assertAlmostEqual(splitter.splits[0], 320.0 / 640.0)
            self.assertEqual(canvas_item1.canvas_rect, Geometry.IntRect(origin=Geometry.IntPoint(x=0, y=0), size=Geometry.IntSize(width=320, height=480)))
            self.assertEqual(canvas_item2.canvas_rect, Geometry.IntRect(origin=Geometry.IntPoint(x=320, y=0), size=Geometry.IntSize(width=320, height=480)))

    def test_nested_splitter_with_minimums_shares_space_evenly(self) -> None:
        ui = TestUI.UserInterface()
        canvas_widget = ui.create_canvas_widget()
        with contextlib.closing(canvas_widget):
            canvas_item = canvas_widget.canvas_item
            splitter = CanvasItem.SplitterCanvasItem("horizontal")
            nested_splitter = CanvasItem.SplitterCanvasItem("horizontal")
            canvas_item1 = _TestCanvasItem()
            canvas_item1.update_sizing(canvas_item1.sizing.with_minimum_width(100))
            canvas_item2 = _TestCanvasItem()
            canvas_item2.update_sizing(canvas_item2.sizing.with_minimum_width(100))
            canvas_item3 = _TestCanvasItem()
            nested_splitter.add_canvas_item(canvas_item1)
            nested_splitter.add_canvas_item(canvas_item2)
            splitter.add_canvas_item(nested_splitter)
            splitter.add_canvas_item(canvas_item3)
            canvas_item.add_canvas_item(splitter)
            canvas_item.update_layout(Geometry.IntPoint(x=0, y=0), Geometry.IntSize(width=640, height=480))
            self.assertEqual(Geometry.IntRect.from_tlhw(0, 0, 480, 160), canvas_item1.canvas_rect)
            self.assertEqual(Geometry.IntRect.from_tlhw(0, 160, 480, 160), canvas_item2.canvas_rect)
            self.assertEqual(Geometry.IntRect.from_tlhw(0, 320, 480, 320), canvas_item3.canvas_rect)

    def test_dragging_splitter_within_limits_resizes_nested_splitter(self) -> None:
        ui = TestUI.UserInterface()
        canvas_widget = ui.create_canvas_widget()
        with contextlib.closing(canvas_widget):
            canvas_item = canvas_widget.canvas_item
            splitter = CanvasItem.SplitterCanvasItem("horizontal")
            nested_splitter = CanvasItem.SplitterCanvasItem("horizontal")
            canvas_item1 = _TestCanvasItem()
            canvas_item1.update_sizing(canvas_item1.sizing.with_minimum_width(100))
            canvas_item2 = _TestCanvasItem()
            canvas_item2.update_sizing(canvas_item2.sizing.with_minimum_width(100))
            canvas_item3 = _TestCanvasItem()
            nested_splitter.add_canvas_item(canvas_item1)
            nested_splitter.add_canvas_item(canvas_item2)
            splitter.add_canvas_item(nested_splitter)
            splitter.add_canvas_item(canvas_item3)
            canvas_item.add_canvas_item(splitter)
            canvas_item.update_layout(Geometry.IntPoint(x=0, y=0), Geometry.IntSize(width=640, height=480))
            self.simulate_drag(canvas_widget, Geometry.IntPoint(x=320, y=240), Geometry.IntPoint(x=400, y=240))
            canvas_item.refresh_layout_immediate()
            self.assertEqual(Geometry.IntRect.from_tlhw(0, 0, 480, 200), canvas_item1.canvas_rect)
            self.assertEqual(Geometry.IntRect.from_tlhw(0, 200, 480, 200), canvas_item2.canvas_rect)
            self.assertEqual(Geometry.IntRect.from_tlhw(0, 400, 480, 240), canvas_item3.canvas_rect)

    def test_dragging_nested_splitter_keeps_outer_split(self) -> None:
        ui = TestUI.UserInterface()
        canvas_widget = ui.create_canvas_widget()
        with contextlib.closing(canvas_widget):
            canvas_item = canvas_widget.canvas_item
            splitter = CanvasItem.SplitterCanvasItem("horizontal")
            nested_splitter = CanvasItem.SplitterCanvasItem("horizontal")
            canvas_item1 = _TestCanvasItem()
            canvas_item1.update_sizing(canvas_item1.sizing.with_minimum_width(100))
            canvas_item2 = _TestCanvasItem()
            canvas_item2.update_sizing(canvas_item2.sizing.with_minimum_width(100))
            canvas_item3 = _TestCanvasItem()
            nested_splitter.add_canvas_item(canvas_item1)
            nested_splitter.add_canvas_item(canvas_item2)
            splitter.add_canvas_item(nested_splitter)
            splitter.add_canvas_item(canvas_item3)
            canvas_item.add_canvas_item(splitter)
            canvas_item.update_layout(Geometry.IntPoint(x=0, y=0), Geometry.IntSize(width=640, height=480))
            self.simulate_drag(canvas_widget, Geometry.IntPoint(x=160, y=240), Geometry.IntPoint(x=120, y=240))
            canvas_item.refresh_layout_immediate()
            self.assertEqual(Geometry.IntRect.from_tlhw(0, 0, 480, 120), canvas_item1.canvas_rect)
            self.assertEqual(Geometry.IntRect.from_tlhw(0, 120, 480, 200), canvas_item2.canvas_rect)
            self.assertEqual(Geometry.IntRect.from_tlhw(0, 320, 480, 320), canvas_item3.canvas_rect)

    def test_resizing_nested_splitter_keeps_relative_sizes(self) -> None:
        ui = TestUI.UserInterface()
        canvas_widget = ui.create_canvas_widget()
        with contextlib.closing(canvas_widget):
            canvas_item = canvas_widget.canvas_item
            splitter = CanvasItem.SplitterCanvasItem("horizontal")
            nested_splitter = CanvasItem.SplitterCanvasItem("horizontal")
            canvas_item1 = _TestCanvasItem()
            canvas_item1.update_sizing(canvas_item1.sizing.with_minimum_width(100))
            canvas_item2 = _TestCanvasItem()
            canvas_item2.update_sizing(canvas_item2.sizing.with_minimum_width(100))
            canvas_item3 = _TestCanvasItem()
            nested_splitter.add_canvas_item(canvas_item1)
            nested_splitter.add_canvas_item(canvas_item2)
            splitter.add_canvas_item(nested_splitter)
            splitter.add_canvas_item(canvas_item3)
            canvas_item.add_canvas_item(splitter)
            canvas_item.update_layout(Geometry.IntPoint(x=0, y=0), Geometry.IntSize(width=640, height=480))
            canvas_item.update_layout(Geometry.IntPoint(x=0, y=0), Geometry.IntSize(width=400, height=480))
            self.assertEqual(Geometry.IntRect.from_tlhw(0, 100, 480, 100), canvas_item2.canvas_rect)
            self.assertEqual(Geometry.IntRect.from_tlhw(0, 200, 480, 200), canvas_item3.canvas_rect)
            canvas_item.update_layout(Geometry.IntPoint(x=0, y=0), Geometry.IntSize(width=640, height=480))
            self.assertEqual(Geometry.IntRect.from_tlhw(0, 160, 480, 160), canvas_item2.canvas_rect)
            self.assertEqual(Geometry.IntRect.from_tlhw(0, 320, 480, 320), canvas_item3.canvas_rect)

    def test_collapsed_nested_splitter_reopens(self) -> None:
        ui = TestUI.UserInterface()
        canvas_widget = ui.create_canvas_widget()
        with contextlib.closing(canvas_widget):
            canvas_item = canvas_widget.canvas_item
            splitter = CanvasItem.SplitterCanvasItem("horizontal")
            nested_splitter = CanvasItem.SplitterCanvasItem("horizontal")
            canvas_item1 = _TestCanvasItem()
            canvas_item1.update_sizing(canvas_item1.sizing.with_minimum_width(100))
            canvas_item2 = _TestCanvasItem()
            canvas_item2.update_sizing(canvas_item2.sizing.with_minimum_width(100))
            canvas_item3 = _TestCanvasItem()
            nested_splitter.add_canvas_item(canvas_item1)
            nested_splitter.add_canvas_item(canvas_item2)
            splitter.add_canvas_item(nested_splitter)
            splitter.add_canvas_item(canvas_item3)
            canvas_item.add_canvas_item(splitter)
            canvas_item.update_layout(Geometry.IntPoint(x=0, y=0), Geometry.IntSize(width=640, height=480))
            self.simulate_drag(canvas_widget, Geometry.IntPoint(x=320, y=240), Geometry.IntPoint(x=0, y=240))
            canvas_item.refresh_layout_immediate()
            self.assertEqual(Geometry.IntRect.from_tlhw(0, 0, 480, 640), canvas_item3.canvas_rect)
            self.simulate_drag(canvas_widget, Geometry.IntPoint(x=0, y=240), Geometry.IntPoint(x=320, y=240))
            canvas_item.refresh_layout_immediate()
            self.assertEqual(Geometry.IntRect.from_tlhw(0, 0, 480, 160), canvas_item1.canvas_rect)
            self.assertEqual(Geometry.IntRect.from_tlhw(0, 160, 480, 160), canvas_item2.canvas_rect)
            self.assertEqual(Geometry.IntRect.from_tlhw(0, 320, 480, 320), canvas_item3.canvas_rect)

    def test_dragging_splitter_far_with_default_minimums(self) -> None:
        ui = TestUI.UserInterface()
        canvas_widget = ui.create_canvas_widget()
        with contextlib.closing(canvas_widget):
            canvas_item = canvas_widget.canvas_item
            splitter = CanvasItem.SplitterCanvasItem("horizontal")
            splitter.collapsible = False
            nested_splitter = CanvasItem.SplitterCanvasItem("horizontal")
            canvas_item1 = _TestCanvasItem()
            canvas_item2 = _TestCanvasItem()
            canvas_item3 = _TestCanvasItem()
            nested_splitter.add_canvas_item(canvas_item1)
            nested_splitter.add_canvas_item(canvas_item2)
            splitter.add_canvas_item(nested_splitter)
            splitter.add_canvas_item(canvas_item3)
            canvas_item.add_canvas_item(splitter)
            canvas_item.update_layout(Geometry.IntPoint(x=0, y=0), Geometry.IntSize(width=640, height=480))
            self.simulate_drag(canvas_widget, Geometry.IntPoint(x=320, y=240), Geometry.IntPoint(x=0, y=240))
            canvas_item.refresh_layout_immediate()
            # each child falls back to a tenth of its own splitter, so the nested children do not add up to a larger limit.
            self.assertEqual(Geometry.IntRect.from_tlhw(0, 32, 480, 32), canvas_item2.canvas_rect)
            self.assertEqual(Geometry.IntRect.from_tlhw(0, 64, 480, 576), canvas_item3.canvas_rect)

    def test_removing_child_from_nested_splitter_shares_its_space(self) -> None:
        ui = TestUI.UserInterface()
        canvas_widget = ui.create_canvas_widget()
        with contextlib.closing(canvas_widget):
            canvas_item = canvas_widget.canvas_item
            splitter = CanvasItem.SplitterCanvasItem("horizontal")
            nested_splitter = CanvasItem.SplitterCanvasItem("horizontal")
            canvas_item1 = _TestCanvasItem()
            canvas_item1.update_sizing(canvas_item1.sizing.with_minimum_width(100))
            canvas_item2 = _TestCanvasItem()
            canvas_item2.update_sizing(canvas_item2.sizing.with_minimum_width(100))
            canvas_item3 = _TestCanvasItem()
            canvas_item3.update_sizing(canvas_item3.sizing.with_minimum_width(100))
            canvas_item4 = _TestCanvasItem()
            nested_splitter.add_canvas_item(canvas_item1)
            nested_splitter.add_canvas_item(canvas_item2)
            nested_splitter.add_canvas_item(canvas_item3)
            splitter.add_canvas_item(nested_splitter)
            splitter.add_canvas_item(canvas_item4)
            canvas_item.add_canvas_item(splitter)
            canvas_item.update_layout(Geometry.IntPoint(x=0, y=0), Geometry.IntSize(width=640, height=480))
            nested_splitter.remove_canvas_item(canvas_item3)
            canvas_item.refresh_layout_immediate()
            self.assertEqual(Geometry.IntRect.from_tlhw(0, 0, 480, 160), canvas_item1.canvas_rect)
            self.assertEqual(Geometry.IntRect.from_tlhw(0, 160, 480, 160), canvas_item2.canvas_rect)
            self.assertEqual(Geometry.IntRect.from_tlhw(0, 320, 480, 320), canvas_item4.canvas_rect)

    def test_scroll_area_content_gets_added_at_offset_zero(self) -> None:
        # setup canvas
        canvas_item = CanvasItem.CanvasItemComposition()
        content = _TestCanvasItem()
        content.update_layout(Geometry.IntPoint(), Geometry.IntSize(width=100, height=1000))
        scroll_area = CanvasItem.ScrollAreaCanvasItem(content)
        canvas_item.add_canvas_item(scroll_area)
        canvas_item.update_layout(Geometry.IntPoint(x=0, y=0), Geometry.IntSize(width=100, height=500))
        self.assertEqual(content.canvas_origin, Geometry.IntPoint())

    def test_scroll_bar_thumb_rect_disappears_when_visible_larger_than_content(self) -> None:
        # setup canvas
        canvas_item = CanvasItem.CanvasItemComposition()
        canvas_item.layout = CanvasItem.CanvasItemRowLayout()
        content = _TestCanvasItem()
        content.update_layout(Geometry.IntPoint(), Geometry.IntSize(width=100, height=100))
        scroll_area = CanvasItem.ScrollAreaCanvasItem(content)
        scroll_bar = CanvasItem.ScrollBarCanvasItem(scroll_area)
        canvas_item.add_canvas_item(scroll_area)
        canvas_item.add_canvas_item(scroll_bar)
        canvas_item.update_layout(Geometry.IntPoint(x=0, y=0), Geometry.IntSize(width=100, height=500))
        # check assumptions
        self.assertEqual(content.canvas_rect, Geometry.IntRect(origin=Geometry.IntPoint(x=0, y=0), size=Geometry.IntSize(width=100, height=100)))
        self.assertEqual(scroll_bar.thumb_rect, Geometry.IntRect(origin=Geometry.IntPoint(x=0, y=0), size=Geometry.IntSize(width=16, height=0)))

    def test_scroll_bar_can_adjust_full_range_of_content(self) -> None:
        # setup canvas
        ui = TestUI.UserInterface()
        canvas_widget = ui.create_canvas_widget()
        with contextlib.closing(canvas_widget):
            canvas_item = canvas_widget.canvas_item
            canvas_item.layout = CanvasItem.CanvasItemRowLayout()
            content = _TestCanvasItem()
            content.update_layout(Geometry.IntPoint(), Geometry.IntSize(width=100, height=1000))
            scroll_area = CanvasItem.ScrollAreaCanvasItem(content)
            scroll_bar = CanvasItem.ScrollBarCanvasItem(scroll_area)
            canvas_item.add_canvas_item(scroll_area)
            canvas_item.add_canvas_item(scroll_bar)
            canvas_item.update_layout(Geometry.IntPoint(x=0, y=0), Geometry.IntSize(width=100, height=500))
            # check assumptions
            self.assertEqual(scroll_bar.thumb_rect, Geometry.IntRect(origin=Geometry.IntPoint(x=0, y=0), size=Geometry.IntSize(width=16, height=250)))
            self.assertEqual(content.canvas_rect, Geometry.IntRect(origin=Geometry.IntPoint(x=0, y=0), size=Geometry.IntSize(width=100, height=1000)))
            # drag the thumb down as far as possible
            self.simulate_drag(canvas_widget, Geometry.IntPoint(x=90, y=125), Geometry.IntPoint(x=90, y=500))
            self.assertEqual(scroll_bar.thumb_rect, Geometry.IntRect(origin=Geometry.IntPoint(x=0, y=250), size=Geometry.IntSize(width=16, height=250)))
            self.assertEqual(content.canvas_rect, Geometry.IntRect(origin=Geometry.IntPoint(x=0, y=0), size=Geometry.IntSize(width=100, height=1000)))
            self.assertEqual(Geometry.IntPoint(x=0, y=-500), scroll_area.content_origin)
            self.assertEqual(Geometry.IntSize(width=100, height=1000), scroll_area.content_size)

    def test_scroll_bar_can_adjust_full_range_of_content_when_thumb_is_minimum_size(self) -> None:
        # setup canvas
        ui = TestUI.UserInterface()
        canvas_widget = ui.create_canvas_widget()
        with contextlib.closing(canvas_widget):
            canvas_item = canvas_widget.canvas_item
            canvas_item.layout = CanvasItem.CanvasItemRowLayout()
            content = _TestCanvasItem()
            content.update_layout(Geometry.IntPoint(), Geometry.IntSize(width=100, height=30000))
            scroll_area = CanvasItem.ScrollAreaCanvasItem(content)
            scroll_bar = CanvasItem.ScrollBarCanvasItem(scroll_area)
            canvas_item.add_canvas_item(scroll_area)
            canvas_item.add_canvas_item(scroll_bar)
            canvas_item.update_layout(Geometry.IntPoint(x=0, y=0), Geometry.IntSize(width=100, height=500))
            # check assumptions
            self.assertEqual(scroll_bar.thumb_rect, Geometry.IntRect(origin=Geometry.IntPoint(x=0, y=0), size=Geometry.IntSize(width=16, height=32)))
            self.assertEqual(content.canvas_rect, Geometry.IntRect(origin=Geometry.IntPoint(x=0, y=0), size=Geometry.IntSize(width=100, height=30000)))
            # drag the thumb down as far as possible
            self.simulate_drag(canvas_widget, Geometry.IntPoint(x=90, y=8), Geometry.IntPoint(x=90, y=500))
            self.assertEqual(scroll_bar.thumb_rect, Geometry.IntRect(origin=Geometry.IntPoint(x=0, y=468), size=Geometry.IntSize(width=16, height=32)))
            self.assertEqual(content.canvas_rect, Geometry.IntRect(origin=Geometry.IntPoint(x=0, y=0), size=Geometry.IntSize(width=100, height=30000)))
            self.assertEqual(Geometry.IntPoint(x=0, y=-29500), scroll_area.content_origin)
            self.assertEqual(Geometry.IntSize(width=100, height=30000), scroll_area.content_size)

    def test_resizing_scroll_area_with_scroll_bar_adjusts_thumb_rect(self) -> None:
        # setup canvas
        ui = TestUI.UserInterface()
        canvas_widget = ui.create_canvas_widget()
        with contextlib.closing(canvas_widget):
            canvas_item = canvas_widget.canvas_item
            canvas_item.layout = CanvasItem.CanvasItemRowLayout()
            content = _TestCanvasItem()
            content.update_layout(Geometry.IntPoint(), Geometry.IntSize(width=100, height=1000))
            scroll_area = CanvasItem.ScrollAreaCanvasItem(content)
            scroll_bar = CanvasItem.ScrollBarCanvasItem(scroll_area)
            canvas_item.add_canvas_item(scroll_area)
            canvas_item.add_canvas_item(scroll_bar)
            canvas_item.update_layout(Geometry.IntPoint(x=0, y=0), Geometry.IntSize(width=100, height=500))
            # check assumptions
            self.assertEqual(scroll_bar.thumb_rect, Geometry.IntRect(origin=Geometry.IntPoint(x=0, y=0), size=Geometry.IntSize(width=16, height=250)))
            self.assertEqual(content.canvas_rect, Geometry.IntRect(origin=Geometry.IntPoint(x=0, y=0), size=Geometry.IntSize(width=100, height=1000)))
            # resize the canvas item
            canvas_item.size_changed(100, 750)
            canvas_item.refresh_layout_immediate()
            self.assertEqual(scroll_bar.thumb_rect, Geometry.IntRect(origin=Geometry.IntPoint(x=0, y=0), size=Geometry.IntSize(width=16, height=int(750 * 0.75))))
            self.assertEqual(content.canvas_rect, Geometry.IntRect(origin=Geometry.IntPoint(x=0, y=0), size=Geometry.IntSize(width=100, height=1000)))

    def test_resizing_scroll_area_with_scroll_bar_adjusts_thumb_rect_when_canvas_is_offset_already(self) -> None:
        # setup canvas
        ui = TestUI.UserInterface()
        canvas_widget = ui.create_canvas_widget()
        with contextlib.closing(canvas_widget):
            canvas_item = canvas_widget.canvas_item
            canvas_item.layout = CanvasItem.CanvasItemRowLayout()
            content = _TestCanvasItem()
            content.update_layout(Geometry.IntPoint(), Geometry.IntSize(width=100, height=1000))
            scroll_area = CanvasItem.ScrollAreaCanvasItem(content)
            scroll_bar = CanvasItem.ScrollBarCanvasItem(scroll_area)
            canvas_item.add_canvas_item(scroll_area)
            canvas_item.add_canvas_item(scroll_bar)
            canvas_item.update_layout(Geometry.IntPoint(x=0, y=0), Geometry.IntSize(width=100, height=500))
            scroll_area.update_content_origin(Geometry.IntPoint(x=0, y=-500))
            # check assumptions
            self.assertEqual(scroll_bar.thumb_rect, Geometry.IntRect(origin=Geometry.IntPoint(x=0, y=250), size=Geometry.IntSize(width=16, height=250)))
            self.assertEqual(content.canvas_rect, Geometry.IntRect(origin=Geometry.IntPoint(x=0, y=0), size=Geometry.IntSize(width=100, height=1000)))
            self.assertEqual(Geometry.IntPoint(x=0, y=-500), scroll_area.content_origin)
            self.assertEqual(Geometry.IntSize(width=100, height=1000), scroll_area.content_size)
            # resize the canvas item
            canvas_item.size_changed(100, 750)
            canvas_item.refresh_layout_immediate()
            self.assertEqual(scroll_bar.thumb_rect, Geometry.IntRect(origin=Geometry.IntPoint(x=0, y=750 - int(750 * 0.75)), size=Geometry.IntSize(width=16, height=int(750 * 0.75))))
            self.assertEqual(content.canvas_rect, Geometry.IntRect(origin=Geometry.IntPoint(x=0, y=0), size=Geometry.IntSize(width=100, height=1000)))
            self.assertEqual(Geometry.IntPoint(x=0, y=-250), scroll_area.content_origin)
            self.assertEqual(Geometry.IntSize(width=100, height=1000), scroll_area.content_size)

    def test_resizing_scroll_area_content_with_adjusts_thumb_rect(self) -> None:
        # setup canvas
        canvas_item = CanvasItem.CanvasItemComposition()
        canvas_item.layout = CanvasItem.CanvasItemRowLayout()
        content = _TestCanvasItem()
        content.update_layout(Geometry.IntPoint(), Geometry.IntSize(width=100, height=1000))
        scroll_area = CanvasItem.ScrollAreaCanvasItem(content)
        scroll_bar = CanvasItem.ScrollBarCanvasItem(scroll_area)
        canvas_item.add_canvas_item(scroll_area)
        canvas_item.add_canvas_item(scroll_bar)
        canvas_item.update_layout(Geometry.IntPoint(x=0, y=0), Geometry.IntSize(width=100, height=500))
        # check assumptions
        self.assertEqual(scroll_bar.thumb_rect, Geometry.IntRect(origin=Geometry.IntPoint(x=0, y=0), size=Geometry.IntSize(width=16, height=250)))
        self.assertEqual(content.canvas_rect, Geometry.IntRect(origin=Geometry.IntPoint(x=0, y=0), size=Geometry.IntSize(width=100, height=1000)))
        # resize the content. make sure the thumb_rect is correct.
        content.update_layout(Geometry.IntPoint(x=0, y=0), Geometry.IntSize(width=100, height=750))
        self.assertEqual(scroll_bar.thumb_rect, Geometry.IntRect(origin=Geometry.IntPoint(x=0, y=0), size=Geometry.IntSize(width=16, height=int(500*2.0/3))))
        self.assertEqual(content.canvas_rect, Geometry.IntRect(origin=Geometry.IntPoint(x=0, y=0), size=Geometry.IntSize(width=100, height=750)))

    def test_resizing_scroll_area_content_with_scroll_bar_adjusts_content_position(self) -> None:
        # setup canvas
        canvas_item = CanvasItem.CanvasItemComposition()
        canvas_item.layout = CanvasItem.CanvasItemRowLayout()
        content = _TestCanvasItem()
        content.update_layout(Geometry.IntPoint(), Geometry.IntSize(width=100, height=1000))
        scroll_area = CanvasItem.ScrollAreaCanvasItem(content)
        scroll_bar = CanvasItem.ScrollBarCanvasItem(scroll_area)
        canvas_item.add_canvas_item(scroll_area)
        canvas_item.add_canvas_item(scroll_bar)
        canvas_item.update_layout(Geometry.IntPoint(x=0, y=0), Geometry.IntSize(width=100, height=500))
        scroll_area.update_content_origin(Geometry.IntPoint(x=0, y=-500))
        # check assumptions
        self.assertEqual(scroll_bar.thumb_rect, Geometry.IntRect(origin=Geometry.IntPoint(x=0, y=250), size=Geometry.IntSize(width=16, height=250)))
        self.assertEqual(content.canvas_rect, Geometry.IntRect(origin=Geometry.IntPoint(x=0, y=0), size=Geometry.IntSize(width=100, height=1000)))
        self.assertEqual(Geometry.IntPoint(x=0, y=-500), scroll_area.content_origin)
        self.assertEqual(Geometry.IntSize(width=100, height=1000), scroll_area.content_size)
        # resize the content. make sure that it will not let the origin be wrong.
        content.update_layout(Geometry.IntPoint(x=0, y=0), Geometry.IntSize(width=100, height=750))
        self.assertEqual(scroll_bar.thumb_rect, Geometry.IntRect(origin=Geometry.IntPoint(x=0, y=int(500*1.0/3+0.5)), size=Geometry.IntSize(width=16, height=int(500*2.0/3))))
        self.assertEqual(content.canvas_rect, Geometry.IntRect(origin=Geometry.IntPoint(x=0, y=0), size=Geometry.IntSize(width=100, height=750)))
        self.assertEqual(Geometry.IntPoint(x=0, y=-250), scroll_area.content_origin)
        self.assertEqual(Geometry.IntSize(width=100, height=750), scroll_area.content_size)

    def test_scroll_area_scrolled_to_end_stays_at_end_when_content_grows(self) -> None:
        content = _TestCanvasItem()
        content.update_layout(Geometry.IntPoint(), Geometry.IntSize(width=100, height=1000))
        scroll_area = CanvasItem.ScrollAreaCanvasItem(content)
        scroll_area.update_layout(Geometry.IntPoint(), Geometry.IntSize(width=100, height=500))
        scroll_area.scroll_to_end()
        content.update_layout(Geometry.IntPoint(), Geometry.IntSize(width=100, height=1500))
        self.assertEqual(Geometry.IntPoint(x=0, y=-1000), scroll_area.content_origin)

    def test_scroll_area_scrolled_to_end_stays_at_end_when_it_shrinks(self) -> None:
        content = _TestCanvasItem()
        content.update_layout(Geometry.IntPoint(), Geometry.IntSize(width=100, height=1000))
        scroll_area = CanvasItem.ScrollAreaCanvasItem(content)
        scroll_area.update_layout(Geometry.IntPoint(), Geometry.IntSize(width=100, height=500))
        scroll_area.scroll_to_end()
        scroll_area.update_layout(Geometry.IntPoint(), Geometry.IntSize(width=100, height=400))
        self.assertEqual(Geometry.IntPoint(x=0, y=-600), scroll_area.content_origin)

    def test_scroll_area_stops_following_the_end_when_scrolled_elsewhere(self) -> None:
        content = _TestCanvasItem()
        content.update_layout(Geometry.IntPoint(), Geometry.IntSize(width=100, height=1000))
        scroll_area = CanvasItem.ScrollAreaCanvasItem(content)
        scroll_area.update_layout(Geometry.IntPoint(), Geometry.IntSize(width=100, height=500))
        scroll_area.scroll_to_end()
        scroll_area.update_content_origin(Geometry.IntPoint(x=0, y=-100))
        content.update_layout(Geometry.IntPoint(), Geometry.IntSize(width=100, height=1500))
        self.assertEqual(Geometry.IntPoint(x=0, y=-100), scroll_area.content_origin)

    def test_removing_item_from_layout_causes_container_to_relayout(self) -> None:
        ui = TestUI.UserInterface()
        canvas_widget = ui.create_canvas_widget()
        with contextlib.closing(canvas_widget):
            canvas_item = canvas_widget.canvas_item
            canvas_item.layout = CanvasItem.CanvasItemColumnLayout()
            empty1 = CanvasItem.EmptyCanvasItem()
            empty2 = CanvasItem.EmptyCanvasItem()
            empty2.update_sizing(empty2.sizing.with_fixed_height(40))
            canvas_item.add_canvas_item(empty1)
            canvas_item.add_canvas_item(empty2)
            canvas_item.update_layout(Geometry.IntPoint(x=0, y=0), Geometry.IntSize(width=100, height=100))
            # check assumptions
            empty1_canvas_bounds = empty1.canvas_bounds or Geometry.IntRect.empty_rect()
            empty2_canvas_bounds = empty2.canvas_bounds or Geometry.IntRect.empty_rect()
            self.assertEqual(empty1_canvas_bounds.height, 60)
            self.assertEqual(empty2_canvas_bounds.height, 40)
            # remove 2nd canvas item
            canvas_item.remove_canvas_item(empty2)
            # check that column was laid out again
            canvas_item.refresh_layout_immediate()
            empty1_canvas_bounds = empty1.canvas_bounds or Geometry.IntRect.empty_rect()
            self.assertEqual(empty1_canvas_bounds.height, 100)

    def test_removing_item_from_collapsible_layout_that_gets_resized_causes_container_to_relayout(self) -> None:
        ui = TestUI.UserInterface()
        canvas_widget = ui.create_canvas_widget()
        with contextlib.closing(canvas_widget):
            canvas_item = canvas_widget.canvas_item
            canvas_item.layout = CanvasItem.CanvasItemColumnLayout()
            empty1 = CanvasItem.EmptyCanvasItem()
            row = CanvasItem.CanvasItemComposition()
            row.update_sizing(row.sizing.with_collapsible(True))
            row.layout = CanvasItem.CanvasItemRowLayout()
            empty2 = CanvasItem.EmptyCanvasItem()
            empty2.update_sizing(empty2.sizing.with_fixed_height(40))
            canvas_item.add_canvas_item(empty1)
            row.add_canvas_item(empty2)
            canvas_item.add_canvas_item(row)
            canvas_item.update_layout(Geometry.IntPoint(x=0, y=0), Geometry.IntSize(width=100, height=100))
            # check assumptions
            empty1_canvas_bounds = empty1.canvas_bounds or Geometry.IntRect.empty_rect()
            empty2_canvas_bounds = empty2.canvas_bounds or Geometry.IntRect.empty_rect()
            row_canvas_bounds = row.canvas_bounds or Geometry.IntRect.empty_rect()
            self.assertEqual(empty1_canvas_bounds.height, 60)
            self.assertEqual(row_canvas_bounds.height, 40)
            self.assertEqual(empty2_canvas_bounds.height, 40)
            # remove 2nd canvas item
            row.remove_canvas_item(empty2)
            # check that column was laid out again
            canvas_item.refresh_layout_immediate()
            empty1_canvas_bounds = empty1.canvas_bounds or Geometry.IntRect.empty_rect()
            row_canvas_bounds = row.canvas_bounds or Geometry.IntRect.empty_rect()
            self.assertEqual(empty1_canvas_bounds.height, 100)
            self.assertEqual(row_canvas_bounds.height, 0)

    def test_preferred_size_in_overlap_does_not_limit_sibling_sizes(self) -> None:
        ui = TestUI.UserInterface()
        canvas_widget = ui.create_canvas_widget()
        with contextlib.closing(canvas_widget):
            canvas_item = canvas_widget.canvas_item
            container = CanvasItem.CanvasItemComposition()  # overlap layout
            item1 = CanvasItem.CanvasItemComposition()
            item2 = CanvasItem.CanvasItemComposition()
            row = CanvasItem.CanvasItemComposition()
            row.layout = CanvasItem.CanvasItemRowLayout()
            column = CanvasItem.CanvasItemComposition()
            column.layout = CanvasItem.CanvasItemColumnLayout()
            row.add_stretch()
            row.add_spacing(8)
            column.add_stretch()
            column.add_canvas_item(row)
            column.add_spacing(8)
            item1.add_canvas_item(column)
            container.add_canvas_item(item1)
            container.add_canvas_item(item2)
            canvas_item.layout = CanvasItem.CanvasItemColumnLayout()
            canvas_item.add_canvas_item(container)
            canvas_item.add_stretch()
            canvas_item.update_layout(Geometry.IntPoint(x=0, y=0), Geometry.IntSize(width=100, height=100))
            # check that items use full container (due to item2 not having preferred size)
            self.assertIsNone(container.layout.get_sizing(container.canvas_items).preferred_height)
            canvas_size1 = item1.canvas_size or Geometry.IntSize()
            canvas_size2 = item2.canvas_size or Geometry.IntSize()
            self.assertEqual(canvas_size1.width, 100)
            self.assertEqual(canvas_size1.height, 50)  # vertical is shared evenly between item1 and stretch
            self.assertEqual(canvas_size2.width, 100)
            self.assertEqual(canvas_size2.height, 50)  # vertical is shared evenly between item2 and stretch

    def test_preferred_width_in_column_does_not_limit_sibling_sizes(self) -> None:
        ui = TestUI.UserInterface()
        canvas_widget = ui.create_canvas_widget()
        with contextlib.closing(canvas_widget):
            canvas_item = canvas_widget.canvas_item
            container = CanvasItem.CanvasItemComposition()  # column layout
            container.layout = CanvasItem.CanvasItemColumnLayout()
            item1 = CanvasItem.CanvasItemComposition()
            item2 = CanvasItem.CanvasItemComposition()
            row = CanvasItem.CanvasItemComposition()
            row.layout = CanvasItem.CanvasItemRowLayout()
            row.add_stretch()
            row.add_spacing(8)
            item1.add_canvas_item(row)
            container.add_canvas_item(item1)
            container.add_canvas_item(item2)
            canvas_item.layout = CanvasItem.CanvasItemRowLayout()
            canvas_item.add_canvas_item(container)
            canvas_item.add_stretch()
            canvas_item.update_layout(Geometry.IntPoint(x=0, y=0), Geometry.IntSize(width=100, height=100))
            # check that items use full container width (due to item2 not having preferred width)
            self.assertIsNone(container.layout.get_sizing(container.canvas_items).preferred_width)
            canvas_size1 = item1.canvas_size or Geometry.IntSize()
            canvas_size2 = item2.canvas_size or Geometry.IntSize()
            self.assertEqual(canvas_size1.width, 50)
            self.assertEqual(canvas_size1.height, 50)  # vertical is shared evenly between item1 and stretch
            self.assertEqual(canvas_size2.width, 50)
            self.assertEqual(canvas_size2.height, 50)  # vertical is shared evenly between item2 and stretch

    def test_preferred_height_in_row_does_not_limit_sibling_sizes(self) -> None:
        ui = TestUI.UserInterface()
        canvas_widget = ui.create_canvas_widget()
        with contextlib.closing(canvas_widget):
            canvas_item = canvas_widget.canvas_item
            container = CanvasItem.CanvasItemComposition()  # row layout
            container.layout = CanvasItem.CanvasItemRowLayout()
            item1 = CanvasItem.CanvasItemComposition()
            item2 = CanvasItem.CanvasItemComposition()
            column = CanvasItem.CanvasItemComposition()
            column.layout = CanvasItem.CanvasItemColumnLayout()
            column.add_stretch()
            column.add_spacing(8)
            item1.add_canvas_item(column)
            container.add_canvas_item(item1)
            container.add_canvas_item(item2)
            canvas_item.layout = CanvasItem.CanvasItemColumnLayout()
            canvas_item.add_canvas_item(container)
            canvas_item.add_stretch()
            canvas_item.update_layout(Geometry.IntPoint(x=0, y=0), Geometry.IntSize(width=100, height=100))
            # check that items use full container width (due to item2 not having preferred width)
            self.assertIsNone(container.layout.get_sizing(container.canvas_items).preferred_width)
            canvas_size1 = item1.canvas_size or Geometry.IntSize()
            canvas_size2 = item2.canvas_size or Geometry.IntSize()
            self.assertEqual(canvas_size1.width, 50)
            self.assertEqual(canvas_size1.height, 50)  # vertical is shared evenly between item1 and stretch
            self.assertEqual(canvas_size2.width, 50)
            self.assertEqual(canvas_size2.height, 50)  # vertical is shared evenly between item2 and stretch

    def test_repaint_immediate_paints_child_layers_and_their_elements_too(self) -> None:
        outer_layer = CanvasItem.LayerCanvasItem()
        with contextlib.closing(outer_layer):
            inner_composition = CanvasItem.CanvasItemComposition()
            inner_layer = CanvasItem.LayerCanvasItem()
            test_canvas_item = _TestCanvasItem()
            outer_layer.add_canvas_item(inner_composition)
            inner_composition.add_canvas_item(inner_layer)
            inner_layer.add_canvas_item(test_canvas_item)
            outer_layer_repaint_count = outer_layer._repaint_count
            inner_layer_repaint_count = inner_layer._repaint_count
            test_canvas_item_repaint_count = test_canvas_item._repaint_count
            outer_layer.repaint_immediate(DrawingContext.DrawingContext(), Geometry.IntSize(100, 100))
            self.assertEqual(outer_layer_repaint_count + 1, outer_layer._repaint_count)
            self.assertEqual(inner_layer_repaint_count + 1, inner_layer._repaint_count)
            self.assertEqual(test_canvas_item_repaint_count + 1, test_canvas_item._repaint_count)

    def test_repaint_threaded_paints_child_layers_and_their_elements_too(self) -> None:
        CanvasItem._threaded_rendering_enabled = True
        outer_layer = CanvasItem.LayerCanvasItem()
        with contextlib.closing(outer_layer):
            inner_composition = CanvasItem.CanvasItemComposition()
            inner_layer = CanvasItem.LayerCanvasItem()
            test_canvas_item = _TestCanvasItem()
            outer_layer.add_canvas_item(inner_composition)
            inner_composition.add_canvas_item(inner_layer)
            inner_layer.add_canvas_item(test_canvas_item)
            # update the outer layer with the initial size. this will run immediately.
            outer_layer.update_layout_immediate(Geometry.IntPoint(), Geometry.IntSize(width=640, height=480))
            # wait for any thread repainting to finish
            time.sleep(0.05)
            # save the repaint counts
            outer_layer_repaint_count = outer_layer._repaint_count
            inner_layer_repaint_count = inner_layer._repaint_count
            test_canvas_item_repaint_count = test_canvas_item._repaint_count
            # update the canvas item and make sure everyone repaints
            test_canvas_item.update()
            # wait for any thread repainting to finish
            time.sleep(0.05)
            # check the repaint counts were all incremented
            self.assertEqual(outer_layer_repaint_count + 1, outer_layer._repaint_count)
            self.assertEqual(inner_layer_repaint_count + 1, inner_layer._repaint_count)
            self.assertEqual(test_canvas_item_repaint_count + 1, test_canvas_item._repaint_count)

    def test_update_during_repaint_triggers_another_repaint(self) -> None:
        CanvasItem._threaded_rendering_enabled = True
        outer_layer = CanvasItem.LayerCanvasItem()
        with contextlib.closing(outer_layer):
            test_canvas_item = _TestCanvasItem()
            test_canvas_item.repaint_delay = 0.1
            outer_layer.add_canvas_item(test_canvas_item)
            # update the outer layer with the initial size
            outer_layer.update_layout(Geometry.IntPoint(), Geometry.IntSize(width=640, height=480))
            # sleep a short time to allow thread to run
            time.sleep(test_canvas_item.repaint_delay / 2)
            test_canvas_item.update()
            start_time = time.perf_counter()
            while test_canvas_item._repaint_count < 2 and time.perf_counter() - start_time < test_canvas_item.repaint_delay * 10:
                time.sleep(0.01)
            self.assertEqual(2, test_canvas_item._repaint_count)

    def test_layer_repaint_keeps_newer_layout_from_container(self) -> None:
        CanvasItem._threaded_rendering_enabled = True
        container = CanvasItem.CanvasItemComposition()
        with contextlib.closing(container):
            layer = CanvasItem.LayerCanvasItem()
            layer.add_canvas_item(_TestCanvasItem())
            container.add_canvas_item(layer)
            container.update_layout(Geometry.IntPoint(), Geometry.IntSize(width=640, height=480))
            bounds_read = threading.Event()
            resume = threading.Event()
            follow_up_bounds_read = threading.Event()
            follow_up_sizes: typing.List[typing.Optional[Geometry.IntSize]] = list()

            def handle_repaint_bounds_read() -> None:
                bounds_read.set()
                resume.wait(5.0)

            def handle_follow_up_repaint_bounds_read() -> None:
                follow_up_sizes.append(layer.canvas_size)
                follow_up_bounds_read.set()

            # pause a repaint after it reads the layer's bounds, and lay the layer out at a new size meanwhile.
            layer._on_repaint_bounds_read = handle_repaint_bounds_read
            layer.update()
            self.assertTrue(bounds_read.wait(5.0))
            layer._on_repaint_bounds_read = handle_follow_up_repaint_bounds_read
            container.update_layout(Geometry.IntPoint(), Geometry.IntSize(width=320, height=240))
            resume.set()
            # the new layout queues another repaint, which runs once the paused repaint finishes.
            self.assertTrue(follow_up_bounds_read.wait(5.0))
            layer._on_repaint_bounds_read = None
            self.assertEqual(Geometry.IntSize(width=320, height=240), follow_up_sizes[0])

    def test_parent_canvas_item_triggers_only_one_layout_for_each_descendent(self) -> None:
        CanvasItem._threaded_rendering_enabled = True
        outer_layer = CanvasItem.LayerCanvasItem()
        with contextlib.closing(outer_layer):
            inner_composition = CanvasItem.CanvasItemComposition()
            inner_layer = CanvasItem.LayerCanvasItem()
            test_canvas_item = _TestCanvasItem()
            outer_layer.add_canvas_item(inner_composition)
            inner_composition.add_canvas_item(inner_layer)
            inner_layer.add_canvas_item(test_canvas_item)
            # update the outer layer with the initial size
            outer_layer.update_layout_immediate(Geometry.IntPoint(), Geometry.IntSize(width=640, height=480))
            # wait for any thread repainting to finish
            time.sleep(0.05)
            # save the layout counts
            outer_layer_layout_count = outer_layer._layout_count
            inner_composition_layout_count = inner_composition._layout_count
            inner_layer_layout_count = inner_layer._layout_count
            test_canvas_item_layout_count = test_canvas_item._layout_count
            # update the canvas item and make sure all descendents update layout once
            outer_layer.update_layout_immediate(Geometry.IntPoint(), Geometry.IntSize(width=720, height=540))
            # the size change just performed triggers _layout_changed on outer_layer and inner_layer (both
            # LayerCanvasItems), which queues a background repaint for each. wait for those to finish before
            # checking counts below, otherwise the background repaint's own composer tree can race with (and
            # double-count on top of) the synchronous immediate layout above.
            time.sleep(0.05)
            # check the repaint counts were all incremented
            self.assertEqual(outer_layer_layout_count + 1, outer_layer._layout_count)
            self.assertEqual(inner_composition_layout_count + 1, inner_composition._layout_count)
            self.assertEqual(inner_layer_layout_count + 1, inner_layer._layout_count)
            self.assertEqual(test_canvas_item_layout_count + 1, test_canvas_item._layout_count)

    def test_canvas_item_layout_does_not_trigger_parent_sibling_layouts(self) -> None:
        CanvasItem._threaded_rendering_enabled = True
        outer_layer = CanvasItem.LayerCanvasItem()
        # outer_layer.layout = CanvasItem.CanvasItemColumnLayout()
        with contextlib.closing(outer_layer):
            inner_composition = CanvasItem.CanvasItemComposition()
            inner_composition.layout = CanvasItem.CanvasItemRowLayout()
            test_canvas_item1 = _TestCanvasItem()
            inner_composition.add_canvas_item(test_canvas_item1)
            inner_composition2 = CanvasItem.CanvasItemComposition()
            inner_composition2.layout = CanvasItem.CanvasItemRowLayout()
            test_canvas_item2 = _TestCanvasItem()
            inner_composition2.add_canvas_item(test_canvas_item2)
            outer_layer.add_canvas_item(inner_composition)
            outer_layer.add_canvas_item(inner_composition2)
            # update the outer layer with the initial size
            outer_layer.update_layout_immediate(Geometry.IntPoint(), Geometry.IntSize(width=640, height=480))
            # wait for any thread repainting to finish
            time.sleep(0.05)
            # save the layout counts
            outer_layer_layout_count = outer_layer._layout_count
            inner_composition_layout_count = inner_composition._layout_count
            inner_composition2_layout_count = inner_composition2._layout_count
            test_canvas_item1_layout_count = test_canvas_item1._layout_count
            test_canvas_item2_layout_count = test_canvas_item2._layout_count
            # add a row and ensure only siblings are layed out
            test_canvas_item1a = _TestCanvasItem()
            inner_composition.add_canvas_item(test_canvas_item1a)
            # add_canvas_item triggers update() which, since outer_layer is a LayerCanvasItem, queues a
            # background repaint that lays out the same descendants using its own composer tree. wait for
            # that background repaint to finish before doing a synchronous immediate layout below, otherwise
            # the two composer trees can race on the shared canvas item layout state (_layout_count, etc.).
            time.sleep(0.05)
            outer_layer.update_layout_immediate(Geometry.IntPoint(), Geometry.IntSize(width=640, height=480))
            # wait for any thread repainting to finish
            time.sleep(0.05)
            # check the repaint counts were all incremented
            self.assertEqual(outer_layer_layout_count, outer_layer._layout_count)
            self.assertEqual(inner_composition_layout_count, inner_composition._layout_count)
            self.assertEqual(test_canvas_item1_layout_count + 1, test_canvas_item1._layout_count)
            self.assertEqual(inner_composition2_layout_count, inner_composition2._layout_count)
            self.assertEqual(test_canvas_item2_layout_count, test_canvas_item2._layout_count)

    def test_concurrent_remove_of_same_canvas_item_is_race_safe(self) -> None:
        # Regression test for a race in CanvasItemComposition's canvas item list. ThreadedCanvasItem
        # documents that its on_will_repaint callback (invoked on the background repaint thread) may
        # mutate the canvas item hierarchy. If another thread (main thread, another background actor,
        # etc.) removes the same canvas item at the same time, both removals used to race on the same
        # underlying list: the loser would crash with "ValueError: list.remove(x): x not in list" (or
        # double-close the canvas item, since both callers had already snapshotted the item as present).
        # Removal must be atomic and idempotent instead.
        composition = CanvasItem.CanvasItemComposition()
        close_counts: typing.Dict[int, int] = {}

        class _CountingCanvasItem(_TestCanvasItem):
            def close(self) -> None:
                close_counts[id(self)] = close_counts.get(id(self), 0) + 1
                super().close()

        item_to_remove = _CountingCanvasItem()
        composition.add_canvas_item(item_to_remove)
        composition.add_canvas_item(_TestCanvasItem())

        errors: typing.List[BaseException] = []
        barrier = threading.Barrier(2)

        def remove_it() -> None:
            try:
                barrier.wait(timeout=5)
                # both threads believe (correctly, at the time they read canvas_items) that the item
                # is still present, mirroring the on_will_repaint-vs-other-thread race.
                composition.remove_canvas_item(item_to_remove)
            except BaseException as e:
                errors.append(e)

        threads = [threading.Thread(target=remove_it) for _ in range(2)]
        # the winning thread will close item_to_remove from a thread other than its owner thread,
        # which is expected here (mirrors the real on_will_repaint background-thread scenario) and
        # intentionally triggers AbstractCanvasItem.close()'s informational cross-thread warning.
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            for t in threads:
                t.start()
            for t in threads:
                t.join(timeout=5)

        self.assertEqual([], errors)
        self.assertEqual(1, close_counts.get(id(item_to_remove), 0))
        self.assertEqual(1, composition.canvas_items_count)

    def test_remove_all_canvas_items_empties_composition(self) -> None:
        composition = CanvasItem.CanvasItemComposition()
        canvas_items = [composition.add_canvas_item(CanvasItem.EmptyCanvasItem()) for _ in range(3)]
        composition.remove_all_canvas_items()
        self.assertEqual(0, composition.canvas_items_count)
        self.assertEqual([None, None, None], [canvas_item.container for canvas_item in canvas_items])
        composition.close()

    def test_remove_all_canvas_items_repaints_once(self) -> None:
        composition = CanvasItem.CanvasItemComposition()
        for _ in range(3):
            composition.add_canvas_item(CanvasItem.EmptyCanvasItem())
        update_count = composition._update_count
        composition.remove_all_canvas_items()
        self.assertEqual(update_count + 1, composition._update_count)
        composition.close()

    def test_replace_canvas_items_repaints_once(self) -> None:
        composition = CanvasItem.CanvasItemComposition()
        for _ in range(3):
            composition.add_canvas_item(CanvasItem.EmptyCanvasItem())
        update_count = composition._update_count
        composition.replace_canvas_items([CanvasItem.EmptyCanvasItem(), CanvasItem.EmptyCanvasItem()])
        self.assertEqual(update_count + 1, composition._update_count)
        composition.close()

    def test_replace_canvas_item_keeps_position(self) -> None:
        composition = CanvasItem.CanvasItemComposition()
        first_canvas_item = composition.add_canvas_item(CanvasItem.EmptyCanvasItem())
        second_canvas_item = composition.add_canvas_item(CanvasItem.EmptyCanvasItem())
        third_canvas_item = composition.add_canvas_item(CanvasItem.EmptyCanvasItem())
        new_canvas_item = CanvasItem.EmptyCanvasItem()
        composition.replace_canvas_item(second_canvas_item, new_canvas_item)
        self.assertEqual([first_canvas_item, new_canvas_item, third_canvas_item], list(composition.canvas_items))
        self.assertIsNone(second_canvas_item.container)
        composition.close()

    def test_replace_canvas_item_repaints_once(self) -> None:
        composition = CanvasItem.CanvasItemComposition()
        composition.add_canvas_item(CanvasItem.EmptyCanvasItem())
        old_canvas_item = composition.add_canvas_item(CanvasItem.EmptyCanvasItem())
        update_count = composition._update_count
        composition.replace_canvas_item(old_canvas_item, CanvasItem.EmptyCanvasItem())
        self.assertEqual(update_count + 1, composition._update_count)
        composition.close()

    def test_remove_canvas_item_ignores_stale_index(self) -> None:
        # a caller may pass an index which an earlier change to the composition has made stale.
        composition = CanvasItem.CanvasItemComposition()
        first_canvas_item = composition.add_canvas_item(CanvasItem.EmptyCanvasItem())
        second_canvas_item = composition.add_canvas_item(CanvasItem.EmptyCanvasItem())
        third_canvas_item = composition.add_canvas_item(CanvasItem.EmptyCanvasItem())
        composition.remove_canvas_item(second_canvas_item, index=0)
        self.assertEqual([first_canvas_item, third_canvas_item], list(composition.canvas_items))
        composition.remove_canvas_item(third_canvas_item, index=5)
        self.assertEqual([first_canvas_item], list(composition.canvas_items))
        composition.close()

    def test_concurrent_parent_and_child_updates_do_not_deadlock(self) -> None:
        # Regression test for an AB-BA lock-order-inversion deadlock in AbstractCanvasItem's
        # batch-update mechanism. _end_batch_update used to call subclass hooks
        # (_batch_update_ended) and the update-propagation chain (_update -> _updated ->
        # container._update_child -> container.update()) while still holding its own
        # __update_lock. A composition whose _batch_update_ended pushes an update into a child
        # (exactly what GridFlowCanvasItem._batch_update_ended does to refresh selection state)
        # acquires parent-lock-then-child-lock; meanwhile a child's own update finishing and
        # propagating up to its container acquires child-lock-then-parent-lock. When those two
        # directions run concurrently on separate threads, they can deadlock: one thread holds
        # the parent's lock waiting for the child's, while the other holds the child's lock
        # waiting for the parent's.
        class CascadingParentCanvasItem(CanvasItem.CanvasItemComposition):
            def __init__(self, child: CanvasItem.AbstractCanvasItem) -> None:
                super().__init__()
                self.__child = child
                self.__needs_child_update = False

            def request_child_update(self) -> None:
                self.__needs_child_update = True

            def _batch_update_ended(self) -> None:
                # mirrors GridFlowCanvasItem._batch_update_ended calling into a child's update,
                # guarded the same way (a "needs update" flag cleared once handled) so this
                # terminates instead of ping-ponging forever when the child's own update
                # propagates back up to the parent (container._update_child -> parent.update()).
                if self.__needs_child_update:
                    self.__needs_child_update = False
                    self.__child.update()

        child = _TestCanvasItem()
        parent = CascadingParentCanvasItem(child)
        parent.add_canvas_item(child)

        with contextlib.closing(parent):
            stop_event = threading.Event()
            errors: typing.List[BaseException] = list()

            def hammer_parent() -> None:
                try:
                    while not stop_event.is_set():
                        parent.request_child_update()
                        parent.update()
                except BaseException as e:
                    errors.append(e)

            def hammer_child() -> None:
                try:
                    while not stop_event.is_set():
                        child.update()
                except BaseException as e:
                    errors.append(e)

            parent_thread = threading.Thread(target=hammer_parent, daemon=True)
            child_thread = threading.Thread(target=hammer_child, daemon=True)
            parent_thread.start()
            child_thread.start()
            time.sleep(1.0)
            stop_event.set()
            parent_thread.join(timeout=5.0)
            child_thread.join(timeout=5.0)
            self.assertFalse(parent_thread.is_alive(), "deadlock detected: parent update thread did not finish")
            self.assertFalse(child_thread.is_alive(), "deadlock detected: child update thread did not finish")
            self.assertEqual(list(), errors)

    def test_canvas_item_layout_triggers_container_layout_if_autosized(self) -> None:
        outer_composition = CanvasItem.CanvasItemComposition()
        outer_composition.layout = CanvasItem.CanvasItemColumnLayout()
        with contextlib.closing(outer_composition):
            inner_row = CanvasItem.CanvasItemComposition()
            inner_row.layout = CanvasItem.CanvasItemRowLayout()
            inner_composition = CanvasItem.CanvasItemComposition()
            inner_composition.layout = CanvasItem.CanvasItemColumnLayout()
            inner_composition.add_canvas_item(inner_row)
            outer_composition.add_stretch()
            outer_composition.add_canvas_item(inner_composition)
            outer_composition.update_layout(Geometry.IntPoint(), Geometry.IntSize(width=640, height=480))
            # any change that causes refresh_layout should fully modify the layout up and down the hierarchy.
            inner_row.add_canvas_item(inner_composition.layout.create_spacing_item(10))  # an item with height=10
            canvas_size = inner_composition.canvas_size or Geometry.IntSize()
            inner_composition_height = canvas_size.height
            # nothing should change with a layout from the top which doesn't change the root size.
            outer_composition.update_layout(Geometry.IntPoint(), Geometry.IntSize(width=640, height=480))
            self.assertEqual(inner_composition_height, canvas_size.height)

    def test_layout_intrinsic_and_constrained_within_container(self) -> None:
        # tests layout with labels with intrinsic width and fixed width and stretch within a container.
        column = CanvasItem.CanvasItemComposition()
        column.layout = CanvasItem.CanvasItemColumnLayout()
        with contextlib.closing(column):
            row = CanvasItem.CanvasItemComposition()
            row.layout = CanvasItem.CanvasItemRowLayout()
            fm = TestUI.make_font_metrics_for_tests()
            label1 = CanvasItem.TextCanvasItem(text="M")
            label1.size_to_content(fm.get_font_metrics)
            label2 = CanvasItem.TextCanvasItem(text="M")
            label2.size_to_content(fm.get_font_metrics)
            label2.update_sizing(label1.sizing.with_fixed_width(30))
            label3 = CanvasItem.TextCanvasItem(text="M")
            label3.size_to_content(fm.get_font_metrics)
            label4 = CanvasItem.TextCanvasItem(text="M")
            label4.size_to_content(fm.get_font_metrics)
            label4.update_sizing(label3.sizing.with_fixed_width(40))
            label5 = CanvasItem.TextCanvasItem(text="M")
            label5.size_to_content(fm.get_font_metrics)
            label6 = CanvasItem.TextCanvasItem(text="M")
            label6.size_to_content(fm.get_font_metrics)
            row.add_canvas_item(label1)
            row.add_canvas_item(label2)
            row.add_canvas_item(label3)
            row.add_canvas_item(label4)
            row.add_canvas_item(label5)
            row.add_stretch()
            row.add_canvas_item(label6)
            column.add_canvas_item(row)
            column.update_layout(Geometry.IntPoint(), Geometry.IntSize(width=200, height=20))
            expected_rects = [
                Geometry.IntRect.from_tlhw(0, 0, 21, 18),
                Geometry.IntRect.from_tlhw(0, 18, 21, 30),
                Geometry.IntRect.from_tlhw(0, 48, 21, 18),
                Geometry.IntRect.from_tlhw(0, 66, 21, 40),
                Geometry.IntRect.from_tlhw(0, 106, 21, 18),
                Geometry.IntRect.from_tlhw(10, 124, 0, 58),
                Geometry.IntRect.from_tlhw(0, 182, 21, 18),
            ]
            for canvas_item, expected_rect in zip(row.canvas_items, expected_rects):
                self.assertEqual(canvas_item.canvas_rect, expected_rect)

    def test_alignment_within_column_row_is_left_top(self) -> None:
        # tests that the alignment of items within a row and column is left and top aligned by default.
        column = CanvasItem.CanvasItemComposition()
        column.layout = CanvasItem.CanvasItemColumnLayout()
        column.layout.alignment = "start"
        with contextlib.closing(column):
            label1 = CanvasItem.TextCanvasItem(text="M")
            label1.update_sizing(label1.sizing.with_fixed_size(Geometry.IntSize(width=30, height=30)))
            label2 = CanvasItem.TextCanvasItem(text="M")
            label2.update_sizing(label2.sizing.with_fixed_size(Geometry.IntSize(width=40, height=30)))
            column.add_canvas_item(label1)
            column.add_canvas_item(label2)
            column.add_stretch()
            column.update_layout(Geometry.IntPoint(), Geometry.IntSize(width=40, height=100))
            for canvas_item in column.canvas_items:
                canvas_rect = canvas_item.canvas_rect
                assert canvas_rect
                self.assertEqual(0, canvas_rect.left)
            column.layout.alignment = "end"
            column.update()
            column.update_layout(Geometry.IntPoint(), Geometry.IntSize(width=40, height=100))
            for canvas_item in column.canvas_items:
                canvas_rect = canvas_item.canvas_rect
                assert canvas_rect
                self.assertEqual(40, canvas_rect.right)
            column.layout.alignment = None
            column.update()
            column.update_layout(Geometry.IntPoint(), Geometry.IntSize(width=40, height=100))
            for canvas_item in column.canvas_items:
                canvas_rect = canvas_item.canvas_rect
                assert canvas_rect
                self.assertEqual(20, canvas_rect.center.x)

    def test_composer_cache_gives_items_of_different_types_with_equal_keys_their_own_values(self) -> None:
        class SquareCacheItem:
            def key(self) -> int:
                return 3

            def calculate(self) -> int:
                return 9

        class CubeCacheItem:
            def key(self) -> int:
                return 3

            def calculate(self) -> int:
                return 27

        composer_cache = CanvasItem.ComposerCache()
        square_cache_value = composer_cache.get_cache_value(SquareCacheItem())
        cube_cache_value = composer_cache.get_cache_value(CubeCacheItem())
        self.assertEqual((9, 27), (square_cache_value.value, cube_cache_value.value))

    def test_color_overlay_is_blended_over_a_translucent_background(self) -> None:
        # a white overlay at half alpha over a half transparent blue background.
        self.assertEqual("rgba(170, 170, 255, 0.751)", CanvasItem.blend_color_overlay("#0000ff80", "#ffffff", 0.5))


if __name__ == '__main__':
    logging.getLogger().setLevel(logging.DEBUG)
    unittest.main()
