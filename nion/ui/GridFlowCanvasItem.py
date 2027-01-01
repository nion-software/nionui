# futures
from __future__ import annotations

# standard libraries
import dataclasses
import threading
import typing
import weakref

# third party libraries
# none

# local libraries
from nion.ui import CanvasItem
from nion.ui import UserInterface
from nion.ui import Window
from nion.utils import Event
from nion.utils import Geometry
from nion.utils import ListModel
from nion.utils import Model
from nion.utils import ReferenceCounting
from nion.utils import Selection

if typing.TYPE_CHECKING:
    from nion.ui import DrawingContext


class GridFlowItemAdornmentsCanvasItemComposer(CanvasItem.BaseComposer):
    def __init__(self, canvas_item: CanvasItem.AbstractCanvasItem, layout_sizing: CanvasItem.Sizing, composer_cache: CanvasItem.ComposerCache, is_dropping: bool) -> None:
        super().__init__(canvas_item, layout_sizing, composer_cache)
        self.__is_dropping = is_dropping

    def _repaint(self, drawing_context: DrawingContext.DrawingContext, canvas_rect: Geometry.IntRect, composer_cache: CanvasItem.ComposerCache) -> None:
        if self.__is_dropping:
            with drawing_context.saver():
                drop_border_width = 2.5
                rect_in = canvas_rect.to_float_rect().inset(drop_border_width / 2, drop_border_width / 2).to_int_rect()
                drawing_context.begin_path()
                drawing_context.rect(rect_in.left, rect_in.top, rect_in.width, rect_in.height)
                drawing_context.line_width = drop_border_width
                drawing_context.stroke_style = "rgba(56, 117, 214, 0.8)"
                drawing_context.stroke()


class GridFlowItemAdornmentsCanvasItem(CanvasItem.AbstractCanvasItem):
    # ADR: since this is an internal class, we can use a weak reference to the list canvas item as a way to send messages
    def __init__(self, grid_flow_canvas_item: GridFlowCanvasItem, item: typing.Any, is_dropping: bool = False) -> None:
        super().__init__()
        self.__item = item
        self.__grid_flow_canvas_item_ref = weakref.ref(grid_flow_canvas_item)
        self.__is_dropping = is_dropping

    @property
    def is_dropping(self) -> bool:
        return self.__is_dropping

    @is_dropping.setter
    def is_dropping(self, value: bool) -> None:
        self.__is_dropping = value
        self.update()

    def _get_composer(self, composer_cache: CanvasItem.ComposerCache) -> CanvasItem.BaseComposer | None:
        return GridFlowItemAdornmentsCanvasItemComposer(self, self.layout_sizing, composer_cache, self.__is_dropping)


GridFlowItemFactory = typing.Callable[[typing.Any, Model.PropertyModel[bool]], CanvasItem.AbstractCanvasItem]


class GridFlowItemFactoryLike(typing.Protocol):
    """Create and destroy the canvas item displaying a single item.

    `create` is called when an item is inserted into the list model. The returned canvas item is added to the canvas
    item representing the item in the grid flow; that canvas item closes it when the item is removed from the list
    model or when the grid flow itself closes.

    `destroy` is called immediately before the canvas item is closed, giving the factory a chance to release anything
    it associated with the canvas item but which is not part of the canvas item hierarchy, such as a handler or a
    listener. The factory must not close the canvas item itself.
    """

    def create(self, item: typing.Any, is_selected_model: Model.PropertyModel[bool]) -> CanvasItem.AbstractCanvasItem: ...

    def destroy(self, item_canvas_item: CanvasItem.AbstractCanvasItem) -> None: ...


# a factory can be supplied either as the full protocol or as a plain callable that only creates the canvas item.
GridFlowItemFactoryType = typing.Union[GridFlowItemFactoryLike, GridFlowItemFactory]


class CallableGridFlowItemFactory(GridFlowItemFactoryLike):
    """Adapt a plain create-callable to the factory protocol. Destroying such an item does nothing."""

    def __init__(self, item_factory: GridFlowItemFactory) -> None:
        self.__item_factory = item_factory

    def create(self, item: typing.Any, is_selected_model: Model.PropertyModel[bool]) -> CanvasItem.AbstractCanvasItem:
        return self.__item_factory(item, is_selected_model)

    def destroy(self, item_canvas_item: CanvasItem.AbstractCanvasItem) -> None:
        pass


def make_grid_flow_item_factory(item_factory: GridFlowItemFactoryType) -> GridFlowItemFactoryLike:
    """Return a factory protocol object for the given factory, which may be a plain create-callable."""
    if hasattr(item_factory, "create"):
        return typing.cast(GridFlowItemFactoryLike, item_factory)
    return CallableGridFlowItemFactory(typing.cast(GridFlowItemFactory, item_factory))


