from __future__ import annotations

# standard libraries
import asyncio
import dataclasses
import functools
import gettext
import re
import typing

# local libraries
from nion.ui import CanvasItem
from nion.ui import Dialog
from nion.ui import GridFlowCanvasItem
from nion.ui import UserInterface
from nion.ui import Window
from nion.ui import Widgets
from nion.utils import Binding
from nion.utils import Event
from nion.utils import ListModel
from nion.utils import Model
from nion.utils import Observable
from nion.utils import Registry
from nion.utils import Selection

if typing.TYPE_CHECKING:
    from nion.ui import Application


UIDescription = typing.Mapping[str, typing.Any]  # when napolean works: typing.NewType("UIDescription", typing.Dict)
UIDescriptionResult = typing.Dict[str, typing.Any]  # when napolean works: typing.NewType("UIDescription", typing.Dict)
UIResources = typing.Mapping[str, typing.Any]  # when napolean works: typing.NewType("UIResources", typing.Dict)
UIPoints = int  # when napolean works: typing.NewType("UIPoints", int)
UILabel = str
UIIdentifier = str  # typing.NewType("UIIndentifier", str)
UICallableIdentifier = str  # typing.NewType("UICallableIdentifier", str)
UIWidget = UserInterface.Widget
UIKey = UserInterface.Key

_FinishesListType = typing.List[typing.Callable[[], None]]

_ = gettext.gettext


