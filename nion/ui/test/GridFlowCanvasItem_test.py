from __future__ import annotations

# standard libraries
import typing
import unittest

# third party libraries
# None

# local libraries
from nion.ui import Application
from nion.ui import CanvasItem
from nion.ui import GridCanvasItem
from nion.ui import GridFlowCanvasItem
from nion.ui import ListCanvasItem
from nion.ui import TestUI
from nion.ui import UserInterface
from nion.ui import Window
from nion.utils import Geometry
from nion.utils import ListModel
from nion.utils import Selection


def make_list_canvas_item(list_model: ListModel.ListModel[int], selection: Selection.IndexedSelection, *, is_shared_selection: bool = False) -> ListCanvasItem.ListCanvasItem2:
    def item_factory(item: typing.Any, is_selected_model: typing.Any) -> CanvasItem.AbstractCanvasItem:
        return CanvasItem.EmptyCanvasItem()

    return ListCanvasItem.ListCanvasItem2(list_model, selection, item_factory, GridFlowCanvasItem.GridFlowCanvasItemDelegate(), item_height=20, key="items", is_shared_selection=is_shared_selection)


def drawn_selected_items(grid_flow_canvas_item: GridFlowCanvasItem.GridFlowCanvasItem) -> set[int]:
    # the items whose canvas items are drawn as selected.
    return {canvas_item.item for canvas_item in grid_flow_canvas_item._grid_flow_item_canvas_items if canvas_item.is_selected}


def selected_items(list_model: ListModel.ListModel[int], selection: Selection.IndexedSelection) -> set[int]:
    # the items the selection refers to.
    return {list_model.items[index] for index in selection.indexes}