class GridFlowItemCanvasItem(CanvasItem.CanvasItemComposition):
    def __init__(self, grid_flow_canvas_item: GridFlowCanvasItem, item: typing.Any, item_factory: GridFlowItemFactoryLike) -> None:
        super().__init__()
        self.__grid_flow_canvas_item_ref = weakref.ref(grid_flow_canvas_item)
        self.__item = item
        self.__item_factory = item_factory
        self.__is_selected_model = Model.PropertyModel(False)
        self.__is_focused_model = Model.PropertyModel(False)
        self.__is_dropping_model = Model.PropertyModel(False)
        self.__background_canvas_item = CanvasItem.BackgroundCanvasItem(None, None)  # no fallback color
        self.__adornments_canvas_item = GridFlowItemAdornmentsCanvasItem(grid_flow_canvas_item, item)
        self.add_canvas_item(self.__background_canvas_item)
        self._canvas_item = item_factory.create(item, self.__is_selected_model)
        self.add_canvas_item(self._canvas_item)
        self.add_canvas_item(self.__adornments_canvas_item)

    def close(self) -> None:
        # give the factory a chance to release anything associated with the canvas item before it gets closed as part
        # of closing this composition. this is the single point where the factory-created canvas item goes away, both
        # when the item is removed from the list model and when the entire grid flow closes.
        self.__item_factory.destroy(self._canvas_item)
        super().close()

    @property
    def __grid_flow_canvas_item(self) -> GridFlowCanvasItem:
        grid_flow_canvas_item = self.__grid_flow_canvas_item_ref()
        assert grid_flow_canvas_item
        return grid_flow_canvas_item

    @property
    def item(self) -> typing.Any:
        return self.__item

    @property
    def is_selected(self) -> bool:
        return self.__is_selected_model.value or False

    @is_selected.setter
    def is_selected(self, value: bool) -> None:
        if value != self.is_selected:
            self.__is_selected_model.value = value
            self.__update_background_color()
            self.update()

    @property
    def is_focused(self) -> bool:
        return self.__is_focused_model.value or False

    @is_focused.setter
    def is_focused(self, value: bool) -> None:
        if value != self.is_focused:
            self.__is_focused_model.value = value
            self.__update_background_color()
            self.update()

    @property
    def tool_tip(self) -> str | None:
        grid_flow_canvas_item = self.__grid_flow_canvas_item_ref()
        if grid_flow_canvas_item:
            return grid_flow_canvas_item._get_tool_tip(self.__item)
        return str()

    @tool_tip.setter
    def tool_tip(self, value: str | None) -> None:
        pass

    def __update_background_color(self) -> None:
        if self.is_selected:
            background_color = "#3875D6" if self.is_focused else "#DDD"
        else:
            background_color = None
        self.__background_canvas_item.background_color = background_color

    @property
    def is_dropping(self) -> bool:
        return self.__is_dropping_model.value or False

    @is_dropping.setter
    def is_dropping(self, value: bool) -> None:
        if value != self.is_dropping:
            self.__is_dropping_model.value = value
            # the adornments are what draw the drop highlight over the item.
            self.__adornments_canvas_item.is_dropping = value

    def context_menu_event(self, x: int, y: int, gx: int, gy: int) -> bool:
        grid_flow_canvas_item = self.__grid_flow_canvas_item_ref()
        if grid_flow_canvas_item:
            if grid_flow_canvas_item._handle_context_menu_event(self.__item, Geometry.IntPoint(x=x, y=y), Geometry.IntPoint(x=gx, y=gy)):
                return True
        return super().context_menu_event(x, y, gx, gy)


@dataclasses.dataclass
class GridFlowCanvasItemKeyPressedEvent:
    """A key pressed in a grid which the grid itself did not handle.

    selected_items are the selected items in index order, and are empty when nothing is selected. item is the
    selection's anchor item when it is selected, or None otherwise.
    """
    item: typing.Any
    selected_items: typing.Sequence[typing.Any]
    key: UserInterface.Key


@dataclasses.dataclass
class GridFlowCanvasItemDoubleClickedEvent:
    """A double click on an item in a grid.

    item is the item double clicked, which is always selected by then. selected_items are the selected items in index
    order, so they always include item. p is the position of the double click in the grid and modifiers are the keyboard
    modifiers held during it.
    """
    item: typing.Any
    selected_items: typing.Sequence[typing.Any]
    p: Geometry.IntPoint
    modifiers: UserInterface.KeyboardModifiers


@dataclasses.dataclass
class GridFlowCanvasItemContextMenuEvent:
    """A request for a context menu on an item in a grid.

    item is the item under the pointer. selected_items are the selected items in index order when item is one of them,
    and only item otherwise. p is the position of the request in the grid and gp is its position on the screen.
    """
    item: typing.Any
    selected_items: typing.Sequence[typing.Any]
    p: Geometry.IntPoint
    gp: Geometry.IntPoint


@dataclasses.dataclass
class GridFlowCanvasItemDeleteEvent:
    """A request from a grid to its delegate to delete items.

    selected_items are the items to delete, which are the selected items in index order. item is the selection's anchor
    item when it is selected, or None otherwise, so item is always None or one of selected_items.

    invoked_from is where a person asked for the delete: ActionOrigin.KEY for the grid's Delete key. It is None when the
    delete came from elsewhere, such as the window's Delete action, whose action context carries its own invoked_from.
    It is also None in the event passed to get_delete_action, since whoever runs the action supplies invoked_from.
    """
    item: typing.Any
    selected_items: typing.Sequence[typing.Any]
    invoked_from: Window.ActionOrigin | None = None