class DeclarativeUI:

    # ----: row
    # ----: column
    # ----: spacing
    # ----: stretch
    # ----: stack
    # ----: tab
    # ----: label
    # ----: text edit
    # ----: line edit
    # TODO: scroll area
    # ----: group box
    # ----: status bar
    # ----: tool tips
    # TODO: expander
    # TODO: border
    # TODO: divider
    # ----: push button
    # ----: check box
    # ----: combo box
    # ----: radio buttons
    # ----: splitter
    # ----: image
    # ----: component
    # TODO: part
    # TODO: data view
    # TODO: list view
    # TODO: tree view
    # ----: slider
    # TODO: menus
    # TODO: context menu
    # ----: progress bar
    # TODO: key handler
    # TODO: key validator
    # TODO: field validator
    # TODO: canvas
    # TODO: dock panels
    # TODO: windows
    # TODO: thumbnails
    # TODO: display panels
    # TODO: periodic
    # ----: focus handler
    # ----: bindings
    # TODO: commands
    # TODO: standard dialog boxes, open, save, print, confirm
    # ----: all static text (checkbox 'text') should be bindable
    # TODO: how to define resources for a sub component?
    # TODO: windows: fit to content; fixed sizes
    # ----: tab label should be bindable
    # TODO: window and dialog title should be bindable
    # ----: placeholder text should be bindable
    # TODO: text color, font, etc. bindable

    def __init__(self) -> None:
        pass

    def __process_common_properties(self, d: typing.MutableMapping[str, typing.Any], **kwargs: typing.Any) -> None:
        common_properties = (
            "enabled",
            "visible",
            "width",
            "min_width",
            "max_width",
            "preferred_width",
            "height",
            "min_height",
            "max_height",
            "preferred_height",
            "size_policy_horizontal",
            "size_policy_vertical",
            "tool_tip",
            "text_alignment_horizontal",
            "text_alignment_vertical",
            "color",
            "font",
            "background_color",
            "border_color",
            "widget_id",
            "style",
            "on_focus_changed",
        )
        for k in common_properties:
            if k in kwargs and kwargs[k] is not None:
                d[k] = kwargs[k]

    def __process_margins(self, d: typing.MutableMapping[str, typing.Any], **kwargs: typing.Any) -> None:
        margin_properties = (
            "margin",
            "margin_top",
            "margin_left",
            "margin_bottom",
            "margin_right",
            "margin_horizontal",
            "margin_vertical",
        )
        for k in margin_properties:
            if k in kwargs and kwargs[k] is not None:
                d[k] = kwargs[k]

    def create_column(self, *children: UIDescription, name: typing.Optional[UIIdentifier] = None,
                      items: typing.Optional[UIIdentifier] = None, item_component_id: typing.Optional[str] = None,
                      spacing: typing.Optional[UIPoints] = None,
                      alignment: typing.Optional[str] = None,
                      **kwargs: typing.Any) -> UIDescriptionResult:
        """Create a column UI description with children or dynamic items, spacing, and margin.

        The children can be passed as parameters or constructed from an observable list specified by `items` and
        `item_component_id`.

        If the children are constructed from an observable list, a component instance will be created for each item
        in the list. Adding or removing items from the list will dynamically update the children. The associated
        handler must implement the `resources` property with a value for the key `item_component_id` describing the
        component UI. It must also implement `create_handler` to create a handler for each component. The
        `create_handler` call will receive two extra keyword arguments `container` and `item` in additional to the
        `component_id`.

        Args:
            children: children to put into the column

        Keyword Args:
            items: handler observable list property from which to build child components
            item_component_id: resource identifier of component ui description for child components
            spacing: spacing between items, in points
            margin: margin, in points

        Returns:
            a UI description of the column
        """
        d: UIDescriptionResult = {"type": "column"}
        if name is not None:
            d["name"] = name
        if items:
            d["items"] = items
        if item_component_id:
            d["item_component_id"] = item_component_id
        if spacing is not None:
            d["spacing"] = spacing
        if alignment is not None:
            d["alignment"] = alignment
        if len(children) > 0:
            d_children = d.setdefault("children", list())
            for child in children:
                d_children.append(child)
        self.__process_common_properties(d, **kwargs)
        self.__process_margins(d, **kwargs)
        return d

    def create_row(self, *children: UIDescription, name: typing.Optional[UIIdentifier] = None,
                   items: typing.Optional[UIIdentifier] = None, item_component_id: typing.Optional[str] = None,
                   spacing: typing.Optional[UIPoints] = None,
                   alignment: typing.Optional[str] = None,
                   **kwargs: typing.Any) -> UIDescriptionResult:
        """Create a row UI description with children or dynamic items, spacing, and margin.

        The children can be passed as parameters or constructed from an observable list specified by `items` and
        `item_component_id`.

        If the children are constructed from an observable list, a component instance will be created for each item
        in the list. Adding or removing items from the list will dynamically update the children. The associated
        handler must implement the `resources` property with a value for the key `item_component_id` describing the
        component UI. It must also implement `create_handler` to create a handler for each component. The
        `create_handler` call will receive two extra keyword arguments `container` and `item` in additional to the
        `component_id`.

        Args:
            children: children to put into the row

        Keyword Args:
            items: handler observable list property from which to build child components
            item_component_id: resource identifier of component ui description for child components
            spacing: spacing between items, in points
            margin: margin, in points

        Returns:
            a UI description of the row
        """
        d: UIDescriptionResult = {"type": "row"}
        if name is not None:
            d["name"] = name
        if items:
            d["items"] = items
        if item_component_id:
            d["item_component_id"] = item_component_id
        if spacing is not None:
            d["spacing"] = spacing
        if alignment is not None:
            d["alignment"] = alignment
        if len(children) > 0:
            d_children = d.setdefault("children", list())
            for child in children:
                d_children.append(child)
        self.__process_common_properties(d, **kwargs)
        self.__process_margins(d, **kwargs)
        return d

    def create_spacing(self, size: UIPoints) -> UIDescriptionResult:
        """Create a spacing UI description for a row or column.

        Keyword Args:
            size: spacing, in points

        Returns:
            a UI description of the spacing
        """
        return {"type": "spacing", "size": size}

    def create_stretch(self) -> UIDescriptionResult:
        """Create a stretch UI description for a row or column.

        Returns:
            a UI description of the stretch
        """
        return {"type": "stretch"}

    def create_section(self, content: UIDescription, name: typing.Optional[UIIdentifier] = None,
                       title: typing.Optional[UILabel] = None, expanded: typing.Optional[UILabel] = None,
                       **kwargs: typing.Any) -> UIDescriptionResult:
        """Create a section UI description with title, content.

        Args:
            content: UI description of the content

        Keyword Args:
            name: handler property in which to store widget (optional)
            title: title of the section
            margin: margin in points

        Returns:
            UI description of the section
        """
        d: UIDescriptionResult = {"type": "section", "content": content}
        if name is not None:
            d["name"] = name
        if title is not None:
            d["title"] = title
        if expanded is not None:
            d["expanded"] = expanded
        self.__process_common_properties(d, **kwargs)
        return d

    def create_tab(self, label: UILabel, content: UIDescription) -> UIDescriptionResult:
        """Create a tab UI description with a label and content.

        Args:
            label: label for the tab
            content: UI description of the content

        Returns:
            a UI description of the tab
        """
        return {"type": "tab", "label": label, "content": content}

    def create_tabs(self, *tabs: UIDescription, name: typing.Optional[UIIdentifier] = None,
                    current_index: typing.Optional[UIIdentifier] = None,
                    on_current_index_changed: typing.Optional[UICallableIdentifier] = None,
                    **kwargs: typing.Any) -> UIDescriptionResult:
        """Create a tabs UI description with children, the current index and optional changed event.

        The children must be tabs created by :py:meth:`create_tab`.

        The current_index controls which tab is displayed.

        The on_current_index_changed callback reference takes ``widget`` and ``current_index`` parameters. The type
        signature in the handler should be ``typing.Callable[[UIWidget, int], None]``.

        Args:
            children: child tabs

        Keyword Args:
            name: handler property in which to store widget (optional)
            current_index: current index handler reference (bindable, optional)
            on_current_index_changed: callback when current index changes (optional)

        Returns:
            a UI description of the tabs
        """
        d: UIDescriptionResult = {"type": "tabs"}
        if len(tabs) > 0:
            d_children = d.setdefault("tabs", list())
            for child in tabs:
                d_children.append(child)
        if name is not None:
            d["name"] = name
        if current_index is not None:
            d["current_index"] = current_index
        if on_current_index_changed is not None:
            d["on_current_index_changed"] = on_current_index_changed
        self.__process_common_properties(d, **kwargs)
        return d

    def create_stack(self, *children: UIDescription, items: typing.Optional[UIIdentifier] = None,
                     item_component_id: typing.Optional[str] = None, name: typing.Optional[UIIdentifier] = None,
                     current_index: typing.Optional[UIIdentifier] = None,
                     on_current_index_changed: typing.Optional[UICallableIdentifier] = None,
                     item_construction: typing.Optional[str] = None,
                     **kwargs: typing.Any) -> UIDescriptionResult:
        """Create a stack UI description with children or dynamic items, the current index and optional changed event.

        The children can be passed as parameters or constructed from an observable list specified by `items` and
        `item_component_id`.

        If the children are constructed from an observable list, a component instance will be created for each item
        in the list. Adding or removing items from the list will dynamically update the children. The associated
        handler must implement the `resources` property with a value for the key `item_component_id` describing the
        component UI. It must also implement `create_handler` to create a handler for each component. The
        `create_handler` call will receive two extra keyword arguments `container` and `item` in additional to the
        `component_id`.

        The current_index controls which child is displayed.

        The on_current_index_changed callback reference takes ``widget`` and ``current_index`` parameters. The type
        signature in the handler should be ``typing.Callable[[UIWidget, int], None]``.

        Args:
            children: stack items

        Keyword Args:
            items: handler observable list property from which to build child components
            item_component_id: resource identifier of component ui description for child components
            name: handler property in which to store widget (optional)
            current_index: current index handler reference (bindable, optional)
            on_current_index_changed: callback when current index changes (optional)
            item_construction: "eager" (default) or "deferred"

        Returns:
            a UI description of the stack

        A stack displays one child at a time but constructs all of them, which for a stack of expensive children
        means building many to show one. With `item_construction` set to "deferred", a child, and its handler, is
        constructed when it is first displayed and kept from then on.

        Deferred construction trades size for construction cost, so it is not the default. A stack takes its size
        from the largest of its children, and a child which has not been built cannot be measured: a stack whose
        children are deferred reports the largest child built so far and may grow as the user navigates. Give
        such a stack its size, using the sizing properties or a container which supplies the size, unless the children
        are alike enough for this not to matter. The child being displayed is always built, so the stack is never
        unsized.

        Deferred construction also means a handler does not exist until its child is displayed, which does not suit
        a handler whose construction has side effects or whose state is read by the container.
        """
        d: UIDescriptionResult = {"type": "stack"}
        if len(children) > 0:
            d_children = d.setdefault("children", list())
            for child in children:
                d_children.append(child)
        if items:
            d["items"] = items
        if item_component_id:
            d["item_component_id"] = item_component_id
        if name is not None:
            d["name"] = name
        if current_index is not None:
            d["current_index"] = current_index
        if on_current_index_changed is not None:
            d["on_current_index_changed"] = on_current_index_changed
        if item_construction is not None:
            assert item_construction in ("eager", "deferred")
            d["item_construction"] = item_construction
        self.__process_common_properties(d, **kwargs)
        return d

    def create_splitter(self, *children: UIDescription, name: typing.Optional[UIIdentifier] = None,
                        orientation: typing.Optional[str] = None,
                        **kwargs: typing.Any) -> UIDescriptionResult:
        """Create a splitter UI description with children and an orientation.

        The children are arranged along the orientation axis, separated by draggable splitter handles. The user
        controls the relative sizes of the children by dragging the handles.

        The orientation is either "horizontal" (children side by side, handles move left/right) or "vertical"
        (children stacked, handles move up/down). The default is backend dependent.

        Args:
            children: children to put into the splitter

        Keyword Args:
            name: handler property in which to store widget (optional)
            orientation: "horizontal" or "vertical" (optional)

        Returns:
            a UI description of the splitter
        """
        d: UIDescriptionResult = {"type": "splitter"}
        if name is not None:
            d["name"] = name
        if orientation is not None:
            d["orientation"] = orientation
        if len(children) > 0:
            d_children = d.setdefault("children", list())
            for child in children:
                d_children.append(child)
        self.__process_common_properties(d, **kwargs)
        return d

    def create_scroll_area(self, content: UIDescription, name: typing.Optional[UIIdentifier] = None,
                           **kwargs: typing.Any) -> UIDescriptionResult:
        """Create a scroll area UI description with content and a name.

        Args:
            content: UI description of the content

        Keyword Args:
            name: handler property in which to store widget (optional)
            size_to_content: whether the scroll area starts at the size of its content and is never narrower than its
                content, scrolling only when made shorter than its content (optional)

        Returns:
            UI description of the scroll area
        """
        d: UIDescriptionResult = {"type": "scroll_area", "content": content}
        if name is not None:
            d["name"] = name
        if "vertical_scroll_bar_policy" in kwargs:
            d["vertical_scroll_bar_policy"] = kwargs["vertical_scroll_bar_policy"]
        if "horizontal_scroll_bar_policy" in kwargs:
            d["horizontal_scroll_bar_policy"] = kwargs["horizontal_scroll_bar_policy"]
        if kwargs.get("size_to_content"):
            d["size_to_content"] = True
        self.__process_common_properties(d, **kwargs)
        return d

    def create_group(self, content: UIDescription, name: typing.Optional[UIIdentifier] = None,
                     title: typing.Optional[UILabel] = None,
                     **kwargs: typing.Any) -> UIDescriptionResult:
        """Create a group UI description with content, a name, a title, and a margin.

        Args:
            content: UI description of the content

        Keyword Args:
            name: handler property in which to store widget (optional)
            title: title of the group
            margin: margin in points

        Returns:
            UI description of the group
        """
        d: UIDescriptionResult = {"type": "group", "content": content}
        if name is not None:
            d["name"] = name
        if title is not None:
            d["title"] = title
        self.__process_common_properties(d, **kwargs)
        self.__process_margins(d, **kwargs)
        return d

    def create_label(self, *, text: typing.Optional[UILabel] = None, name: typing.Optional[UIIdentifier] = None,
                     **kwargs: typing.Any) -> UIDescriptionResult:
        """Create a label UI description with text and an optional name.

        Keyword Args:
            text: text of the label (bindable)
            name: handler property in which to store widget (optional)
            width: width in points (optional, default None)

        Returns:
            UI description of the label
        """
        d: UIDescriptionResult = {"type": "text_label"}
        if text is not None:
            d["text"] = text
        if name is not None:
            d["name"] = name
        self.__process_common_properties(d, **kwargs)
        if "word_wrap" in kwargs:
            d["word_wrap"] = bool(kwargs["word_wrap"])
        return d

    def create_image(self, *, image: typing.Optional[UIIdentifier] = None, name: typing.Optional[UIIdentifier] = None,
                     on_clicked: typing.Optional[UICallableIdentifier] = None,
                     **kwargs: typing.Any) -> UIDescriptionResult:
        """Create an image UI description with image, name, an event.

        The ``on_clicked`` callback is invoked when the user clicks the image. The widget is passed to the callback.
        The type signature in the handler should be ``typing.Callable[[UIWidget], None]``.

        Keyword Args:
            image: image, bindable to numpy uint32 bgra array
            name: handler property in which to store widget (optional)
            width: width in points (optional, default None)
            on_clicked: callback when button clicked

        Returns:
            UI description of the push button
        """
        d: UIDescriptionResult = {"type": "image"}
        if image is not None:
            d["image"] = image
        if name is not None:
            d["name"] = name
        if on_clicked is not None:
            d["on_clicked"] = on_clicked
        self.__process_common_properties(d, **kwargs)
        return d

    def create_line_edit(self, *,
                         text: typing.Optional[UIIdentifier] = None,
                         name: typing.Optional[UIIdentifier] = None,
                         editable: typing.Optional[bool] = None,
                         placeholder_text: typing.Optional[UILabel] = None,
                         clear_button_enabled: typing.Optional[bool] = None,
                         on_editing_finished: typing.Optional[UICallableIdentifier] = None,
                         on_escape_pressed: typing.Optional[UICallableIdentifier] = None,
                         on_return_pressed: typing.Optional[UICallableIdentifier] = None,
                         on_key_pressed: typing.Optional[UICallableIdentifier] = None,
                         on_text_edited: typing.Optional[UICallableIdentifier] = None,
                         **kwargs: typing.Any) -> UIDescriptionResult:
        """Create a line edit UI description with text, name, placeholder, options, and events.

        The ``on_editing_finished`` callback is invoked when the user presses return or escape or when they change
        keyboard focus away from the line edit. The line edit widget and string are passed to the callback. The type
        signature in the handler should be ``typing.Callable[[UIWidget, str], None]``.

        The ``on_escape_pressed`` and ``on_return_pressed`` callbacks are invoked when the user presses escape or
        return. The line edit widget is passed and these methods must return ``True`` if they handle the key or
        ``False`` otherwise. Their type signatures in the handler should be ``typing.Callable[[UIWidget], bool]``.

        The ``on_key_pressed`` callback is invoked when the user types a key. The line edit widget and a key instance
        are passed. This method should return ``True`` if the key is handled (it will not go into the line edit field)
        and return ``False`` if not handled (it will be entered as regular text). The type signature in the handler
        should be ``typing.Callable[[UIWidget, UIKey], bool]``.

        The ``on_text_edited`` callback is invoked when the user changes the text. The line edit widget and the new text
        are passed to the callback. The type signature in the handler should be ``typing.Callable[[UIWidget, str],
        None]``.

        Keyword Args:
            text: handler reference to line edit text (bindable, required)
            name: handler property in which to store widget (optional)
            editable: whether the line edit text is editable (optional, default True)
            placeholder_text: text to display when line edit is empty (optional)
            clear_button_enabled: whether the clear button is enabled (optional, default False)
            width: width in points (optional, default None)
            on_editing_finished: callback when editing is finished (return or blur focus)
            on_escape_pressed: callback when escape is pressed, return true if handled
            on_return_pressed: callback when return is pressed, return true if handled
            on_key_pressed: callback when a key is pressed, return true if handled
            on_text_edited: callback when text is edited

        Returns:
            UI description of the line edit
        """
        d: UIDescriptionResult = {"type": "line_edit"}
        if text is not None:
            d["text"] = text
        if name is not None:
            d["name"] = name
        if editable is not None:
            d["editable"] = editable
        if placeholder_text is not None:
            d["placeholder_text"] = placeholder_text
        if clear_button_enabled is not None:
            d["clear_button_enabled"] = clear_button_enabled
        if on_editing_finished is not None:
            d["on_editing_finished"] = on_editing_finished
        if on_escape_pressed is not None:
            d["on_escape_pressed"] = on_escape_pressed
        if on_return_pressed is not None:
            d["on_return_pressed"] = on_return_pressed
        if on_key_pressed is not None:
            d["on_key_pressed"] = on_key_pressed
        if on_text_edited is not None:
            d["on_text_edited"] = on_text_edited
        self.__process_common_properties(d, **kwargs)
        return d

    def create_text_edit(self, *,
                         text: typing.Optional[UIIdentifier] = None,
                         name: typing.Optional[UIIdentifier] = None,
                         editable: typing.Optional[bool] = None,
                         placeholder_text: typing.Optional[UILabel] = None,
                         clear_button_enabled: typing.Optional[bool] = None,
                         on_escape_pressed: typing.Optional[UICallableIdentifier] = None,
                         on_return_pressed: typing.Optional[UICallableIdentifier] = None,
                         on_text_edited: typing.Optional[UICallableIdentifier] = None,
                         **kwargs: typing.Any) -> UIDescriptionResult:
        """Create a multi-line text edit UI description with text, name, placeholder, options, and events.

        The ``on_escape_pressed`` and ``on_return_pressed`` callbacks are invoked when the user presses escape or
        return. The text edit widget is passed and these methods must return ``True`` if they handle the key or
        ``False`` otherwise. Their type signatures in the handler should be ``typing.Callable[[UIWidget], bool]``.

        The ``on_text_edited`` callback is invoked when the user changes the text. The text edit widget and the new text
        are passed to the callback. The type signature in the handler should be ``typing.Callable[[UIWidget, str],
        None]``.

        Keyword Args:
            text: handler reference to line edit text (bindable, required)
            name: handler property in which to store widget (optional)
            editable: whether the line edit text is editable (optional, default True)
            placeholder_text: text to display when line edit is empty (optional)
            clear_button_enabled: whether the clear button is enabled (optional, default False)
            width: width in points (optional, default None)
            height: width in points (optional, default None)
            on_escape_pressed: callback when escape is pressed, return true if handled
            on_return_pressed: callback when return is pressed, return true if handled
            on_text_edited: callback when text is edited

        Returns:
            UI description of the text edit
        """
        d: UIDescriptionResult = {"type": "text_edit"}
        if text is not None:
            d["text"] = text
        if name is not None:
            d["name"] = name
        if editable is not None:
            d["editable"] = editable
        if placeholder_text is not None:
            d["placeholder_text"] = placeholder_text
        if clear_button_enabled is not None:
            d["clear_button_enabled"] = clear_button_enabled
        if on_escape_pressed is not None:
            d["on_escape_pressed"] = on_escape_pressed
        if on_return_pressed is not None:
            d["on_return_pressed"] = on_return_pressed
        if on_text_edited is not None:
            d["on_text_edited"] = on_text_edited
        self.__process_common_properties(d, **kwargs)
        return d

    def create_text_browser(self, *,
                            text: typing.Optional[UIIdentifier] = None,
                            markdown: typing.Optional[UIIdentifier] = None,
                            name: typing.Optional[UIIdentifier] = None,
                            on_anchor_clicked: typing.Optional[UICallableIdentifier] = None,
                            **kwargs: typing.Any) -> UIDescriptionResult:
        """Create a multi-line text browser UI description with text, name, markdown, options, and events.

        Keyword Args:
            text: handler reference to text (bindable, required)
            text: handler reference to markdown (bindable, required)
            name: handler property in which to store widget (optional)
            on_anchor_clicked: callback when an anchor is clicked

        Returns:
            UI description of the text edit
        """
        d: UIDescriptionResult = {"type": "text_browser"}
        if text is not None:
            d["text"] = text
        if markdown is not None:
            d["markdown"] = markdown
        if name is not None:
            d["name"] = name
        if on_anchor_clicked is not None:
            d["on_anchor_clicked"] = on_anchor_clicked
        self.__process_common_properties(d, **kwargs)
        return d

    def create_push_button(self, *, text: typing.Optional[UILabel] = None, icon: typing.Optional[UIIdentifier] = None,
                           name: typing.Optional[UIIdentifier] = None,
                           on_clicked: typing.Optional[UICallableIdentifier] = None,
                           **kwargs: typing.Any) -> UIDescriptionResult:
        """Create a push button UI description with text, name, an event.

        The ``on_clicked`` callback is invoked when the user clicks the button. The widget is passed to the callback.
        The type signature in the handler should be ``typing.Callable[[UIWidget], None]``.

        Keyword Args:
            text: text of the label (bindable)
            icon: icon, bindable to numpy uint32 bgra array
            name: handler property in which to store widget (optional)
            width: width in points (optional, default None)
            on_clicked: callback when button clicked

        Returns:
            UI description of the push button
        """
        d: UIDescriptionResult = {"type": "push_button"}
        if text is not None:
            d["text"] = text
        if icon is not None:
            d["icon"] = icon
        if name is not None:
            d["name"] = name
        if on_clicked is not None:
            d["on_clicked"] = on_clicked
        self.__process_common_properties(d, **kwargs)
        return d

    def create_check_box(self, *,
                         text: typing.Optional[UILabel] = None,
                         icon: typing.Optional[UIIdentifier] = None,
                         name: typing.Optional[UIIdentifier] = None,
                         checked: typing.Optional[str] = None,
                         check_state: typing.Optional[str] = None,
                         tristate: typing.Optional[bool] = None,
                         on_checked_changed: typing.Optional[UICallableIdentifier] = None,
                         on_check_state_changed: typing.Optional[UICallableIdentifier] = None,
                         **kwargs: typing.Any) -> UIDescriptionResult:
        """Create a check box UI description with text, name, state information, and events.

        The ``checked`` and ``check_state`` both refer to the check state. Some callers may choose to use the simpler
        ``checked`` which is a simple boolean. ``check_state`` is a string and must be one of 'checked', 'unchecked', or
        'partial'. 'partial' is only valid if ``tristate`` is ``True``.

        The ``on_checked_changed`` callback is invoked when the user changes the state of the check box. The widget and
        the new state of the check box are passed to the callback. The type signature in the handler should be
        ``typing.Callable[[UIWidget, bool], None]``.

        The ``on_check_state_changed`` callback is invoked when the user changes the state of the check box, but it also
        includes the 'partial' state if enabled. The widget and the new state of the check box are passed to the
        callback. The type signature in the handler should be ``typing.Callable[[UIWidget, str], None]``.

        Keyword Args:
            text: text of the label (bindable)
            name: handler property in which to store widget (optional)
            checked: checked state (bool)
            check_state: checked state (string: checked, unchecked, or partial)
            tristate: whether the check box is tristate or not
            on_checked_changed: callback when checked changes (optional)
            on_check_state_changed: callback when check state changes (optional)

        Returns:
            UI description of the check box
        """
        d: UIDescriptionResult = {"type": "check_box"}
        if text is not None:
            d["text"] = text
        if icon is not None:
            d["icon"] = icon
        if checked is not None:
            d["checked"] = checked
        if check_state is not None:
            d["check_state"] = check_state
        if tristate is not None:
            d["tristate"] = tristate
        if name is not None:
            d["name"] = name
        if on_checked_changed is not None:
            d["on_checked_changed"] = on_checked_changed
        if on_check_state_changed is not None:
            d["on_check_state_changed"] = on_check_state_changed
        self.__process_common_properties(d, **kwargs)
        return d

    def create_combo_box(self, *,
                         name: typing.Optional[UIIdentifier] = None,
                         items: typing.Optional[typing.Sequence[UILabel]] = None,
                         items_ref: typing.Optional[UIIdentifier] = None,
                         current_index: typing.Optional[UIIdentifier] = None,
                         on_current_index_changed: typing.Optional[UICallableIdentifier] = None,
                         **kwargs: typing.Any) -> UIDescriptionResult:
        """Create a combo box UI description with name, items, current index, and events.

        The ``on_current_index_changed`` callback is invoked when the user changes the selected item in the combo box.
        The widget and the new index of the selected item are passed to the callback. The type signature in the handler
        should be ``typing.Callable[[UIWidget, int], None]``.

        Keyword Args:
            name: handler property in which to store widget (optional)
            items: list combo box items (strings, optional)
            items_ref: handler reference of combo box items (bindable, optional)
            current_index: current index handler reference (bindable, optional)
            on_current_index_changed: callback when current index changes (optional)

        Returns:
            UI description of the combo box
        """
        d: UIDescriptionResult = {"type": "combo_box"}
        if name is not None:
            d["name"] = name
        if items is not None:
            d["items"] = list(items)
        if items_ref is not None:
            d["items_ref"] = items_ref
        if current_index is not None:
            d["current_index"] = current_index
        if on_current_index_changed is not None:
            d["on_current_index_changed"] = on_current_index_changed
        self.__process_common_properties(d, **kwargs)
        return d

    def create_radio_button(self, *,
                            name: typing.Optional[UIIdentifier] = None,
                            text: typing.Optional[UILabel] = None,
                            icon: typing.Optional[UIIdentifier] = None,
                            value: typing.Any = None,
                            group_value: typing.Optional[UIIdentifier] = None,
                            **kwargs: typing.Any) -> UIDescriptionResult:
        """Create a radio button UI description with text, name, value, and group value.

        A set of radio buttons should be created such that each has a different ``value`` but shares a common
        ``group_value``. The type of ``value`` must match the type of ``group_value``.

        Keyword Args:
            name: handler property in which to store widget (optional)
            text: text of the label (bindable)
            value: unique value within its group (required)
            group_value: common value handler reference (bindable, required)

        Returns:
            UI description of the radio button
        """
        d: UIDescriptionResult = {"type": "radio_button"}
        if name is not None:
            d["name"] = name
        if text is not None:
            d["text"] = text
        if icon is not None:
            d["icon"] = icon
        if value is not None:
            d["value"] = value
        if group_value is not None:
            d["group_value"] = group_value
        self.__process_common_properties(d, **kwargs)
        return d

    def create_slider(self, *,
                      name: typing.Optional[UIIdentifier] = None,
                      value: typing.Optional[UIIdentifier] = None,
                      minimum: typing.Optional[int] = None,
                      maximum: typing.Optional[int] = None,
                      on_value_changed: typing.Optional[UICallableIdentifier] = None,
                      on_slider_pressed: typing.Optional[UICallableIdentifier] = None,
                      on_slider_released: typing.Optional[UICallableIdentifier] = None,
                      on_slider_moved: typing.Optional[UICallableIdentifier] = None,
                      **kwargs: typing.Any) -> UIDescriptionResult:
        """Create a slider UI description with name, value, limits, and events.

        The ``on_value_changed`` callback is invoked whenever the slider value changes, including if set
        programmatically. The widget and the new value are passed to the callback. The type signature in the handler
        should be ``typing.Callable[[UIWidget, int], None]``.

        The ``on_slider_pressed`` callback is invoked when the user begins dragging the slider. The widget is passed to
        the callback. The type signature in the handler should be ``typing.Callable[[UIWidget], None]``.

        The ``on_slider_released`` callback is invoked when the user stops dragging the slider. The widget is passed to
        the callback. The type signature in the handler should be ``typing.Callable[[UIWidget], None]``.

        The ``on_slider_moved`` callback is invoked whenever the slider value changes while the user is dragging. The
        widget and the new value are passed to the callback. The type signature in the handler should be
        ``typing.Callable[[UIWidget, int], None]``.

        Keyword Args:
            name: handler property in which to store widget (optional)
            value: handler reference to the current value (required, bindable)
            minimum: minimum value (default 0)
            maximum: maximum value (default 100)
            on_value_changed: callback when value changes, any source (optional)
            on_slider_pressed: callback when slider is pressed (optional)
            on_slider_released: callback when slider is released (optional)
            on_slider_moved: callback when slider moves, user initiated only (optional)

        Returns:
            UI description of the slider
        """
        d: UIDescriptionResult = {"type": "slider"}
        if name is not None:
            d["name"] = name
        if value is not None:
            d["value"] = value
        if minimum is not None:
            d["minimum"] = minimum
        if maximum is not None:
            d["maximum"] = maximum
        if on_value_changed is not None:
            d["on_value_changed"] = on_value_changed
        if on_slider_pressed is not None:
            d["on_slider_pressed"] = on_slider_pressed
        if on_slider_released is not None:
            d["on_slider_released"] = on_slider_released
        if on_slider_moved is not None:
            d["on_slider_moved"] = on_slider_moved
        self.__process_common_properties(d, **kwargs)
        return d

    def create_range_slider(self, *,
                      name: typing.Optional[UIIdentifier] = None,
                      range_center: typing.Optional[UIIdentifier] = None,
                      range_width: typing.Optional[UIIdentifier] = None,
                      range_minimum: typing.Optional[UIIdentifier] = None,
                      range_maximum: typing.Optional[UIIdentifier] = None,
                      minimum: typing.Optional[int] = None,
                      maximum: typing.Optional[int] = None,
                      on_value_changed: typing.Optional[UICallableIdentifier] = None,
                      on_slider_pressed: typing.Optional[UICallableIdentifier] = None,
                      on_slider_released: typing.Optional[UICallableIdentifier] = None,
                      on_slider_moved: typing.Optional[UICallableIdentifier] = None,
                      **kwargs: typing.Any) -> UIDescriptionResult:
        """Create a slider UI description with name, value, limits, and events.

        Keyword Args:
            name: handler property in which to store widget (optional)
            range_center: handler reference to the current range center (required, bindable)
            range_width: handler reference to the current range width (required, bindable)
            range_minimum: handler reference to the current minimum value (required, bindable)
            range_maximum: handler reference to the current maximum value (required, bindable)
            minimum: minimum value (default 0)
            maximum: maximum value (default 100)
            on_value_changed: callback when value changes, any source (optional)
            on_slider_pressed: callback when slider is pressed (optional)
            on_slider_released: callback when slider is released (optional)
            on_slider_moved: callback when slider moves, user initiated only (optional)

        Returns:
            UI description of the slider
        """
        d: UIDescriptionResult = {"type": "range_slider"}
        if name is not None:
            d["name"] = name
        if range_center is not None:
            d["range_center"] = range_center
        if range_width is not None:
            d["range_width"] = range_width
        if range_minimum is not None:
            d["range_minimum"] = range_minimum
        if range_maximum is not None:
            d["range_maximum"] = range_maximum
        if minimum is not None:
            d["minimum"] = minimum
        if maximum is not None:
            d["maximum"] = maximum
        if on_value_changed is not None:
            d["on_value_changed"] = on_value_changed
        if on_slider_pressed is not None:
            d["on_slider_pressed"] = on_slider_pressed
        if on_slider_released is not None:
            d["on_slider_released"] = on_slider_released
        if on_slider_moved is not None:
            d["on_slider_moved"] = on_slider_moved
        self.__process_common_properties(d, **kwargs)
        return d

    def create_divider(self, *,
                       name: typing.Optional[UIIdentifier] = None,
                       orientation: typing.Optional[str] = None,
                       **kwargs: typing.Any) -> UIDescriptionResult:
        """Create a divider description with name and orientation.

        Keyword Args:
            name: handler property in which to store widget (optional)
            orientation: "horizontal" or "vertical" (default)
        """
        d: UIDescriptionResult = {"type": "divider"}
        if name is not None:
            d["name"] = name
        if orientation is not None:
            d["orientation"] = orientation
        self.__process_common_properties(d, **kwargs)
        return d

    def create_progress_bar(self, *,
                            name: typing.Optional[UIIdentifier] = None,
                            value: typing.Optional[UIIdentifier] = None,
                            minimum: typing.Optional[int] = None,
                            maximum: typing.Optional[int] = None,
                            **kwargs: typing.Any) -> UIDescriptionResult:
        """Create a progress bar UI description with name, value, and limits.

        Keyword Args:
            name: handler property in which to store widget (optional)
            value: handler reference to the current value (required, bindable)
            minimum: minimum value (default 0)
            maximum: maximum value (default 100)

        Returns:
            UI description of the progress bar
        """
        d: UIDescriptionResult = {"type": "progress_bar"}
        if name is not None:
            d["name"] = name
        if value is not None:
            d["value"] = value
        if minimum is not None:
            d["minimum"] = minimum
        if maximum is not None:
            d["maximum"] = maximum
        self.__process_common_properties(d, **kwargs)
        return d

    def create_list_box(self, *,
                        name: typing.Optional[UIIdentifier] = None,
                        items: typing.Optional[typing.Sequence[typing.Union[UILabel, typing.Any]]] = None,
                        items_ref: typing.Optional[UIIdentifier] = None,
                        current_index: typing.Optional[UIIdentifier] = None,
                        on_item_changed: typing.Optional[UICallableIdentifier] = None,
                        on_item_selected: typing.Optional[UICallableIdentifier] = None,
                        on_escape_pressed: typing.Optional[UICallableIdentifier] = None,
                        on_return_pressed: typing.Optional[UICallableIdentifier] = None,
                        on_item_handle_context_menu: typing.Optional[UICallableIdentifier] = None,
                        **kwargs: typing.Any) -> UIDescriptionResult:
        """Create a list box UI description with name, items, current index, and events.

        Keyword Args:
            name: handler property in which to store widget (optional)
            items: list list box items (strings or objects which have str conversion, optional)
            items_ref: handler reference of list box items (bindable, optional)
            current_index: current index handler reference (bindable, optional)
            on_item_changed: callback when current item changes (optional)
            on_item_selected: callback when current item changes (optional)
            on_escape_pressed: callback when escape is pressed, return true if handled
            on_return_pressed: callback when return is pressed, return true if handled
            on_item_handle_context_menu: callback to display context menu, passes gx, gy, index (optional).

        Returns:
            UI description of the list box

        The ``on_current_index_changed`` callback is invoked when the user changes the selected item in the list box.
        The widget and the new index of the selected item are passed to the callback. The type signature in the handler
        should be ``typing.Callable[[UIWidget, int], None]``.

        The items can be either strings or objects which implement a str conversion. The items can also include a
        `tool_tip` property which will be displayed when the user hovers over the item.
        """
        d: UIDescriptionResult = {"type": "list_box"}
        if name is not None:
            d["name"] = name
        if items is not None:
            d["items"] = list(items)
        if items_ref is not None:
            d["items_ref"] = items_ref
        if current_index is not None:
            d["current_index"] = current_index
        if on_item_changed is not None:
            d["on_item_changed"] = on_item_changed
        if on_item_selected is not None:
            d["on_item_selected"] = on_item_selected
        if on_escape_pressed is not None:
            d["on_escape_pressed"] = on_escape_pressed
        if on_return_pressed is not None:
            d["on_return_pressed"] = on_return_pressed
        if on_item_handle_context_menu is not None:
            d["on_item_handle_context_menu"] = on_item_handle_context_menu
        self.__process_common_properties(d, **kwargs)
        return d

    def create_list_view(self, *,
                         name: typing.Optional[UIIdentifier] = None,
                         items: typing.Optional[UIIdentifier] = None,
                         item_component_id: typing.Optional[str] = None,
                         item_height: typing.Optional[UIPoints] = None,
                         selection_style: typing.Optional[str] = None,
                         current_index: typing.Optional[UIIdentifier] = None,
                         on_item_changed: typing.Optional[UICallableIdentifier] = None,
                         on_item_selected: typing.Optional[UICallableIdentifier] = None,
                         on_escape_pressed: typing.Optional[UICallableIdentifier] = None,
                         on_return_pressed: typing.Optional[UICallableIdentifier] = None,
                         on_item_handle_context_menu: typing.Optional[UICallableIdentifier] = None,
                         on_item_drag_started: typing.Optional[UICallableIdentifier] = None,
                         on_can_drop_mime_data: typing.Optional[UICallableIdentifier] = None,
                         on_drop_mime_data: typing.Optional[UICallableIdentifier] = None,
                         **kwargs: typing.Any) -> UIDescriptionResult:
        """Create a list view UI description with items, an item component, and the item height.

        A list view displays one component for each item of an observable list. The component is described by
        `item_component_id` and constructed for each item the same way as the dynamic children of a column, row, or
        stack: the handler must implement `create_handler`, which will receive the `component_id`, `item`, and
        `container` keyword arguments and return a handler with a `ui_view` describing the item.

        Unlike a list box, whose items are strings drawn by the list box itself, the items of a list view can be
        arbitrary UI, such as a row with an icon and a label.

        Keyword Args:
            name: handler property in which to store widget (optional)
            items: handler reference of the observable list of items (required)
            item_component_id: identifier of the component describing an item (required)
            item_height: height of each item in points (required)
            selection_style: one of "none", "single", "single_or_none" (default), or "multiple"
            current_index: current index handler reference (bindable, optional)
            on_item_changed: callback when the current item changes (optional)
            on_item_selected: callback when an item is chosen, by double click or return (optional)
            on_escape_pressed: callback when escape is pressed, return true if handled (optional)
            on_return_pressed: callback when return is pressed, return true if handled (optional)
            on_item_handle_context_menu: callback to display context menu, passes gx, gy, index (optional)
            on_item_drag_started: callback when the user starts dragging an item, passes index, x, y, modifiers (optional)
            on_can_drop_mime_data: callback asking whether mime data can be dropped, passes mime_data, action, drop_index (optional)
            on_drop_mime_data: callback to accept dropped mime data at drop_index, passes mime_data, action, drop_index (optional)

        Returns:
            UI description of the list view

        The `items` reference names an observable list property on the handler, following the dotted path if one is
        given, e.g. `document.entries`. The list must send `item_inserted_event` and `item_removed_event` so that the
        list view can add and remove the item components as the list changes.

        Each item handler is given an `is_selected_model` property, a boolean property model tracking whether its item
        is selected. An item component can bind to it, e.g. `@binding(is_selected_model.value)`, to display the item
        differently when it is selected.

        An item can also carry a `tool_tip` property, which is displayed while the mouse rests on that item. Unlike
        the tool tip of the list view itself, which is the same wherever the mouse rests on it, this one belongs to
        the one item and changes as the mouse moves from item to item.

        The `on_item_drag_started` callback describes the item being dragged as mime data and starts the drag, by
        calling `drag` on the widget it is passed. The list takes part in a drop only when it is given
        `on_can_drop_mime_data` or `on_drop_mime_data`. A drop lands in the gap between two items, so `drop_index` is
        the index the drop would be inserted at: zero for the gap before the first item, and the number of items for
        the gap after the last one, which is also what a list with no items at all reports.
        `on_drop_mime_data` returns the action taken, or "ignore".
        """
        d: UIDescriptionResult = {"type": "list_view"}
        if name is not None:
            d["name"] = name
        if items is not None:
            d["items"] = items
        if item_component_id is not None:
            d["item_component_id"] = item_component_id
        if item_height is not None:
            d["item_height"] = item_height
        if selection_style is not None:
            d["selection_style"] = selection_style
        if current_index is not None:
            d["current_index"] = current_index
        if on_item_changed is not None:
            d["on_item_changed"] = on_item_changed
        if on_item_selected is not None:
            d["on_item_selected"] = on_item_selected
        if on_escape_pressed is not None:
            d["on_escape_pressed"] = on_escape_pressed
        if on_return_pressed is not None:
            d["on_return_pressed"] = on_return_pressed
        if on_item_handle_context_menu is not None:
            d["on_item_handle_context_menu"] = on_item_handle_context_menu
        if on_item_drag_started is not None:
            d["on_item_drag_started"] = on_item_drag_started
        if on_can_drop_mime_data is not None:
            d["on_can_drop_mime_data"] = on_can_drop_mime_data
        if on_drop_mime_data is not None:
            d["on_drop_mime_data"] = on_drop_mime_data
        self.__process_common_properties(d, **kwargs)
        return d

    def create_modeless_dialog(self, content: UIDescription, *, title: typing.Optional[str] = None,
                               resources: typing.Optional[UIResources] = None,
                               **kwargs: typing.Any) -> UIDescriptionResult:
        """Create a modeless dialog UI description with content, title, resources, and margin.

        Args:
            content: UI description of the content

        Keyword Args:
            title: title of the window
            resources: additional resources
            margin: margin in points

        Returns:
            a UI description of the dialog
        """
        d: UIDescriptionResult = {"type": "modeless_dialog", "content": content}
        if title is not None:
            d["title"] = title
        if resources is not None:
            d["resources"] = resources
        self.__process_margins(d, **kwargs)
        return d

    def create_window(self, content: UIDescription, *, title: typing.Optional[str] = None,
                      resources: typing.Optional[UIResources] = None,
                      window_style: typing.Optional[str] = None,
                      **kwargs: typing.Any) -> UIDescriptionResult:
        """Create a window UI description with content, title, resources, and margin.

        Args:
            content: UI description description of the content

        Keyword Args:
            title: title of the window
            resources: additional resources
            margin: margin in points

        Returns:
            a UI description of the window
        """
        d: UIDescriptionResult = {"type": "window", "content": content}
        if title is not None:
            d["title"] = title
        if resources is not None:
            d["resources"] = resources
        if window_style is not None:
            d["window_style"] = window_style
        self.__process_margins(d, **kwargs)
        return d

    def define_component(self, content: UIDescription, *, component_id: typing.Optional[str] = None,
                         events: typing.Optional[typing.Sequence[typing.Mapping[str, typing.Any]]] = None) -> UIDescriptionResult:
        d: UIDescriptionResult = {"type": "component", "content": content}
        if component_id is not None:
            d["component_id"] = component_id
        if events is not None:
            d["events"] = events
        return d

    def create_component_instance(self, identifier: str,
                                  properties: typing.Optional[typing.Mapping[str, typing.Any]] = None,
                                  **kwargs: typing.Any) -> UIDescriptionResult:
        properties = properties if properties is not None else dict()
        d: UIDescriptionResult = {"type": "component", "identifier": identifier, "properties": properties}
        for k, v in kwargs.items():
            d[k] = v
        return d