class TestGridFlowCanvasItemClass(unittest.TestCase):

    def test_removing_selected_item_draws_remaining_selected_items_as_selected(self) -> None:
        list_model = ListModel.ListModel[int]("items", items=list(range(10)))
        selection = Selection.IndexedSelection()
        list_canvas_item = make_list_canvas_item(list_model, selection)
        selection.set_multiple({2, 5})
        list_model.remove_item(2)
        self.assertEqual({5}, selected_items(list_model, selection))
        self.assertEqual({5}, drawn_selected_items(list_canvas_item))
        list_canvas_item.close()

    def test_removing_unselected_item_before_selected_item_keeps_drawing_the_same_item_as_selected(self) -> None:
        list_model = ListModel.ListModel[int]("items", items=list(range(10)))
        selection = Selection.IndexedSelection()
        list_canvas_item = make_list_canvas_item(list_model, selection)
        selection.set(5)
        list_model.remove_item(1)
        self.assertEqual({4}, selection.indexes)
        self.assertEqual({5}, drawn_selected_items(list_canvas_item))
        list_canvas_item.close()

    def test_removing_several_items_in_one_batch_update_draws_remaining_selected_items_as_selected(self) -> None:
        list_model = ListModel.ListModel[int]("items", items=list(range(10)))
        selection = Selection.IndexedSelection()
        list_canvas_item = make_list_canvas_item(list_model, selection)
        selection.set_multiple({2, 5, 8})
        with list_canvas_item.batch_update():
            list_model.remove_item(5)
            list_model.remove_item(0)
            list_model.remove_item(0)
        self.assertEqual({2, 8}, selected_items(list_model, selection))
        self.assertEqual({2, 8}, drawn_selected_items(list_canvas_item))
        list_canvas_item.close()

    def test_list_removal_keeps_item_order(self) -> None:
        # a filter which narrows the list model removes each item at the index after the items it keeps. drawing and hit
        # testing use separate lists of the canvas items, which have to stay in step.
        list_model = ListModel.ListModel[int]("items", items=list(range(10)))
        list_canvas_item = make_list_canvas_item(list_model, Selection.IndexedSelection())
        for index in range(5):
            list_model.remove_item(index)
        list_canvas_item.update_layout(Geometry.IntPoint(), Geometry.IntSize(width=300, height=100))
        self.assertEqual([1, 3, 5, 7, 9], [typing.cast(GridFlowCanvasItem.GridFlowItemCanvasItem, canvas_item).item for canvas_item in list_canvas_item.canvas_items])
        # each item is 20px high.
        items_at_points = list[list[int]]()
        for row in range(5):
            canvas_items = list_canvas_item.canvas_items_at_point(50, row * 20 + 10)
            items_at_points.append([canvas_item.item for canvas_item in canvas_items if isinstance(canvas_item, GridFlowCanvasItem.GridFlowItemCanvasItem)])
        self.assertEqual([[1], [3], [5], [7], [9]], items_at_points)
        list_canvas_item.close()

    def test_removing_items_from_a_grid_draws_remaining_selected_items_as_selected(self) -> None:
        list_model = ListModel.ListModel[int]("items", items=list(range(10)))
        selection = Selection.IndexedSelection()

        def item_factory(item: typing.Any, is_selected_model: typing.Any) -> CanvasItem.AbstractCanvasItem:
            return CanvasItem.EmptyCanvasItem()

        grid_canvas_item = GridCanvasItem.GridCanvasItem2(list_model, selection, item_factory, GridFlowCanvasItem.GridFlowCanvasItemDelegate(), Geometry.IntSize(40, 40), key="items")
        selection.set_multiple({3, 6})
        list_model.remove_item(3)
        list_model.remove_item(0)
        self.assertEqual({6}, selected_items(list_model, selection))
        self.assertEqual({6}, drawn_selected_items(grid_canvas_item))
        grid_canvas_item.close()

    def test_inserting_item_before_selected_items_keeps_drawing_the_same_items_as_selected(self) -> None:
        list_model = ListModel.ListModel[int]("items", items=list(range(10)))
        selection = Selection.IndexedSelection()
        list_canvas_item = make_list_canvas_item(list_model, selection)
        selection.set_multiple({3, 4})
        list_model.insert_item(0, 100)
        self.assertEqual({4, 5}, selection.indexes)
        self.assertEqual({3, 4}, drawn_selected_items(list_canvas_item))
        list_canvas_item.close()

    def test_inserting_item_after_selected_items_keeps_drawing_the_same_items_as_selected(self) -> None:
        list_model = ListModel.ListModel[int]("items", items=list(range(10)))
        selection = Selection.IndexedSelection()
        list_canvas_item = make_list_canvas_item(list_model, selection)
        selection.set_multiple({3, 4})
        list_model.insert_item(8, 100)
        self.assertEqual({3, 4}, selection.indexes)
        self.assertEqual({3, 4}, drawn_selected_items(list_canvas_item))
        list_canvas_item.close()

    def test_inserting_item_among_selected_items_draws_the_new_item_as_unselected(self) -> None:
        list_model = ListModel.ListModel[int]("items", items=list(range(10)))
        selection = Selection.IndexedSelection()
        list_canvas_item = make_list_canvas_item(list_model, selection)
        selection.set_multiple({3, 4})
        list_model.insert_item(4, 100)
        self.assertEqual({3, 5}, selection.indexes)
        self.assertEqual({3, 4}, drawn_selected_items(list_canvas_item))
        list_canvas_item.close()

    def test_inserting_items_with_expanded_changed_event_keeps_drawing_the_same_items_as_selected(self) -> None:
        # a selection with expanded_changed_event fires its changed event while the insert is being handled.
        list_model = ListModel.ListModel[int]("items", items=list(range(10)))
        selection = Selection.IndexedSelection(expanded_changed_event=True)
        list_canvas_item = make_list_canvas_item(list_model, selection)
        selection.set_multiple({3, 4})
        list_model.insert_item(0, 100)
        list_model.insert_item(5, 101)
        list_model.remove_item(4)
        self.assertEqual({4}, drawn_selected_items(list_canvas_item))
        self.assertEqual(selected_items(list_model, selection), drawn_selected_items(list_canvas_item))
        list_canvas_item.close()

    def test_selection_set_draws_only_the_set_item_as_selected(self) -> None:
        list_model = ListModel.ListModel[int]("items", items=list(range(10)))
        selection = Selection.IndexedSelection()
        list_canvas_item = make_list_canvas_item(list_model, selection)
        selection.set_multiple({1, 2})
        selection.set(7)
        self.assertEqual({7}, drawn_selected_items(list_canvas_item))
        list_canvas_item.close()

    def test_selection_add_draws_the_added_item_as_selected(self) -> None:
        list_model = ListModel.ListModel[int]("items", items=list(range(10)))
        selection = Selection.IndexedSelection()
        list_canvas_item = make_list_canvas_item(list_model, selection)
        selection.set(1)
        selection.add(7)
        self.assertEqual({1, 7}, drawn_selected_items(list_canvas_item))
        list_canvas_item.close()

    def test_selection_extend_draws_the_extended_range_as_selected(self) -> None:
        list_model = ListModel.ListModel[int]("items", items=list(range(10)))
        selection = Selection.IndexedSelection()
        list_canvas_item = make_list_canvas_item(list_model, selection)
        selection.set(2)
        selection.extend(5)
        self.assertEqual({2, 3, 4, 5}, drawn_selected_items(list_canvas_item))
        list_canvas_item.close()

    def test_selection_toggle_draws_the_toggled_item_with_its_new_state(self) -> None:
        list_model = ListModel.ListModel[int]("items", items=list(range(10)))
        selection = Selection.IndexedSelection()
        list_canvas_item = make_list_canvas_item(list_model, selection)
        selection.set_multiple({2, 5})
        selection.toggle(5)
        self.assertEqual({2}, drawn_selected_items(list_canvas_item))
        selection.toggle(8)
        self.assertEqual({2, 8}, drawn_selected_items(list_canvas_item))
        list_canvas_item.close()

    def test_selection_clear_draws_no_item_as_selected(self) -> None:
        list_model = ListModel.ListModel[int]("items", items=list(range(10)))
        selection = Selection.IndexedSelection()
        list_canvas_item = make_list_canvas_item(list_model, selection)
        selection.set_multiple({2, 5})
        selection.clear()
        self.assertEqual(set(), drawn_selected_items(list_canvas_item))
        list_canvas_item.close()

    def test_selection_set_multiple_draws_only_the_new_items_as_selected(self) -> None:
        list_model = ListModel.ListModel[int]("items", items=list(range(10)))
        selection = Selection.IndexedSelection()
        list_canvas_item = make_list_canvas_item(list_model, selection)
        selection.set_multiple({1, 2, 3})
        selection.set_multiple({3, 4})
        self.assertEqual({3, 4}, drawn_selected_items(list_canvas_item))
        list_canvas_item.close()

    def test_selection_made_before_creation_is_kept_and_drawn_as_selected(self) -> None:
        # the selection passed in already refers to the items in the list model, so creating the canvas item must not
        # shift it as though the items were being inserted.
        list_model = ListModel.ListModel[int]("items", items=list(range(10)))
        selection = Selection.IndexedSelection()
        selection.set_multiple({2, 5})
        list_canvas_item = make_list_canvas_item(list_model, selection)
        self.assertEqual({2, 5}, selection.indexes)
        self.assertEqual({2, 5}, drawn_selected_items(list_canvas_item))
        list_canvas_item.close()

    def test_shared_selection_made_before_creation_is_drawn_as_selected(self) -> None:
        list_model = ListModel.ListModel[int]("items", items=list(range(10)))
        selection = Selection.IndexedSelection()
        selection.set_multiple({2, 5})
        list_canvas_item = make_list_canvas_item(list_model, selection, is_shared_selection=True)
        self.assertEqual({2, 5}, drawn_selected_items(list_canvas_item))
        list_canvas_item.close()

    def test_shared_selection_adjusted_before_removal_is_handled_draws_remaining_selected_items_as_selected(self) -> None:
        # the owner of a shared selection may adjust it before the canvas item handles the removal, so for a moment the
        # selection indexes refer to the list after the removal while the canvas items still match the list before it.
        list_model = ListModel.ListModel[int]("items", items=list(range(10)))
        selection = Selection.IndexedSelection(expanded_changed_event=True)
        item_removed_listener = list_model.item_removed_event.listen(lambda key, item, index: selection.remove_index(index))
        list_canvas_item = make_list_canvas_item(list_model, selection, is_shared_selection=True)
        selection.set_multiple({2, 5, 8})
        list_model.remove_item(5)
        list_model.remove_item(0)
        self.assertEqual({2, 8}, selected_items(list_model, selection))
        self.assertEqual({2, 8}, drawn_selected_items(list_canvas_item))
        list_canvas_item.close()
        del item_removed_listener

    def test_shared_selection_adjusted_after_removal_is_handled_draws_remaining_selected_items_as_selected(self) -> None:
        list_model = ListModel.ListModel[int]("items", items=list(range(10)))
        selection = Selection.IndexedSelection(expanded_changed_event=True)
        list_canvas_item = make_list_canvas_item(list_model, selection, is_shared_selection=True)
        item_removed_listener = list_model.item_removed_event.listen(lambda key, item, index: selection.remove_index(index))
        selection.set_multiple({2, 5, 8})
        list_model.remove_item(5)
        list_model.remove_item(0)
        self.assertEqual({2, 8}, selected_items(list_model, selection))
        self.assertEqual({2, 8}, drawn_selected_items(list_canvas_item))
        list_canvas_item.close()
        del item_removed_listener

    def test_shared_selection_adjusted_before_insertion_is_handled_keeps_drawing_the_same_items_as_selected(self) -> None:
        list_model = ListModel.ListModel[int]("items", items=list(range(10)))
        selection = Selection.IndexedSelection(expanded_changed_event=True)
        item_inserted_listener = list_model.item_inserted_event.listen(lambda key, item, index: selection.insert_index(index))
        list_canvas_item = make_list_canvas_item(list_model, selection, is_shared_selection=True)
        selection.set_multiple({3, 4})
        list_model.insert_item(0, 100)
        list_model.insert_item(5, 101)
        self.assertEqual({3, 4}, selected_items(list_model, selection))
        self.assertEqual({3, 4}, drawn_selected_items(list_canvas_item))
        list_canvas_item.close()
        del item_inserted_listener

    def test_shared_selection_changed_by_its_owner_is_drawn_by_every_canvas_item_sharing_it(self) -> None:
        list_model = ListModel.ListModel[int]("items", items=list(range(10)))
        selection = Selection.IndexedSelection(expanded_changed_event=True)
        list_canvas_item = make_list_canvas_item(list_model, selection, is_shared_selection=True)
        other_list_canvas_item = make_list_canvas_item(list_model, selection, is_shared_selection=True)
        selection.set_multiple({1, 2})
        selection.toggle(1)
        selection.add(6)
        self.assertEqual({2, 6}, drawn_selected_items(list_canvas_item))
        self.assertEqual({2, 6}, drawn_selected_items(other_list_canvas_item))
        list_canvas_item.close()
        other_list_canvas_item.close()

    def test_item_canvas_items_in_view_of_a_list_are_the_items_scrolled_into_view(self) -> None:
        # a client loads expensive content, such as an image, only for the items in view.
        list_model = ListModel.ListModel[int]("items", items=list(range(100)))
        list_canvas_item = make_list_canvas_item(list_model, Selection.IndexedSelection())
        scroll_area_canvas_item = CanvasItem.ScrollAreaCanvasItem(list_canvas_item)
        scroll_area_canvas_item.layout_immediate(Geometry.IntSize(width=300, height=100))
        item_canvas_items = [grid_flow_item_canvas_item._canvas_item for grid_flow_item_canvas_item in list_canvas_item._grid_flow_item_canvas_items]
        self.assertEqual(item_canvas_items[0:5], list(list_canvas_item.item_canvas_items_in_view))
        # 1010px down, at 20px per item, is partway into the item at index 50.
        scroll_area_canvas_item.update_content_origin(Geometry.IntPoint(y=-1010))
        self.assertEqual(item_canvas_items[50:56], list(list_canvas_item.item_canvas_items_in_view))
        scroll_area_canvas_item.close()

    def test_list_repaints_item_partly_in_view(self) -> None:
        list_model = ListModel.ListModel[int]("items", items=list(range(100)))
        list_canvas_item = make_list_canvas_item(list_model, Selection.IndexedSelection())
        scroll_area_canvas_item = CanvasItem.ScrollAreaCanvasItem(list_canvas_item)
        scroll_area_canvas_item.layout_immediate(Geometry.IntSize(width=300, height=100))
        # the view shows 1010px to 1110px, which holds parts of the 20px items at indexes 50 and 55.
        scroll_area_canvas_item.update_content_origin(Geometry.IntPoint(y=-1010))
        for index in (50, 55):
            update_count = list_canvas_item._update_count
            list_canvas_item._grid_flow_item_canvas_items[index].update()
            self.assertEqual(update_count + 1, list_canvas_item._update_count, f"item {index}")
        scroll_area_canvas_item.close()

    def test_list_skips_repaint_out_of_view(self) -> None:
        # an item updates when its thumbnail loads, even while it is out of view.
        list_model = ListModel.ListModel[int]("items", items=list(range(100)))
        list_canvas_item = make_list_canvas_item(list_model, Selection.IndexedSelection())
        scroll_area_canvas_item = CanvasItem.ScrollAreaCanvasItem(list_canvas_item)
        scroll_area_canvas_item.layout_immediate(Geometry.IntSize(width=300, height=100))
        # the view shows 1010px to 1110px, which holds the 20px items at indexes 50 to 55.
        scroll_area_canvas_item.update_content_origin(Geometry.IntPoint(y=-1010))
        update_count = list_canvas_item._update_count
        list_canvas_item._grid_flow_item_canvas_items[2].update()
        list_canvas_item._grid_flow_item_canvas_items[90].update()
        self.assertEqual(update_count, list_canvas_item._update_count)
        scroll_area_canvas_item.close()

    def test_grid_repaints_item_partly_in_view(self) -> None:
        list_model = ListModel.ListModel[int]("items", items=list(range(1000)))

        def item_factory(item: typing.Any, is_selected_model: typing.Any) -> CanvasItem.AbstractCanvasItem:
            return CanvasItem.EmptyCanvasItem()

        grid_canvas_item = GridCanvasItem.GridCanvasItem2(list_model, Selection.IndexedSelection(), item_factory, GridFlowCanvasItem.GridFlowCanvasItemDelegate(), Geometry.IntSize(80, 80), key="items")
        scroll_area_canvas_item = CanvasItem.ScrollAreaCanvasItem(grid_canvas_item)
        scroll_area_canvas_item.auto_resize_contents = True
        # four columns of 82px share the 330px width.
        scroll_area_canvas_item.layout_immediate(Geometry.IntSize(width=330, height=160))
        # the view shows 8040px to 8200px, which holds parts of rows 100 and 102 of 80px each. row 100 starts with the
        # item at index 400, and row 102 ends with the item at index 411.
        scroll_area_canvas_item.update_content_origin(Geometry.IntPoint(y=-8040))
        for index in (400, 411):
            update_count = grid_canvas_item._update_count
            grid_canvas_item._grid_flow_item_canvas_items[index].update()
            self.assertEqual(update_count + 1, grid_canvas_item._update_count, f"item {index}")
        scroll_area_canvas_item.close()

    def test_collapsed_grid_finds_items_in_view(self) -> None:
        list_model = ListModel.ListModel[int]("items", items=list(range(20)))

        def item_factory(item: typing.Any, is_selected_model: typing.Any) -> CanvasItem.AbstractCanvasItem:
            return CanvasItem.EmptyCanvasItem()

        grid_canvas_item = GridCanvasItem.GridCanvasItem2(list_model, Selection.IndexedSelection(), item_factory, GridFlowCanvasItem.GridFlowCanvasItemDelegate(), Geometry.IntSize(80, 80), key="items")
        scroll_area_canvas_item = CanvasItem.ScrollAreaCanvasItem(grid_canvas_item)
        scroll_area_canvas_item.auto_resize_contents = True
        # a panel collapsed to zero width gives a grid of zero width, and the view shows the top of the grid.
        scroll_area_canvas_item.layout_immediate(Geometry.IntSize(width=0, height=200))
        item_canvas_items = [grid_flow_item_canvas_item._canvas_item for grid_flow_item_canvas_item in grid_canvas_item._grid_flow_item_canvas_items]
        item_canvas_items_in_view = list(grid_canvas_item.item_canvas_items_in_view)
        self.assertEqual(item_canvas_items[:len(item_canvas_items_in_view)], item_canvas_items_in_view)
        scroll_area_canvas_item.close()

    def test_grid_finds_item_anywhere_in_its_column(self) -> None:
        # the item under the pointer receives hovers and context menus.
        list_model = ListModel.ListModel[int]("items", items=list(range(3)))

        def item_factory(item: typing.Any, is_selected_model: typing.Any) -> CanvasItem.AbstractCanvasItem:
            return CanvasItem.EmptyCanvasItem()

        grid_canvas_item = GridCanvasItem.GridCanvasItem2(list_model, Selection.IndexedSelection(), item_factory, GridFlowCanvasItem.GridFlowCanvasItemDelegate(), Geometry.IntSize(80, 80), key="items")
        # three columns of 83px share the 250px width, and three of 76px share 230px.
        for width, column_width in ((250, 83), (230, 76)):
            grid_canvas_item.update_layout(Geometry.IntPoint(), Geometry.IntSize(width=width, height=80))
            for column in range(3):
                for x in range(column * column_width, column * column_width + column_width):
                    items_at_point = [canvas_item.item for canvas_item in grid_canvas_item.canvas_items_at_point(x, 40) if isinstance(canvas_item, GridFlowCanvasItem.GridFlowItemCanvasItem)]
                    self.assertEqual([column], items_at_point, f"at x={x} in {width}px")
        grid_canvas_item.close()

    def test_grid_click_selects_item_under_pointer(self) -> None:
        list_model = ListModel.ListModel[int]("items", items=list(range(5)))
        selection = Selection.IndexedSelection()

        def item_factory(item: typing.Any, is_selected_model: typing.Any) -> CanvasItem.AbstractCanvasItem:
            return CanvasItem.EmptyCanvasItem()

        grid_canvas_item = GridCanvasItem.GridCanvasItem2(list_model, selection, item_factory, GridFlowCanvasItem.GridFlowCanvasItemDelegate(), Geometry.IntSize(80, 80), key="items")
        # three columns of 83px share the 250px width, so the second row holds the items at indexes 3 and 4.
        grid_canvas_item.update_layout(Geometry.IntPoint(), Geometry.IntSize(width=250, height=240))
        grid_canvas_item.simulate_click(Geometry.IntPoint(y=120, x=160))
        self.assertEqual({4}, selection.indexes)
        # a click where the second row has no item keeps the selection.
        grid_canvas_item.simulate_click(Geometry.IntPoint(y=120, x=200))
        self.assertEqual({4}, selection.indexes)
        # a click in the 1px strip to the right of the third column keeps the selection.
        grid_canvas_item.simulate_click(Geometry.IntPoint(y=40, x=249))
        self.assertEqual({4}, selection.indexes)
        grid_canvas_item.close()

    def test_grid_shows_tool_tip_of_item_under_pointer(self) -> None:
        class ToolTipDelegate(GridFlowCanvasItem.GridFlowCanvasItemDelegate):
            def item_tool_tip(self, item: typing.Any) -> str | None:
                # only the first item has a tool tip.
                return "first" if item == 0 else None

        list_model = ListModel.ListModel[int]("items", items=list(range(5)))

        def item_factory(item: typing.Any, is_selected_model: typing.Any) -> CanvasItem.AbstractCanvasItem:
            return CanvasItem.EmptyCanvasItem()

        grid_canvas_item = GridCanvasItem.GridCanvasItem2(list_model, Selection.IndexedSelection(), item_factory, ToolTipDelegate(), Geometry.IntSize(80, 80), key="items")
        # three columns of 83px share the 250px width, so the second row holds the items at indexes 3 and 4.
        grid_canvas_item.update_layout(Geometry.IntPoint(), Geometry.IntSize(width=250, height=240))
        # the pointer moves over the items at indexes 0 and 1, then to where the second row has no item.
        self.assertEqual([True, False, False], [grid_canvas_item.handle_tool_tip(x, y, 0, 0) for x, y in ((40, 40), (120, 40), (200, 120))])
        grid_canvas_item.close()

    def test_grid_drop_highlight_follows_pointer(self) -> None:
        class DropDelegate(GridFlowCanvasItem.GridFlowCanvasItemDelegate):
            def can_drop_mime_data(self, mime_data: UserInterface.MimeData, action: str, drop_index: int | None) -> bool:
                return True

        list_model = ListModel.ListModel[int]("items", items=list(range(5)))

        def item_factory(item: typing.Any, is_selected_model: typing.Any) -> CanvasItem.AbstractCanvasItem:
            return CanvasItem.EmptyCanvasItem()

        grid_canvas_item = GridCanvasItem.GridCanvasItem2(list_model, Selection.IndexedSelection(), item_factory, DropDelegate(), Geometry.IntSize(80, 80), key="items")
        # three columns of 83px share the 250px width, so the second row holds the items at indexes 3 and 4.
        grid_canvas_item.update_layout(Geometry.IntPoint(), Geometry.IntSize(width=250, height=240))
        mime_data = TestUI.MimeData()
        highlighted_items = list[list[int]]()
        # the drag moves over the items at indexes 4 and 0, then to where the second row has no item.
        for x, y in ((160, 120), (40, 40), (200, 120)):
            grid_canvas_item.drag_move(mime_data, x, y)
            highlighted_items.append([canvas_item.item for canvas_item in grid_canvas_item._grid_flow_item_canvas_items if canvas_item.is_dropping])
        self.assertEqual([[4], [0], []], highlighted_items)
        grid_canvas_item.close()

    def test_grid_double_click_reports_item_under_pointer(self) -> None:
        double_clicked_items = list[typing.Any]()

        class RecordingDelegate(GridFlowCanvasItem.GridFlowCanvasItemDelegate):
            def mouse_double_clicked_event(self, double_clicked_event: GridFlowCanvasItem.GridFlowCanvasItemDoubleClickedEvent) -> bool:
                double_clicked_items.append(double_clicked_event.item)
                return True

        list_model = ListModel.ListModel[int]("items", items=list(range(5)))

        def item_factory(item: typing.Any, is_selected_model: typing.Any) -> CanvasItem.AbstractCanvasItem:
            return CanvasItem.EmptyCanvasItem()

        grid_canvas_item = GridCanvasItem.GridCanvasItem2(list_model, Selection.IndexedSelection(), item_factory, RecordingDelegate(), Geometry.IntSize(80, 80), key="items")
        # three columns of 83px share the 250px width, so the second row holds the items at indexes 3 and 4.
        grid_canvas_item.update_layout(Geometry.IntPoint(), Geometry.IntSize(width=250, height=240))
        grid_canvas_item.mouse_double_clicked(40, 40, CanvasItem.KeyboardModifiers())
        grid_canvas_item.mouse_double_clicked(200, 120, CanvasItem.KeyboardModifiers())
        self.assertEqual([0], double_clicked_items)
        grid_canvas_item.close()

    def test_grid_drag_starts_with_selected_items(self) -> None:
        dragged_items = list[list[str]]()

        class RecordingDelegate(GridFlowCanvasItem.GridFlowCanvasItemDelegate):
            def drag_started_event(self, event: GridFlowCanvasItem.GridFlowCanvasItemDragStartedEvent) -> bool:
                dragged_items.append(sorted(event.selected_items))
                return True

        list_model = ListModel.ListModel[str]("items", items=["a", "b", "c", "d", "e"])
        selection = Selection.IndexedSelection()

        def item_factory(item: typing.Any, is_selected_model: typing.Any) -> CanvasItem.AbstractCanvasItem:
            return CanvasItem.EmptyCanvasItem()

        grid_canvas_item = GridCanvasItem.GridCanvasItem2(list_model, selection, item_factory, RecordingDelegate(), Geometry.IntSize(80, 80), key="items")
        # three columns of 83px share the 250px width, so the first row holds the items at indexes 0 to 2.
        grid_canvas_item.update_layout(Geometry.IntPoint(), Geometry.IntSize(width=250, height=240))
        selection.set_multiple({0, 2, 4})
        # a drag which starts on the selected item at index 2 carries every selected item, and one which starts on the
        # item at index 1 carries only that item.
        grid_canvas_item.simulate_drag(Geometry.IntPoint(y=40, x=200), Geometry.IntPoint(y=40, x=230))
        grid_canvas_item.simulate_drag(Geometry.IntPoint(y=40, x=120), Geometry.IntPoint(y=40, x=150))
        self.assertEqual([["a", "c", "e"], ["b"]], dragged_items)
        grid_canvas_item.close()

    def test_grid_context_menu_reports_selected_items(self) -> None:
        context_menu_items = list[list[str]]()

        class RecordingDelegate(GridFlowCanvasItem.GridFlowCanvasItemDelegate):
            def context_menu_event(self, event: GridFlowCanvasItem.GridFlowCanvasItemContextMenuEvent) -> bool:
                context_menu_items.append(sorted(event.selected_items))
                return True

        list_model = ListModel.ListModel[str]("items", items=["a", "b", "c", "d", "e"])
        selection = Selection.IndexedSelection()

        def item_factory(item: typing.Any, is_selected_model: typing.Any) -> CanvasItem.AbstractCanvasItem:
            return CanvasItem.EmptyCanvasItem()

        grid_canvas_item = GridCanvasItem.GridCanvasItem2(list_model, selection, item_factory, RecordingDelegate(), Geometry.IntSize(80, 80), key="items")
        grid_canvas_item.update_layout(Geometry.IntPoint(), Geometry.IntSize(width=250, height=240))
        selection.set_multiple({0, 2, 4})
        # a context menu on the selected item at index 2 reports every selected item, and one on the item at index 1
        # reports only that item.
        grid_canvas_item._grid_flow_item_canvas_items[2].context_menu_event(5, 5, 0, 0)
        grid_canvas_item._grid_flow_item_canvas_items[1].context_menu_event(5, 5, 0, 0)
        self.assertEqual([["a", "c", "e"], ["b"]], context_menu_items)
        grid_canvas_item.close()

    def test_grid_drag_orders_items_by_index(self) -> None:
        dragged_items = list[list[str]]()

        class RecordingDelegate(GridFlowCanvasItem.GridFlowCanvasItemDelegate):
            def drag_started_event(self, event: GridFlowCanvasItem.GridFlowCanvasItemDragStartedEvent) -> bool:
                dragged_items.append(list(event.selected_items))
                return True

        list_model = ListModel.ListModel[str]("items", items=["a", "b", "c", "d", "e", "f", "g", "h", "i", "j"])
        selection = Selection.IndexedSelection()

        def item_factory(item: typing.Any, is_selected_model: typing.Any) -> CanvasItem.AbstractCanvasItem:
            return CanvasItem.EmptyCanvasItem()

        grid_canvas_item = GridCanvasItem.GridCanvasItem2(list_model, selection, item_factory, RecordingDelegate(), Geometry.IntSize(80, 80), key="items")
        # three columns of 83px share the 250px width, so the item at index 1 is in the middle of the first row.
        grid_canvas_item.update_layout(Geometry.IntPoint(), Geometry.IntSize(width=250, height=320))
        # the set of selected indexes yields 8 before 1.
        selection.set_multiple({1, 8})
        grid_canvas_item.simulate_drag(Geometry.IntPoint(y=40, x=120), Geometry.IntPoint(y=40, x=150))
        self.assertEqual([["b", "i"]], dragged_items)
        grid_canvas_item.close()

    def test_grid_context_menu_orders_items_by_index(self) -> None:
        context_menu_items = list[list[str]]()

        class RecordingDelegate(GridFlowCanvasItem.GridFlowCanvasItemDelegate):
            def context_menu_event(self, event: GridFlowCanvasItem.GridFlowCanvasItemContextMenuEvent) -> bool:
                context_menu_items.append(list(event.selected_items))
                return True

        list_model = ListModel.ListModel[str]("items", items=["a", "b", "c", "d", "e", "f", "g", "h", "i", "j"])
        selection = Selection.IndexedSelection()

        def item_factory(item: typing.Any, is_selected_model: typing.Any) -> CanvasItem.AbstractCanvasItem:
            return CanvasItem.EmptyCanvasItem()

        grid_canvas_item = GridCanvasItem.GridCanvasItem2(list_model, selection, item_factory, RecordingDelegate(), Geometry.IntSize(80, 80), key="items")
        grid_canvas_item.update_layout(Geometry.IntPoint(), Geometry.IntSize(width=250, height=320))
        # the set of selected indexes yields 8 before 1.
        selection.set_multiple({1, 8})
        grid_canvas_item._grid_flow_item_canvas_items[1].context_menu_event(5, 5, 0, 0)
        self.assertEqual([["b", "i"]], context_menu_items)
        grid_canvas_item.close()

    def test_grid_drop_highlight_moves_after_removal(self) -> None:
        class DropDelegate(GridFlowCanvasItem.GridFlowCanvasItemDelegate):
            def can_drop_mime_data(self, mime_data: UserInterface.MimeData, action: str, drop_index: int | None) -> bool:
                return True

        list_model = ListModel.ListModel[int]("items", items=list(range(5)))

        def item_factory(item: typing.Any, is_selected_model: typing.Any) -> CanvasItem.AbstractCanvasItem:
            return CanvasItem.EmptyCanvasItem()

        grid_canvas_item = GridCanvasItem.GridCanvasItem2(list_model, Selection.IndexedSelection(), item_factory, DropDelegate(), Geometry.IntSize(80, 80), key="items")
        # three columns of 83px share the 250px width, so the second row holds the items at indexes 3 and 4.
        grid_canvas_item.update_layout(Geometry.IntPoint(), Geometry.IntSize(width=250, height=240))
        mime_data = TestUI.MimeData()
        # an item before the highlighted item is removed during the drag, and the drag then moves to the first item.
        grid_canvas_item.drag_move(mime_data, 160, 120)
        list_model.remove_item(0)
        grid_canvas_item.drag_move(mime_data, 40, 40)
        self.assertEqual([1], [canvas_item.item for canvas_item in grid_canvas_item._grid_flow_item_canvas_items if canvas_item.is_dropping])
        grid_canvas_item.close()

    def test_item_canvas_items_in_view_of_a_grid_are_the_items_scrolled_into_view(self) -> None:
        list_model = ListModel.ListModel[int]("items", items=list(range(1000)))

        def item_factory(item: typing.Any, is_selected_model: typing.Any) -> CanvasItem.AbstractCanvasItem:
            return CanvasItem.EmptyCanvasItem()

        grid_canvas_item = GridCanvasItem.GridCanvasItem2(list_model, Selection.IndexedSelection(), item_factory, GridFlowCanvasItem.GridFlowCanvasItemDelegate(), Geometry.IntSize(80, 80), key="items")
        scroll_area_canvas_item = CanvasItem.ScrollAreaCanvasItem(grid_canvas_item)
        scroll_area_canvas_item.auto_resize_contents = True
        scroll_area_canvas_item.layout_immediate(Geometry.IntSize(width=320, height=160))
        item_canvas_items = [grid_flow_item_canvas_item._canvas_item for grid_flow_item_canvas_item in grid_canvas_item._grid_flow_item_canvas_items]
        # four columns of 80px, and two rows of 80px.
        self.assertEqual(item_canvas_items[0:8], list(grid_canvas_item.item_canvas_items_in_view))
        # 8040px down, at 80px per row, is partway into row 100, and the view extends partway into row 102.
        scroll_area_canvas_item.update_content_origin(Geometry.IntPoint(y=-8040))
        self.assertEqual(item_canvas_items[400:412], list(grid_canvas_item.item_canvas_items_in_view))
        scroll_area_canvas_item.close()

    def test_grid_height_fits_every_row(self) -> None:
        list_model = ListModel.ListModel[int]("items", items=list(range(20)))

        def item_factory(item: typing.Any, is_selected_model: typing.Any) -> CanvasItem.AbstractCanvasItem:
            return CanvasItem.EmptyCanvasItem()

        grid_canvas_item = GridCanvasItem.GridCanvasItem2(list_model, Selection.IndexedSelection(), item_factory, GridFlowCanvasItem.GridFlowCanvasItemDelegate(), Geometry.IntSize(80, 80), key="items")
        # four columns of 75px share the 300px width, so the 20 items take five rows of 80px.
        grid_canvas_item.update_layout(Geometry.IntPoint(), Geometry.IntSize(width=300, height=100))
        self.assertEqual(Geometry.IntSize(width=300, height=400), grid_canvas_item.canvas_size)
        grid_canvas_item.close()

    def test_grid_down_arrow_selects_next_row(self) -> None:
        list_model = ListModel.ListModel[int]("items", items=list(range(20)))
        selection = Selection.IndexedSelection()

        def item_factory(item: typing.Any, is_selected_model: typing.Any) -> CanvasItem.AbstractCanvasItem:
            return CanvasItem.EmptyCanvasItem()

        grid_canvas_item = GridCanvasItem.GridCanvasItem2(list_model, selection, item_factory, GridFlowCanvasItem.GridFlowCanvasItemDelegate(), Geometry.IntSize(80, 80), key="items")
        # four columns of 75px share the 300px width.
        grid_canvas_item.update_layout(Geometry.IntPoint(), Geometry.IntSize(width=300, height=400))
        selection.set(1)
        grid_canvas_item.key_pressed(TestUI.Key("", "down", CanvasItem.KeyboardModifiers()))
        self.assertEqual({5}, selection.indexes)
        grid_canvas_item.close()

    def test_grid_up_arrow_selects_previous_row(self) -> None:
        list_model = ListModel.ListModel[int]("items", items=list(range(20)))
        selection = Selection.IndexedSelection()

        def item_factory(item: typing.Any, is_selected_model: typing.Any) -> CanvasItem.AbstractCanvasItem:
            return CanvasItem.EmptyCanvasItem()

        grid_canvas_item = GridCanvasItem.GridCanvasItem2(list_model, selection, item_factory, GridFlowCanvasItem.GridFlowCanvasItemDelegate(), Geometry.IntSize(80, 80), key="items")
        # four columns of 75px share the 300px width.
        grid_canvas_item.update_layout(Geometry.IntPoint(), Geometry.IntSize(width=300, height=400))
        selection.set(6)
        grid_canvas_item.key_pressed(TestUI.Key("", "up", CanvasItem.KeyboardModifiers()))
        self.assertEqual({2}, selection.indexes)
        grid_canvas_item.close()

    def test_item_canvas_items_in_view_are_empty_while_a_container_is_hidden(self) -> None:
        # a list in a hidden tab, for instance, has no items in view.
        list_model = ListModel.ListModel[int]("items", items=list(range(100)))
        list_canvas_item = make_list_canvas_item(list_model, Selection.IndexedSelection())
        scroll_area_canvas_item = CanvasItem.ScrollAreaCanvasItem(list_canvas_item)
        scroll_area_canvas_item.layout_immediate(Geometry.IntSize(width=300, height=100))
        scroll_area_canvas_item.visible = False
        self.assertEqual(list(), list(list_canvas_item.item_canvas_items_in_view))
        scroll_area_canvas_item.close()

    def test_items_in_view_changed_event_fires_when_scrolled(self) -> None:
        list_model = ListModel.ListModel[int]("items", items=list(range(100)))
        list_canvas_item = make_list_canvas_item(list_model, Selection.IndexedSelection())
        scroll_area_canvas_item = CanvasItem.ScrollAreaCanvasItem(list_canvas_item)
        scroll_area_canvas_item.layout_immediate(Geometry.IntSize(width=300, height=100))
        fired_count = 0

        def handle_items_in_view_changed() -> None:
            nonlocal fired_count
            fired_count += 1

        items_in_view_changed_listener = list_canvas_item.items_in_view_changed_event.listen(handle_items_in_view_changed)
        scroll_area_canvas_item.update_content_origin(Geometry.IntPoint(y=-1000))
        self.assertLess(0, fired_count)
        scroll_area_canvas_item.close()

    def test_items_in_view_changed_event_fires_when_an_item_is_inserted(self) -> None:
        # inserting an item moves the items after it, so the items in view change without scrolling.
        list_model = ListModel.ListModel[int]("items", items=list(range(100)))
        list_canvas_item = make_list_canvas_item(list_model, Selection.IndexedSelection())
        scroll_area_canvas_item = CanvasItem.ScrollAreaCanvasItem(list_canvas_item)
        scroll_area_canvas_item.layout_immediate(Geometry.IntSize(width=300, height=100))
        fired_count = 0

        def handle_items_in_view_changed() -> None:
            nonlocal fired_count
            fired_count += 1

        items_in_view_changed_listener = list_canvas_item.items_in_view_changed_event.listen(handle_items_in_view_changed)
        list_model.insert_item(0, 100)
        self.assertLess(0, fired_count)
        scroll_area_canvas_item.close()

    def test_items_in_view_changed_event_fires_when_the_scroll_area_is_resized(self) -> None:
        # a window made taller shows more items.
        list_model = ListModel.ListModel[int]("items", items=list(range(100)))
        list_canvas_item = make_list_canvas_item(list_model, Selection.IndexedSelection())
        scroll_area_canvas_item = CanvasItem.ScrollAreaCanvasItem(list_canvas_item)
        scroll_area_canvas_item.layout_immediate(Geometry.IntSize(width=300, height=100))
        fired_count = 0

        def handle_items_in_view_changed() -> None:
            nonlocal fired_count
            fired_count += 1

        items_in_view_changed_listener = list_canvas_item.items_in_view_changed_event.listen(handle_items_in_view_changed)
        scroll_area_canvas_item.layout_immediate(Geometry.IntSize(width=300, height=200))
        self.assertLess(0, fired_count)
        self.assertEqual(10, len(list_canvas_item.item_canvas_items_in_view))
        scroll_area_canvas_item.close()

    def test_window_delete_with_a_grid_focused_and_nothing_selected_stops_at_the_grid(self) -> None:
        # Edit > Delete goes on to the window's own handle_delete when the focused grid declines it. in nionswift that
        # deletes something which the grid doesn't show, so a grid with nothing selected must take the request itself.
        delete_events = list[GridFlowCanvasItem.GridFlowCanvasItemDeleteEvent]()
        window_delete_count = 0

        class RecordingDelegate(GridFlowCanvasItem.GridFlowCanvasItemDelegate):
            def delete_event(self, delete_event: GridFlowCanvasItem.GridFlowCanvasItemDeleteEvent) -> bool:
                delete_events.append(delete_event)
                return True

        class RecordingWindow(Window.Window):
            # the window's Delete action is enabled only for a window which handles delete.
            def handle_delete(self) -> bool:
                nonlocal window_delete_count
                window_delete_count += 1
                return True

        def item_factory(item: typing.Any, is_selected_model: typing.Any) -> CanvasItem.AbstractCanvasItem:
            return CanvasItem.EmptyCanvasItem()

        app = Application.BaseApplication(TestUI.UserInterface())
        app.initialize()
        self.addCleanup(app.deinitialize)
        window = RecordingWindow(app.ui, app=app)
        self.addCleanup(window.close)
        list_model = ListModel.ListModel[int]("items", items=list(range(10)))
        list_canvas_item = ListCanvasItem.ListCanvasItem2(list_model, Selection.IndexedSelection(), item_factory, RecordingDelegate(), item_height=20, key="items")
        canvas_widget = app.ui.create_canvas_widget()
        canvas_widget.canvas_item.add_canvas_item(list_canvas_item)
        window.attach_widget(canvas_widget)
        canvas_widget.canvas_item.update_layout(Geometry.IntPoint(), Geometry.IntSize(width=300, height=200))
        canvas_widget.focused = True
        window.perform_action("window.delete")
        self.assertEqual([], delete_events)
        self.assertEqual(0, window_delete_count)

    def test_delete_key_gives_the_delete_event_the_key_origin_and_the_window_delete_action_gives_it_none(self) -> None:
        # nionswift logs the Delete key with the key origin, and the window's Delete action with the origin its action context carries.
        delete_events = list[GridFlowCanvasItem.GridFlowCanvasItemDeleteEvent]()

        class RecordingDelegate(GridFlowCanvasItem.GridFlowCanvasItemDelegate):
            def delete_event(self, delete_event: GridFlowCanvasItem.GridFlowCanvasItemDeleteEvent) -> bool:
                delete_events.append(delete_event)
                return True

        class DeletingWindow(Window.Window):
            # the window's Delete action is enabled only for a window which handles delete.
            def handle_delete(self) -> bool:
                return True

        def item_factory(item: typing.Any, is_selected_model: typing.Any) -> CanvasItem.AbstractCanvasItem:
            return CanvasItem.EmptyCanvasItem()

        app = Application.BaseApplication(TestUI.UserInterface())
        app.initialize()
        self.addCleanup(app.deinitialize)
        window = DeletingWindow(app.ui, app=app)
        self.addCleanup(window.close)
        list_model = ListModel.ListModel[int]("items", items=list(range(10)))
        list_canvas_item = ListCanvasItem.ListCanvasItem2(list_model, Selection.IndexedSelection(), item_factory, RecordingDelegate(), item_height=20, key="items")
        canvas_widget = app.ui.create_canvas_widget()
        canvas_widget.canvas_item.add_canvas_item(list_canvas_item)
        window.attach_widget(canvas_widget)
        canvas_widget.canvas_item.update_layout(Geometry.IntPoint(), Geometry.IntSize(width=300, height=200))
        canvas_widget.focused = True
        list_canvas_item.simulate_click(Geometry.IntPoint(y=70, x=50))
        list_canvas_item.key_pressed(TestUI.Key(str(), "delete", CanvasItem.KeyboardModifiers()))
        window.perform_action("window.delete")
        self.assertEqual([Window.ActionOrigin.KEY, None], [delete_event.invoked_from for delete_event in delete_events])

    def test_delete_edit_command_runs_the_action_the_delegate_of_a_focused_grid_provides(self) -> None:
        # the delete event must not run as well, or the items are deleted twice.
        calls = list[str]()

        class DeleteItemsTestAction(Window.Action):
            action_id = "grid_flow_canvas_item_test.delete_items"
            action_name = "Delete Items Test"

            def execute(self, context: Window.ActionContext) -> Window.ActionResult:
                calls.append("action")
                return Window.ActionResult(Window.ActionStatus.FINISHED)

        class ActionProvidingDelegate(GridFlowCanvasItem.GridFlowCanvasItemDelegate):
            def __init__(self, window: Window.Window) -> None:
                self.__window = window

            def delete_event(self, delete_event: GridFlowCanvasItem.GridFlowCanvasItemDeleteEvent) -> bool:
                calls.append("delete_event")
                return True

            def get_delete_action(self, delete_event: GridFlowCanvasItem.GridFlowCanvasItemDeleteEvent) -> Window.BoundAction | None:
                return Window.BoundAction(DeleteItemsTestAction(), self.__window._get_action_context())

        def item_factory(item: typing.Any, is_selected_model: typing.Any) -> CanvasItem.AbstractCanvasItem:
            return CanvasItem.EmptyCanvasItem()

        app = Application.BaseApplication(TestUI.UserInterface())
        app.initialize()
        self.addCleanup(app.deinitialize)
        window = Window.Window(app.ui, app=app)
        self.addCleanup(window.close)
        list_model = ListModel.ListModel[int]("items", items=list(range(10)))
        selection = Selection.IndexedSelection()
        grid_canvas_item = GridCanvasItem.GridCanvasItem2(list_model, selection, item_factory, ActionProvidingDelegate(window), item_size=Geometry.IntSize(40, 40))
        canvas_widget = app.ui.create_canvas_widget()
        canvas_widget.canvas_item.add_canvas_item(grid_canvas_item)
        window.attach_widget(canvas_widget)
        canvas_widget.canvas_item.update_layout(Geometry.IntPoint(), Geometry.IntSize(width=300, height=200))
        grid_canvas_item.request_focus()
        selection.set(3)
        window.perform_edit_command("delete", invoked_from=Window.ActionOrigin.MENU)
        self.assertEqual(["action"], calls, "Delete does not run the action the grid's delegate provides once, in place of its delete event")

    def test_delete_edit_command_gives_the_delete_event_to_a_delegate_of_a_focused_grid_which_provides_no_action(self) -> None:
        delete_events = list[GridFlowCanvasItem.GridFlowCanvasItemDeleteEvent]()

        class RecordingDelegate(GridFlowCanvasItem.GridFlowCanvasItemDelegate):
            def delete_event(self, delete_event: GridFlowCanvasItem.GridFlowCanvasItemDeleteEvent) -> bool:
                delete_events.append(delete_event)
                return True

        def item_factory(item: typing.Any, is_selected_model: typing.Any) -> CanvasItem.AbstractCanvasItem:
            return CanvasItem.EmptyCanvasItem()

        app = Application.BaseApplication(TestUI.UserInterface())
        app.initialize()
        self.addCleanup(app.deinitialize)
        window = Window.Window(app.ui, app=app)
        self.addCleanup(window.close)
        list_model = ListModel.ListModel[int]("items", items=list(range(10)))
        selection = Selection.IndexedSelection()
        grid_canvas_item = GridCanvasItem.GridCanvasItem2(list_model, selection, item_factory, RecordingDelegate(), item_size=Geometry.IntSize(40, 40))
        canvas_widget = app.ui.create_canvas_widget()
        canvas_widget.canvas_item.add_canvas_item(grid_canvas_item)
        window.attach_widget(canvas_widget)
        canvas_widget.canvas_item.update_layout(Geometry.IntPoint(), Geometry.IntSize(width=300, height=200))
        grid_canvas_item.request_focus()
        selection.set(3)
        window.perform_edit_command("delete", invoked_from=Window.ActionOrigin.MENU)
        self.assertEqual([[3]], [list(delete_event.selected_items) for delete_event in delete_events], "Delete does not give the selected item to the grid's delete event once")

    def test_delete_key_after_command_clicking_the_anchor_item_off_deletes_only_the_item_still_selected(self) -> None:
        # command-clicking the anchor item off leaves the selection's anchor on it, but it is no longer selected.
        delete_events = list[GridFlowCanvasItem.GridFlowCanvasItemDeleteEvent]()

        class RecordingDelegate(GridFlowCanvasItem.GridFlowCanvasItemDelegate):
            def delete_event(self, delete_event: GridFlowCanvasItem.GridFlowCanvasItemDeleteEvent) -> bool:
                delete_events.append(delete_event)
                return True

        def item_factory(item: typing.Any, is_selected_model: typing.Any) -> CanvasItem.AbstractCanvasItem:
            return CanvasItem.EmptyCanvasItem()

        list_model = ListModel.ListModel[int]("items", items=list(range(10)))
        list_canvas_item = ListCanvasItem.ListCanvasItem2(list_model, Selection.IndexedSelection(), item_factory, RecordingDelegate(), item_height=20, key="items")
        list_canvas_item.update_layout(Geometry.IntPoint(), Geometry.IntSize(width=300, height=200))
        command_modifiers = CanvasItem.KeyboardModifiers(control=True)
        list_canvas_item.simulate_click(Geometry.IntPoint(y=10, x=50))
        list_canvas_item.simulate_click(Geometry.IntPoint(y=30, x=50), command_modifiers)
        list_canvas_item.simulate_click(Geometry.IntPoint(y=10, x=50), command_modifiers)
        list_canvas_item.key_pressed(TestUI.Key(str(), "delete", CanvasItem.KeyboardModifiers()))
        self.assertEqual([[1]], [list(delete_event.selected_items) for delete_event in delete_events])
        list_canvas_item.close()

    def test_return_with_nothing_selected_does_not_ask_the_delegate_to_select(self) -> None:
        select_events = list[GridFlowCanvasItem.GridFlowCanvasItemSelectEvent]()

        class RecordingDelegate(GridFlowCanvasItem.GridFlowCanvasItemDelegate):
            def select_event(self, select_event: GridFlowCanvasItem.GridFlowCanvasItemSelectEvent) -> bool:
                select_events.append(select_event)
                return True

        def item_factory(item: typing.Any, is_selected_model: typing.Any) -> CanvasItem.AbstractCanvasItem:
            return CanvasItem.EmptyCanvasItem()

        list_model = ListModel.ListModel[int]("items", items=list(range(10)))
        list_canvas_item = ListCanvasItem.ListCanvasItem2(list_model, Selection.IndexedSelection(), item_factory, RecordingDelegate(), item_height=20, key="items")
        list_canvas_item.key_pressed(TestUI.Key(str(), "return", CanvasItem.KeyboardModifiers()))
        self.assertEqual([], select_events)
        list_canvas_item.close()

    def test_letter_key_after_the_selected_last_item_is_removed_gives_the_delegate_no_items(self) -> None:
        # a grid with its own selection, as a list view has, removes the index of an item removed from its list. the
        # anchor can then be past the end of the list.
        key_events = list[GridFlowCanvasItem.GridFlowCanvasItemKeyPressedEvent]()

        class RecordingDelegate(GridFlowCanvasItem.GridFlowCanvasItemDelegate):
            def key_pressed_event(self, key_event: GridFlowCanvasItem.GridFlowCanvasItemKeyPressedEvent) -> bool:
                key_events.append(key_event)
                return True

        def item_factory(item: typing.Any, is_selected_model: typing.Any) -> CanvasItem.AbstractCanvasItem:
            return CanvasItem.EmptyCanvasItem()

        list_model = ListModel.ListModel[int]("items", items=list(range(10)))
        list_canvas_item = ListCanvasItem.ListCanvasItem2(list_model, Selection.IndexedSelection(), item_factory, RecordingDelegate(), item_height=20, key="items")
        list_canvas_item.update_layout(Geometry.IntPoint(), Geometry.IntSize(width=300, height=200))
        list_canvas_item.simulate_click(Geometry.IntPoint(y=190, x=50))
        list_model.remove_item(9)
        list_canvas_item.key_pressed(TestUI.Key("v", "v", CanvasItem.KeyboardModifiers()))
        self.assertEqual([(None, [])], [(key_event.item, list(key_event.selected_items)) for key_event in key_events])
        list_canvas_item.close()

    def test_command_double_click_after_command_clicking_the_anchor_item_off_gives_the_delegate_only_selected_items(self) -> None:
        # command-clicking the anchor item off leaves the selection's anchor on it, and command-clicking another item
        # adds it without moving the anchor. a double click arrives as a click followed by a double click.
        double_clicked_events = list[GridFlowCanvasItem.GridFlowCanvasItemDoubleClickedEvent]()

        class RecordingDelegate(GridFlowCanvasItem.GridFlowCanvasItemDelegate):
            def mouse_double_clicked_event(self, double_clicked_event: GridFlowCanvasItem.GridFlowCanvasItemDoubleClickedEvent) -> bool:
                double_clicked_events.append(double_clicked_event)
                return True

        def item_factory(item: typing.Any, is_selected_model: typing.Any) -> CanvasItem.AbstractCanvasItem:
            return CanvasItem.EmptyCanvasItem()

        list_model = ListModel.ListModel[int]("items", items=list(range(10)))
        list_canvas_item = ListCanvasItem.ListCanvasItem2(list_model, Selection.IndexedSelection(), item_factory, RecordingDelegate(), item_height=20, key="items")
        list_canvas_item.update_layout(Geometry.IntPoint(), Geometry.IntSize(width=300, height=200))
        command_modifiers = CanvasItem.KeyboardModifiers(control=True)
        list_canvas_item.simulate_click(Geometry.IntPoint(y=10, x=50))
        list_canvas_item.simulate_click(Geometry.IntPoint(y=30, x=50), command_modifiers)
        list_canvas_item.simulate_click(Geometry.IntPoint(y=10, x=50), command_modifiers)
        list_canvas_item.simulate_click(Geometry.IntPoint(y=50, x=50), command_modifiers)
        list_canvas_item.mouse_double_clicked(50, 50, command_modifiers)
        list_canvas_item.mouse_released(50, 50, command_modifiers)
        self.assertEqual([(2, [1, 2])], [(double_clicked_event.item, list(double_clicked_event.selected_items)) for double_clicked_event in double_clicked_events])
        list_canvas_item.close()

    def test_select_all_edit_command_is_disabled_and_keeps_the_selection_of_a_focused_list_which_allows_one_selected_item(self) -> None:
        # such a list is the list of a declarative list box. giving its selection every item clears it.
        app = Application.BaseApplication(TestUI.UserInterface())
        app.initialize()
        self.addCleanup(app.deinitialize)
        window = Window.Window(app.ui, app=app)
        self.addCleanup(window.close)
        window.build_menu(None, [{"type": "menu", "menu_id": "edit", "title": "Edit", "items": [{"type": "edit_command", "edit_command_id": "select_all"}]}])
        list_model = ListModel.ListModel[int]("items", items=list(range(10)))
        selection = Selection.IndexedSelection(Selection.Style.single_or_none)
        list_canvas_item = make_list_canvas_item(list_model, selection)
        canvas_widget = app.ui.create_canvas_widget()
        canvas_widget.canvas_item.add_canvas_item(list_canvas_item)
        window.attach_widget(canvas_widget)
        canvas_widget.canvas_item.update_layout(Geometry.IntPoint(), Geometry.IntSize(width=300, height=200))
        list_canvas_item.request_focus()
        selection.set(3)
        # build_menu publishes each top level menu as an attribute named after its menu id.
        menu = typing.cast(UserInterface.Menu, getattr(window, "_edit_menu"))
        menu.about_to_show()
        menu_action = menu.items[0].action
        assert menu_action
        self.assertFalse(menu_action.enabled, "Select All is enabled for a list which allows one selected item")
        menu_action.trigger()
        self.assertEqual({3}, selection.indexes, "Select All changes the selection of a list which allows one selected item")

    def test_closed_list_releases_its_scroll_area(self) -> None:
        # a closed list which is still referenced must not keep its scroll area alive.
        list_model = ListModel.ListModel[int]("items", items=list(range(100)))
        list_canvas_item = make_list_canvas_item(list_model, Selection.IndexedSelection())
        scroll_area_canvas_item = CanvasItem.ScrollAreaCanvasItem(list_canvas_item)
        scroll_area_canvas_item.layout_immediate(Geometry.IntSize(width=300, height=100))
        self.assertEqual(1, scroll_area_canvas_item.content_updated_event.listener_count)
        scroll_area_canvas_item.close()
        self.assertEqual(0, scroll_area_canvas_item.content_updated_event.listener_count)


if __name__ == '__main__':
    unittest.main()
