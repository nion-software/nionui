"""
    Grid of thumbnails.

    TODO: GridCanvasItem should handle dragging multiple items
    TODO: GridCanvasItem should handle keyboard navigation
    TODO: GridCanvasItem should allow drag selection to select multiple
"""
from __future__ import annotations

# standard libraries
import enum

# third party libraries
# none

# local libraries
import functools
import typing

from nion.ui import CanvasItem
from nion.ui import GridFlowCanvasItem
from nion.ui import UserInterface
from nion.utils import Geometry
from nion.utils import Selection

if typing.TYPE_CHECKING:
    from nion.ui import DrawingContext
    from nion.utils import ListModel


class Direction(enum.Enum):
    """Enumeration to specify row first or column first layout."""
    Row = 0
    Column = 1


class GridCanvasItemDelegate(typing.Protocol):
    # items: see https://github.com/python/mypy/issues/4125
    # items: typing.Sequence[typing.Any]

    @property
    def items(self) -> typing.Sequence[typing.Any]:
        raise NotImplementedError()

    @items.setter
    def items(self, value: typing.Sequence[typing.Any]) -> None:
        raise NotImplementedError()

    @property
    def item_count(self) -> int: raise NotImplementedError()

    def paint_item(self, drawing_context: DrawingContext.DrawingContext, item: typing.Any, rect: Geometry.IntRect, is_selected: bool) -> None:
        return  # required to avoid being recognized as abstract by mypy

    def item_tool_tip(self, index: int) -> typing.Optional[str]:
        return None

    def context_menu_event(self, index: typing.Optional[int], x: int, y: int, gx: int, gy: int) -> bool:
        return False

    def delete_pressed(self) -> None:
        return  # required to avoid being recognized as abstract by mypy

    def key_pressed(self, key: UserInterface.Key) -> bool:
        return False

    def mouse_double_clicked(self, mouse_index: int, x: int, y: int, modifiers: UserInterface.KeyboardModifiers) -> bool:
        return False

    def drag_started(self, index: int, x: int, y: int, modifiers: UserInterface.KeyboardModifiers) -> None:
        return  # required to avoid being recognized as abstract by mypy