class HandlerLike(typing.Protocol):
    def close(self) -> None: ...


class Handler(Observable.Observable, HandlerLike):
    def __init__(self) -> None:
        super().__init__()

    def close(self) -> None:
        pass


def connect_name(widget: UserInterface.Widget, d: UIDescription, handler: HandlerLike) -> None:
    name = d.get("name", None)
    if name:
        setattr(handler, name, widget)


def parse_property_path(property_path: str, base: typing.Any) -> typing.Tuple[typing.Any, str, typing.Any]:
    handler_property_path = property_path.split('.')
    source = base
    for p in handler_property_path[:-1]:
        source = getattr(source, p.strip())
    last_property_path_component = handler_property_path[-1].strip()
    return source, last_property_path_component, getattr(source, last_property_path_component, None)


def connect_string_value(widget: UserInterface.Widget, d: UIDescription, handler: HandlerLike, property: str,
                         finishes: _FinishesListType) -> None:
    """Connects a value in the property, but also allows binding.

    A value means the value for the property is directly contained in the string.
    """
    v = d.get(property)
    m = re.match(r"^@binding\((.+)\)$", v if v else "")
    # print(f"{v}, {m}, {m.group(1) if m else 'NA'}")
    if m:
        b = m.group(1)
        parts = [p.strip() for p in b.split(',')]
        def finish_binding() -> None:
            source, last_property_path_component, value = parse_property_path(parts[0], handler)
            converter = None
            for part in parts:
                if part.startswith("converter="):
                    converter = getattr(handler, part[len("converter="):])
            if hasattr(source, "property_changed_event"):
                binding = None
                get_binding = getattr(handler, "get_binding", None)
                if callable(get_binding):
                    binding = get_binding(source, last_property_path_component, converter=converter)
                binding = binding or Binding.PropertyBinding(source, last_property_path_component, converter=converter)
                getattr(widget, "bind_" + property)(binding)
            else:
                setattr(widget, property, str(value))
        finishes.append(finish_binding)
    else:
        setattr(widget, property, v)