@dataclasses.dataclass
class GridFlowCanvasItemSelectEvent:
    """A request from a grid to its delegate to act on the selected items, as Return does.

    selected_items are the selected items in index order, and are never empty. item is the selection's anchor item when
    it is selected, or None otherwise.
    """
    item: typing.Any
    selected_items: typing.Sequence[typing.Any]


@dataclasses.dataclass
class GridFlowCanvasItemDragStartedEvent:
    """A drag which starts on an item in a grid.

    item is the item on which the drag starts. selected_items are the selected items in index order when item is one of
    them, and only item otherwise. p is the position of the pointer in the grid when the drag starts and modifiers are
    the keyboard modifiers held then.
    """
    item: typing.Any
    selected_items: typing.Sequence[typing.Any]
    p: Geometry.IntPoint
    modifiers: UserInterface.KeyboardModifiers


class GridFlowCanvasItemDelegate:

    def key_pressed_event(self, key_event: GridFlowCanvasItemKeyPressedEvent) -> bool:
        return False

    def mouse_double_clicked_event(self, double_clicked_event: GridFlowCanvasItemDoubleClickedEvent) -> bool:
        return False

    def context_menu_event(self, context_menu_event: GridFlowCanvasItemContextMenuEvent) -> bool:
        return False

    def select_event(self, select_event: GridFlowCanvasItemSelectEvent) -> bool:
        return False

    def delete_event(self, delete_event: GridFlowCanvasItemDeleteEvent) -> bool:
        return False

    def get_delete_action(self, delete_event: GridFlowCanvasItemDeleteEvent) -> Window.BoundAction | None:
        """Return the action which deletes the items of the delete event, for the Delete edit command.

        The grid asks this when it is focused and has a selection. When it returns None, the grid calls delete_event for
        the Delete edit command.
        """
        return None

    def drag_started_event(self, event: GridFlowCanvasItemDragStartedEvent) -> bool:
        return False

    def can_drop_mime_data(self, mime_data: UserInterface.MimeData, action: str, drop_index: int | None) -> bool:
        return False

    def drop_mime_data(self, mime_data: UserInterface.MimeData, action: str, drop_index: int | None) -> str:
        return "ignore"

    def item_tool_tip(self, item: typing.Any) -> str | None:
        return None