class GridCanvasItemComposer(CanvasItem.BaseComposer):
    def __init__(self,
                 canvas_item: CanvasItem.AbstractCanvasItem,
                 layout_sizing: CanvasItem.Sizing,
                 composer_cache: CanvasItem.ComposerCache,
                 delegate: GridCanvasItemDelegate,
                 direction: Direction,
                 wrap: bool,
                 selection: Selection.IndexedSelection,
                 focused: bool) -> None:
        super().__init__(canvas_item, layout_sizing, composer_cache)
        self.__delegate = delegate
        self.__direction = direction
        self.__wrap = wrap
        self.__selection = selection
        self.__focused = focused

    def _adjust_canvas_bounds(self, canvas_bounds: Geometry.IntRect) -> Geometry.IntRect:
        canvas_size = canvas_bounds.size
        item_count = self.__delegate.item_count
        direction = self.__direction
        wrap = self.__wrap
        # update the layout based on the current canvas size
        item_size = GridCanvasItem.calculate_item_size(canvas_size, wrap, direction)
        if direction == Direction.Row:
            items_per_row = max(1, int(canvas_size.width / item_size.width) if wrap else item_count)
            item_rows = max((item_count + items_per_row - 1) // items_per_row, 1)
            width = canvas_size.width if wrap else item_count * item_size.width
            canvas_size = Geometry.IntSize(height=item_rows * item_size.height, width=width)
        else:
            items_per_column = max(1, int(canvas_size.height / item_size.height) if wrap else item_count)
            item_columns = max((item_count + items_per_column - 1) // items_per_column, 1)
            height = canvas_size.height if wrap else item_count * item_size.height
            canvas_size = Geometry.IntSize(height=height, width=item_columns * item_size.width)
        return Geometry.IntRect(canvas_bounds.origin, canvas_size)

    def _repaint_visible(self, drawing_context: DrawingContext.DrawingContext, canvas_rect: Geometry.IntRect, visible_rect: Geometry.IntRect, composer_cache: CanvasItem.ComposerCache) -> None:
        canvas_size = canvas_rect.size
        # the visible rect arrives in the coordinate space of the canvas rect; the cells below are laid out and drawn
        # relative to the top left of the grid, so move it into the grid's own coordinate space. within a scroll area
        # the canvas rect covers every cell, so only the visible rect says which cells are worth painting.
        visible_rect = visible_rect - canvas_rect.origin
        delegate = self.__delegate
        wrap = self.__wrap
        direction = self.__direction
        selection = self.__selection
        focused = self.__focused
        if canvas_size.height > 0 and canvas_size.width > 0:
            item_size = self.__calculate_item_size(canvas_size)
            items = delegate.items if delegate else list()
            item_count = len(items)
            items_per_row = max(1, int(canvas_size.width / item_size.width) if wrap else item_count)
            items_per_column = max(1, int(canvas_size.height / item_size.height) if wrap else item_count)

            with drawing_context.saver():
                drawing_context.translate(canvas_rect.left, canvas_rect.top)
                # the rows and columns worth painting are the ones the visible rect touches: the one holding its
                # top (left) edge through the one holding its last visible pixel. a visible rect that starts above
                # or left of the grid gives a negative first row or column, which is clamped away here.
                top_visible_row = max(0, visible_rect.top // item_size.height)
                bottom_visible_row = (visible_rect.bottom - 1) // item_size.height
                left_visible_column = max(0, visible_rect.left // item_size.width)
                right_visible_column = (visible_rect.right - 1) // item_size.width
                # the grid is only so many items across the direction it wraps in; a column (row) past that one
                # holds the next row's (column's) first item, which would then be painted twice.
                if direction == Direction.Row:
                    right_visible_column = min(right_visible_column, items_per_row - 1)
                else:
                    bottom_visible_row = min(bottom_visible_row, items_per_column - 1)
                for row in range(top_visible_row, bottom_visible_row + 1):
                    for column in range(left_visible_column, right_visible_column + 1):
                        if direction == Direction.Row:
                            index = row * items_per_row + column
                        else:
                            index = row + column * items_per_column
                        if 0 <= index < item_count:
                            rect = Geometry.IntRect(origin=Geometry.IntPoint(y=row * item_size.height, x=column * item_size.width),
                                                    size=Geometry.IntSize(width=item_size.width, height=item_size.height))
                            if rect.intersects_rect(visible_rect):
                                is_selected = selection.contains(index)
                                if is_selected:
                                    with drawing_context.saver():
                                        drawing_context.begin_path()
                                        drawing_context.rect(rect.left, rect.top, rect.width, rect.height)
                                        drawing_context.fill_style = "#3875D6" if focused else "#BBB"
                                        drawing_context.fill()
                                delegate.paint_item(drawing_context, items[index], rect, is_selected)

    def __calculate_item_size(self, canvas_size: Geometry.IntSize) -> Geometry.IntSize:
        direction = self.__direction
        wrap = self.__wrap
        item_size = GridCanvasItem.calculate_item_size(canvas_size, wrap, direction)
        return item_size if item_size else Geometry.IntSize()


class GridCanvasItem(CanvasItem.AbstractCanvasItem):
    """
    Takes a delegate that supports the following properties, methods, and optional methods:

    Properties:
        item_count: the number of items to be displayed

    Methods:
        paint_item(drawing_context, index, rect, is_selected): paint the cell for index at the position

    Optional methods:
        content_menu_event(index, x, y, gx, gy): called when user wants context menu for given index
        key_pressed(key): called when user presses a key
        delete_pressed(): called when user presses delete key
        drag_started(index, x, y, modifiers): called when user begins drag with given index
    """

    def __init__(self, delegate: GridCanvasItemDelegate, selection: Selection.IndexedSelection,
                 direction: Direction = Direction.Row, wrap: bool = True) -> None:
        super().__init__()
        # store parameters
        self.__delegate: typing.Optional[GridCanvasItemDelegate] = delegate
        self.__selection = selection
        self.__selection_changed_listener = self.__selection.changed_event.listen(self.update)
        # configure super
        self.wants_mouse_events = True
        self.focusable = True
        # internal variables
        self.__mouse_pressed = False
        self.__mouse_pressed_for_dragging = False
        self.__mouse_index: typing.Optional[int] = None
        self.__mouse_position: typing.Optional[Geometry.IntPoint] = None
        self.__mouse_dragging = False
        self.__direction = direction
        self.__wrap = wrap

    def close(self) -> None:
        self.__selection_changed_listener.close()
        self.__selection_changed_listener = typing.cast(typing.Any, None)
        super().close()

    def detach_delegate(self) -> None:
        self.__delegate = None

    @property
    def direction(self) -> Direction:
        return self.__direction

    @direction.setter
    def direction(self, value: Direction) -> None:
        self.__direction = value
        self.update()

    @property
    def wrap(self) -> bool:
        return self.__wrap

    def set_wrap(self, value: bool, canvas_size: Geometry.IntSize) -> None:
        self._set_canvas_origin(Geometry.IntPoint())
        self._set_canvas_size(canvas_size)
        self.__wrap = value
        self.update()

    @classmethod
    def calculate_item_size(cls, canvas_size: Geometry.IntSize, wrap: bool, direction: Direction) -> Geometry.IntSize:
        if wrap:
            target_size = 80
            item_width = max(60, int(canvas_size.width / max(1, ((canvas_size.width + target_size // 4) // target_size))))
            return Geometry.IntSize(item_width, item_width)
        else:
            if direction == Direction.Row:
                return Geometry.IntSize(canvas_size.height, canvas_size.height)
            else:
                return Geometry.IntSize(canvas_size.width, canvas_size.width)

    @classmethod
    def calculate_layout_size(cls, wrap: bool, direction: Direction, item_count: int, canvas_size: typing.Optional[Geometry.IntSize]) -> typing.Optional[Geometry.IntSize]:
        if not canvas_size:
            return None
        # update the layout based on the current canvas size
        item_size = GridCanvasItem.calculate_item_size(canvas_size, wrap, direction)
        if direction == Direction.Row:
            items_per_row = max(1, int(canvas_size.width / item_size.width) if wrap else item_count)
            item_rows = max((item_count + items_per_row - 1) // items_per_row, 1)
            width = canvas_size.width if wrap else item_count * item_size.width
            canvas_size = Geometry.IntSize(height=item_rows * item_size.height, width=width)
        else:
            items_per_column = max(1, int(canvas_size.height / item_size.height) if wrap else item_count)
            item_columns = max((item_count + items_per_column - 1) // items_per_column, 1)
            height = canvas_size.height if wrap else item_count * item_size.height
            canvas_size = Geometry.IntSize(height=height, width=item_columns * item_size.width)
        return canvas_size

    def handle_tool_tip(self, x: int, y: int, gx: int, gy: int) -> bool:
        delegate = self.__delegate
        max_index = delegate.item_count if delegate else 0
        mouse_index = self.__get_item_index_at(x, y)
        if mouse_index >= 0 and mouse_index < max_index:
            if delegate:
                text = delegate.item_tool_tip(mouse_index)
                if text:
                    self.show_tool_tip_text(text, gx, gy)
                    return True
        return super().handle_tool_tip(x, y, gx, gy)

    def __calculate_item_size(self, canvas_size: Geometry.IntSize) -> Geometry.IntSize:
        item_size = GridCanvasItem.calculate_item_size(canvas_size, self.wrap, self.direction)
        return item_size if item_size else Geometry.IntSize()

    def __rect_for_index(self, index: int) -> Geometry.IntRect:
        canvas_size = self.canvas_size
        if canvas_size:
            item_size = self.__calculate_item_size(canvas_size)
            delegate = self.__delegate
            item_count = delegate.item_count if delegate else 0
            items_per_row = max(1, int(canvas_size.width / item_size.width) if self.wrap else item_count)
            items_per_column = max(1, int(canvas_size.height / item_size.height) if self.wrap else item_count)
            if self.direction == Direction.Row:
                row = index // items_per_row
                column = index - row * items_per_row
            else:
                column = index // items_per_column
                row = index - column * items_per_column
            return Geometry.IntRect(origin=Geometry.IntPoint(y=row * item_size.height, x=column * item_size.width), size=Geometry.IntSize(width=item_size.width, height=item_size.height))
        return Geometry.IntRect.empty_rect()

    def _get_composer(self, composer_cache: CanvasItem.ComposerCache) -> typing.Optional[CanvasItem.BaseComposer]:
        assert self.__delegate
        return GridCanvasItemComposer(self, self.layout_sizing, composer_cache, self.__delegate, self.direction, self.wrap, self.__selection, self.focused)

    def context_menu_event(self, x: int, y: int, gx: int, gy: int) -> bool:
        delegate = self.__delegate
        if delegate:
            mouse_index = self.__get_item_index_at(x, y)
            max_index = delegate.item_count
            if mouse_index >= 0 and mouse_index < max_index:
                if not self.__selection.contains(mouse_index):
                    self.__selection.set(mouse_index)
                return delegate.context_menu_event(mouse_index, x, y, gx, gy)
            else:
                return delegate.context_menu_event(None, x, y, gx, gy)
        return False

    def __get_item_index_at(self, x: int, y: int) -> int:
        canvas_size = self.canvas_size
        if canvas_size:
            item_size = self.__calculate_item_size(canvas_size)
            delegate = self.__delegate
            item_count = delegate.item_count if delegate else 0
            items_per_row = max(1, int(canvas_size.width / item_size.width) if self.wrap else item_count)
            items_per_column = max(1, int(canvas_size.height / item_size.height) if self.wrap else item_count)
            mouse_row = y // item_size.height
            mouse_column = x // item_size.width
            if self.direction == Direction.Row:
                mouse_index = mouse_row * items_per_row + mouse_column
            else:
                mouse_index = mouse_row + items_per_column * mouse_column
            return mouse_index
        return 0

    def mouse_pressed(self, x: int, y: int, modifiers: UserInterface.KeyboardModifiers) -> bool:
        delegate = self.__delegate
        if delegate:
            mouse_index = self.__get_item_index_at(x, y)
            max_index = delegate.item_count
            if mouse_index >= 0 and mouse_index < max_index:
                self.__mouse_index = mouse_index
                self.__mouse_pressed = True
                if not modifiers.shift and not modifiers.control:
                    self.__mouse_pressed_for_dragging = True
                    self.__mouse_position = Geometry.IntPoint(y=y, x=x)
                return True
            return super().mouse_pressed(x, y, modifiers)
        return False

    def __mouse_released(self, x: int, y: int, modifiers: UserInterface.KeyboardModifiers, do_select: bool) -> None:
        delegate = self.__delegate
        if delegate and self.__mouse_pressed and do_select:
            # double check whether mouse_released has been called explicitly as part of a drag.
            # see https://bugreports.qt.io/browse/QTBUG-40733
            mouse_index = self.__mouse_index
            max_index = delegate.item_count
            if mouse_index is not None and mouse_index >= 0 and mouse_index < max_index:
                if modifiers.shift:
                    self.__selection.extend(mouse_index)
                elif modifiers.control:
                    self.__selection.toggle(mouse_index)
                else:
                    self.__selection.set(mouse_index)
        self.__mouse_pressed = False
        self.__mouse_pressed_for_dragging = False
        self.__mouse_index = None
        self.__mouse_position = None
        self.__mouse_dragging = False

    def mouse_released(self, x: int, y: int, modifiers: UserInterface.KeyboardModifiers) -> bool:
        self.__mouse_released(x, y, modifiers, True)
        return True

    def mouse_position_changed(self, x: int, y: int, modifiers: UserInterface.KeyboardModifiers) -> bool:
        if self.__mouse_pressed_for_dragging and self.__mouse_position and self.__mouse_index is not None:
            mouse_position_f = self.__mouse_position.to_float_point()
            point_f = Geometry.FloatPoint(y=y, x=x)
            if not self.__mouse_dragging and Geometry.distance(mouse_position_f, point_f) > 8:
                self.__mouse_dragging = True
                delegate = self.__delegate
                if delegate:
                    base_container = self._base_container
                    if base_container:
                        base_container._bypass_request_focus()
                    delegate.drag_started(self.__mouse_index, x, y, modifiers)
                    # once a drag starts, mouse release will not be called; call it here instead
                    self.__mouse_released(x, y, modifiers, False)
                return True
        return super().mouse_position_changed(x, y, modifiers)

    def mouse_double_clicked(self, x: int, y: int, modifiers: UserInterface.KeyboardModifiers) -> bool:
        mouse_index = self.__get_item_index_at(x, y)
        delegate = self.__delegate
        max_index = delegate.item_count if delegate else 0
        if mouse_index >= 0 and mouse_index < max_index:
            if delegate and delegate.mouse_double_clicked(mouse_index, x, y, modifiers):
                return True
        return super().mouse_double_clicked(x, y, modifiers)

    def __make_selection_visible(self, top: bool) -> None:
        if self.__delegate:
            selected_indexes = list(self.__selection.indexes)
            if len(selected_indexes) > 0 and self.canvas_bounds is not None:
                min_index = min(selected_indexes)
                max_index = max(selected_indexes)
                min_rect = self.__rect_for_index(min_index)
                max_rect = self.__rect_for_index(max_index)
                scroll_area = self.container
                if isinstance(scroll_area, CanvasItem.ScrollAreaCanvasItem):
                    is_vertical = (self.direction == Direction.Row and self.wrap) or (self.direction == Direction.Column and not self.wrap)
                    scroll_area.make_selection_visible(min_rect, max_rect, not is_vertical, is_vertical, top)

    def make_selection_visible(self) -> None:
        self.__make_selection_visible(True)

    def key_pressed(self, key: UserInterface.Key) -> bool:
        canvas_size = self.canvas_size
        assert canvas_size
        item_size = self.__calculate_item_size(canvas_size)
        delegate = self.__delegate
        item_count = delegate.item_count if delegate else 0
        items_per_row = max(1, int(canvas_size.width / item_size.width) if self.wrap else item_count)
        items_per_column = max(1, int(canvas_size.height / item_size.height) if self.wrap else item_count)
        if delegate:
            if delegate.key_pressed(key):
                return True
            if key.is_delete:
                delegate.delete_pressed()
                return True
            if key.is_up_arrow:
                amount = items_per_row if self.direction == Direction.Row else 1
                self.__selection.select_backward(delegate.item_count, False, amount)
                self.__make_selection_visible(top=True)
                return True
            if key.is_down_arrow:
                amount = items_per_row if self.direction == Direction.Row else 1
                self.__selection.select_forward(delegate.item_count, False, amount)
                self.__make_selection_visible(top=False)
                return True
            if key.is_left_arrow:
                amount = 1 if self.direction == Direction.Row else items_per_column
                self.__selection.select_backward(delegate.item_count, False, amount)
                self.__make_selection_visible(top=True)
                return True
            if key.is_right_arrow:
                amount = 1 if self.direction == Direction.Row else items_per_column
                self.__selection.select_forward(delegate.item_count, False, amount)
                self.__make_selection_visible(top=False)
                return True
        return super().key_pressed(key)

    def _can_dispatch_any(self, method: str) -> bool:
        # a grid whose selection allows at most one item does not handle Select All, so the window's Select All action is
        # disabled for it.
        if method == "handle_select_all" and self.__selection.selection_style != Selection.Style.multiple:
            return False
        return super()._can_dispatch_any(method)

    def get_select_all_menu_item_state(self) -> UserInterface.MenuItemState | None:
        # disable the Select All edit command for a grid whose selection allows at most one item.
        if self.__selection.selection_style != Selection.Style.multiple:
            return UserInterface.MenuItemState(title=None, enabled=False, checked=False)
        return None

    def handle_select_all(self) -> bool:
        # select every item, unless the selection allows at most one item, since giving such a selection several items
        # clears it.
        delegate = self.__delegate
        if delegate and self.__selection.selection_style == Selection.Style.multiple:
            self.__selection.set_multiple(set(range(delegate.item_count)))
            return True
        return False

    def handle_delete(self) -> bool:
        delegate = self.__delegate
        if delegate:
            delegate.delete_pressed()
        return True


class GridLayout(CanvasItem.CanvasItemAbstractLayout):
    def __init__(self, item_size: Geometry.IntSize, margins: typing.Optional[Geometry.Margins] = None, spacing: typing.Optional[int] = None) -> None:
        super().__init__(margins, spacing)
        self.item_size = item_size

    def copy(self) -> CanvasItem.CanvasItemAbstractLayout:
        return GridLayout(self.item_size, self.margins, self.spacing)

    def layout(self, canvas_origin: Geometry.IntPoint, canvas_size: Geometry.IntSize, canvas_items: typing.Sequence[CanvasItem.LayoutItem]) -> None:
        # layout does nothing in this class. instead the items themselves are laid out with a 0,0 origin and then the repaint
        # adjusts each items position as it is drawn.
        return

    def get_sizing(self, canvas_items: typing.Sequence[CanvasItem.LayoutSizingItem]) -> CanvasItem.Sizing:
        sizing_data = CanvasItem.SizingData()
        return CanvasItem.Sizing(sizing_data)

    def create_spacing_item(self, spacing: int) -> CanvasItem.AbstractCanvasItem:
        raise NotImplementedError()

    def create_stretch_item(self) -> CanvasItem.AbstractCanvasItem:
        raise NotImplementedError()


# each caller unpacks the two values, so the return type is a tuple.
def _get_grid_columns(width: int, item_width: int) -> tuple[int, int]:
    """Return the column count and column width of a grid of width with items of item_width.

    The columns share the width, so a column can be wider or narrower than an item.
    """
    column_count = max(1, round(width / item_width))
    return column_count, width // column_count


class Grid2CanvasItemCompositionComposer(CanvasItem.CanvasItemCompositionComposer):
    def __init__(self,
                 canvas_item: CanvasItem.AbstractCanvasItem,
                 layout_sizing: CanvasItem.Sizing,
                 composer_cache: CanvasItem.ComposerCache,
                 layout: CanvasItem.CanvasItemAbstractLayout,
                 child_composers: typing.Sequence[CanvasItem.BaseComposer],
                 background_color: typing.Optional[typing.Union[str, DrawingContext.LinearGradient]],
                 border_color: typing.Optional[str],
                 list_model: ListModel.ListModelLike,
                 item_size: Geometry.IntSize) -> None:
        super().__init__(canvas_item, layout_sizing, composer_cache, layout, child_composers, background_color, border_color)
        self.__list_model = list_model
        self.__item_size = item_size

    def _repaint_children(self, drawing_context: DrawingContext.DrawingContext, canvas_rect: Geometry.IntRect, visible_rect: Geometry.IntRect, child_composers: typing.Sequence[CanvasItem.BaseComposer]) -> None:
        with drawing_context.saver():
            drawing_context.translate(canvas_rect.left, canvas_rect.top)
            visible_rect -= canvas_rect.origin
            item_size = self.__item_size
            column_count, column_width = _get_grid_columns(canvas_rect.width, item_size.width)
            canvas_item_size = Geometry.IntSize(width=column_width, height=item_size.height)
            for index, child_composer in enumerate(child_composers):
                row = index // column_count
                column = index - row * column_count
                child_canvas_rect = Geometry.IntRect(Geometry.IntPoint(y=row * canvas_item_size.height, x=column * canvas_item_size.width), canvas_item_size)
                if visible_rect.intersects_rect(child_canvas_rect):
                    with drawing_context.saver():
                        child_composer.update_layout(Geometry.IntPoint(), child_canvas_rect.size)
                        child_composer.repaint(drawing_context, child_canvas_rect, visible_rect)

    def _adjust_canvas_bounds(self, canvas_bounds: Geometry.IntRect) -> Geometry.IntRect:
        item_size = self.__item_size
        column_count, _ = _get_grid_columns(canvas_bounds.width, item_size.width)
        item_rows = (len(self.__list_model.items) + column_count - 1) // column_count
        canvas_bounds = Geometry.IntRect(canvas_bounds.origin, Geometry.IntSize(item_rows * item_size.height, canvas_bounds.width))
        return canvas_bounds


class GridCanvasItem2(GridFlowCanvasItem.GridFlowCanvasItem):
    """A canvas item that displays a grid of items.

    is_shared_selection parameter is used to share the selection with another canvas item and prevents the selection
    from being modified when items are inserted or removed.
    """

    def __init__(self, list_model: ListModel.ListModelLike, selection: Selection.IndexedSelection, item_factory: GridFlowCanvasItem.GridFlowItemFactoryType, delegate: GridFlowCanvasItem.GridFlowCanvasItemDelegate, item_size: Geometry.IntSize | None = None, *, key: typing.Optional[str] = None, is_shared_selection: bool = False) -> None:
        self.__item_size = item_size or Geometry.IntSize(80, 80)
        super().__init__(list_model, selection, GridLayout(self.__item_size), item_factory, delegate, key=key, is_shared_selection=is_shared_selection)

    def _get_composition_composer(self, child_composers: typing.Sequence[CanvasItem.BaseComposer], composer_cache: CanvasItem.ComposerCache) -> CanvasItem.BaseComposer:
        return Grid2CanvasItemCompositionComposer(self, self.layout_sizing, composer_cache, self.layout.copy(), child_composers, self.background_color, self.border_color, self._list_model, self.__item_size)

    def _handle_up_arrow(self, key: UserInterface.Key) -> bool:
        canvas_size = self.canvas_size
        if canvas_size:
            column_count, _ = _get_grid_columns(canvas_size.width, self.__item_size.width)
            return self._adjust_selection_backward(column_count, key.modifiers.shift)
        return False

    def _handle_down_arrow(self, key: UserInterface.Key) -> bool:
        canvas_size = self.canvas_size
        if canvas_size:
            column_count, _ = _get_grid_columns(canvas_size.width, self.__item_size.width)
            return self._adjust_selection_forward(column_count, key.modifiers.shift)
        return False

    def _handle_left_arrow(self, key: UserInterface.Key) -> bool:
        return self._adjust_selection_backward(1, key.modifiers.shift)

    def _handle_right_arrow(self, key: UserInterface.Key) -> bool:
        return self._adjust_selection_forward(1, key.modifiers.shift)

    def _get_grid_flow_item_canvas_rect(self, index: int, canvas_size: Geometry.IntSize) -> Geometry.IntRect:
        item_size = self.__item_size
        column_count, column_width = _get_grid_columns(canvas_size.width, item_size.width)
        canvas_item_size = Geometry.IntSize(width=column_width, height=item_size.height)
        row = index // column_count
        column = index - row * column_count
        return Geometry.IntRect(Geometry.IntPoint(y=row * canvas_item_size.height, x=column * canvas_item_size.width), canvas_item_size)

    def _get_index_for_point(self, p: Geometry.IntPoint, canvas_size: Geometry.IntSize) -> int:
        item_size = self.__item_size
        column_count, column_width = _get_grid_columns(canvas_size.width, item_size.width)
        # a grid of zero width has columns of zero width.
        return (p.y // item_size.height) * column_count + (p.x // max(1, column_width))