class Closer:
    """A helper class to facilitate closing handlers and associated closeable items.

    A closer is attached to each handler and used to close the handler, extra closeable items that the engine may
    created, and child component handlers.

    A handler held here is released either by `pop_closeable`, when whatever displays it goes away, or by `close`,
    which releases everything still held. Either can happen first, and the other is then a no-op, so a handler is
    closed exactly once however the teardown is ordered.
    """
    def __init__(self) -> None:
        self.__handlers: typing.Set[HandlerLike] = set()

    def push_closeable(self, handler: HandlerLike) -> None:
        assert handler not in self.__handlers
        self.__handlers.add(handler)

    def pop_closeable(self, handler: HandlerLike) -> None:
        # this closer may have closed everything it held already, which is the case when the handler of a window or a
        # widget is closed before the widgets displaying its components. the handler has been closed; nothing to do.
        if self.__handlers is None:
            return
        assert handler in self.__handlers
        if callable(getattr(handler, "close", None)):
            handler.close()
        if hasattr(handler, "_closer"):
            getattr(handler, "_closer").close()
        self.__handlers.remove(handler)

    def close(self) -> None:
        for handler in self.__handlers:
            if callable(getattr(handler, "close", None)):
                handler.close()
            if hasattr(handler, "_closer"):
                getattr(handler, "_closer").close()
        self.__handlers = typing.cast(typing.Any, None)


def connect_reference_value(bindable: typing.Any, d: UIDescription, handler: HandlerLike, property: str,
                            finishes: _FinishesListType, binding_name: typing.Optional[str] = None,
                            value_type: typing.Optional[typing.Any] = None) -> None:
    """Connects a reference to the property, but also allows binding.

    A reference means the property specifies a property in the handler.
    """
    binding_name_ = binding_name if binding_name else property
    v = d.get(property)
    m = re.match(r"^@binding\((.+)\)$", v if isinstance(v, str) else "")
    # print(f"{v}, {m}, {m.group(1) if m else 'NA'}")
    if m:
        b = m.group(1)
        parts = [p.strip() for p in b.split(',')]

        # finish binding is called after the window has been constructed using the 'finishes' list.
        def finish_binding() -> None:
            source, last_property_path_component, value = parse_property_path(parts[0], handler)
            converter = None
            # check if any of the parts has a converter.
            for part in parts:
                if part.startswith("converter="):
                    converter = getattr(handler, part[len("converter="):])
            # configure the binding if the source and widget meet the criteria.
            if hasattr(source, "property_changed_event") and hasattr(bindable, "bind_" + binding_name_):
                binding = None
                get_binding = getattr(handler, "get_binding", None)
                if callable(get_binding):
                    binding = get_binding(source, last_property_path_component, converter=converter)
                binding = binding or Binding.PropertyBinding(source, last_property_path_component, converter=converter)
                getattr(bindable, "bind_" + binding_name_)(binding)
            # otherwise as a fallback, set the value.
            else:
                setattr(bindable, binding_name_, value)

        finishes.append(finish_binding)
    elif v is not None:
        if value_type == str and hasattr(handler, v):
            # backwards compatible binding
            setattr(bindable, binding_name_, getattr(handler, v))
        elif value_type and isinstance(v, value_type):
            setattr(bindable, binding_name_, v)
        else:
            setattr(bindable, binding_name_, getattr(handler, v))


def connect_event(widget: UserInterface.Widget, source: typing.Any, d: UIDescription, handler: HandlerLike,
                  event_str: str, arg_names: typing.Sequence[str]) -> None:
    event_method_name = d.get(event_str, None)
    if event_method_name:
        event_fn = getattr(handler, event_method_name)
        if event_fn:
            def trampoline(*args: typing.Any, **kwargs: typing.Any) -> typing.Any:
                combined_args = dict()
                for arg_name, arg in zip(arg_names, args):
                    combined_args[arg_name] = arg
                combined_args.update(kwargs)
                return event_fn(widget, **combined_args)
            setattr(source, event_str, trampoline)
        else:
            print("WARNING: '" + event_str + "' method " + event_method_name + " not found in handler.")