class GridFlowCanvasItem(CanvasItem.CanvasItemComposition):
    """A canvas item that displays a list of items in a grid flow layout.

    is_shared_selection parameter is used to share the selection with another canvas item and prevents the selection
    from being modified when items are inserted or removed.
    """

    def __init__(self, list_model: ListModel.ListModelLike, selection: Selection.IndexedSelection, layout: CanvasItem.CanvasItemAbstractLayout, item_factory: GridFlowItemFactoryType, delegate: GridFlowCanvasItemDelegate, *, key: str | None = None, is_shared_selection: bool = False) -> None:
        super().__init__()
        # store parameters
        self.__list_model = list_model
        self.__list_model_key = key or "items"
        self.__selection = selection
        self.__layout = layout
        self.__item_factory = make_grid_flow_item_factory(item_factory)
        self.__delegate = delegate
        self.__is_shared_selection = is_shared_selection
        # configure super
        self.layout = self.__layout
        self.wants_mouse_events = True
        self.focusable = True
        # internal variables
        self.__selection_changed_listener: Event.EventListener | None = self.__selection.changed_event.listen(ReferenceCounting.weak_partial(GridFlowCanvasItem.__handle_selection_changed, self))
        self.__needs_size_to_content = False  # delay sizing during batch updates
        self.__needs_handle_selection_changed = False  # delay selection handling during batch updates
        # only the main thread changes the list of canvas items. _update_child reads it on other threads without a lock.
        self.__grid_flow_item_canvas_items = list[GridFlowItemCanvasItem]()
        # the canvas items currently drawn as selected, so that a selection change only visits the items whose drawn
        # state differs. it is confined to the main thread.
        self.__selected_canvas_items = set[GridFlowItemCanvasItem]()
        self.__item_inserted_listener: Event.EventListener | None = list_model.item_inserted_event.listen(ReferenceCounting.weak_partial(GridFlowCanvasItem.__handle_item_inserted, self))
        self.__item_removed_listener: Event.EventListener | None = list_model.item_removed_event.listen(ReferenceCounting.weak_partial(GridFlowCanvasItem.__handle_item_removed, self))
        self.__begin_changes_listener: Event.EventListener | None = None
        self.__end_changes_listener: Event.EventListener | None = None
        if hasattr(list_model, "begin_changes_event") and hasattr(list_model, "end_changes_event"):
            self.__begin_changes_listener = list_model.begin_changes_event.listen(ReferenceCounting.weak_partial(GridFlowCanvasItem.__begin_changes, self))
            self.__end_changes_listener = list_model.end_changes_event.listen(ReferenceCounting.weak_partial(GridFlowCanvasItem.__end_changes, self))
        self.__mouse_index: int | None = None
        self.__mouse_canvas_item: GridFlowItemCanvasItem | None = None
        self.__mouse_pressed = False
        self.__mouse_pressed_for_dragging = False
        self.__mouse_position: Geometry.IntPoint | None = None
        self.__mouse_dragging = False
        self.__drop_index: int | None = None
        # remember the canvas item which shows the drop, so that a change of drop index changes only that canvas item
        # and the new one. it is confined to the main thread.
        self.__drop_canvas_item: GridFlowItemCanvasItem | None = None

        # the items in view changed event is fired when the items in view may have changed, such as by scrolling,
        # resizing, or inserting or removing items. layout changes are made on render threads, so it is fired on any
        # thread. it is not fired when this canvas item or a container is hidden or shown, and it follows scrolling only
        # when the scroll area is the direct container.
        self.items_in_view_changed_event = Event.Event()

        # the scroll area is found once this canvas item has a layout, since it has no container when it is created. the
        # lock protects the scroll area and its listener, since layout happens on render threads.
        self.__scroll_area_lock = threading.Lock()
        self.__scroll_area: CanvasItem.ScrollAreaCanvasItem | None = None
        self.__scroll_area_content_updated_listener: Event.EventListener | None = None

        # initialize. the selection already refers to the items in the list model, so it is left unchanged.
        with self.batch_update():
            for index, item in enumerate(list_model.items):
                self.__insert_grid_flow_item_canvas_item(item, index)
        self.__handle_selection_changed()

    @property
    def _list_model(self) -> ListModel.ListModelLike:
        return self.__list_model

    @property
    def _delegate(self) -> GridFlowCanvasItemDelegate:
        return self.__delegate

    @property
    def _selection(self) -> Selection.IndexedSelection:
        return self.__selection

    @property
    def _grid_flow_item_canvas_items(self) -> typing.List[GridFlowItemCanvasItem]:
        # for TESTING
        return self.__grid_flow_item_canvas_items

    def __begin_changes(self, key: str) -> None:
        self._begin_batch_update()

    def __end_changes(self, key: str) -> None:
        self._end_batch_update()

    def __handle_item_inserted(self, key: str, item: typing.Any, index: int) -> None:
        if key == self.__list_model_key:
            with self.batch_update():
                self.__insert_grid_flow_item_canvas_item(item, index)
                if not self.__is_shared_selection:
                    self.__selection.insert_index(index)

    def __insert_grid_flow_item_canvas_item(self, item: typing.Any, index: int) -> None:
        grid_flow_item_canvas_item = GridFlowItemCanvasItem(self, item, self.__item_factory)
        # a new item starts out unfocused; give it the focus state of the list, the way _set_focused does for the
        # items already present, so that selecting a newly inserted item draws it as selected and focused.
        grid_flow_item_canvas_item.is_focused = self.focused
        with self.batch_update():
            self.insert_canvas_item(index, grid_flow_item_canvas_item)
            self.__grid_flow_item_canvas_items.insert(index, grid_flow_item_canvas_item)
            self.__needs_handle_selection_changed = True
            self.__needs_size_to_content = True

    def __handle_item_removed(self, key: str, item: typing.Any, index: int) -> None:
        if key == self.__list_model_key:
            with self.batch_update():
                # use the internal list, not the self.canvas_items property, which returns a full copy on
                # every access; this handler runs once per removed item, so a copy here is O(n) per item
                # removed (O(n*m) for m removals), which is noticeable for large filtered lists.
                grid_flow_item_canvas_item = self.__grid_flow_item_canvas_items[index]
                # the grid flow item canvas items are the only canvas items, so their indexes match.
                self.remove_canvas_item(grid_flow_item_canvas_item, index=index)
                self.__grid_flow_item_canvas_items.pop(index)
                self.__selected_canvas_items.discard(grid_flow_item_canvas_item)
                # a removed canvas item no longer shows the drop.
                if grid_flow_item_canvas_item is self.__drop_canvas_item:
                    self.__drop_canvas_item = None
                if not self.__is_shared_selection:
                    self.__selection.remove_index(index)
                self.__needs_handle_selection_changed = True
                self.__needs_size_to_content = True

    def _update_child(self, canvas_item: CanvasItem.AbstractCanvasItem) -> None:
        # propagate the update unless the item is outside the visible rect of the scroll area. an update always
        # propagates when this canvas item is not in a scroll area, so that it reaches the screen.
        scroll_area = self.container
        if isinstance(scroll_area, CanvasItem.ScrollAreaCanvasItem):
            visible_rect = scroll_area.visible_rect
            if visible_rect and not self.__item_touches_rect(canvas_item, visible_rect):
                return
        self.update()

    def __item_touches_rect(self, canvas_item: CanvasItem.AbstractCanvasItem, rect: Geometry.IntRect) -> bool:
        # return whether the grid flow item canvas item intersects rect or touches its edge. this runs on any thread.
        canvas_bounds = self.canvas_bounds
        if not canvas_bounds:
            # each item has the empty rect at the origin until this canvas item has a layout.
            return Geometry.IntRect.empty_rect().intersects_rect(rect)
        # only the items from just outside the top left of rect to its bottom right can touch it, so searching those
        # keeps each update fast in a long list.
        grid_flow_item_canvas_items = self.__grid_flow_item_canvas_items
        start_index = max(0, self._get_index_for_point(rect.top_left - Geometry.IntSize(1, 1), canvas_bounds.size))
        end_index = min(len(grid_flow_item_canvas_items), self._get_index_for_point(rect.bottom_right, canvas_bounds.size) + 1)
        # the slice copies the items being searched. an item misjudged during an insert or remove still appears, since
        # the insert or remove repaints this canvas item.
        for index, grid_flow_item_canvas_item in enumerate(grid_flow_item_canvas_items[start_index:end_index], start_index):
            if grid_flow_item_canvas_item is canvas_item:
                return self._get_grid_flow_item_canvas_rect(index, canvas_bounds.size).intersects_rect(rect)
        return False

    def _batch_update_ended(self) -> None:
        if self.__needs_handle_selection_changed:
            # the selection status (drawing) of each item is uncertain after insert/remove, so update it
            self.__handle_selection_changed()
            self.__needs_handle_selection_changed = False
        if self.__needs_size_to_content:
            self.size_to_content()
            self.__needs_size_to_content = False
            # items were inserted or removed, which moves the items after them.
            self.items_in_view_changed_event.fire()

    def close(self) -> None:
        # the list model, the selection and the scroll area may outlive this canvas item, which may itself stay in memory
        # after closing while something, such as the handler of a declarative list view, still refers to it. release them
        # so that a closed canvas item does not keep the scroll area alive or react to changes in any of them.
        self.__item_inserted_listener = None
        self.__item_removed_listener = None
        self.__begin_changes_listener = None
        self.__end_changes_listener = None
        self.__selection_changed_listener = None
        with self.__scroll_area_lock:
            self.__scroll_area = None
            self.__scroll_area_content_updated_listener = None
        super().close()

    def _layout_changed(self) -> None:
        # called on a render thread when the canvas origin or size changes.
        super()._layout_changed()
        container = self.container
        scroll_area = container if isinstance(container, CanvasItem.ScrollAreaCanvasItem) else None
        with self.__scroll_area_lock:
            if scroll_area is not self.__scroll_area:
                self.__scroll_area = scroll_area
                self.__scroll_area_content_updated_listener = scroll_area.content_updated_event.listen(ReferenceCounting.weak_partial(GridFlowCanvasItem.__handle_scroll_area_content_updated, self)) if scroll_area else None
        self.items_in_view_changed_event.fire()

    def __handle_scroll_area_content_updated(self) -> None:
        # called on any thread when the scroll area scrolls or its layout changes.
        self.items_in_view_changed_event.fire()

    @property
    def item_canvas_items_in_view(self) -> typing.Sequence[CanvasItem.AbstractCanvasItem]:
        """Return the canvas items made by the item factory for the items in view.

        An item is in view when it intersects the visible part of the scroll area which directly contains this canvas
        item, or this canvas item when it is not directly in a scroll area. No items are in view before this canvas item
        has a layout, or while it or one of its containers is hidden. Call on the main thread.
        """
        container: CanvasItem.AbstractCanvasItem | None = self
        while container:
            if not container.visible:
                return list()
            container = container.container
        canvas_bounds = self.canvas_bounds
        if not canvas_bounds:
            return list()
        visible_rect: Geometry.IntRect | None = canvas_bounds
        if isinstance(scroll_area := self.container, CanvasItem.ScrollAreaCanvasItem):
            visible_rect = scroll_area.visible_rect
        if not visible_rect:
            return list()
        # the items flow in index order, so only the items from the top left to the bottom right of the visible rect
        # need to be checked.
        grid_flow_item_canvas_items = self.__grid_flow_item_canvas_items
        start_index = max(0, self._get_index_for_point(visible_rect.top_left, canvas_bounds.size))
        end_index = min(len(grid_flow_item_canvas_items), self._get_index_for_point(visible_rect.bottom_right - Geometry.IntSize(1, 1), canvas_bounds.size) + 1)
        return [grid_flow_item_canvas_items[index]._canvas_item for index in range(start_index, end_index) if self._get_grid_flow_item_canvas_rect(index, canvas_bounds.size).intersects_rect(visible_rect)]

    def __handle_selection_changed(self) -> None:
        # change the drawn selection state of only the canvas items whose state differs from the selection.
        grid_flow_item_canvas_items = self.__grid_flow_item_canvas_items
        canvas_item_count = len(grid_flow_item_canvas_items)
        selected_canvas_items = {grid_flow_item_canvas_items[index] for index in self.__selection.indexes if 0 <= index < canvas_item_count}
        for canvas_item in self.__selected_canvas_items - selected_canvas_items:
            canvas_item.is_selected = False
        for canvas_item in selected_canvas_items - self.__selected_canvas_items:
            canvas_item.is_selected = True
        self.__selected_canvas_items = selected_canvas_items

    def __get_item_index_at_point(self, p: Geometry.IntPoint) -> int | None:
        # return the index of the item whose rect contains p, or None when no item contains p.
        canvas_bounds = self.canvas_bounds
        return self.__get_item_index_at_point_for_canvas_size(p, canvas_bounds.size) if canvas_bounds else None

    def __get_item_index_at_point_for_canvas_size(self, p: Geometry.IntPoint, canvas_size: Geometry.IntSize) -> int | None:
        # return the index of the item whose rect in a layout of canvas_size contains p, or None when no item contains
        # p. a caller which also uses the item's rect passes the canvas size it read, since a render thread can change
        # the layout between two reads.
        index = self._get_index_for_point(p, canvas_size)
        if 0 <= index < len(self.__grid_flow_item_canvas_items) and self._get_grid_flow_item_canvas_rect(index, canvas_size).contains_point(p):
            return index
        return None

    def _get_grid_flow_item_canvas_rect(self, index: int, canvas_size: Geometry.IntSize) -> Geometry.IntRect:
        raise NotImplementedError()

    def _get_index_for_point(self, p: Geometry.IntPoint, canvas_size: Geometry.IntSize) -> int:
        """Return the index of the item at p, in the flow order of _get_grid_flow_item_canvas_rect.

        A subclass returns an index which agrees with _get_grid_flow_item_canvas_rect, since finding the item at a point
        and searching the items near a rect both depend on it.
        """
        raise NotImplementedError()

    def canvas_items_at_point(self, x: int, y: int) -> typing.List[CanvasItem.AbstractCanvasItem]:
        canvas_items: typing.List[CanvasItem.AbstractCanvasItem] = []
        canvas_bounds = self.canvas_bounds
        if canvas_bounds:
            p = Geometry.IntPoint(x=x, y=y)
            index = self.__get_item_index_at_point_for_canvas_size(p, canvas_bounds.size)
            if index is not None:
                canvas_item = self.__grid_flow_item_canvas_items[index]
                canvas_point = p - self._get_grid_flow_item_canvas_rect(index, canvas_bounds.size).origin
                canvas_items.extend(canvas_item.canvas_items_at_point(canvas_point.x, canvas_point.y))
                canvas_items.append(canvas_item)
            if canvas_bounds.contains_point(p):
                canvas_items.append(self)
        return canvas_items

    def mouse_double_clicked(self, x: int, y: int, modifiers: UserInterface.KeyboardModifiers) -> bool:
        # a double click on an unselected item first selects only that item, so the item double clicked is always
        # selected when the delegate is told about it. returns True when the double click is on an item.
        mouse_index = self.__get_item_index_at_point(Geometry.IntPoint(x=x, y=y))
        if mouse_index is not None:
            canvas_item = self.__grid_flow_item_canvas_items[mouse_index]
            if not self.__selection.contains(mouse_index):
                self.__selection.set(mouse_index)
                self.handle_select()
            _, selected_items = self.__get_anchor_item_and_selected_items()
            self.__delegate.mouse_double_clicked_event(GridFlowCanvasItemDoubleClickedEvent(canvas_item.item, selected_items, Geometry.IntPoint(x=x, y=y), modifiers))
            return True
        return super().mouse_double_clicked(x, y, modifiers)

    def mouse_pressed(self, x: int, y: int, modifiers: UserInterface.KeyboardModifiers) -> bool:
        mouse_index = self.__get_item_index_at_point(Geometry.IntPoint(x=x, y=y))
        if mouse_index is not None:
            self.__mouse_index = mouse_index
            self.__mouse_canvas_item = self.__grid_flow_item_canvas_items[mouse_index]
            self.__mouse_pressed = True
            if not modifiers.shift and not modifiers.control:
                self.__mouse_pressed_for_dragging = True
                self.__mouse_position = Geometry.IntPoint(y=y, x=x)
            return True
        return super().mouse_pressed(x, y, modifiers)

    def mouse_released(self, x: int, y: int, modifiers: UserInterface.KeyboardModifiers) -> bool:
        self.__mouse_released(x, y, modifiers, True)
        return True

    def mouse_position_changed(self, x: int, y: int, modifiers: UserInterface.KeyboardModifiers) -> bool:
        if self.__mouse_pressed_for_dragging and self.__mouse_position and self.__mouse_index is not None:
            mouse_position_f = self.__mouse_position.to_float_point()
            point_f = Geometry.FloatPoint(y=y, x=x)
            if self.__mouse_canvas_item and not self.__mouse_dragging and Geometry.distance(mouse_position_f, point_f) > 8:
                self.__mouse_dragging = True
                base_container = self._base_container
                if base_container:
                    base_container._bypass_request_focus()
                _, selected_items = self.__get_anchor_item_and_selected_items()
                selected_items = selected_items if self.__mouse_canvas_item.item in selected_items else [self.__mouse_canvas_item.item]
                if self.__delegate.drag_started_event(GridFlowCanvasItemDragStartedEvent(self.__mouse_canvas_item.item, selected_items, Geometry.IntPoint(x=x, y=y), modifiers)):
                    # once a drag starts, mouse release will not be called; call it here instead
                    self.__mouse_released(x, y, modifiers, False)
                    return True
        return super().mouse_position_changed(x, y, modifiers)

    def __mouse_released(self, x: int, y: int, modifiers: UserInterface.KeyboardModifiers, do_select: bool) -> None:
        if self.__mouse_pressed and do_select:
            # double check whether mouse_released has been called explicitly as part of a drag.
            # see https://bugreports.qt.io/browse/QTBUG-40733
            mouse_index = self.__mouse_index
            if mouse_index is not None:
                if modifiers.shift:
                    self.__selection.extend(mouse_index)
                elif modifiers.control:
                    self.__selection.toggle(mouse_index)
                else:
                    self.__selection.set(mouse_index)
        self.__mouse_pressed = False
        self.__mouse_pressed_for_dragging = False
        self.__mouse_index = None
        self.__mouse_canvas_item = None
        self.__mouse_position = None
        self.__mouse_dragging = False

    def _handle_context_menu_event(self, item: typing.Any, p: Geometry.IntPoint, gp: Geometry.IntPoint) -> bool:
        _, selected_items = self.__get_anchor_item_and_selected_items()
        selected_items = selected_items if item in selected_items else [item]
        return self.__delegate.context_menu_event(GridFlowCanvasItemContextMenuEvent(item, selected_items, p, gp))

    def handle_tool_tip(self, x: int, y: int, gx: int, gy: int) -> bool:
        mouse_index = self.__get_item_index_at_point(Geometry.IntPoint(x=x, y=y))
        if mouse_index is not None:
            text = self.__grid_flow_item_canvas_items[mouse_index].tool_tip
            if text:
                self.show_tool_tip_text(text, gx, gy)
                return True
        return super().handle_tool_tip(x, y, gx, gy)

    def _get_tool_tip(self, item: typing.Any) -> str | None:
        return self.__delegate.item_tool_tip(item)

    def _rect_for_index(self, index: int) -> Geometry.IntRect:
        canvas_bounds = self.canvas_bounds
        if canvas_bounds:
            canvas_rect = self._get_grid_flow_item_canvas_rect(index, canvas_bounds.size)
            if canvas_rect:
                return canvas_rect
        return Geometry.IntRect.empty_rect()

    def __make_selection_visible(self, style: int) -> None:
        selected_indexes = list(self.__selection.indexes)
        if len(selected_indexes) > 0 and self.canvas_bounds is not None:
            min_index = min(selected_indexes)
            max_index = max(selected_indexes)
            min_rect = self._rect_for_index(min_index)
            max_rect = self._rect_for_index(max_index)
            scroll_area = self.container
            if isinstance(scroll_area, CanvasItem.ScrollAreaCanvasItem):
                scroll_area.make_selection_visible(min_rect, max_rect, True, True, style < 0)

    def make_selection_visible(self) -> None:
        self.__make_selection_visible(-1)

    def _set_focused(self, focused: bool) -> None:
        super()._set_focused(focused)
        for grid_flow_item_canvas_item in self.__grid_flow_item_canvas_items:
            grid_flow_item_canvas_item.is_focused = focused

    def key_pressed(self, key: UserInterface.Key) -> bool:
        if key.is_delete:
            if self.handle_delete(invoked_from=Window.ActionOrigin.KEY):
                return True
        if key.is_enter_or_return:
            if self.handle_select():
                return True
        if key.is_up_arrow:
            if self._handle_up_arrow(key):
                return True
        if key.is_down_arrow:
            if self._handle_down_arrow(key):
                return True
        if key.is_left_arrow:
            if self._handle_left_arrow(key):
                return True
        if key.is_right_arrow:
            if self._handle_right_arrow(key):
                return True
        item, selected_items = self.__get_anchor_item_and_selected_items()
        if self.__delegate.key_pressed_event(GridFlowCanvasItemKeyPressedEvent(item, selected_items, key)):
            return True
        return super().key_pressed(key)

    def _handle_up_arrow(self, key: UserInterface.Key) -> bool:
        return False

    def _handle_down_arrow(self, key: UserInterface.Key) -> bool:
        return False

    def _handle_left_arrow(self, key: UserInterface.Key) -> bool:
        return False

    def _handle_right_arrow(self, key: UserInterface.Key) -> bool:
        return False

    def _adjust_selection_backward(self, n: int, extend: bool) -> bool:
        item_count = len(self._list_model.items)
        selection = self._selection
        new_index = None
        indexes = selection.indexes
        if len(indexes) > 0:
            new_index = max(min(indexes) - n, 0)
        elif item_count > 0:
            new_index = item_count - n
        if new_index is not None:
            if extend:
                selection.extend(new_index)
            else:
                selection.set(new_index)
        self.make_selection_visible()
        return True

    def _adjust_selection_forward(self, n: int, extend: bool) -> bool:
        item_count = len(self._list_model.items)
        selection = self._selection
        new_index = None
        indexes = selection.indexes
        if len(indexes) > 0:
            new_index = min(max(indexes) + n, item_count - 1)
        elif item_count > 0:
            new_index = 0
        if new_index is not None:
            if extend:
                selection.extend(new_index)
            else:
                selection.set(new_index)
        self.make_selection_visible()
        return True

    def _can_drop_mime_data(self, mime_data: UserInterface.MimeData, action: str, drop_index: int) -> bool:
        return False

    def _drop_mime_data(self, mime_data: UserInterface.MimeData, action: str, drop_index: int) -> str:
        return "ignore"

    def drag_enter(self, mime_data: UserInterface.MimeData) -> str:
        return "ignore"

    def drag_move(self, mime_data: UserInterface.MimeData, x: int, y: int) -> str:
        drop_index = self._get_drop_index(x, y)
        if drop_index is not None:
            # the point is a possible drop target if either this canvas item can take the drop itself or the delegate
            # can. the delegate is asked here, and not only when the drop arrives, so that it is the one deciding
            # where a drop lands and so that the drop is shown while the drag is over it.
            if not self._can_drop_mime_data(mime_data, "move", drop_index) and not self.__delegate.can_drop_mime_data(mime_data, "copy", drop_index):
                drop_index = None
        self.__set_drop_index(drop_index)
        return "ignore"

    def _get_drop_index(self, x: int, y: int) -> int | None:
        """Return the index a drop at the given point would land on, or None where it would land nowhere.

        The index is the item the drop lands on. A subclass which lands a drop between its items instead returns the
        index the drop would be inserted at, which runs from zero up to and including the number of items.
        """
        mouse_index = self.__get_mouse_index(x, y)
        return mouse_index if 0 <= mouse_index < len(self.__list_model.items) else None

    def _show_drop_index(self, drop_index: int | None) -> None:
        """Show where a drop would land. The item it would land on is the one which shows it."""
        if self.__drop_canvas_item:
            self.__drop_canvas_item.is_dropping = False
        grid_flow_item_canvas_items = self.__grid_flow_item_canvas_items
        self.__drop_canvas_item = grid_flow_item_canvas_items[drop_index] if drop_index is not None and 0 <= drop_index < len(grid_flow_item_canvas_items) else None
        if self.__drop_canvas_item:
            self.__drop_canvas_item.is_dropping = True

    def __set_drop_index(self, drop_index: int | None) -> None:
        # only one place shows the drop at a time: the one the drop would land on.
        if drop_index != self.__drop_index:
            self.__drop_index = drop_index
            self._show_drop_index(drop_index)

    @property
    def _drop_index(self) -> int | None:
        """The index a drop would land on while a drag is over this canvas item, or None."""
        return self.__drop_index

    def __get_mouse_index(self, x: int, y: int) -> int:
        item_index = self.__get_item_index_at_point(Geometry.IntPoint(x=x, y=y))
        if item_index is not None:
            mouse_index = item_index
        elif x <= 0 or y <= 0:
            mouse_index = 0
        else:
            mouse_index = len(self.__grid_flow_item_canvas_items)
        return mouse_index

    def drag_leave(self) -> str:
        self.__set_drop_index(None)
        return "ignore"

    def drop(self, mime_data: UserInterface.MimeData, x: int, y: int) -> str:
        drop_index = self.__drop_index
        self.__set_drop_index(None)
        self.update()
        if drop_index is not None:
            internal_drop_result = self._drop_mime_data(mime_data, "move", drop_index)
            if internal_drop_result != "ignore":
                return internal_drop_result
        if self.__delegate.can_drop_mime_data(mime_data, "copy", drop_index):
            if self.__delegate.drop_mime_data(mime_data, "copy", drop_index) != "ignore":
                return "accept"
        return "ignore"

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
        if self.__selection.selection_style == Selection.Style.multiple:
            self.__selection.set_multiple(set(range(len(self.__list_model.items))))
            return True
        return False

    def handle_delete(self, *, invoked_from: Window.ActionOrigin | None = None) -> bool:
        """Ask the delegate to delete the selected items, and return whether it handled the request.

        invoked_from is where a person asked for the delete, and is passed to the delegate in the delete event. The
        window's Delete action calls this with no arguments, so its event has no origin.

        When nothing is selected, the delegate is not asked and True is returned, so that the request stops at the grid.
        Otherwise the window's Delete action would go on to the window's own handle_delete, which can delete something
        the grid doesn't show.
        """
        item, selected_items = self.__get_anchor_item_and_selected_items()
        if not selected_items:
            return True
        if self.__delegate.delete_event(GridFlowCanvasItemDeleteEvent(item, selected_items, invoked_from)):
            return True
        return False

    def get_delete_action(self) -> Window.BoundAction | None:
        """Return the action the delegate provides for the Delete edit command, or None.

        The delegate is not asked when nothing is selected, and None is returned.
        """
        item, selected_items = self.__get_anchor_item_and_selected_items()
        if not selected_items:
            return None
        return self.__delegate.get_delete_action(GridFlowCanvasItemDeleteEvent(item, selected_items))

    def __get_anchor_item_and_selected_items(self) -> tuple[typing.Any, typing.Sequence[typing.Any]]:
        """Return the anchor item and the selected items.

        The selected items are in index order. The anchor can be an item which is no longer selected, so the anchor item
        is None when the anchor isn't one of the selected items.

        The two values are returned as a tuple, since they differ in kind.
        """
        items = self.__list_model.items
        selected_indexes = sorted(self.__selection.indexes)
        anchor_index = self.__selection.anchor_index
        item = items[anchor_index] if anchor_index is not None and self.__selection.contains(anchor_index) else None
        return item, [items[index] for index in selected_indexes]

    def handle_select(self) -> bool:
        """Ask the delegate to act on the selected items, as Return does, and return whether it handled the request.

        The delegate is not asked when nothing is selected, and False is returned.
        """
        item, selected_items = self.__get_anchor_item_and_selected_items()
        if not selected_items:
            return False
        if self.__delegate.select_event(GridFlowCanvasItemSelectEvent(item, selected_items)):
            return True
        return False

    def size_to_content(self) -> None:
        """Size the canvas item to the height of the items."""
        self.update_sizing(self.__layout.get_sizing(self.__grid_flow_item_canvas_items))