def connect_attributes(widget: UserInterface.Widget, d: UIDescription, handler: HandlerLike, finishes: _FinishesListType) -> None:
    connect_reference_value(widget, d, handler, "enabled", finishes, value_type=bool)
    connect_reference_value(widget, d, handler, "visible", finishes, value_type=bool)
    connect_string_value(widget, d, handler, "tool_tip", finishes)
    connect_reference_value(widget, d, handler, "background_color", finishes, value_type=str)
    connect_reference_value(widget, d, handler, "border_color", finishes, value_type=str)
    connect_reference_value(widget, d, handler, "color", finishes, value_type=str)
    connect_reference_value(widget, d, handler, "font", finishes, value_type=str)
    # every widget reports when it gains or loses the keyboard focus, so the callback is connected here rather
    # than by each widget in turn.
    connect_event(widget, widget, d, handler, "on_focus_changed", ["focused"])
    widget.widget_id = d.get("widget_id", widget.widget_id)


class WindowHandler(Observable.Observable):
    """Base handler to run a declarative window inside the application.

    `close_window` can be called directly or used as a target for a button.
    """

    def __init__(self, *, completion_fn: typing.Optional[typing.Callable[[], None]] = None):
        super().__init__()
        self.window = typing.cast(Window.Window, None)
        self.__completion_fn = completion_fn
        self.__on_close: typing.Optional[typing.Callable[[], None]] = None

    def close(self) -> None:
        pass

    def close_window(self, widget: typing.Optional[UIWidget] = None) -> None:
        assert self.window
        self.window.request_close()

    def run(self, d: UIDescription, *, app: typing.Optional[Application.BaseApplication] = None,
            parent_window: typing.Optional[Window.Window] = None, window_style: typing.Optional[str] = None,
            persistent_id: typing.Optional[str] = None) -> None:
        self.window = run_window(d, self, app=app, parent_window=parent_window, window_style=window_style, persistent_id=persistent_id)
        self.__on_close = self.window.on_close

        def handle_close() -> None:
            if callable(self.__on_close):
                self.__on_close()
            if callable(self.__completion_fn):
                self.__completion_fn()

        self.window.on_close = handle_close


def run_window(d: UIDescription, handler: HandlerLike, *, app: typing.Optional[Application.BaseApplication] = None,
               parent_window: typing.Optional[Window.Window] = None, window_style: typing.Optional[str] = None,
               persistent_id: typing.Optional[str] = None) -> Window.Window:
    if app:
        ui = app.ui
    else:
        assert parent_window
        ui = parent_window.ui
    d_type = d.get("type")
    assert d_type == "window"
    title = d.get("title", _("Untitled"))
    margin = d.get("margin")
    persistent_id = d.get("persistent_id", persistent_id)
    window_style = d.get("window_style", window_style)
    content = typing.cast(UIDescription, d.get("content"))
    resources = d.get("resources", dict())
    for k, v in resources.items():
        resources[k] = v
    if not hasattr(handler, "resources"):
        setattr(handler, "resources", resources)
    else:
        getattr(handler, "resources").update(resources)
    closer = Closer()
    finishes: _FinishesListType = list()
    window = Window.Window(ui, app=app, parent_window=parent_window, persistent_id=persistent_id, window_style=window_style)
    window.title = title
    window.on_close = closer.close
    if parent_window:
        # a window with a parent is a dialog of that window. a window without a parent is not a dialog: it is one of
        # the windows which keep the application running, so registering it as a dialog would let the application quit
        # as soon as any other window closed.
        parent_window.register_dialog(window)
    # make and attach closer for the handler; put handler into container closer
    setattr(handler, "_closer", Closer())
    closer.push_closeable(handler)
    outer_row = ui.create_row_widget()
    outer_column = ui.create_column_widget()
    inner_content = construct(ui, window, content, handler, finishes)
    if margin is not None:
        outer_row.add_spacing(margin)
        outer_column.add_spacing(margin)
    outer_column.add(inner_content)
    outer_row.add(outer_column)
    if margin is not None:
        outer_row.add_spacing(margin)
        outer_column.add_spacing(margin)
    window.attach_widget(outer_row)
    # window._create_menus()  # not needed; see pr#39.
    window.show()
    for finish in finishes:
        finish()
    setattr(handler, "_event_loop", window.event_loop)
    if callable(getattr(handler, "init_handler", None)):
        getattr(handler, "init_handler")()
    return window


@dataclasses.dataclass
class UIMargins:
    top: typing.Optional[int] = None
    left: typing.Optional[int] = None
    bottom: typing.Optional[int] = None
    right: typing.Optional[int] = None


def construct_margins_box(ui: UserInterface.UserInterface, content: UserInterface.Widget, margins: UIMargins) -> UserInterface.BoxWidget:
    new_content = ui.create_column_widget()
    new_content.add(content)
    if margins.left or margins.right:
        row = ui.create_row_widget()
        row.add_spacing(margins.left or 0)
        row.add(new_content)
        row.add_spacing(margins.right or 0)
        new_content = row
    if margins.top or margins.bottom:
        column = ui.create_column_widget()
        column.add_spacing(margins.top or 0)
        column.add(new_content)
        column.add_spacing(margins.bottom or 0)
        new_content = column
    return new_content


def construct_sizing_properties(d: UIDescription) -> UIDescriptionResult:
    properties: UIDescriptionResult = dict()
    for k in ("width", "min_width", "max_width", "preferred_width", "height", "min_height", "max_height", "preferred_height"):
        v = d.get(k, None)
        if v is not None:
            properties[k.replace("_", "-")] = int(v)
    for k in ("size_policy_horizontal", "size_policy_vertical"):
        v = d.get(k, None)
        if v is not None:
            properties[k.replace("_", "-")] = str(v)
    return properties


def construct_margins(d: UIDescription) -> UIMargins:
    margins = UIMargins()
    margin = d.get("margin")
    margin_h = d.get("margin_horizontal")
    margin_v = d.get("margin_vertical")
    margin_top = d.get("margin_top")
    margin_left = d.get("margin_left")
    margin_bottom = d.get("margin_bottom")
    margin_right = d.get("margin_right")
    if margin:
        margins.top = margin
        margins.left = margin
        margins.bottom = margin
        margins.right = margin
    if margin_h:
        margins.left = margin_h
        margins.right = margin_h
    if margin_v:
        margins.top = margin_v
        margins.bottom = margin_v
    if margin_top:
        margins.top = margin_top
    if margin_left:
        margins.left = margin_left
    if margin_bottom:
        margins.bottom = margin_bottom
    if margin_right:
        margins.right = margin_right
    return margins


def construct_child(ui: UserInterface.UserInterface, window: Window.Window, d: UIDescription,
                    handler: HandlerLike) -> UserInterface.Widget:
    """Construct a widget and run its finishes immediately, for content constructed after the containing window."""
    child_finishes: _FinishesListType = list()
    widget = construct(ui, window, d, handler, child_finishes)
    for finish in child_finishes:
        finish()
    return widget


class DeferredStackChildren:
    """The children of a stack whose construction has been deferred, and the builder for each one.

    Each child of the stack is a wrapper widget which starts out empty. When the stack is about to display one, the
    builder registered for that wrapper is called and its result becomes the content of the wrapper; the child is no
    longer deferred. A child which is never displayed is never built, and neither is its handler.

    The builders are keyed by wrapper widget rather than by index so that inserting and removing children does not
    have to keep a parallel list of indexes in step.
    """

    def __init__(self, stack_widget: UserInterface.StackWidget) -> None:
        self.__stack_widget = stack_widget
        self.__builders: typing.Dict[UserInterface.Widget, typing.Callable[[], typing.Optional[UserInterface.Widget]]] = dict()
        stack_widget.on_will_set_current_index = self.__build_child

    def add_builder(self, wrapper_widget: UserInterface.Widget,
                    builder: typing.Callable[[], typing.Optional[UserInterface.Widget]]) -> None:
        # an empty wrapper has no size of its own, and a child of unknown size makes the size of the whole stack
        # unknown. give the wrapper a zero spacing so that a child which has not been built contributes a known
        # nothing, leaving the stack the size of the largest child which has been built.
        typing.cast(UserInterface.BoxWidget, wrapper_widget).add_spacing(0)
        self.__builders[wrapper_widget] = builder

    def discard_builder(self, wrapper_widget: UserInterface.Widget) -> None:
        self.__builders.pop(wrapper_widget, None)

    def build_current(self) -> None:
        # build the child being displayed, so that the stack is never an empty shell before the first index change.
        self.__build_child(self.__stack_widget.current_index)

    def __build_child(self, index: typing.Optional[int]) -> None:
        children = self.__stack_widget.children
        if index is not None and 0 <= index < len(children):
            wrapper_widget = children[index]
            builder = self.__builders.pop(wrapper_widget, None)
            if builder:
                widget = builder()
                if widget:
                    typing.cast(UserInterface.BoxWidget, wrapper_widget).add(widget)


# to properly type the container widget needs more work. substitute typing.Any for now.
def parse_items_path(handler: HandlerLike, items: UIIdentifier) -> typing.Tuple[typing.Any, str]:
    """Return the container and key for an items reference such as `entries` or `document.entries`."""
    items_parts = items.split('.')
    container: typing.Any = handler
    for items_part in items_parts[:-1]:
        container = getattr(container, items_part.strip())
    return container, items_parts[-1]


class ItemsListModel(ListModel.ListModelLike):
    """Present an observable list property of a container as a list model.

    The canvas items displaying a list take a list model, whose items are always available as `items`; a declarative
    items reference can name any property on any container, so this adapts one to the other. The insert and remove
    events are the container's own, filtered by the property key, which is what the canvas item does with the `key`
    it is given.
    """

    def __init__(self, container: typing.Any, items_key: str) -> None:
        self.__container = container
        self.__items_key = items_key

    @property
    def item_inserted_event(self) -> Event.Event:
        return typing.cast(Event.Event, self.__container.item_inserted_event)

    @property
    def item_removed_event(self) -> Event.Event:
        return typing.cast(Event.Event, self.__container.item_removed_event)

    @property
    def items(self) -> typing.Sequence[typing.Any]:
        return typing.cast(typing.Sequence[typing.Any], getattr(self.__container, self.__items_key))


def construct_item_component(ui: UserInterface.UserInterface, window: Window.Window, handler: HandlerLike,
                             item_component_id: str, item: typing.Any, container: typing.Any, *,
                             is_selected_model: typing.Optional[Model.PropertyModel[bool]] = None
                             ) -> typing.Tuple[typing.Optional[HandlerLike], typing.Optional[UserInterface.Widget]]:
    """Construct the component displaying an item, and return its handler and its widget.

    The component is established using several techniques. First, if the handler responds to `get_resource`, it is
    called with the `item_component_id`, `item`, and `container`; otherwise the `resources` map on the handler is
    consulted. Either may supply the component content. Next, `create_handler` is called with the `component_id`,
    `item`, and `container`; if the resulting handler defines `ui_view`, that is used as the component content
    instead.

    The component handler, when there is one, is given a closer linked to the closer of the container handler, and an
    `is_selected_model` when one is supplied, before the component is constructed, so that the component can bind to
    the selection state of its item. The handler is attached to the widget so that it can be retrieved from it.
    """
    component_content: typing.Optional[UIDescription] = None
    component = None
    if callable(getattr(handler, "get_resource", None)):
        component = getattr(handler, "get_resource")(item_component_id, item=item, container=container)
    component = component or getattr(handler, "resources", dict()).get(item_component_id)
    if component:
        assert component.get("type") == "component"
        assert component.get("component_id", item_component_id) == item_component_id, "an item component may not be renamed"
        # the component will have a content portion, which is a widget description. component events are ignored in
        # this case.
        component_content = component.get("content")
    assert callable(getattr(handler, "create_handler", None))
    # create the handler first, but don't initialize it.
    component_handler = typing.cast(typing.Optional[HandlerLike],
                                    getattr(handler, "create_handler")(component_id=item_component_id, item=item,
                                                                       container=container))
    # make and attach closer for the component handler and link it to the container handler.
    if component_handler:
        setattr(component_handler, "_closer", Closer())
        getattr(handler, "_closer").push_closeable(component_handler)
        if is_selected_model is not None:
            setattr(component_handler, "is_selected_model", is_selected_model)
        component_content = getattr(component_handler, "ui_view", component_content)
    assert component_content, f"missing component content {item_component_id=}"
    item_finishes: _FinishesListType = list()
    # now construct the widget. construct tolerates a missing handler; it skips the handler connections.
    widget = construct(ui, window, component_content, typing.cast(HandlerLike, component_handler), item_finishes)
    # since the handler is custom to the widget, make a way to retrieve it from the widget
    setattr(widget, "handler", component_handler)
    for finish in item_finishes:
        finish()
    if component_handler:
        setattr(component_handler, "_event_loop", window.event_loop)
        init_handler = getattr(component_handler, "init_handler", None)
        if callable(init_handler):
            init_handler()
    return component_handler, widget


def connect_items(ui: UserInterface.UserInterface, window: Window.Window, container_widget: UserInterface.BoxWidget | UserInterface.StackWidget,
                  handler: HandlerLike, items: str, item_component_id: str, is_column: bool = True, spacing: int | None = None,
                  deferred_stack_children: typing.Optional[DeferredStackChildren] = None) -> None:
    """Connect list of item components to container widget.

    Several declarative elements (columns, rows, stacks) take a list of item components. This method connects the item
    components to the element, inserting and removing them as the list changes. The component for each item is
    constructed by `construct_item_component`, which describes how the content and the handler are established.

    The preferred technique for dynamic content is to define `create_handler` to return a handler for the given
    `item_component_id` and associated `item` with a defined `ui_view` and do not define `get_resource` or `resources`
    to respond to the `item_component_id`.

    When `deferred_stack_children` is supplied, which only a stack does, the content of each item is built when the
    stack is about to display it rather than when the item is inserted.
    """
    assert window is not None
    container, items_key = parse_items_path(handler, items)

    # the _closer should have been set on the handler, even if no close method is present. insert_item makes this
    # assumption so that subcomponents have a path by which to get closed.
    assert getattr(handler, "_closer")

    used_spacing = spacing or 0

    def adjust_spacing() -> None:
        # Keep one trailing spacer in each wrapper except the last one:
        # non-last wrappers should be [item, spacer], while the last is [item].
        if used_spacing and container_widget.children:
            last_child = container_widget.children[-1]
            for item_wrapper_widget in container_widget.children:
                assert isinstance(item_wrapper_widget, UserInterface.BoxWidget)
                if item_wrapper_widget != last_child:
                    if len(item_wrapper_widget.children) == 1:
                        item_wrapper_widget.add_spacing(used_spacing)
                else:
                    if len(item_wrapper_widget.children) == 2:
                        item_wrapper_widget.remove(item_wrapper_widget.children[-1])

    def build_item_widget(item: typing.Any) -> typing.Optional[UserInterface.Widget]:
        return construct_item_component(ui, window, handler, item_component_id, item, container)[1]

    def insert_item(index: int, item: typing.Any) -> None:
        # Wrap each item in its own row/column wrapper so spacing can be toggled independently.
        if is_column:
            item_wrapper_widget = ui.create_column_widget()
        else:
            item_wrapper_widget = ui.create_row_widget()
        if deferred_stack_children:
            # build the item when the stack is about to display it, rather than now.
            deferred_stack_children.add_builder(item_wrapper_widget, functools.partial(build_item_widget, item))
        else:
            item_widget = build_item_widget(item)
            if item_widget:
                item_wrapper_widget.add(item_widget)
        container_widget.insert(item_wrapper_widget, index)
        adjust_spacing()

    def row_item_inserted(key: str, value: typing.Any, before_index: int) -> None:
        if key == items_key:
            insert_item(before_index, value)

    def row_item_removed(key: str, value: typing.Any, before_index: int) -> None:
         if key == items_key:
            item_widget = container_widget.children[before_index]
            assert isinstance(item_widget, UserInterface.BoxWidget)
            if deferred_stack_children:
                deferred_stack_children.discard_builder(item_widget)
            # an item which was never built has no content and no handler to close. a deferred item wrapper holds a
            # zero spacing ahead of its content, so look for the content by its handler rather than by position.
            item_content_widgets = [child for child in item_widget.children if hasattr(child, "handler")]
            if item_content_widgets:
                getattr(handler, "_closer").pop_closeable(getattr(item_content_widgets[0], "handler"))
            container_widget.remove(item_widget)
            adjust_spacing()

    for item in getattr(container, items_key):
        insert_item(len(container_widget.children), item)

    getattr(handler, "_closer").push_closeable(container.item_inserted_event.listen(row_item_inserted))
    getattr(handler, "_closer").push_closeable(container.item_removed_event.listen(row_item_removed))


class DeclarativeItemFactory(GridFlowCanvasItem.GridFlowItemFactoryLike):
    """Create and destroy a declarative component for each item of a list.

    This is the item template used by the list-like canvas items: `create` instantiates the component described by
    `item_component_id` for an item and returns the canvas item displaying it; `destroy` releases that component when
    its canvas item goes away, either because the item was removed from the list or because the list itself closed.

    The component is constructed by `construct_item_component`, which describes how the content and the handler are
    established, and which gives the handler the `is_selected_model` so that the component can bind to the selection
    state of its item.

    The component is constructed against a `CanvasUserInterface` so that it reduces to a canvas item, which is what
    the list canvas item is able to display for an item. This is independent of the backend of the `ui` passed in:
    the list canvas item is drawn within a canvas widget in either case.
    """

    def __init__(self, ui: UserInterface.UserInterface, window: Window.Window, handler: HandlerLike,
                 item_component_id: str, container: typing.Any) -> None:
        from nion.ui import CanvasUserInterface  # avoid circular reference
        # construct items against a canvas ui so that each item reduces to a canvas item. wrapping an existing canvas
        # ui again would work, but adds a pointless layer.
        self.__ui = ui if isinstance(ui, CanvasUserInterface.CanvasUserInterface) else CanvasUserInterface.CanvasUserInterface(ui)
        self.__window = window
        self.__handler = handler
        self.__item_component_id = item_component_id
        self.__container = container
        # the handler and widget for each item are needed at destroy time, but only the canvas item is passed back.
        self.__components = dict[CanvasItem.AbstractCanvasItem, typing.Tuple[typing.Optional[HandlerLike], UserInterface.Widget]]()

    def create(self, item: typing.Any, is_selected_model: Model.PropertyModel[bool]) -> CanvasItem.AbstractCanvasItem:
        from nion.ui import CanvasUserInterface  # avoid circular reference
        component_handler, widget = construct_item_component(self.__ui, self.__window, self.__handler,
                                                             self.__item_component_id, item, self.__container,
                                                             is_selected_model=is_selected_model)
        assert widget
        canvas_item = CanvasUserInterface.extract_canvas_item(widget)
        assert canvas_item, f"component {self.__item_component_id} does not produce a canvas item."
        self.__components[canvas_item] = (component_handler, widget)
        return canvas_item

    def destroy(self, item_canvas_item: CanvasItem.AbstractCanvasItem) -> None:
        component_handler, widget = self.__components.pop(item_canvas_item)
        # the canvas item is closed by the canvas item hierarchy that owns it; closing the widget here releases the
        # widget level bindings and listeners, but leaves the canvas item itself alone.
        widget.close()
        if component_handler:
            getattr(self.__handler, "_closer").pop_closeable(component_handler)


class DeclarativeConstructor(typing.Protocol):
    def construct(self, d_type: str, ui: UserInterface.UserInterface, window: Window.Window, d: UIDescription,
                  handler: HandlerLike, finishes: typing.Optional[_FinishesListType] = None) -> UserInterface.Widget:
        ...


def construct(ui: UserInterface.UserInterface, window: Window.Window, d: UIDescription, handler: HandlerLike, finishes: typing.Optional[_FinishesListType] = None) -> UserInterface.Widget:
    finishes = finishes if finishes is not None else list()
    assert finishes is not None
    d_type = typing.cast(str, d.get("type"))
    if d_type == "modeless_dialog":
        # this seems like a type error. is this used anywhere?
        return typing.cast(UserInterface.Widget, construct_modeless_dialog(ui, window, d, handler))
    elif d_type == "column":
        return construct_box(ui, window, True, d, handler, finishes)
    elif d_type == "row":
        return construct_box(ui, window, False, d, handler, finishes)
    elif d_type == "text_label":
        return construct_text_label(ui, d, handler, finishes)
    elif d_type == "image":
        return construct_image(ui, d, handler, finishes)
    elif d_type == "line_edit":
        return construct_line_edit(ui, d, finishes, handler)
    elif d_type == "text_edit":
        return construct_text_edit(ui, d, finishes, handler)
    elif d_type == "text_browser":
        return construct_text_browser(ui, d, finishes, handler)
    elif d_type == "push_button":
        return construct_push_button(ui, d, handler, finishes)
    elif d_type == "check_box":
        return construct_check_box(ui, d, handler, finishes)
    elif d_type == "combo_box":
        return construct_combo_box(ui, d, handler, finishes)
    elif d_type == "radio_button":
        return construct_radio_button(ui, d, handler, finishes)
    elif d_type == "slider":
        return construct_slider(ui, d, handler, finishes)
    elif d_type == "range_slider":
        return construct_range_slider(ui, d, handler, finishes)
    if d_type == "divider":
        return construct_divider(ui, d, handler, finishes)
    elif d_type == "progress_bar":
        return construct_progress_bar(ui, d, handler, finishes)
    elif d_type == "section":
        return construct_section(ui, window, d, handler, finishes)
    elif d_type == "tabs":
        return construct_tabs(ui, window, d, handler, finishes)
    elif d_type == "stack":
        return construct_stack(ui, window, d, handler, finishes)
    elif d_type == "scroll_area":
        return construct_scroll_area(ui, window, d, handler, finishes)
    elif d_type == "splitter":
        return construct_splitter(ui, window, d, handler, finishes)
    elif d_type == "group":
        return construct_group(ui, window, d, handler, finishes)
    elif d_type == "list_box":
        return construct_list_box(ui, d, handler, finishes)
    elif d_type == "list_view":
        return construct_list_view(ui, window, d, handler, finishes)
    elif d_type == "component":
        return construct_component(ui, window, d, handler, finishes)
    else:
        # if the component is not handled yet, check with registered component handlers.
        constructors = typing.cast(typing.List[DeclarativeConstructor], Registry.get_components_by_type("declarative_constructor"))
        for constructor in constructors:
            widget = constructor.construct(d_type, ui, window, d, handler, finishes)
            if widget:
                return widget
    raise Exception(f"Widget type {d_type} cannot be constructed.")


def construct_component(ui: UserInterface.UserInterface, window: Window.Window, d: UIDescription, handler: HandlerLike,
                        finishes: _FinishesListType) -> ComponentWidget:
    # a component needs to be registered before it is instantiated.
    # look up the identifier in the handler resources.
    widget = ComponentWidget(ui, window, d, handler)
    connect_string_value(widget, d, handler, "identifier", finishes)
    return widget


def construct_list_box(ui: UserInterface.UserInterface, d: UIDescription, handler: HandlerLike,
                       finishes: _FinishesListType) -> Widgets.StringListViewWidget:
    # a list box is a list view whose items are displayed as lines of text. the string list view widget supplies that
    # item display, so the two share one list implementation.
    items = d.get("items", None)
    properties = construct_sizing_properties(d)
    widget = Widgets.StringListViewWidget(ui, items=items, selection_style=Selection.Style.single_or_none,
                                          border_color="#888", properties=properties)
    if handler:
        connect_name(widget, d, handler)
        # note: items_ref connects before current_index so that current_index can be valid
        connect_reference_value(widget, d, handler, "items_ref", finishes, binding_name="items", value_type=list)
        connect_reference_value(widget, d, handler, "current_index", finishes, value_type=int)
        connect_event(widget, widget, d, handler, "on_item_changed", ["current_index"])
        connect_event(widget, widget, d, handler, "on_item_selected", ["current_index"])
        connect_event(widget, widget, d, handler, "on_escape_pressed", [])
        connect_event(widget, widget, d, handler, "on_return_pressed", [])
        connect_event(widget, widget, d, handler, "on_item_handle_context_menu", ["x", "y", "gx", "gy", "index"])
        connect_attributes(widget, d, handler, finishes)
    return widget


_selection_styles = {
    "none": Selection.Style.none,
    "single": Selection.Style.single,
    "single_or_none": Selection.Style.single_or_none,
    "multiple": Selection.Style.multiple,
}


def construct_list_view(ui: UserInterface.UserInterface, window: Window.Window, d: UIDescription, handler: HandlerLike,
                        finishes: _FinishesListType) -> Widgets.ListViewWidget:
    properties = construct_sizing_properties(d)
    items = typing.cast(typing.Optional[UIIdentifier], d.get("items"))
    item_component_id = typing.cast(typing.Optional[str], d.get("item_component_id"))
    item_height = typing.cast(typing.Optional[int], d.get("item_height"))
    assert items, "list_view requires 'items', naming an observable list property on the handler."
    assert item_component_id, "list_view requires 'item_component_id', naming the component describing an item."
    assert item_height, "list_view requires 'item_height'; items are laid out with a uniform height."
    selection_style = _selection_styles[str(d.get("selection_style", "single_or_none"))]
    # the items reference names an observable list on the handler; the container is what sends the insert and remove
    # events, and it is also what gets passed to create_handler for each item.
    container, items_key = parse_items_path(handler, items)
    item_factory = DeclarativeItemFactory(ui, window, handler, item_component_id, container)
    widget = Widgets.ListViewWidget(ui, ItemsListModel(container, items_key), item_factory, item_height=item_height,
                                    key=items_key, selection_style=selection_style, border_color="#888",
                                    properties=properties)
    if handler:
        connect_name(widget, d, handler)
        connect_reference_value(widget, d, handler, "current_index", finishes, value_type=int)
        connect_event(widget, widget, d, handler, "on_item_changed", ["current_index"])
        connect_event(widget, widget, d, handler, "on_item_selected", ["current_index"])
        connect_event(widget, widget, d, handler, "on_escape_pressed", [])
        connect_event(widget, widget, d, handler, "on_return_pressed", [])
        connect_event(widget, widget, d, handler, "on_item_handle_context_menu", ["x", "y", "gx", "gy", "index"])
        connect_event(widget, widget, d, handler, "on_item_drag_started", ["index", "x", "y", "modifiers"])
        connect_event(widget, widget, d, handler, "on_can_drop_mime_data", ["mime_data", "action", "drop_index"])
        connect_event(widget, widget, d, handler, "on_drop_mime_data", ["mime_data", "action", "drop_index"])
        # a list which cannot take a drop leaves the drag to whatever is drawn behind it, so only one which says how
        # to handle a drop takes part in one.
        widget.wants_drag_events = "on_can_drop_mime_data" in d or "on_drop_mime_data" in d
        connect_attributes(widget, d, handler, finishes)
    return widget


def construct_group_original(ui: UserInterface.UserInterface, window: Window.Window, d: UIDescription, handler: HandlerLike,
                    finishes: _FinishesListType) -> UserInterface.Widget:
    properties = construct_sizing_properties(d)
    widget = ui.create_group_widget(properties)
    margin = d.get("margin")
    content = typing.cast(UIDescription, d.get("content"))
    outer_row = ui.create_row_widget()
    outer_column = ui.create_column_widget()
    inner_content = construct(ui, window, content, handler, finishes)
    if margin is not None:
        outer_row.add_spacing(margin)
        outer_column.add_spacing(margin)
    outer_column.add(inner_content)
    outer_row.add(outer_column)
    if margin is not None:
        outer_row.add_spacing(margin)
        outer_column.add_spacing(margin)
    widget.add(outer_row)
    if handler:
        connect_name(widget, d, handler)
        connect_string_value(widget, d, handler, "title", finishes)
        connect_attributes(widget, d, handler, finishes)
    return widget


def construct_group(ui: UserInterface.UserInterface, window: Window.Window, d: UIDescription, handler: HandlerLike,
                    finishes: _FinishesListType) -> UserInterface.Widget:
    properties = construct_sizing_properties(d)
    widget = ui.create_group_widget(properties)
    content = construct(ui, window, typing.cast(UIDescription, d.get("content")), handler, finishes)
    margins_box = construct_margins_box(ui, content, construct_margins(d))
    widget.add(margins_box)
    if handler:
        connect_name(widget, d, handler)
        connect_string_value(widget, d, handler, "title", finishes)
        connect_attributes(widget, d, handler, finishes)
    return widget


def construct_scroll_area(ui: UserInterface.UserInterface, window: Window.Window, d: UIDescription,
                          handler: HandlerLike, finishes: _FinishesListType) -> UserInterface.ScrollAreaWidget:
    properties = construct_sizing_properties(d)
    if d.get("size_to_content"):
        properties["size-to-content"] = True
    widget = ui.create_scroll_area_widget(properties)
    widget.set_scrollbar_policies(d.get("horizontal_scroll_bar_policy", "needed"), d.get("vertical_scroll_bar_policy", "needed"))
    content = typing.cast(UIDescription, d.get("content"))
    widget.content = construct(ui, window, content, handler, finishes)
    if handler:
        connect_name(widget, d, handler)
        connect_attributes(widget, d, handler, finishes)
    return widget


def construct_splitter(ui: UserInterface.UserInterface, window: Window.Window, d: UIDescription,
                       handler: HandlerLike, finishes: _FinishesListType) -> UserInterface.SplitterWidget:
    properties = construct_sizing_properties(d)
    widget = ui.create_splitter_widget(d.get("orientation"), properties)
    for child in d.get("children", list()):
        widget.add(construct(ui, window, child, handler, finishes))
    if handler:
        connect_name(widget, d, handler)
        connect_attributes(widget, d, handler, finishes)
    return widget


def construct_stack(ui: UserInterface.UserInterface, window: Window.Window, d: UIDescription, handler: HandlerLike,
                    finishes: _FinishesListType) -> UserInterface.StackWidget:
    properties = construct_sizing_properties(d)
    widget = ui.create_stack_widget(properties)
    # a stack displays one child at a time but constructs all of them. deferred construction builds a child, and its
    # handler, when the child is first displayed. see the note about sizing in create_stack.
    item_construction = d.get("item_construction", "eager")
    assert item_construction in ("eager", "deferred"), f"unrecognized {item_construction=}"
    deferred_stack_children = DeferredStackChildren(widget) if item_construction == "deferred" else None
    for child in d.get("children", list()):
        if deferred_stack_children:
            child_wrapper_widget = ui.create_column_widget()
            widget.add(child_wrapper_widget)
            deferred_stack_children.add_builder(child_wrapper_widget, functools.partial(construct_child, ui, window, child, handler))
        else:
            widget.add(construct(ui, window, child, handler, finishes))
    items = d.get("items")
    item_component_id = d.get("item_component_id")
    if items and item_component_id:
        connect_items(ui, window, widget, handler, items, item_component_id, deferred_stack_children=deferred_stack_children)
    if deferred_stack_children:
        # after the current index has been connected, build the child which is going to be displayed.
        finishes.append(deferred_stack_children.build_current)
    if handler:
        connect_name(widget, d, handler)
        connect_reference_value(widget, d, handler, "current_index", finishes, value_type=int)
        connect_event(widget, widget, d, handler, "on_current_index_changed", ["current_index"])
        connect_attributes(widget, d, handler, finishes)
    return widget


def construct_section(ui: UserInterface.UserInterface, window: Window.Window, d: UIDescription, handler: HandlerLike,
                      finishes: _FinishesListType) -> UserInterface.Widget:
    # properties = construct_sizing_properties(d)
    content = typing.cast(UIDescription, d.get("content"))
    outer_column = ui.create_column_widget()
    inner_content = construct(ui, window, content, handler, finishes)
    outer_column.add(inner_content)
    widget = Widgets.SectionWidget(ui, d["title"], outer_column)
    if handler:
        connect_name(widget, d, handler)
        connect_string_value(widget, d, handler, "title", finishes)
        connect_reference_value(widget, d, handler, "expanded", finishes, value_type=bool)
        connect_event(widget, widget, d, handler, "on_expanded_changed", ["expanded"])
        connect_attributes(widget, d, handler, finishes)
    return widget


def construct_tabs(ui: UserInterface.UserInterface, window: Window.Window, d: UIDescription, handler: HandlerLike,
                   finishes: _FinishesListType) -> UserInterface.TabWidget:
    properties = construct_sizing_properties(d)
    if d.get("style", None) == "minimal":
        widget = UserInterface.TabWidget(Widgets.TabWidgetBehavior(ui))
    else:
        widget = ui.create_tab_widget(properties)
    for tab in d.get("tabs", list()):
        widget.add(construct(ui, window, tab["content"], handler, finishes), tab["label"])
    if handler:
        connect_name(widget, d, handler)
        connect_reference_value(widget, d, handler, "current_index", finishes, value_type=int)
        connect_event(widget, widget, d, handler, "on_current_index_changed", ["current_index"])
        connect_attributes(widget, d, handler, finishes)
    return widget


def construct_progress_bar(ui: UserInterface.UserInterface, d: UIDescription, handler: HandlerLike,
                           finishes: _FinishesListType) -> UserInterface.ProgressBarWidget:
    minimum = d.get("minimum", 0)
    maximum = d.get("maximum", 100)
    properties = construct_sizing_properties(d)
    properties.setdefault("height", 18)
    properties.setdefault("width", 64)
    widget = ui.create_progress_bar_widget(properties=properties)
    widget.minimum = minimum
    widget.maximum = maximum
    if handler:
        connect_name(widget, d, handler)
        connect_reference_value(widget, d, handler, "value", finishes, value_type=int)
        connect_attributes(widget, d, handler, finishes)
    return widget


def construct_divider(ui: UserInterface.UserInterface, d: UIDescription, handler: HandlerLike,
                      finishes: _FinishesListType) -> UserInterface.CanvasWidget:
    orientation = d.get("orientation", "vertical")
    properties = construct_sizing_properties(d)
    if orientation == "vertical":
        properties.setdefault("width", 2)
    else:
        properties.setdefault("height", 2)
    widget = ui.create_canvas_widget(properties=properties)
    widget.canvas_item.add_canvas_item(CanvasItem.DividerCanvasItem(orientation=orientation, color=d.get("border_color", None)))
    if handler:
        connect_name(widget, d, handler)
        connect_attributes(widget, d, handler, finishes)
    return widget


def construct_slider(ui: UserInterface.UserInterface, d: UIDescription, handler: HandlerLike,
                     finishes: _FinishesListType) -> UserInterface.SliderWidget:
    minimum = d.get("minimum", 0)
    maximum = d.get("maximum", 100)
    properties = construct_sizing_properties(d)
    widget = ui.create_slider_widget(properties)
    widget.minimum = minimum
    widget.maximum = maximum

    if handler:
        connect_name(widget, d, handler)
        connect_reference_value(widget, d, handler, "value", finishes, value_type=int)
        connect_event(widget, widget, d, handler, "on_value_changed", ["value"])
        connect_event(widget, widget, d, handler, "on_slider_pressed", [])
        connect_event(widget, widget, d, handler, "on_slider_released", [])
        connect_event(widget, widget, d, handler, "on_slider_moved", ["value"])
        connect_attributes(widget, d, handler, finishes)
    return widget

def construct_range_slider(ui: UserInterface.UserInterface, d: UIDescription, handler: HandlerLike,
                     finishes: _FinishesListType) -> UserInterface.RangeSliderWidget:
    minimum = d.get("minimum", 0)
    maximum = d.get("maximum", 1000)
    properties = construct_sizing_properties(d)
    properties.setdefault("height", 18)
    properties.setdefault("width", 64)
    widget = ui.create_range_slider_widget(properties=properties)
    widget.minimum = minimum
    widget.maximum = maximum
    if handler:
        connect_name(widget, d, handler)
        connect_reference_value(widget, d, handler, "range_center", finishes, value_type=int)
        connect_reference_value(widget, d, handler, "range_width", finishes, value_type=int)
        connect_reference_value(widget, d, handler, "range_minimum", finishes, value_type=int)
        connect_reference_value(widget, d, handler, "range_maximum", finishes, value_type=int)
        connect_attributes(widget, d, handler, finishes)
    return widget

def construct_radio_button(ui: UserInterface.UserInterface, d: UIDescription, handler: HandlerLike,
                           finishes: _FinishesListType) -> UserInterface.Widget:
    properties = construct_sizing_properties(d)
    widget: typing.Optional[UserInterface.Widget] = None
    if d.get("text", None) or d.get("icon", None) is None:
        widget = ui.create_radio_button_widget(properties=properties)
        widget.value = d.get("value", None)
        if handler and d.get("text", None):
            connect_string_value(widget, d, handler, "text", finishes)
    if d.get("icon", None) is not None:
        widget = Widgets.IconRadioButtonWidget(ui, properties=properties)
        widget.value = d.get("value", None)
        if handler and d.get("icon", None):
            connect_reference_value(widget, d, handler, "icon", finishes)
    assert widget
    if handler:
        connect_name(widget, d, handler)
        connect_reference_value(widget, d, handler, "group_value", finishes, value_type=int)
        connect_attributes(widget, d, handler, finishes)
    return widget


def construct_combo_box(ui: UserInterface.UserInterface, d: UIDescription, handler: HandlerLike,
                        finishes: _FinishesListType) -> UserInterface.ComboBoxWidget:
    items = d.get("items", None)
    properties = construct_sizing_properties(d)
    widget = ui.create_combo_box_widget(items=items, properties=properties)
    if handler:
        connect_name(widget, d, handler)
        # note: items_ref connects before current_index so that current_index can be valid
        connect_reference_value(widget, d, handler, "items_ref", finishes, binding_name="items", value_type=list)
        connect_reference_value(widget, d, handler, "current_index", finishes, value_type=int)
        connect_event(widget, widget, d, handler, "on_current_index_changed", ["current_index"])
        connect_attributes(widget, d, handler, finishes)
    return widget


def construct_check_box(ui: UserInterface.UserInterface, d: UIDescription, handler: HandlerLike,
                        finishes: _FinishesListType) -> UserInterface.CheckBoxWidget:
    # TODO: 'checked' and 'check_state' are bindings, not values
    tristate = d.get("tristate", None)
    properties = construct_sizing_properties(d)
    widget = ui.create_check_box_widget(properties=properties)
    if tristate is not None:
        widget.tristate = tristate
    if handler:
        connect_name(widget, d, handler)
        if d.get("text", None):
            connect_string_value(widget, d, handler, "text", finishes)
        if d.get("icon", None):
            connect_reference_value(widget, d, handler, "icon", finishes)
        connect_reference_value(widget, d, handler, "checked", finishes, value_type=bool)
        connect_reference_value(widget, d, handler, "check_state", finishes, value_type=str)
        connect_event(widget, widget, d, handler, "on_checked_changed", ["checked"])
        connect_event(widget, widget, d, handler, "on_check_state_changed", ["check_state"])
        connect_attributes(widget, d, handler, finishes)
    return widget


def construct_push_button(ui: UserInterface.UserInterface, d: UIDescription, handler: HandlerLike,
                          finishes: _FinishesListType) -> UserInterface.PushButtonWidget:
    properties = construct_sizing_properties(d)
    if d.get("style", None) == "minimal":
        widget = UserInterface.PushButtonWidget(Widgets.PushButtonWidgetBehavior(ui, properties=properties), None)
    else:
        widget = ui.create_push_button_widget(properties=properties)
    if handler:
        connect_name(widget, d, handler)
        if d.get("text", None):
            connect_string_value(widget, d, handler, "text", finishes)
        if d.get("icon", None):
            connect_reference_value(widget, d, handler, "icon", finishes)
        connect_event(widget, widget, d, handler, "on_clicked", [])
        connect_attributes(widget, d, handler, finishes)
    return widget


def construct_text_edit(ui: UserInterface.UserInterface, d: UIDescription, finishes: _FinishesListType,
                        handler: HandlerLike) -> UserInterface.TextEditWidget:
    editable = d.get("editable", None)
    properties = construct_sizing_properties(d)
    widget = ui.create_text_edit_widget(properties)
    if editable is not None:
        widget.editable = editable
    if handler:
        connect_name(widget, d, handler)
        connect_string_value(widget, d, handler, "placeholder_text", finishes)
        connect_reference_value(widget, d, handler, "text", finishes)
        connect_event(widget, widget, d, handler, "on_escape_pressed", [])
        connect_event(widget, widget, d, handler, "on_return_pressed", [])
        connect_event(widget, widget, d, handler, "on_text_edited", ["text"])
        connect_attributes(widget, d, handler, finishes)
    return widget


def construct_text_browser(ui: UserInterface.UserInterface, d: UIDescription, finishes: _FinishesListType,
                           handler: HandlerLike) -> UserInterface.TextBrowserWidget:
    properties = construct_sizing_properties(d)
    widget = ui.create_text_browser_widget(properties)
    if handler:
        connect_name(widget, d, handler)
        connect_reference_value(widget, d, handler, "text", finishes)
        connect_reference_value(widget, d, handler, "markdown", finishes)
        connect_event(widget, widget, d, handler, "on_anchor_clicked", ["anchor"])
        connect_attributes(widget, d, handler, finishes)
    return widget


def construct_line_edit(ui: UserInterface.UserInterface, d: UIDescription, finishes: _FinishesListType,
                        handler: HandlerLike) -> UserInterface.LineEditWidget:
    editable = d.get("editable", None)
    clear_button_enabled = d.get("clear_button_enabled", None)
    properties = construct_sizing_properties(d)
    widget = ui.create_line_edit_widget(properties)
    if editable is not None:
        widget.editable = editable
    if clear_button_enabled is not None:
        widget.clear_button_enabled = clear_button_enabled
    if handler:
        connect_name(widget, d, handler)
        connect_string_value(widget, d, handler, "placeholder_text", finishes)
        connect_reference_value(widget, d, handler, "text", finishes)
        connect_event(widget, widget, d, handler, "on_editing_finished", ["text"])
        connect_event(widget, widget, d, handler, "on_escape_pressed", [])
        connect_event(widget, widget, d, handler, "on_return_pressed", [])
        connect_event(widget, widget, d, handler, "on_key_pressed", ["key"])
        connect_event(widget, widget, d, handler, "on_text_edited", ["text"])
        connect_attributes(widget, d, handler, finishes)
    return widget


def construct_image(ui: UserInterface.UserInterface, d: UIDescription, handler: HandlerLike,
                    finishes: _FinishesListType) -> Widgets.ImageWidget:
    properties = construct_sizing_properties(d)
    widget = Widgets.ImageWidget(ui, properties=properties)
    if handler:
        connect_name(widget, d, handler)
        connect_reference_value(widget, d, handler, "image", finishes)
        connect_event(widget, widget, d, handler, "on_clicked", [])
        connect_attributes(widget, d, handler, finishes)
    return widget


def construct_text_label(ui: UserInterface.UserInterface, d: UIDescription, handler: HandlerLike,
                         finishes: _FinishesListType) -> UserInterface.LabelWidget:
    properties = construct_sizing_properties(d)
    widget = ui.create_label_widget(None, properties)
    if handler:
        connect_string_value(widget, d, handler, "text", finishes)
        connect_name(widget, d, handler)
        connect_attributes(widget, d, handler, finishes)
        connect_reference_value(widget, d, handler, "text_alignment_horizontal", finishes, binding_name="text_alignment_horizontal", value_type=str)
        connect_reference_value(widget, d, handler, "text_alignment_vertical", finishes, binding_name="text_alignment_vertical", value_type=str)
        connect_reference_value(widget, d, handler, "color", finishes, binding_name="text_color", value_type=str)
        connect_reference_value(widget, d, handler, "font", finishes, binding_name="text_font", value_type=str)
        connect_reference_value(widget, d, handler, "word_wrap", finishes, value_type=bool)
    return widget


def construct_box(ui: UserInterface.UserInterface, window: Window.Window, is_column: bool,
                  d: UIDescription, handler: HandlerLike, finishes: _FinishesListType) -> UserInterface.BoxWidget:
    sizing_properties = construct_sizing_properties(d)
    alignment = d.get("alignment", None)
    if alignment == "start":
        alignment = "left" if is_column else "top"
    elif alignment == "end":
        alignment = "right" if is_column else "bottom"
    if is_column:
        box_widget = ui.create_column_widget(alignment=alignment, properties=sizing_properties)
    else:
        box_widget = ui.create_row_widget(alignment=alignment, properties=sizing_properties)
    margins_box_widget = construct_margins_box(ui, box_widget, construct_margins(d))
    spacing: typing.Optional[int] = d.get("spacing")
    items = d.get("items")
    item_component_id = d.get("item_component_id")
    children = d.get("children", list())
    assert not items or not children
    first = True
    for child in children:
        if not first and spacing is not None:
            box_widget.add_spacing(spacing)
        if child.get("type") == "spacing":
            box_widget.add_spacing(child.get("size", 0))
        elif child.get("type") == "stretch":
            box_widget.add_stretch()
        else:
            box_widget.add(construct(ui, window, child, handler, finishes))
        first = False
    if items and item_component_id:
        connect_items(ui, window, box_widget, handler, items, item_component_id, is_column=is_column, spacing=spacing)
    if handler:
        connect_name(box_widget, d, handler)
        connect_attributes(margins_box_widget, d, handler, finishes)
    return margins_box_widget


def construct_modeless_dialog(ui: UserInterface.UserInterface, window: Window.Window, d: UIDescription, handler: HandlerLike) -> Dialog.ActionDialog:
    title = d.get("title", _("Untitled"))
    persistent_id = d.get("persistent_id")
    content = typing.cast(UIDescription, d.get("content"))
    resources = d.get("resources", dict())
    for k, v in resources.items():
        resources[k] = v
    if not hasattr(handler, "resources"):
        setattr(handler, "resources", resources)
    else:
        getattr(handler, "resources").update(resources)
    closer = Closer()
    finishes: _FinishesListType = list()
    dialog = Dialog.ActionDialog(ui, title, app=window.app, parent_window=window, persistent_id=persistent_id)
    dialog.on_close = closer.close
    # dialog._create_menus()  # not needed; see pr#39.
    # make and attach closer for the handler; put handler into container closer
    setattr(handler, "_closer", Closer())
    closer.push_closeable(handler)
    content_widget = construct(ui, window, content, handler, finishes)
    dialog.content.add(construct_margins_box(ui, content_widget, construct_margins(d)))
    for finish in finishes:
        finish()
    setattr(handler, "_event_loop", window.event_loop)
    if callable(getattr(handler, "init_handler", None)):
        getattr(handler, "init_handler")()
    return dialog


class ComponentWidget(Widgets.CompositeWidgetBase):
    def __init__(self, ui: UserInterface.UserInterface, window: Window.Window, d: UIDescription, handler: HandlerLike) -> None:
        self.__column_widget = ui.create_column_widget()
        super().__init__(self.__column_widget)
        self.ui = ui
        self.__window = window
        self.__handler = handler
        self.__d = d
        self.__component_handler: typing.Optional[HandlerLike] = None

        def set_identifier(value: typing.Optional[str]) -> None:
            self.__update_identifier(value)

        self.__identifier_binding_helper = UserInterface.BindablePropertyHelper[typing.Optional[str]](None, set_identifier)

    def close(self) -> None:
        self.__identifier_binding_helper.close()
        self.__identifier_binding_helper = typing.cast(typing.Any, None)
        super().close()

    @property
    def identifier(self) -> typing.Optional[str]:
        return self.__identifier_binding_helper.value

    @identifier.setter
    def identifier(self, value: typing.Optional[str]) -> None:
        self.__identifier_binding_helper.value = value

    def __update_identifier(self, identifier: typing.Optional[str]) -> None:
        # see notes in connect_items
        if self.__component_handler:
            getattr(self.__handler, "_closer").pop_closeable(self.__component_handler)
        self.__component_handler = None
        self.__column_widget.remove_all()
        window = self.__window
        handler = self.__handler
        d = self.__d
        ui = self.ui
        component_id: typing.Optional[str]
        component_content: typing.Optional[UIDescription] = None
        events = list()
        component = None
        finishes: _FinishesListType = list()
        if callable(getattr(handler, "get_resource", None)):
            component = getattr(handler, "get_resource")(identifier)
        component = component or getattr(handler, "resources", dict()).get(identifier)
        if component:
            assert component.get("type") == "component"
            # the component will have a content portion, which is a widget description, and a list of events.
            component_id = component.get("component_id", identifier)
            component_content = component.get("content")
            events = component.get("events", list())
        else:
            component_id = identifier
        if component_id:
            # create the handler first, but don't initialize it.
            component_handler = typing.cast(HandlerLike, getattr(handler, "create_handler")(component_id=component_id))
            # make and attach closer for the component handler and link it to the container handler.
            setattr(component_handler, "_closer", Closer())
            getattr(handler, "_closer").push_closeable(component_handler)
            component_content = getattr(component_handler, "ui_view", component_content)
            assert component_content, f"{component_handler} missing 'ui_view'."
            # set properties in the component from the properties dict
            for k, v in d.get("properties", dict()).items():
                # print(f"setting property {k} to {v}")
                setattr(component_handler, k, v)
            self.__component_handler = component_handler
            assert component_content, f"{component_id} not found."
            # now construct the widget
            widget = construct(ui, window, component_content, component_handler, finishes)
            # connect the name to the handler if desired
            connect_name(widget, d, handler)
            # since the handler is custom to the widget, make a way to retrieve it from the widget
            setattr(widget, "handler", component_handler)
            setattr(component_handler, "_event_loop", window.event_loop)
            init_handler = getattr(component_handler, "init_handler", None)
            if callable(init_handler):
                init_handler()
            # connect events
            for event in events:
                # print(f"connecting {event['event']} ({event['parameters']})")
                connect_event(widget, component_handler, d, handler, event["event"], event["parameters"])
            if handler:
                connect_attributes(widget, d, handler, finishes)
            self.__column_widget.add(widget)
        for finish in finishes:
            finish()

    def bind_identifier(self, binding: Binding.Binding) -> None:
        self.__identifier_binding_helper.bind_value(binding)

    def unbind_identifier(self) -> None:
        self.__identifier_binding_helper.unbind_value()


def construct_widget(ui: UserInterface.UserInterface, event_loop: asyncio.AbstractEventLoop, ui_handler: HandlerLike) -> UserInterface.Widget:
    # create a _closer and attach it to the ui_handler. then add the ui_handler to itself to be closed by the top
    # level closer.
    setattr(ui_handler, "_closer", Closer())

    class DummyWindow:
        # dummy Window to supply event loop
        def __init__(self, event_loop: asyncio.AbstractEventLoop) -> None:
            self.event_loop = event_loop

    finishes: _FinishesListType = list()
    widget = construct(ui, typing.cast(Window.Window, DummyWindow(event_loop)), getattr(ui_handler, "ui_view"), ui_handler, finishes)
    for finish in finishes:
        finish()
    setattr(ui_handler, "_event_loop", event_loop)
    if callable(getattr(ui_handler, "init_handler", None)):
        getattr(ui_handler, "init_handler")()

    return widget


class DeclarativeWidget(Widgets.CompositeWidgetBase):
    """A widget containing a declarative ui handler."""

    def __init__(self, ui: UserInterface.UserInterface, event_loop: asyncio.AbstractEventLoop, ui_handler: HandlerLike) -> None:
        stack_widget = ui.create_stack_widget()
        super().__init__(stack_widget)

        # the closer calls close method and _closer.close if either exist.
        # use it for the ui_handler so it covers both cases.
        self.__closer = Closer()

        # save the ui_handler so it can be closed.
        self.__closer.push_closeable(ui_handler)

        # construct the widget.
        widget = construct_widget(ui, event_loop, ui_handler)

        # add it to the stack.
        stack_widget.add(widget)

    def close(self) -> None:
        self.__closer.close()
        super().close()
