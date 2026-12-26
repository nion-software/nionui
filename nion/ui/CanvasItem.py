"""
CanvasItem module contains classes related to canvas items.

OVERVIEW

User interface consists of high-level widgets, usually provided by the host application, and low-level canvas items. 
The canvas items are designed to be lightweight and efficient, and they are used for graphics and other visual 
elements not provided by widgets.

Canvas items are typically created and put into a container to form a tree of canvas items. Canvas items fall into 
two main categories: composite and non-composite. Composite canvas items are containers for other canvas items, 
while non-composite canvas items are the leaf nodes of the canvas item tree. Both are derived from the 
AbstractCanvasItem base class.

The base canvas item in the tree is usually attached to a high level CanvasWidget and receives mouse and keyboard
events via that widget and passes them down through the tree. The base canvas item is also used for sending rendering
drawing commands to the host via the canvas widget.

The base canvas item is a subclass of a special type of canvas item called a layer, which executes layout and
painting on a thread. The canvas item tree can be configured so that the base canvas item is composed of layers that
draw directly to the canvas widget from their thread; or it can be configured so that the base canvas draws to the
canvas widget. When comprised of layers, the base canvas item can be split into drawing disjoint areas,
called sections, each in its own thread for performance.

Each layer canvas item also manages a thread for rendering and is responsible for sending drawing commands to the 
CanvasWidget. Layers acting as sections use the CanvasWidget.draw_section method; whereas base canvas item uses the
CanvasWidget.draw method.

Each canvas item is responsible for maintaining its state, including visibility, sizing preferences, visual properties,
and contents. Each canvas item is also responsible for supplying a composer object representing the canvas item for
layout and drawing.

The composer object represents a snapshot of its canvas item and handles layout and rendering. It is immutable and 
safe to use in threads. Like the canvas items, the composers will be organized into a composer tree that will match 
the hierarchy of the canvas item tree.

When a canvas item needs an update, it will mark itself as needing a new composer and then request a repaint from its 
container. When it moves up the tree to a layer container, it will trigger a repaint on the layer's thread. The 
thread will ask for its layer's composer, layout the composer, and paint the composer. When the painting is finished, 
the thread will send the drawing commands to the CanvasWidget.

An update can be triggered by layout changes, sizing preference changes, property changes, content changes, and more.

Layout occurs on a thread using composers. However, sometimes the canvas item needs to know about its layout,
such as for hit testing. So whenever the layout is painted, the painting thread will inform the canvas item of its
latest position and size via the _update_layout_from_composer method.

CANVAS ITEMS

- AbstractCanvasItem
- CanvasItemComposition (see COMPOSITE CANVAS ITEMS and LAYOUTS below)
- DrawingContextCanvasItem
- SliderCanvasItem
- ScrollBarCanvasItem
- BackgroundCanvasItem
- CellCanvasItem (see CELL STYLE CANVAS ITEMS below)
- CheckBoxCanvasItem
- EmptyCanvasItem
- DrawCanvasItem
- DividerCanvasItem
- ProgressBarCanvasItem
- TimestampCanvasItem

COMPOSITE CANVAS ITEMS

- LayerCanvasItem
- RootCanvasItem (special type of LayerCanvasItem)
- ScrollAreaCanvasItem
- SplitterCanvasItem

LAYOUTS

- CanvasItemAbstractLayout
- CanvasItemLayout (overlapping)
- CanvasItemColumnLayout, CanvasItemRowLayout
- CanvasItemGridLayout
- CanvasItemScrollAreaLayout (used only for ScrollAreaCanvasItem)
- CanvasItemSplitterLayout (used only for SplitterCanvasItem)

CELL STYLE CANVAS ITEMS

- TextCanvasItem
- TwistDownCanvasItem
- BitmapCanvasItem
- StaticTextCanvasItem

GLOSSARY

"widget" is a high level UI element supplied by the host application.

"canvas item" is a low level UI element supplied by the UI library.

"composer" is an immutable object representing a canvas item for layout and drawing.

"layout" is the process of determining the size and position of each canvas item in the tree.

"painting" is the process of creating a list of drawing commands representing the canvas items.

"rendering" is the process of turning the drawing commands into a bitmap.

"blitting" is the process of copying the bitmap to the screen.

"""
from __future__ import annotations

# standard libraries
import abc
import concurrent.futures
import contextlib
import copy
import dataclasses
import datetime
import enum
import functools
import imageio.v3 as imageio
import logging
import math
import operator
import random
import sys
import threading
import time
import typing
import warnings
import weakref

# third party libraries
import numpy

# local libraries
from nion.ui import Bitmap
from nion.ui import DrawingContext
from nion.utils import Color
from nion.utils import Event
from nion.utils import Geometry
from nion.utils import Observable
from nion.utils import Process
from nion.utils import ReferenceCounting
from nion.utils import Stream

if typing.TYPE_CHECKING:
    from nion.ui import UserInterface
    from nion.ui import Window


MAX_VALUE = sys.maxsize

class Orientation(enum.Enum):
    Vertical = 0
    Horizontal = 1


class Constraint:

    """ A constraint on an item in a layout. Preferred is only used when free sizing. """

    def __init__(self) -> None:
        self.minimum: typing.Optional[int] = None
        self.maximum: typing.Optional[int] = None
        self.preferred: typing.Optional[int] = None

    def __repr__(self) -> str:
        return "Constraint (min={0}, max={1}, pref={2})".format(self.minimum, self.maximum, self.preferred)


class SolverItem:
    def __init__(self, constraint: Constraint) -> None:
        self.constraint = constraint
        self.size: typing.Optional[int] = None
        self.is_constrained = False


@dataclasses.dataclass
class ConstraintResultType:
    origins: typing.List[int]
    sizes: typing.List[int]


def constraint_solve(canvas_origin: int, canvas_size: int, canvas_item_constraints: typing.Sequence[Constraint], spacing: int = 0) -> ConstraintResultType:
    """
        Solve the layout by assigning space and enforcing constraints.

        Returns origins, sizes tuple.
    """

    # setup information from each item
    solver_items = [SolverItem(constraint) for constraint in canvas_item_constraints]

    # assign preferred size, if any, to each item. items with preferred size are still
    # free to change as long as they don't become constrained.
    for solver_item in solver_items:
        if solver_item.constraint.preferred is not None:
            solver_item.size = solver_item.constraint.preferred
            assert solver_item.constraint.minimum is not None
            assert solver_item.constraint.maximum is not None
            if solver_item.size < solver_item.constraint.minimum:
                solver_item.size = solver_item.constraint.minimum
                if solver_item.size > solver_item.constraint.maximum:
                    solver_item.size = solver_item.constraint.maximum
                    solver_item.is_constrained = True
            if solver_item.size > solver_item.constraint.maximum:
                solver_item.size = solver_item.constraint.maximum
                if solver_item.size < solver_item.constraint.minimum:
                    solver_item.size = solver_item.constraint.minimum
                    solver_item.is_constrained = True

    # put these here to avoid linter warnings
    remaining_canvas_size = canvas_size
    remaining_count = len(solver_items)

    # assign the free space to the remaining items. first figure out how much space is left
    # and how many items remain. then divide the space up.
    finished = False
    while not finished:
        finished = True
        remaining_canvas_size = canvas_size
        remaining_count = len(solver_items)
        # reset the items that we can, i.e. those that aren't already constrained and don't have a preferred size
        for solver_item in solver_items:
            if not solver_item.is_constrained and solver_item.constraint.preferred is None:
                solver_item.size = None
        # figure out how many free range items there are, i.e. those that don't already have a size assigned
        for solver_item in solver_items:
            if solver_item.size is not None:
                remaining_canvas_size -= solver_item.size
                remaining_count -= 1
        # again attempt to assign sizes
        for solver_item in solver_items:
            if solver_item.size is None:
                size = remaining_canvas_size // remaining_count
                assert solver_item.constraint.minimum is not None
                assert solver_item.constraint.maximum is not None
                if size < solver_item.constraint.minimum:
                    size = solver_item.constraint.minimum
                    solver_item.is_constrained = True
                    finished = False
                if size > solver_item.constraint.maximum:
                    size = solver_item.constraint.maximum
                    solver_item.is_constrained = True
                    finished = False
                solver_item.size = size
                remaining_canvas_size -= size
                remaining_count -= 1
            if not finished:
                break

    # go through again and assign any remaining space
    for solver_item in solver_items:
        if solver_item.size is None:
            solver_item.size = remaining_canvas_size // remaining_count

    # check if we're oversized. if so divide among unconstrained items, but honor minimum size.
    finished = False
    while not finished:
        finished = True
        actual_canvas_size = sum([(solver_item.size or 0) for solver_item in solver_items])
        assert actual_canvas_size is not None
        if actual_canvas_size > canvas_size:
            remaining_count = sum([not solver_item.is_constrained for solver_item in solver_items])
            remaining_canvas_size = actual_canvas_size - canvas_size
            if remaining_count > 0:
                for solver_item in solver_items:
                    if not solver_item.is_constrained:
                        assert solver_item.size is not None
                        assert solver_item.constraint.minimum is not None
                        size = solver_item.size - remaining_canvas_size // remaining_count
                        if size < solver_item.constraint.minimum:
                            size = solver_item.constraint.minimum
                            solver_item.is_constrained = True
                            finished = False
                        adjustment = solver_item.size - size
                        solver_item.size = size
                        remaining_canvas_size -= adjustment
                        remaining_count -= 1
                    if not finished:
                        break

    # check if we're undersized. if so add among unconstrained items, but honor maximum size.
    finished = False
    while not finished:
        finished = True
        actual_canvas_size = sum([(solver_item.size or 0) for solver_item in solver_items])
        assert actual_canvas_size is not None
        if actual_canvas_size < canvas_size:
            remaining_count = sum([not solver_item.is_constrained for solver_item in solver_items])
            remaining_canvas_size = canvas_size - actual_canvas_size
            if remaining_count > 0:
                for solver_item in solver_items:
                    if not solver_item.is_constrained:
                        assert solver_item.size is not None
                        assert solver_item.constraint.maximum is not None
                        size = solver_item.size + remaining_canvas_size // remaining_count
                        if size > solver_item.constraint.maximum:
                            size = solver_item.constraint.maximum
                            solver_item.is_constrained = True
                            finished = False
                        adjustment = size - solver_item.size
                        solver_item.size = size
                        remaining_canvas_size -= adjustment
                        remaining_count -= 1
                    if not finished:
                        break

    # assign layouts
    # TODO: allow for various justification options (start - default, end, center, space-between, space-around)
    # see https://css-tricks.com/snippets/css/a-guide-to-flexbox/
    sizes = [(solver_item.size or 0) for solver_item in solver_items]
    origins = list()
    for index in range(len(canvas_item_constraints)):
        origins.append(canvas_origin)
        canvas_origin += sizes[index] + spacing

    return ConstraintResultType(origins, sizes)


class SizingEnum(enum.Enum):
    UNRESTRAINED = 0


SizingSpecifierType = int | float | SizingEnum | None


@dataclasses.dataclass
class SizingData:
    preferred_width: SizingSpecifierType = None
    preferred_height: SizingSpecifierType = None
    preferred_aspect_ratio: typing.Optional[float] = None
    minimum_width: SizingSpecifierType = None
    minimum_height: SizingSpecifierType = None
    minimum_aspect_ratio: typing.Optional[float] = None
    maximum_width: SizingSpecifierType = None
    maximum_height: SizingSpecifierType = None
    maximum_aspect_ratio: typing.Optional[float] = None
    collapsible: bool = False


class Sizing:

    """
        Describes the sizing for a particular canvas item.

        Aspect ratio, width, and height can each specify minimums, maximums, and preferred values.

        Width and height can be integer or floats. If floats, they specify a percentage of their
        respective maximum.

        Preferred values are only used when free sizing.

        Collapsible items collapse to fixed size of 0 if they don't have children.
    """

    def __init__(self, sizing_data: SizingData) -> None:
        self.__sizing_data = sizing_data

    def __repr__(self) -> str:
        format_str = "Sizing (min_w={0}, max_w={1}, pref_w={2}, min_h={3}, max_h={4}, pref_h={5}, min_a={6}, max_a={7}, pref_a={8}, collapsible={9})"
        return format_str.format(self.minimum_width, self.maximum_width, self.preferred_width,
                                 self.minimum_height, self.maximum_height, self.preferred_height,
                                 self.minimum_aspect_ratio, self.maximum_aspect_ratio, self.preferred_aspect_ratio,
                                 self.collapsible)

    def __eq__(self, other: typing.Any) -> bool:
        return isinstance(other, Sizing) and other.sizing_data == self.sizing_data

    def __deepcopy__(self, memo: typing.Dict[typing.Any, typing.Any]) -> Sizing:
        deepcopy = Sizing(self.sizing_data)
        memo[id(self)] = deepcopy
        return deepcopy

    @property
    def sizing_data(self) -> SizingData:
        return copy.copy(self.__sizing_data)

    @property
    def preferred_width(self) -> SizingSpecifierType:
        return self.__sizing_data.preferred_width

    @property
    def preferred_width_int(self) -> int:
        return round(self.__sizing_data.preferred_width) if isinstance(self.__sizing_data.preferred_width, (int, float)) else 0

    @property
    def preferred_height(self) -> SizingSpecifierType:
        return self.__sizing_data.preferred_height

    @property
    def preferred_height_int(self) -> int:
        return round(self.__sizing_data.preferred_height) if isinstance(self.__sizing_data.preferred_height, (int, float)) else 0

    @property
    def preferred_aspect_ratio(self) -> typing.Optional[float]:
        return self.__sizing_data.preferred_aspect_ratio

    @property
    def minimum_width(self) -> SizingSpecifierType:
        return self.__sizing_data.minimum_width

    @property
    def minimum_height(self) -> SizingSpecifierType:
        return self.__sizing_data.minimum_height

    @property
    def minimum_aspect_ratio(self) -> typing.Optional[float]:
        return self.__sizing_data.minimum_aspect_ratio

    @property
    def maximum_width(self) -> SizingSpecifierType:
        return self.__sizing_data.maximum_width

    @property
    def maximum_height(self) -> SizingSpecifierType:
        return self.__sizing_data.maximum_height

    @property
    def maximum_aspect_ratio(self) -> typing.Optional[float]:
        return self.__sizing_data.maximum_aspect_ratio

    @property
    def collapsible(self) -> bool:
        return self.__sizing_data.collapsible

    def with_preferred_width(self, width: SizingSpecifierType) -> Sizing:
        sizing_data = self.sizing_data
        sizing_data.preferred_width = width
        return Sizing(sizing_data)

    def with_preferred_height(self, height: SizingSpecifierType) -> Sizing:
        sizing_data = self.sizing_data
        sizing_data.preferred_height = height
        return Sizing(sizing_data)

    def with_preferred_aspect_ratio(self, aspect_ratio: typing.Optional[float]) -> Sizing:
        sizing_data = self.sizing_data
        sizing_data.preferred_aspect_ratio = aspect_ratio
        return Sizing(sizing_data)

    def with_minimum_width(self, width: SizingSpecifierType) -> Sizing:
        sizing_data = self.sizing_data
        sizing_data.minimum_width = width
        return Sizing(sizing_data)

    def with_minimum_height(self, height: SizingSpecifierType) -> Sizing:
        sizing_data = self.sizing_data
        sizing_data.minimum_height = height
        return Sizing(sizing_data)

    def with_minimum_aspect_ratio(self, aspect_ratio: typing.Optional[float]) -> Sizing:
        sizing_data = self.sizing_data
        sizing_data.minimum_aspect_ratio = aspect_ratio
        return Sizing(sizing_data)

    def with_maximum_width(self, width: SizingSpecifierType) -> Sizing:
        sizing_data = self.sizing_data
        sizing_data.maximum_width = width
        return Sizing(sizing_data)

    def with_maximum_height(self, height: SizingSpecifierType) -> Sizing:
        sizing_data = self.sizing_data
        sizing_data.maximum_height = height
        return Sizing(sizing_data)

    def with_maximum_aspect_ratio(self, aspect_ratio: typing.Optional[float]) -> Sizing:
        sizing_data = self.sizing_data
        sizing_data.maximum_aspect_ratio = aspect_ratio
        return Sizing(sizing_data)

    def with_collapsible(self, collapsible: bool) -> Sizing:
        sizing_data = self.sizing_data
        sizing_data.collapsible = collapsible
        return Sizing(sizing_data)

    def with_unconstrained_height(self) -> Sizing:
        sizing_data = self.sizing_data
        sizing_data.preferred_height = None
        sizing_data.minimum_height = None
        sizing_data.maximum_height = None
        return Sizing(sizing_data)

    def with_unconstrained_width(self) -> Sizing:
        sizing_data = self.sizing_data
        sizing_data.preferred_width = None
        sizing_data.minimum_width = None
        sizing_data.maximum_width = None
        return Sizing(sizing_data)

    def with_fixed_height(self, height: SizingSpecifierType) -> Sizing:
        sizing_data = self.sizing_data
        sizing_data.preferred_height = height
        sizing_data.minimum_height = height
        sizing_data.maximum_height = height
        return Sizing(sizing_data)

    def with_fixed_width(self, width: SizingSpecifierType) -> Sizing:
        sizing_data = self.sizing_data
        sizing_data.preferred_width = width
        sizing_data.minimum_width = width
        sizing_data.maximum_width = width
        return Sizing(sizing_data)

    def with_fixed_size(self, size: Geometry.IntSizeTuple) -> Sizing:
        size_ = Geometry.IntSize.make(size)
        sizing_data = self.sizing_data
        sizing_data.preferred_width = size_.width
        sizing_data.minimum_width = size_.width
        sizing_data.maximum_width = size_.width
        sizing_data.preferred_height = size_.height
        sizing_data.minimum_height = size_.height
        sizing_data.maximum_height = size_.height
        return Sizing(sizing_data)

    def get_width_constraint(self, width: typing.Union[int, float]) -> Constraint:
        """ Create and return a new width Constraint object made from this sizing object. """
        constraint = Constraint()
        if self.minimum_width is not None and not isinstance(self.minimum_width, SizingEnum):
            if isinstance(self.minimum_width, float) and self.minimum_width <= 1.0:
                constraint.minimum = int(width * self.minimum_width)
            else:
                constraint.minimum = int(self.minimum_width)
        else:
            constraint.minimum = 0
        if self.maximum_width is not None and not isinstance(self.maximum_width, SizingEnum):
            if isinstance(self.maximum_width, float) and self.maximum_width <= 1.0:
                constraint.maximum = int(width * self.maximum_width)
            else:
                constraint.maximum = int(self.maximum_width)
        else:
            constraint.maximum = MAX_VALUE
        if self.preferred_width is not None and not isinstance(self.preferred_width, SizingEnum):
            if isinstance(self.preferred_width, float) and self.preferred_width <= 1.0:
                constraint.preferred = int(width * self.preferred_width)
            else:
                constraint.preferred = int(self.preferred_width)
        else:
            constraint.preferred = None
        return constraint

    def get_height_constraint(self, height: typing.Union[int, float]) -> Constraint:
        """ Create and return a new height Constraint object made from this sizing object. """
        constraint = Constraint()
        if self.minimum_height is not None and not isinstance(self.minimum_height, SizingEnum):
            if isinstance(self.minimum_height, float) and self.minimum_height <= 1.0:
                constraint.minimum = int(height * self.minimum_height)
            else:
                constraint.minimum = int(self.minimum_height)
        else:
            constraint.minimum = 0
        if self.maximum_height is not None and not isinstance(self.maximum_height, SizingEnum):
            if isinstance(self.maximum_height, float) and self.maximum_height <= 1.0:
                constraint.maximum = int(height * self.maximum_height)
            else:
                constraint.maximum = int(self.maximum_height)
        else:
            constraint.maximum = MAX_VALUE
        if self.preferred_height is not None and not isinstance(self.preferred_height, SizingEnum):
            if isinstance(self.preferred_height, float) and self.preferred_height <= 1.0:
                constraint.preferred = int(height * self.preferred_height)
            else:
                constraint.preferred = int(self.preferred_height)
        else:
            constraint.preferred = None
        return constraint

    def get_unrestrained_width(self, maximum_width: typing.Union[int, float]) -> int:
        if self.maximum_width is not None and not isinstance(self.maximum_width, SizingEnum):
            if isinstance(self.maximum_width, float) and self.maximum_width < 1.0:
                return int(self.maximum_width * maximum_width)
            return int(min(self.maximum_width, maximum_width))
        return int(maximum_width)

    def get_unrestrained_height(self, maximum_height: typing.Union[int, float]) -> int:
        if self.maximum_height is not None and not isinstance(self.maximum_height, SizingEnum):
            if isinstance(self.maximum_height, float) and self.maximum_height < 1.0:
                return int(self.maximum_height * maximum_height)
            return int(min(self.maximum_height, maximum_height))
        return int(maximum_height)

    def get_preferred_width(self) -> typing.Union[int, float]:
        if self.preferred_width:
            return self.preferred_width if not isinstance(self.preferred_width, SizingEnum) else 0
        if self.maximum_width:
            return self.maximum_width if not isinstance(self.maximum_width, SizingEnum) else 0
        if self.minimum_width:
            return self.minimum_width if not isinstance(self.minimum_width, SizingEnum) else 0
        return 0

    def get_preferred_height(self) -> typing.Union[int, float]:
        if self.preferred_height:
            return self.preferred_height if not isinstance(self.preferred_height, SizingEnum) else 0
        if self.maximum_height:
            return self.maximum_height if not isinstance(self.maximum_height, SizingEnum) else 0
        if self.minimum_height:
            return self.minimum_height if not isinstance(self.minimum_height, SizingEnum) else 0
        return 0

    def get_preferred_size(self) -> Geometry.IntSize:
        return Geometry.IntSize(int(self.get_preferred_height()), int(self.get_preferred_width()))


class KeyboardModifiers:
    def __init__(self, shift: bool = False, control: bool = False, alt: bool = False, meta: bool = False, keypad: bool = False) -> None:
        self.__shift = shift
        self.__control = control
        self.__alt = alt
        self.__meta = meta
        self.__keypad = keypad

    @property
    def any_modifier(self) -> bool:
        return self.shift or self.control or self.alt or self.meta

    # shift
    @property
    def shift(self) -> bool:
        return self.__shift

    @property
    def only_shift(self) -> bool:
        return self.__shift and not self.__control and not self.__alt and not self.__meta

    # control (command key on mac)
    @property
    def control(self) -> bool:
        return self.__control

    @property
    def only_control(self) -> bool:
        return self.__control and not self.__shift and not self.__alt and not self.__meta

    # alt (option key on mac)
    @property
    def alt(self) -> bool:
        return self.__alt

    @property
    def only_alt(self) -> bool:
        return self.__alt and not self.__control and not self.__shift and not self.__meta

    # option (alt key on windows)
    @property
    def option(self) -> bool:
        return self.__alt

    @property
    def only_option(self) -> bool:
        return self.__alt and not self.__control and not self.__shift and not self.__meta

    # meta (control key on mac)
    @property
    def meta(self) -> bool:
        return self.__meta

    @property
    def only_meta(self) -> bool:
        return self.__meta and not self.__control and not self.__shift and not self.__alt

    # keypad
    @property
    def keypad(self) -> bool:
        return self.__keypad

    @property
    def only_keypad(self) -> bool:
        return self.__keypad

    @property
    def native_control(self) -> bool:
        return self.control


def visible_layout_sizing_item(canvas_item: typing.Optional[LayoutSizingItem]) -> typing.Optional[LayoutSizingItem]:
    return canvas_item if canvas_item and canvas_item.is_visible else None


def visible_layout_item(canvas_item: typing.Optional[LayoutItem]) -> typing.Optional[LayoutItem]:
    return canvas_item if canvas_item and canvas_item.is_visible else None


class ComposerCacheItem(typing.Protocol):
    def key(self) -> typing.Any: ...
    def calculate(self) -> typing.Any: ...


@dataclasses.dataclass(frozen=True)
class CacheValue:
    value: typing.Any


class ComposerCache:
    def __init__(self) -> None:
        self.__cache = dict[typing.Any, weakref.ReferenceType[CacheValue]]()

    def get_cache_value(self, cache_item: ComposerCacheItem) -> CacheValue:
        # items of different types may give equal keys, so the type is part of the key.
        cache_item_key = (type(cache_item), cache_item.key())
        cache_value_ref = self.__cache.get(cache_item_key)
        cache_value = cache_value_ref() if cache_value_ref else None
        if cache_value is None:
            value = cache_item.calculate()
            cache_value = CacheValue(value)
            self.__cache[cache_item_key] = weakref.ref(cache_value)

            def finalize(cache: dict[typing.Any, weakref.ReferenceType[CacheValue]], cache_item_key: typing.Any) -> None:
                cache.pop(cache_item_key, None)

            weakref.finalize(cache_value, finalize, self.__cache, cache_item_key)
        return cache_value


class BaseComposer:
    def __init__(self, canvas_item: AbstractCanvasItem, layout_sizing: Sizing, cache: ComposerCache) -> None:
        self.__canvas_item_ref = weakref.ref(canvas_item)
        self.__layout_sizing = layout_sizing
        self.__drawing_context: typing.Optional[DrawingContext.DrawingContext] = None
        self.__actual_visible_rect: typing.Optional[Geometry.IntRect] = None
        self.__canvas_bounds: typing.Optional[Geometry.IntRect] = None
        self.__cache = cache

    def repaint(self, drawing_context: DrawingContext.DrawingContext, canvas_rect: Geometry.IntRect, visible_rect: Geometry.IntRect) -> None:
        # if layout is changed, update it. it may clear the drawing context.
        self.update_layout(canvas_rect.origin, canvas_rect.size)
        actual_visible_rect = visible_rect.intersect(canvas_rect)
        existing_draw_context = self.__drawing_context
        if not existing_draw_context or self.__actual_visible_rect != actual_visible_rect:
            existing_draw_context = DrawingContext.DrawingContext()
            try:
                self._repaint_visible(existing_draw_context, canvas_rect, visible_rect, self.__cache)
                self._draw_unique_marker(existing_draw_context, canvas_rect)
            except Exception as e:
                logging.exception(f"Error in composer repaint {type(self)} {e}")
            self._update_repaint_count()
        drawing_context.add(existing_draw_context)
        self.__drawing_context = existing_draw_context
        self.__actual_visible_rect = actual_visible_rect

    def _update_repaint_count(self) -> None:
        # this is overridable to allow class DrawingContextCanvasItemComposer to accurately update the repaint count.
        canvas_item = self.__canvas_item_ref()
        if canvas_item:
            canvas_item._update_repaint_count_from_composer()

    # used for debugging
    def _draw_unique_marker(self, drawing_context: DrawingContext.DrawingContext, canvas_bounds: Geometry.IntRect) -> None:
        MARKER_SIZE: typing.Final[int] = 3
        canvas_item = self.__canvas_item_ref()
        draw_unique_marker = (canvas_item and canvas_item._draw_unique_marker) or _g_draw_unique_marker
        if draw_unique_marker and canvas_bounds.width > MARKER_SIZE * 2 and canvas_bounds.height > MARKER_SIZE * 2:
            colors = list(Color.svg_color_map.values())
            for oy in (0, MARKER_SIZE):
                for ox in (0, MARKER_SIZE):
                    with drawing_context.saver():
                        drawing_context.begin_path()
                        drawing_context.rect(ox, oy, MARKER_SIZE, MARKER_SIZE)
                        drawing_context.fill_style = random.choice(colors)
                        drawing_context.fill()

    @property
    def _canvas_item(self) -> AbstractCanvasItem:
        canvas_item = self.__canvas_item_ref()
        assert canvas_item
        return canvas_item

    @property
    def _canvas_bounds(self) -> Geometry.IntRect:
        assert self.__canvas_bounds
        return self.__canvas_bounds

    def _repaint_visible(self, drawing_context: DrawingContext.DrawingContext, canvas_rect: Geometry.IntRect, visible_rect: Geometry.IntRect, composer_cache: ComposerCache) -> None:
        self._repaint(drawing_context, canvas_rect, composer_cache)

    def _repaint(self, drawing_context: DrawingContext.DrawingContext, canvas_rect: Geometry.IntRect, composer_cache: ComposerCache) -> None:
        raise NotImplementedError()

    @property
    def is_visible(self) -> bool:
        return True

    @property
    def layout_sizing(self) -> Sizing:
        return self.__layout_sizing

    @property
    def _has_layout(self) -> bool:
        return self.__canvas_bounds is not None

    def update_layout(self, canvas_origin: typing.Optional[Geometry.IntPoint], canvas_size: typing.Optional[Geometry.IntSize]) -> None:
        canvas_bounds = Geometry.IntRect(canvas_origin or (0, 0), canvas_size or (0, 0))
        canvas_bounds = self._adjust_canvas_bounds(canvas_bounds)
        if self.__canvas_bounds != canvas_bounds:
            self.__canvas_bounds = canvas_bounds
            self.__drawing_context = None
            self._update_layout(canvas_bounds)
        canvas_item = self.__canvas_item_ref()
        if canvas_item:
            canvas_item._update_layout_from_composer(canvas_bounds)

    def _adjust_canvas_bounds(self, canvas_bounds: Geometry.IntRect) -> Geometry.IntRect:
        return canvas_bounds

    def _update_layout(self, canvas_bounds: Geometry.IntRect) -> None:
        pass


class _BaseContainerInterface(typing.Protocol):
    """Interface to allow canvas items to interact with their containers."""

    def show_tool_tip_text(self, text: str, gx: int, gy: int) -> None:
        """Show the tool tip text at the given global coordinates.

        The text will be shown until hide_tool_tip_text is called."""
        ...

    def hide_tool_tip_text(self) -> None:
        """Hide the tool tip text."""
        ...

    def _cursor_shape_changed(self, item: AbstractCanvasItem) -> None:
        """Update the cursor shape."""
        ...

    def map_to_global(self, p: Geometry.IntPoint) -> Geometry.IntPoint:
        """Map the given point from the base container coordinate space to global coordinates."""
        ...

    def drag(self,
             mime_data: UserInterface.MimeData,
             thumbnail: Bitmap.BitmapOrArray | None = None,
             hot_spot_x: int | None = None,
             hot_spot_y: int | None = None,
             drag_finished_fn: typing.Callable[[str], None] | None = None) -> None:
        """Perform a drag with the given mime data and optional thumbnail and hot spot.

        The drag_finished_fn, if provided, will be called with the result of the drag when it finishes.
        """
        ...

    def _request_base_focus(self,
                            focused_item: AbstractCanvasItem | None,
                            p: Geometry.IntPoint | None,
                            modifiers: UserInterface.KeyboardModifiers | None
                            ) -> None:
        """Tells the base container to receive key events."""
        ...

    def _set_focused_item(self,
                          focused_item: AbstractCanvasItem | None,
                          p: Geometry.IntPoint | None = None,
                          modifiers: UserInterface.KeyboardModifiers | None = None) -> None:
        """Sets the focused item so that the base container dispatches key events to focused_item."""
        ...

    def _bypass_request_focus(self) -> None:
        """Tells the base container to bypass the next request focus call.

        This can be used to skip focus requests when drags are initiated.
        """
        ...

    def _release_canvas_item(self, canvas_item: AbstractCanvasItem) -> None:
        """Tells the base container that canvas_item is closing.

        If canvas_item is referenced by any of the base container's tracked canvas item pointers (e.g. the
        focused item, the last focused item, the mouse pressed item, or the mouse tracking/hover item), the base
        container should drop its reference to it so that it does not retain a stale/dangling reference to a
        closed canvas item.
        """
        ...

    def _grab_mouse(self, canvas_item: AbstractCanvasItem) -> None:
        """Tells the base container to route subsequent mouse move and mouse released calls to canvas_item,
        regardless of the pointer's position, until it releases the grab (see AbstractCanvasItem.grab_mouse).
        """
        ...


_g_draw_unique_marker = False


class AbstractCanvasItem:
    """An item drawn on a canvas supporting mouse and keyboard actions.

    CONTAINERS

    A canvas item should be added to a container. It is an error to add a particular canvas item to more than one
    container. The container in which the canvas item resides is accessible via the ``container`` property.

    LAYOUT

    The container is responsible for layout and will set the canvas bounds of this canvas item as a function of the
    container layout algorithm and this canvas item's sizing information.

    The ``sizing`` property is the intrinsic sizing constraints of this canvas item.

    The ``layout_sizing`` property is a the sizing information used by the container layout algorithm.

    If this canvas item is non-composite, then ``layout_sizing`` will be identical to this canvas item's ``sizing``.

    However, if this canvas item is composite, then ``layout_sizing`` is determined by the layout algorithm and then
    additionally constrained by this canvas item's ``sizing``. In this way, by leaving ``sizing`` unconstrained, the
    layout can determine the sizing of this canvas item. Alternatively, by adding a constraint to ``sizing``, the layout
    can be constrained. This corresponds to the contents determining the size of the container vs. the container
    determining the size of the layout.

    Unpredictable layout may occur if an unconstrained item is placed into an unrestrained container. Be sure to
    either restrain (implicitly or explicitly) the content or the container.

    Layout occurs when the structure of the item hierarchy changes, such as when a new canvas item is added to a
    container. Clients can also call ``refresh_layout`` explicitly as needed.

    UPDATES AND DRAWING

    Update is the mechanism by which the container is notified that one of its child canvas items needs updating.
    The update message will ultimately end up at the base container at which point the base container will trigger a
    repaint on a thread.
    """

    def __init__(self, cache: typing.Optional[ComposerCache] = None) -> None:
        super().__init__()
        self.__composer_lock = threading.RLock()
        self.__composer: typing.Optional[BaseComposer] = None
        self.__composer_last_request_time = 0.0
        self.__composer_last_update_time = 0.0
        self.__layout_state_lock = threading.Lock()
        self.__cache = cache or ComposerCache()
        self.__container: typing.Optional[CanvasItemComposition] = None
        self._canvas_size_stream = Stream.ValueStream[Geometry.IntSize]()
        self._canvas_origin_stream = Stream.ValueStream[Geometry.IntPoint]()
        self.__sizing = Sizing(SizingData())
        self.__intrinsic_size: Geometry.IntSize | None = None
        self.__layout_count = 0
        self.__focused = False
        self.__focusable = False
        self.__takes_focus_on_click = True
        self.wants_mouse_events = False
        self.wants_drag_events = False
        self.on_focus_changed: typing.Optional[typing.Callable[[bool], None]] = None
        self.focus_changed_event = Event.Event()
        self.__cursor_shape: typing.Optional[str] = None
        self.__tool_tip: typing.Optional[str] = None
        self.__background_color: typing.Optional[typing.Union[str, DrawingContext.LinearGradient]] = None
        self.__border_color: typing.Optional[str] = None
        self.__border_width: typing.Optional[float] = None
        self.__corner_radius: typing.Optional[float] = None
        self.__visible = True
        self.__enabled = True
        self.__thread = threading.current_thread()
        self.__update_lock = threading.RLock()
        self.__update_level = 0  # used for deferred updating
        self.__update_pending = False  # whether update was called during batch update
        # stats for testing
        self._update_count = 0
        self._repaint_count = 0
        self._layout_count = 0
        self.is_root_opaque = False
        self._draw_unique_marker = False

    def close(self) -> None:
        """ Close the canvas object. """
        if threading.current_thread() != self.__thread:
            warnings.warn('CanvasItem closed on different thread')
            import traceback
            traceback.print_stack()
        # release any stale reference the base container may hold to this item (e.g. as the focused item, the
        # last focused item, the mouse pressed item, or the mouse tracking/hover item) before disconnecting from
        # the container, so that closing an item cannot leave a dangling strong reference to it elsewhere.
        base_container = self._base_container
        if base_container:
            base_container._release_canvas_item(self)
        self.__container = None
        self.on_focus_changed = None

    def _description(self) -> str:
        return self.__class__.__name__

    def _summary(self, indent: typing.Optional[str] = None) -> str:
        indent = indent or str()
        return indent + self._description() + f"+0x{id(self):x}" + " [" + str(self.canvas_rect) + "]" + " (" + str(self.sizing) + ")"

    def __repr__(self) -> str:
        return self._summary()

    @property
    def owner_thread(self) -> threading.Thread:
        return self.__thread

    def _set_owner_thread(self, thread: threading.Thread) -> None:
        self.__thread = thread
        for canvas_item in self.canvas_items:
            canvas_item._set_owner_thread(thread)

    @property
    def canvas_items(self) -> typing.Sequence[AbstractCanvasItem]:
        """ Returns a list of all canvas items in the hierarchy. """
        return list()

    def _focus_chain(self) -> typing.Sequence[AbstractCanvasItem]:
        """Return the canvas items below this one which can take the focus, in display order.

        This is the order the focus walks in when the user moves it from one item to the next with the tab key.
        This item itself is not a candidate.

        An item which can take the focus stands for everything below it: the focus goes to the item itself and the
        walk does not descend into it."""
        focus_chain: typing.List[AbstractCanvasItem] = list()
        for canvas_item in self.canvas_items:
            if canvas_item.focusable:
                focus_chain.append(canvas_item)
            else:
                focus_chain.extend(canvas_item._focus_chain())
        return focus_chain

    def _first_focusable_item(self) -> typing.Optional[AbstractCanvasItem]:
        """Return the first canvas item below this one which can take the focus, in display order.

        This is the item which should take the focus when the widget is given the focus without saying which item
        is to have it, as happens when the user tabs into it. This item itself is not a candidate."""
        focus_chain = self._focus_chain()
        return focus_chain[0] if focus_chain else None

    @property
    def canvas_size(self) -> typing.Optional[Geometry.IntSize]:
        """ Returns size of canvas_rect (external coordinates). """
        return self._canvas_size_stream.value

    def _set_canvas_size(self, canvas_size: typing.Optional[Geometry.IntSizeTuple]) -> None:
        old_canvas_size_ = self._canvas_size_stream.value
        canvas_size_ = Geometry.IntSize.make(canvas_size) if canvas_size is not None else None
        if ((old_canvas_size_ is None) != (canvas_size_ is None)) or (old_canvas_size_ != canvas_size_):
            self._canvas_size_stream.value = canvas_size_
            self.update()

    @property
    def canvas_origin(self) -> typing.Optional[Geometry.IntPoint]:
        """ Returns origin of canvas_rect (external coordinates). """
        return self._canvas_origin_stream.value

    def _set_canvas_origin(self, canvas_origin: typing.Optional[Geometry.IntPointTuple]) -> None:
        old_canvas_origin_ = self._canvas_origin_stream.value
        canvas_origin_ = Geometry.IntPoint.make(canvas_origin) if canvas_origin is not None else None
        if ((old_canvas_origin_ is None) != (canvas_origin_ is None)) or (old_canvas_origin_ != canvas_origin_):
            self._canvas_origin_stream.value = canvas_origin_
            self.update()

    @property
    def _has_layout(self) -> bool:
        return self.canvas_origin is not None and self.canvas_size is not None

    @property
    def canvas_widget(self) -> typing.Optional[UserInterface.CanvasWidget]:
        return self.container.canvas_widget if self.container else None

    @property
    def canvas_bounds(self) -> typing.Optional[Geometry.IntRect]:
        """ Returns a rect of the internal coordinates. """
        if self.canvas_size is not None:
            return Geometry.IntRect((0, 0), self.canvas_size)
        return None

    @property
    def canvas_rect(self) -> typing.Optional[Geometry.IntRect]:
        """ Returns a rect of the external coordinates. """
        if self.canvas_origin is not None and self.canvas_size is not None:
            return Geometry.IntRect(self.canvas_origin, self.canvas_size)
        return None

    @property
    def container(self) -> typing.Optional[CanvasItemComposition]:
        """ Return the container, if any. """
        return self.__container

    @container.setter
    def container(self, container: typing.Optional[CanvasItemComposition]) -> None:
        """ Set container. """
        assert self.__container is None or container is None
        self.__container = container

    @property
    def background_color(self) -> typing.Optional[typing.Union[str, DrawingContext.LinearGradient]]:
        return self.__background_color

    @background_color.setter
    def background_color(self, background_color: typing.Optional[typing.Union[str, DrawingContext.LinearGradient]]) -> None:
        self.__background_color = background_color
        self.update()

    @property
    def border_color(self) -> typing.Optional[str]:
        return self.__border_color

    @border_color.setter
    def border_color(self, border_color: typing.Optional[str]) -> None:
        self.__border_color = border_color
        self.update()

    @property
    def border_width(self) -> typing.Optional[float]:
        return self.__border_width

    @border_width.setter
    def border_width(self, border_width: typing.Optional[float]) -> None:
        self.__border_width = border_width
        self.update()

    @property
    def corner_radius(self) -> typing.Optional[float]:
        """The radius (in pixels) used to round the background/border corners. None/0 means square corners."""
        return self.__corner_radius

    @corner_radius.setter
    def corner_radius(self, corner_radius: typing.Optional[float]) -> None:
        self.__corner_radius = corner_radius
        self.update()

    @property
    def focusable(self) -> bool:
        """ Return whether the canvas item is focusable. """
        return self.__focusable

    @focusable.setter
    def focusable(self, focusable: bool) -> None:
        """
            Set whether the canvas item is focusable.

            If this canvas item is focusable and contains other canvas items, they should
            not be focusable.
        """
        self.__focusable = focusable

    @property
    def takes_focus_on_click(self) -> bool:
        """Return whether clicking this canvas item gives it the focus.

        An item which can take the focus usually takes it when it is clicked: a field clicked into is where the
        typing should go from then on.

        A control operated by the click itself -- a button being pressed, a check box being toggled -- has no use
        for the focus at that moment, and taking it would move the focus away from wherever the user was working.
        Such a control takes the focus only when the focus is walked to it.
        """
        return self.__takes_focus_on_click

    @takes_focus_on_click.setter
    def takes_focus_on_click(self, takes_focus_on_click: bool) -> None:
        self.__takes_focus_on_click = takes_focus_on_click

    @property
    def focused(self) -> bool:
        """ Return whether the canvas item is focused. """
        return self.__focused

    def _set_focused(self, focused: bool) -> None:
        """ Set whether the canvas item is focused. Only called from container. """
        if focused != self.__focused:
            self.__focused = focused
            self.update()
            if callable(self.on_focus_changed):
                self.on_focus_changed(focused)
            self.focus_changed_event.fire()

    def _request_focus(self, p: typing.Optional[Geometry.IntPoint] = None,
                       modifiers: typing.Optional[UserInterface.KeyboardModifiers] = None) -> None:
        # protected method
        if not self.focused:
            base_container = self._base_container
            if base_container:
                base_container._request_base_focus(self, p, modifiers)

    def request_focus(self) -> None:
        """Request focus.

        If this canvas item is not focusable, focus is requested for the nearest focusable
        ancestor instead. This matches the behavior of mouse-driven focus requests and avoids
        silently making a non-focusable canvas item the focused item, which would not receive
        key presses or focus-changed notifications.

        Subclasses should not override. Override _request_focus instead."""
        canvas_item: typing.Optional[AbstractCanvasItem] = self
        while canvas_item is not None and not canvas_item.focusable:
            canvas_item = canvas_item.container
        if canvas_item is not None:
            canvas_item._request_focus()

    def adjust_secondary_focus(self, p: Geometry.IntPoint, modifiers: UserInterface.KeyboardModifiers) -> None:
        """Adjust secondary focus. Default does nothing."""
        pass

    def clear_focus(self) -> None:
        """ Relinquish focus. """
        if self.focused:
            base_container = self._base_container
            if base_container:
                base_container._set_focused_item(None)

    def drag(self, mime_data: UserInterface.MimeData, thumbnail: typing.Optional[Bitmap.BitmapOrArray] = None,
             hot_spot_x: typing.Optional[int] = None, hot_spot_y: typing.Optional[int] = None,
             drag_finished_fn: typing.Optional[typing.Callable[[str], None]] = None) -> None:
        base_container = self._base_container
        if base_container:
            base_container.drag(mime_data, thumbnail, hot_spot_x, hot_spot_y, drag_finished_fn)

    def show_tool_tip_text(self, text: str, gx: int, gy: int) -> None:
        """Show the tool tip text at the given global coordinates."""
        base_container = self._base_container
        if base_container:
            base_container.show_tool_tip_text(text, gx, gy)

    def hide_tool_tip_text(self) -> None:
        """Hide the tool tip text."""
        base_container = self._base_container
        if base_container:
            base_container.hide_tool_tip_text()

    def grab_mouse(self) -> None:
        """Make this canvas item the target of subsequent mouse move and mouse released calls, regardless of
        where the pointer is, until it is released (i.e. until this item's mouse_released is called).

        mouse_pressed already grants this automatically to whichever canvas item handles the press -- that is
        why an ordinary press-drag-release sequence keeps going to the same canvas item even after the pointer
        leaves its bounds. mouse_double_clicked does not grant this automatically, because a double click is
        normally a discrete, self-contained action rather than the start of a drag. Call this from within
        mouse_double_clicked if handling the double click begins a drag-like operation (for example, extending a
        selection while the button stays down) that needs to keep receiving mouse move and mouse released calls
        until the button comes up.
        """
        base_container = self._base_container
        if base_container:
            base_container._grab_mouse(self)

    @property
    def tool_tip(self) -> typing.Optional[str]:
        return self.__tool_tip

    @tool_tip.setter
    def tool_tip(self, value: typing.Optional[str]) -> None:
        self.__tool_tip = value
        # clear the tool tip when setting to None. this will happen whenever the mouse exits any item, whether it has
        # a tool tip or not. this may need refinement in the future.
        if value is None:
            self.hide_tool_tip_text()

    @property
    def _base_container(self) -> _BaseContainerInterface | None:
        """Return the base container, if any."""
        return self.__container._base_container if self.__container else None

    @property
    def cursor_shape(self) -> typing.Optional[str]:
        return self.__cursor_shape

    @cursor_shape.setter
    def cursor_shape(self, cursor_shape: typing.Optional[str]) -> None:
        self.__cursor_shape = cursor_shape
        base_container = self._base_container
        if base_container:
            base_container._cursor_shape_changed(self)

    def map_to_canvas_item(self, p: Geometry.IntPointTuple, canvas_item: AbstractCanvasItem) -> Geometry.IntPoint:
        """ Map the point to the local coordinates of canvas_item. """
        o1 = self.map_to_base_container(Geometry.IntPoint())
        o2 = canvas_item.map_to_base_container(Geometry.IntPoint())
        return Geometry.IntPoint.make(p) + o1 - o2

    def map_to_base_container(self, p: Geometry.IntPoint) -> Geometry.IntPoint:
        """ Map the point to the coordinates of the base container. """
        canvas_item: AbstractCanvasItem | None = self
        # until BaseContainer is a base class, cast explicitly to abstract canvas item
        base_container = typing.cast(AbstractCanvasItem | None, self._base_container)
        while canvas_item and canvas_item is not base_container:  # handle case where last canvas item was base
            canvas_item_origin = canvas_item.canvas_origin
            if canvas_item_origin is not None:  # handle case where canvas item is not base but has no parent
                p = canvas_item.map_to_container(p)
                canvas_item = canvas_item.container
            else:
                break
        return p

    def map_to_container(self, p: Geometry.IntPoint) -> Geometry.IntPoint:
        """ Map the point to the coordinates of the container. """
        canvas_origin = self.canvas_origin
        assert canvas_origin
        return p + canvas_origin

    def map_to_global(self, p: Geometry.IntPoint) -> Geometry.IntPoint:
        base_container = self._base_container
        assert base_container
        return base_container.map_to_global(self.map_to_base_container(p))

    def _inserted(self, container: typing.Optional[AbstractCanvasItem]) -> None:
        """Subclasses may override to know when inserted into a container."""
        pass

    def _removed(self, container: typing.Optional[AbstractCanvasItem]) -> None:
        """Subclasses may override to know when removed from a container."""
        pass

    def update_layout(self, canvas_origin: typing.Optional[Geometry.IntPoint], canvas_size: typing.Optional[Geometry.IntSize]) -> None:
        """Update the layout with a new canvas_origin and canvas_size. Update child layouts, too.

        canvas_origin and canvas_size are the external bounds.

        The canvas_origin and canvas_size properties are valid after calling this method and _has_layout is True.
        """
        # TEST ONLY
        self.update_layout_using_composer(Geometry.IntRect(canvas_origin or (0, 0), canvas_size or (0, 0)))

    def update_layout_immediate(self, canvas_origin: typing.Optional[Geometry.IntPoint], canvas_size: typing.Optional[Geometry.IntSize]) -> None:
        """Update the layout with a new canvas_origin and canvas_size. Update child layouts, too.

        canvas_origin and canvas_size are the external bounds.

        The canvas_origin and canvas_size properties are valid after calling this method and _has_layout is True.
        """
        # TEST ONLY
        self.update_layout_using_composer_immediate(Geometry.IntRect(canvas_origin or (0, 0), canvas_size or (0, 0)))

    def refresh_layout_immediate(self) -> None:
        """Immediate re-layout the item. Deprecated. Use refresh_layout instead."""
        # TEST ONLY
        canvas_rect = self.canvas_rect
        assert canvas_rect
        self.update_layout_using_composer_immediate(canvas_rect)

    @property
    def visible(self) -> bool:
        return self.__visible

    @visible.setter
    def visible(self, value: bool) -> None:
        if self.__visible != value:
            self.__visible = value
            self.update()
            # the regular update path will only invalidate the composer and call _updated
            # if the item is visible. if we just set it to not visible, we need to call it
            # here to get things to update properly. hack. one place where this would show
            # up is in the line plot legend being set between none and top-right.
            if not self.__visible:
                self._invalidate_composer()
                self._updated()

    @property
    def is_visible(self) -> bool:
        return self.__visible

    @property
    def enabled(self) -> bool:
        return self.__enabled

    @enabled.setter
    def enabled(self, value: bool) -> None:
        if self.__enabled != value:
            self.__enabled = value
            self.update()

    @property
    def sizing(self) -> Sizing:
        """
            Return sizing information for this canvas item.

            The sizing property is read only, but the object itself
            can be modified.
        """
        return self.__sizing

    @property
    def layout_sizing(self) -> Sizing:
        """
            Return layout sizing information for this canvas item.

            The layout sizing is read only and cannot be modified. It is
            used from the layout engine.
        """
        sizing = self.sizing

        if self.__intrinsic_size:
            if not sizing.minimum_width:
                sizing = sizing.with_minimum_width(self.__intrinsic_size.width)
            if not sizing.preferred_width:
                sizing = sizing.with_preferred_width(self.__intrinsic_size.width)
            if not sizing.maximum_width:
                sizing = sizing.with_maximum_width(self.__intrinsic_size.width)

        if self.__intrinsic_size:
            if not sizing.minimum_height:
                sizing = sizing.with_minimum_height(self.__intrinsic_size.height)
            if not sizing.preferred_height:
                sizing = sizing.with_preferred_height(self.__intrinsic_size.height)
            if not sizing.maximum_height:
                sizing = sizing.with_maximum_height(self.__intrinsic_size.height)

        return sizing

    def copy_sizing(self) -> Sizing:
        return self.sizing

    def update_sizing(self, new_sizing: Sizing) -> None:
        if new_sizing != self.sizing:
            self.__sizing = new_sizing
            self.update()

    @property
    def intrinsic_size(self) -> Geometry.IntSize | None:
        return self.__intrinsic_size

    @intrinsic_size.setter
    def intrinsic_size(self, size: Geometry.IntSize | None) -> None:
        if size != self.__intrinsic_size:
            self.__intrinsic_size = size
            self.update()

    def _begin_batch_update(self) -> None:
        # note: _batch_update_started is deliberately called *outside* of __update_lock. subclasses
        # (e.g. GridFlowCanvasItem) may use this hook to touch other canvas items (children, the
        # container), which acquire their own __update_lock -- calling out to another canvas item's
        # lock while still holding this one risks an AB-BA lock-order-inversion deadlock against a
        # different thread doing the same thing in the opposite direction (e.g. a child's update
        # propagating up to its container at the same moment the container's update is propagating
        # down to that same child).
        with self.__update_lock:
            # Reset state at the start of each outermost batch.
            is_outermost = self.__update_level == 0
            if is_outermost:
                self.__update_pending = False
            # Count the update level so that the first/last batch update can be determined.
            self.__update_level += 1
        # Call _batch_update_started to allow subclasses to know when a batch update is starting.
        if is_outermost:
            self._batch_update_started()

    def _end_batch_update(self) -> None:
        # note: _batch_update_ended/_update are deliberately called *outside* of __update_lock; see
        # the comment in _begin_batch_update for why.
        with self.__update_lock:
            # Count the update level so that the first/last batch update can be determined.
            self.__update_level -= 1
            # When `__update_level` reaches zero, _batch_update_ended is called (below, outside the
            # lock) to allow subclasses to know when a batch update is ending, and _update is called
            # (also below) if an update is pending.
            is_outermost = self.__update_level == 0
            update_pending = is_outermost and self.__update_pending
        if is_outermost:
            self._batch_update_ended()
            if update_pending:
                self._update()

    def _batch_update_started(self) -> None:
        pass

    def _batch_update_ended(self) -> None:
        pass

    @contextlib.contextmanager
    def batch_update(self) -> typing.Generator[None, None, None]:
        """Context manager for batching multiple updates together.

        An update is triggered at the end of the outermost batch update if any updates were requested within the
        batch update. This allows multiple updates to be coalesced into a single update, which can improve
        performance when making multiple changes to a canvas item.
        """
        self._begin_batch_update()
        try:
            yield
        finally:
            self._end_batch_update()

    def _update(self) -> None:
        """Mark canvas item as needing a display update.

        Thread-safe.

        The canvas item will be repainted by the base canvas item.
        """
        if self.is_visible:
            self._update_count += 1
            self._invalidate_composer()
            self._updated()

    def update(self) -> None:
        """Mark canvas item as needing an update (repaint).

        Thread-safe.
        """
        # Defer the actual update until the outermost batch ends.
        with self.batch_update():
            self.__update_pending = True

    def redraw(self) -> None:
        """Force full redraw of this item and children. Used for resolution changes."""
        with self.batch_update():
            for canvas_item in self.canvas_items:
                canvas_item.redraw()
        self._redraw()

    def _redraw(self) -> None:
        """Force full redraw of this item. Used for resolution changes. Subclasses may override."""
        self.update()

    def _updated(self) -> None:
        # Notify this canvas item that a child has been updated, repaint if needed at next opportunity.
        # thread-safe
        if container := self.__container:
            container._update_child(self)

    def _update_child(self, canvas_item: AbstractCanvasItem) -> None:
        # Notify this canvas item that a child has been updated, repaint if needed at next opportunity.
        # thread-safe
        self.update()

    def _get_composer_cache(self) -> ComposerCache:
        return self.__cache

    def _invalidate_composer(self) -> None:
        # avoid the race condition where the composer gets set in _get_composer_inner immediately after
        # being cleared here and no further updates occur, resulting in an incorrect composer.
        with self.__composer_lock:
            self.__composer = None
            # record the last request time so that get composed knows whether it is out of date or not.
            self.__composer_last_request_time = time.time()

    def get_composer(self, cache: ComposerCache) -> typing.Optional[BaseComposer]:
        """Return the composer for this canvas item. Subclasses should not override.

        The layer canvas item is special in that it will not have a composer when called
        from the container. This is because the layer canvas item runs its layout on a thread
        and draws itself directly in the base container. The layer canvas item uses the
        _get_composer_inner function to get its composer when it is ready to draw.
        """
        return self._get_composer_inner(cache)

    def _get_composer_inner(self, cache: ComposerCache) -> typing.Optional[BaseComposer]:
        with self.__composer_lock:
            # if either the composer is missing or the last request time is newer than the last update time,
            # then we need to get the composer. the last update time is updated when the composer is generated.
            if not self.__composer or self.__composer_last_request_time > self.__composer_last_update_time:
                self.__composer = self._get_composer(cache)
                self.__composer_last_update_time = time.time()
                # assert self.__composer, f"missing composer for {type(self)}"
            # return composer within lock to avoid race condition with _invalidate_composer clearing the value.
            return self.__composer

    def _get_composer(self, composer_cache: ComposerCache) -> typing.Optional[BaseComposer]:
        return None

    def get_composer_immediate(self, composer_cache: ComposerCache) -> typing.Optional[BaseComposer]:
        return self.get_composer(composer_cache)

    def update_layout_using_composer(self, canvas_rect: Geometry.IntRect) -> None:
        composer = self.get_composer(self._get_composer_cache())
        if composer:
            composer.update_layout(canvas_rect.origin, canvas_rect.size)

    def update_layout_using_composer_immediate(self, canvas_rect: Geometry.IntRect) -> None:
        # TEST ONLY
        composer = self.get_composer_immediate(self._get_composer_cache())
        if composer:
            composer.update_layout(canvas_rect.origin, canvas_rect.size)

    def _repaint(self, drawing_context: DrawingContext.DrawingContext) -> None:
        """Repaint the canvas item to the drawing context.

        Subclasses should override this method to paint. Non-composite canvas items can ignore the visible_rect
        parameter. It is only being used when a composite item is repainting its children.

        This method will be called on a thread.

        The drawing should take place within the canvas_bounds.
        """
        assert self.canvas_size is not None
        composer = self.get_composer(self._get_composer_cache())
        canvas_rect = self.canvas_rect
        if composer and canvas_rect:
            composer.repaint(drawing_context, canvas_rect, canvas_rect)

    def _update_repaint_count_from_composer(self) -> None:
        self._repaint_count += 1

    def _update_layout_from_composer(self, canvas_bounds: Geometry.IntRect) -> None:
        # this can be invoked from more than one composer tree for the same canvas item (e.g. a
        # threaded LayerCanvasItem repaint running concurrently with a synchronous immediate layout),
        # so the read-compare-write of the layout state below must be atomic to avoid a data race on
        # _layout_count and the canvas origin/size streams.
        with self.__layout_state_lock:
            did_layout_change = False
            old_canvas_origin_ = self._canvas_origin_stream.value
            if (old_canvas_origin_ is None) or (old_canvas_origin_ != canvas_bounds.origin):
                self._canvas_origin_stream.value = canvas_bounds.origin
                did_layout_change = True
            old_canvas_size_ = self._canvas_size_stream.value
            if (old_canvas_size_ is None) or (old_canvas_size_ != canvas_bounds.size):
                self._canvas_size_stream.value = canvas_bounds.size
                did_layout_change = True
            self._layout_count += 1 if did_layout_change else 0
        if did_layout_change:
            self._layout_changed()

    def _layout_changed(self) -> None:
        pass

    def _draw_background(self, drawing_context: DrawingContext.DrawingContext) -> None:
        """Draw the background. Subclasses can call this."""
        background_color = self.__background_color
        if background_color:
            rect = self.canvas_bounds
            if rect:
                with drawing_context.saver():
                    drawing_context.begin_path()
                    drawing_context.rect(rect.left, rect.top, rect.width, rect.height)
                    drawing_context.fill_style = background_color
                    drawing_context.fill()

    def _draw_border(self, drawing_context: DrawingContext.DrawingContext) -> None:
        """Draw the border. Subclasses can call this."""
        border_color = self.__border_color
        if border_color:
            rect = self.canvas_bounds
            if rect:
                with drawing_context.saver():
                    drawing_context.begin_path()
                    drawing_context.rect(rect.left, rect.top, rect.width, rect.height)
                    drawing_context.stroke_style = border_color
                    drawing_context.stroke()

    def canvas_item_at_point(self, x: int, y: int) -> typing.Optional[AbstractCanvasItem]:
        canvas_items = self.canvas_items_at_point(x, y)
        return canvas_items[0] if len(canvas_items) > 0 else None

    def canvas_items_at_point(self, x: int, y: int) -> typing.List[AbstractCanvasItem]:
        """ Return the canvas item at the point. May return None. """
        canvas_bounds = self.canvas_bounds
        if canvas_bounds and canvas_bounds.contains_point(Geometry.IntPoint(x=x, y=y)):
            return [self]
        return []

    def get_root_opaque_canvas_items(self) -> typing.List[AbstractCanvasItem]:
        return [self] if self.is_root_opaque else list()

    def mouse_clicked(self, x: int, y: int, modifiers: UserInterface.KeyboardModifiers) -> bool:
        """ Handle a mouse click within this canvas item. Return True if handled. """
        return False

    def mouse_double_clicked(self, x: int, y: int, modifiers: UserInterface.KeyboardModifiers) -> bool:
        """ Handle a mouse double click within this canvas item. Return True if handled. """
        return False

    def mouse_entered(self) -> bool:
        """ Handle a mouse entering this canvas item. Return True if handled. """
        return False

    def mouse_exited(self) -> bool:
        """ Handle a mouse exiting this canvas item. Return True if handled. """
        return False

    def mouse_pressed(self, x: int, y: int, modifiers: UserInterface.KeyboardModifiers) -> bool:
        """ Handle a mouse press within this canvas item. Return True if handled. """
        return False

    def mouse_released(self, x: int, y: int, modifiers: UserInterface.KeyboardModifiers) -> bool:
        """ Handle a mouse release within this canvas item. Return True if handled. """
        return False

    def mouse_position_changed(self, x: int, y: int, modifiers: UserInterface.KeyboardModifiers) -> bool:
        """ Handle a mouse move within this canvas item. Return True if handled. """
        return False

    def wheel_changed(self, x: int, y: int, dx: int, dy: int, is_horizontal: bool) -> bool:
        """ Handle a mouse wheel changed within this canvas item. Return True if handled. """
        return False

    def context_menu_event(self, x: int, y: int, gx: int, gy: int) -> bool:
        """ Handle a context menu event. x, y are local coordinates. gx, gy are global coordinates. """
        return False

    def key_pressed(self, key: UserInterface.Key) -> bool:
        """ Handle a key pressed while this canvas item has focus. Return True if handled. """
        return False

    def key_released(self, key: UserInterface.Key) -> bool:
        """ Handle a key released while this canvas item has focus. Return True if handled. """
        return False

    def wants_drag_event(self, mime_data: UserInterface.MimeData, x: int, y: int) -> bool:
        """ Determines if the item should handle certain mime_data at a certain point. Return True if handled."""
        return self.wants_drag_events

    def drag_enter(self, mime_data: UserInterface.MimeData) -> str:
        """ Handle a drag event entering this canvas item. Return action if handled. """
        return "ignore"

    def drag_leave(self) -> str:
        """ Handle a drag event leaving this canvas item. Return action if handled. """
        return "ignore"

    def drag_move(self, mime_data: UserInterface.MimeData, x: int, y: int) -> str:
        """ Handle a drag event moving within this canvas item. Return action if handled. """
        return "ignore"

    def drop(self, mime_data: UserInterface.MimeData, x: int, y: int) -> str:
        """ Handle a drop event in this canvas item. Return action if handled. """
        return "ignore"

    def handle_tool_tip(self, x: int, y: int, gx: int, gy: int) -> bool:
        return False

    def pan_gesture(self, dx: int, dy: int) -> bool:
        """ Handle a pan gesture in this canvas item. Return action if handled. """
        return False

    def _dispatch_any(self, method: str, *args: typing.Any, **kwargs: typing.Any) -> bool:
        if hasattr(self, method):
            return typing.cast(bool, getattr(self, method)(*args, **kwargs))
        return False

    def _can_dispatch_any(self, method: str) -> bool:
        return hasattr(self, method)

    def _get_menu_item_state(self, command_id: str) -> typing.Optional[UserInterface.MenuItemState]:
        from nion.ui import UserInterface  # avoid circular reference
        handle_method = "handle_" + command_id
        menu_item_state_method = "get_" + command_id + "_menu_item_state"
        if hasattr(self, menu_item_state_method):
            menu_item_state = getattr(self, menu_item_state_method)()
            if menu_item_state:
                return typing.cast(UserInterface.MenuItemState, menu_item_state)
        if hasattr(self, handle_method):
            return UserInterface.MenuItemState(title=None, enabled=True, checked=False)
        return None

    def _get_action(self, command_id: str) -> Window.BoundAction | None:
        # return the action this canvas item provides for the command, through a method get_<command_id>_action, if it has one.
        action_method = "get_" + command_id + "_action"
        if hasattr(self, action_method):
            return typing.cast("Window.BoundAction | None", getattr(self, action_method)())
        return None

    def simulate_click(self, p: Geometry.IntPointTuple, modifiers: typing.Optional[UserInterface.KeyboardModifiers] = None) -> None:
        modifiers_ = modifiers or typing.cast("UserInterface.KeyboardModifiers", KeyboardModifiers())
        self.mouse_pressed(p[1], p[0], modifiers_)
        self.mouse_released(p[1], p[0], modifiers_)

    def simulate_drag(self, p1: Geometry.IntPointTuple, p2: Geometry.IntPointTuple, modifiers: typing.Optional[UserInterface.KeyboardModifiers] = None) -> None:
        modifiers_ = modifiers or typing.cast("UserInterface.KeyboardModifiers", KeyboardModifiers())
        self.mouse_pressed(p1[1], p1[0], modifiers_)
        self.mouse_position_changed(p1[1], p1[0], modifiers_)
        midpoint = Geometry.midpoint(Geometry.IntPoint.make(p1).to_float_point(), Geometry.IntPoint.make(p2).to_float_point())
        self.mouse_position_changed(round(midpoint[1]), round(midpoint[0]), modifiers_)
        self.mouse_position_changed(p2[1], p2[0], modifiers_)
        self.mouse_released(p2[1], p2[0], modifiers_)

    def simulate_press(self, p: Geometry.IntPointTuple, modifiers: typing.Optional[UserInterface.KeyboardModifiers] = None) -> None:
        modifiers_ = modifiers or typing.cast("UserInterface.KeyboardModifiers", KeyboardModifiers())
        self.mouse_pressed(p[1], p[0], modifiers_)

    def simulate_move(self, p: Geometry.IntPointTuple, modifiers: typing.Optional[UserInterface.KeyboardModifiers] = None) -> None:
        modifiers_ = modifiers or typing.cast("UserInterface.KeyboardModifiers", KeyboardModifiers())
        self.mouse_position_changed(p[1], p[0], modifiers_)

    def simulate_release(self, p: Geometry.IntPointTuple, modifiers: typing.Optional[UserInterface.KeyboardModifiers] = None) -> None:
        modifiers_ = modifiers or typing.cast("UserInterface.KeyboardModifiers", KeyboardModifiers())
        self.mouse_released(p[1], p[0], modifiers_)


class LayoutItem(typing.Protocol):

    @property
    def is_visible(self) -> bool: raise NotImplementedError()

    @property
    def layout_sizing(self) -> Sizing: raise NotImplementedError()

    @property
    def _has_layout(self) -> bool: raise NotImplementedError()

    def update_layout(self, canvas_origin: typing.Optional[Geometry.IntPoint], canvas_size: typing.Optional[Geometry.IntSize]) -> None: ...


class LayoutSizingItem(typing.Protocol):

    @property
    def is_visible(self) -> bool: raise NotImplementedError()

    @property
    def layout_sizing(self) -> Sizing: raise NotImplementedError()


class CanvasItemAbstractLayout:

    """
        Layout canvas items within a larger space.

        Subclasses must implement layout method.

        NOTE: origin=0 is at the top
    """

    def __init__(self, margins: Geometry.Margins | None = None, spacing: int | None = None, alignment: str | None = None) -> None:
        self.margins = margins if margins is not None else Geometry.Margins(0, 0, 0, 0)
        self.spacing = spacing if spacing else 0
        self.alignment = alignment

    def copy(self) -> CanvasItemAbstractLayout:
        raise NotImplementedError()

    def calculate_row_layout(self, canvas_origin: Geometry.IntPoint, canvas_size: Geometry.IntSize,
                             canvas_items: typing.Sequence[LayoutItem]) -> ConstraintResultType:
        """ Use constraint_solve to return the positions of canvas items as if they are in a row. """
        canvas_item_count = len(canvas_items)
        spacing_count = canvas_item_count - 1
        content_left = canvas_origin.x + self.margins.left
        content_width = canvas_size.width - self.margins.left - self.margins.right - self.spacing * spacing_count
        constraints = [canvas_item.layout_sizing.get_width_constraint(content_width) for canvas_item in canvas_items]
        return constraint_solve(content_left, content_width, constraints, self.spacing)

    def calculate_column_layout(self, canvas_origin: Geometry.IntPoint, canvas_size: Geometry.IntSize,
                                canvas_items: typing.Sequence[LayoutItem]) -> ConstraintResultType:
        """ Use constraint_solve to return the positions of canvas items as if they are in a column. """
        canvas_item_count = len(canvas_items)
        spacing_count = canvas_item_count - 1
        content_top = canvas_origin.y + self.margins.top
        content_height = canvas_size.height - self.margins.top - self.margins.bottom - self.spacing * spacing_count
        constraints = [canvas_item.layout_sizing.get_height_constraint(content_height) for canvas_item in canvas_items]
        return constraint_solve(content_top, content_height, constraints, self.spacing)

    def update_canvas_item_layout(self, canvas_item_origin: Geometry.IntPoint, canvas_item_size: Geometry.IntSize, canvas_item: LayoutItem) -> None:
        """ Given a container box, adjust a single canvas item within the box according to aspect_ratio constraints. """
        # TODO: Also adjust canvas items for maximums, and positioning
        aspect_ratio = canvas_item_size.aspect_ratio
        rect = Geometry.IntRect(origin=canvas_item_origin, size=canvas_item_size)
        layout_sizing = canvas_item.layout_sizing
        if layout_sizing.minimum_aspect_ratio is not None and aspect_ratio < layout_sizing.minimum_aspect_ratio:
            rect = Geometry.fit_to_aspect_ratio(rect, layout_sizing.minimum_aspect_ratio).to_int_rect()
        elif layout_sizing.maximum_aspect_ratio is not None and aspect_ratio > layout_sizing.maximum_aspect_ratio:
            rect = Geometry.fit_to_aspect_ratio(rect, layout_sizing.maximum_aspect_ratio).to_int_rect()
        elif layout_sizing.preferred_aspect_ratio is not None:
            rect = Geometry.fit_to_aspect_ratio(rect, layout_sizing.preferred_aspect_ratio).to_int_rect()
        canvas_item.update_layout(rect.origin, rect.size)

    def layout_canvas_items(self, x_positions: typing.Sequence[int], y_positions: typing.Sequence[int],
                            widths: typing.Sequence[int], heights: typing.Sequence[int],
                            canvas_items: typing.Sequence[LayoutItem]) -> None:
        """ Set the container boxes for the canvas items using update_canvas_item_layout on the individual items. """
        for index, canvas_item in enumerate(canvas_items):
            if canvas_item is not None:
                canvas_item_origin = Geometry.IntPoint(x=x_positions[index], y=y_positions[index])
                canvas_item_size = Geometry.IntSize(width=widths[index], height=heights[index])
                self.update_canvas_item_layout(canvas_item_origin, canvas_item_size, canvas_item)

    def _combine_sizing_property(self, sizing_data: SizingData, canvas_item_sizing: Sizing, property: str,
                                 combiner: typing.Callable[[typing.Any, typing.Any], typing.Any],
                                 clear_if_missing: bool = False) -> None:
        """ Utility method for updating the property of the sizing object using the combiner function and the canvas_item_sizing. """
        canvas_item_value = getattr(canvas_item_sizing, property)
        if isinstance(canvas_item_value, SizingEnum):
            canvas_item_value = None
        value = getattr(sizing_data, property)
        if canvas_item_value is not None:
            if clear_if_missing:
                setattr(sizing_data, property, combiner(value, canvas_item_value) if value is not None else None)
            else:
                setattr(sizing_data, property, combiner(value, canvas_item_value) if value is not None else canvas_item_value)
        elif clear_if_missing:
            setattr(sizing_data, property, None)

    def _get_overlap_sizing(self, canvas_items: typing.Sequence[typing.Optional[LayoutSizingItem]]) -> Sizing:
        """
            A commonly used sizing method to determine the preferred/min/max assuming everything is stacked/overlapping.
            Does not include spacing or margins.
        """
        sizing_data = SizingData()
        sizing_data.maximum_width = 0
        sizing_data.maximum_height = 0
        sizing_data.preferred_width = 0
        sizing_data.preferred_height = 0
        for canvas_item in canvas_items:
            if canvas_item is not None:
                canvas_item_sizing = canvas_item.layout_sizing
                self._combine_sizing_property(sizing_data, canvas_item_sizing, "preferred_width", max, True)
                self._combine_sizing_property(sizing_data, canvas_item_sizing, "preferred_height", max, True)
                self._combine_sizing_property(sizing_data, canvas_item_sizing, "minimum_width", max)  # if any minimum_width is present, take the maximum one
                self._combine_sizing_property(sizing_data, canvas_item_sizing, "minimum_height", max)
                self._combine_sizing_property(sizing_data, canvas_item_sizing, "maximum_width", max, True)
                self._combine_sizing_property(sizing_data, canvas_item_sizing, "maximum_height", max, True)
        if sizing_data.maximum_width == 0 or len(canvas_items) == 0:
            sizing_data.maximum_width = None
        if sizing_data.maximum_height == 0 or len(canvas_items) == 0:
            sizing_data.maximum_height = None
        if sizing_data.preferred_width == 0 or len(canvas_items) == 0:
            sizing_data.preferred_width = None
        if sizing_data.preferred_height == 0 or len(canvas_items) == 0:
            sizing_data.preferred_height = None
        return Sizing(sizing_data)

    def _get_column_sizing(self, canvas_items: typing.Sequence[LayoutSizingItem])-> Sizing:
        """
            A commonly used sizing method to determine the preferred/min/max assuming everything is a column.
            Does not include spacing or margins.
        """
        sizing_data = SizingData()
        sizing_data.maximum_width = 0
        sizing_data.maximum_height = 0
        sizing_data.preferred_width = 0
        for canvas_item in canvas_items:
            if canvas_item is not None:
                canvas_item_sizing = canvas_item.layout_sizing
                self._combine_sizing_property(sizing_data, canvas_item_sizing, "preferred_width", max, True)
                self._combine_sizing_property(sizing_data, canvas_item_sizing, "preferred_height", operator.add)
                self._combine_sizing_property(sizing_data, canvas_item_sizing, "minimum_width", max)
                self._combine_sizing_property(sizing_data, canvas_item_sizing, "minimum_height", operator.add)
                self._combine_sizing_property(sizing_data, canvas_item_sizing, "maximum_width", max, True)
                self._combine_sizing_property(sizing_data, canvas_item_sizing, "maximum_height", operator.add, True)
        if sizing_data.maximum_width == 0 or len(canvas_items) == 0:
            sizing_data.maximum_width = None
        if sizing_data.preferred_width == 0 or len(canvas_items) == 0:
            sizing_data.preferred_width = None
        if sizing_data.maximum_height == MAX_VALUE or len(canvas_items) == 0:
            sizing_data.maximum_height = None
        return Sizing(sizing_data)

    def _get_row_sizing(self, canvas_items: typing.Sequence[LayoutSizingItem]) -> Sizing:
        """
            A commonly used sizing method to determine the preferred/min/max assuming everything is a column.
            Does not include spacing or margins.
        """
        sizing_data = SizingData()
        sizing_data.maximum_width = 0
        sizing_data.maximum_height = 0
        sizing_data.preferred_height = 0
        for canvas_item in canvas_items:
            if canvas_item is not None:
                canvas_item_sizing = canvas_item.layout_sizing
                self._combine_sizing_property(sizing_data, canvas_item_sizing, "preferred_width", operator.add)
                self._combine_sizing_property(sizing_data, canvas_item_sizing, "preferred_height", max, True)
                self._combine_sizing_property(sizing_data, canvas_item_sizing, "minimum_width", operator.add)
                self._combine_sizing_property(sizing_data, canvas_item_sizing, "minimum_height", max)
                self._combine_sizing_property(sizing_data, canvas_item_sizing, "maximum_width", operator.add, True)
                self._combine_sizing_property(sizing_data, canvas_item_sizing, "maximum_height", max, True)
        if sizing_data.maximum_width == MAX_VALUE or len(canvas_items) == 0:
            sizing_data.maximum_width = None
        if sizing_data.maximum_height == 0 or len(canvas_items) == 0:
            sizing_data.maximum_height = None
        if sizing_data.preferred_height == 0 or len(canvas_items) == 0:
            sizing_data.preferred_height = None
        return Sizing(sizing_data)

    def _adjust_sizing(self, sizing_data: SizingData, x_spacing: int, y_spacing: int) -> SizingData:
        """ Adjust the sizing object by adding margins and spacing. Spacing is total, not per item. """
        if sizing_data.minimum_width is not None and not isinstance(sizing_data.minimum_width, SizingEnum):
            sizing_data.minimum_width += self.margins.left + self.margins.right + x_spacing
        if sizing_data.maximum_width is not None and not isinstance(sizing_data.maximum_width, SizingEnum):
            sizing_data.maximum_width += self.margins.left + self.margins.right + x_spacing
        if sizing_data.preferred_width is not None and not isinstance(sizing_data.preferred_width, SizingEnum):
            sizing_data.preferred_width += self.margins.left + self.margins.right + x_spacing
        if sizing_data.minimum_height is not None and not isinstance(sizing_data.minimum_height, SizingEnum):
            sizing_data.minimum_height += self.margins.top + self.margins.bottom + y_spacing
        if sizing_data.maximum_height is not None and not isinstance(sizing_data.maximum_height, SizingEnum):
            sizing_data.maximum_height += self.margins.top + self.margins.bottom + y_spacing
        if sizing_data.preferred_height is not None and not isinstance(sizing_data.preferred_height, SizingEnum):
            sizing_data.preferred_height += self.margins.top + self.margins.bottom + y_spacing
        return sizing_data

    def add_canvas_item(self, canvas_item: typing.Any, pos: typing.Optional[Geometry.IntPoint]) -> None:
        """
            Subclasses may override this method to get position specific information when a canvas item is added to
            the layout.
        """
        pass

    def remove_canvas_item(self, canvas_item: typing.Any) -> None:
        """
            Subclasses may override this method to clean up position specific information when a canvas item is removed
            from the layout.
        """
        pass

    def layout(self, canvas_origin: Geometry.IntPoint, canvas_size: Geometry.IntSize, canvas_items: typing.Sequence[LayoutItem]) -> None:
        """ Subclasses must override this method to layout canvas item. """
        raise NotImplementedError()

    def get_sizing(self, canvas_items: typing.Sequence[LayoutSizingItem]) -> Sizing:
        """
            Return the sizing object for this layout. Includes spacing and margins.

            Subclasses must implement.
        """
        raise NotImplementedError()

    def create_spacing_item(self, spacing: int) -> AbstractCanvasItem:
        raise NotImplementedError()

    def create_stretch_item(self) -> AbstractCanvasItem:
        raise NotImplementedError()


class CanvasItemLayout(CanvasItemAbstractLayout):

    """
        Default layout which overlays all items on one another.

        Pass margins.
    """

    def __init__(self, margins: typing.Optional[Geometry.Margins] = None, spacing: typing.Optional[int] = None) -> None:
        super().__init__(margins, spacing)

    def copy(self) -> CanvasItemAbstractLayout:
        return CanvasItemLayout(self.margins, self.spacing)

    def layout(self, canvas_origin: Geometry.IntPoint, canvas_size: Geometry.IntSize, canvas_items: typing.Sequence[LayoutItem]) -> None:
        for canvas_item in canvas_items:
            self.update_canvas_item_layout(canvas_origin, canvas_size, canvas_item)

    def get_sizing(self, canvas_items: typing.Sequence[LayoutSizingItem]) -> Sizing:
        return Sizing(self._adjust_sizing(self._get_overlap_sizing(canvas_items).sizing_data, 0, 0))

    def create_spacing_item(self, spacing: int) -> AbstractCanvasItem:
        raise NotImplementedError()

    def create_stretch_item(self) -> AbstractCanvasItem:
        raise NotImplementedError()


class CanvasItemColumnLayout(CanvasItemAbstractLayout):

    """
        Layout items in a column.

        Pass margins and spacing.
    """

    def __init__(self, margins: typing.Optional[Geometry.Margins] = None, spacing: typing.Optional[int] = None,
                 alignment: typing.Optional[str] = None) -> None:
        super().__init__(margins, spacing, alignment)

    def copy(self) -> CanvasItemAbstractLayout:
        return CanvasItemColumnLayout(self.margins, self.spacing, self.alignment)

    def layout(self, canvas_origin: Geometry.IntPoint, canvas_size: Geometry.IntSize, canvas_items: typing.Sequence[LayoutItem]) -> None:
        # calculate the vertical placement
        column_layout = self.calculate_column_layout(canvas_origin, canvas_size, canvas_items)
        widths = [canvas_item.layout_sizing.get_unrestrained_width(canvas_size.width - self.margins.left - self.margins.right) for canvas_item in canvas_items]
        available_width = canvas_size.width - self.margins.left - self.margins.right
        if self.alignment == "start":
            x_positions = [canvas_origin.x + self.margins.left for width in widths]
        elif self.alignment == "end":
            x_positions = [canvas_origin.x + self.margins.left + (available_width - width) for width in widths]
        else:
            x_positions = [round(canvas_origin.x + self.margins.left + (available_width - width) * 0.5) for width in widths]
        self.layout_canvas_items(x_positions, column_layout.origins, widths, column_layout.sizes, canvas_items)

    def get_sizing(self, canvas_items: typing.Sequence[LayoutSizingItem]) -> Sizing:
        return Sizing(self._adjust_sizing(self._get_column_sizing(canvas_items).sizing_data, 0, self.spacing * (len(canvas_items) - 1)))

    def create_spacing_item(self, spacing: int) -> AbstractCanvasItem:
        spacing_item = EmptyCanvasItem()
        spacing_item.update_sizing(spacing_item.sizing.with_fixed_height(spacing).with_fixed_width(0))
        return spacing_item

    def create_stretch_item(self) -> AbstractCanvasItem:
        spacing_item = EmptyCanvasItem()
        spacing_item.update_sizing(spacing_item.sizing.with_fixed_width(0))
        return spacing_item


class CanvasItemRowLayout(CanvasItemAbstractLayout):

    """
        Layout items in a row.

        Pass margins and spacing.
    """

    def __init__(self, margins: typing.Optional[Geometry.Margins] = None, spacing: typing.Optional[int] = None,
                 alignment: typing.Optional[str] = None) -> None:
        super().__init__(margins, spacing, alignment)

    def copy(self) -> CanvasItemAbstractLayout:
        return CanvasItemRowLayout(self.margins, self.spacing, self.alignment)

    def layout(self, canvas_origin: Geometry.IntPoint, canvas_size: Geometry.IntSize, canvas_items: typing.Sequence[LayoutItem]) -> None:
        row_layout = self.calculate_row_layout(canvas_origin, canvas_size, canvas_items)
        heights = [canvas_item.layout_sizing.get_unrestrained_height(canvas_size.height - self.margins.top - self.margins.bottom) for canvas_item in canvas_items]
        available_height = canvas_size.height - self.margins.top - self.margins.bottom
        if self.alignment == "start":
            y_positions = [canvas_origin.y + self.margins.top for width in row_layout.sizes]
        elif self.alignment == "end":
            y_positions = [canvas_origin.y + self.margins.top + (available_height - height) for height in heights]
        else:
            y_positions = [round(canvas_origin.y + self.margins.top + (available_height - height) // 2) for height in heights]
        self.layout_canvas_items(row_layout.origins, y_positions, row_layout.sizes, heights, canvas_items)

    def get_sizing(self, canvas_items: typing.Sequence[LayoutSizingItem]) -> Sizing:
        return Sizing(self._adjust_sizing(self._get_row_sizing(canvas_items).sizing_data, self.spacing * (len(canvas_items) - 1), 0))

    def create_spacing_item(self, spacing: int) -> AbstractCanvasItem:
        spacing_item = EmptyCanvasItem()
        spacing_item.update_sizing(spacing_item.sizing.with_fixed_width(spacing).with_fixed_height(0))
        return spacing_item

    def create_stretch_item(self) -> AbstractCanvasItem:
        spacing_item = EmptyCanvasItem()
        spacing_item.update_sizing(spacing_item.sizing.with_fixed_height(0))
        return spacing_item


class CanvasItemGridLayout(CanvasItemAbstractLayout):

    """
        Layout items in a grid specified by size (IntSize).

        Pass margins and spacing.

        Canvas items must be added to container canvas item using
        add_canvas_item with the position (IntPoint) passed as pos
        parameter.
    """

    def __init__(self, size: Geometry.IntSize, margins: typing.Optional[Geometry.Margins] = None, spacing: typing.Optional[int] = None, columns: typing.Optional[typing.List[typing.List[typing.Optional[typing.Any]]]] = None, canvas_items: typing.Optional[typing.List[typing.Any]] = None) -> None:
        super().__init__(margins, spacing)
        assert size.width > 0 and size.height > 0
        self.__size = size
        # columns stores the canvas items in a grid. canvas items keeps track of the order in which they're added or
        # removed. this allows for finding the associated index of a canvas item in the layout so that the layout can
        # use the list of layout items passed in to layout or get_sizing.
        self.__columns = [[None for _ in range(size.height)] for _ in range(size.width)]
        if columns is not None and canvas_items is not None:
            self.__canvas_items = list(canvas_items)
            for row in range(size.height):
                for column in range(size.width):
                    old_canvas_item = columns[column][row]
                    if old_canvas_item:
                        index = canvas_items.index(columns[column][row])
                        self.__columns[column][row] = self.__canvas_items[index]
                    else:
                        self.__columns[column][row] = None
        else:
            self.__columns = [[None for _ in range(size.height)] for _ in range(size.width)]
            self.__canvas_items = list()

    def copy(self) -> CanvasItemAbstractLayout:
        return CanvasItemGridLayout(self.__size, self.margins, self.spacing, self.__columns, self.__canvas_items)

    def add_canvas_item(self, canvas_item: typing.Any, pos: typing.Optional[Geometry.IntPoint]) -> None:
        assert pos
        assert pos.x >= 0 and pos.x < self.__size.width
        assert pos.y >= 0 and pos.y < self.__size.height
        self.__columns[pos.x][pos.y] = canvas_item
        self.__canvas_items.append(canvas_item)

    def remove_canvas_item(self, canvas_item: typing.Any) -> None:
        for x in range(self.__size.width):
            for y in range(self.__size.height):
                if self.__columns[x][y] == canvas_item:
                    self.__columns[x][y] = None
        self.__canvas_items.remove(canvas_item)

    def __layout_sizing_item_at(self, canvas_items: typing.Sequence[LayoutSizingItem], x: int, y: int) -> typing.Optional[LayoutSizingItem]:
        canvas_item = self.__columns[x][y]
        if canvas_item is not None:
            index = self.__canvas_items.index(canvas_item)
            return canvas_items[index]
        return None

    def __layout_item_at(self, canvas_items: typing.Sequence[LayoutItem], x: int, y: int) -> typing.Optional[LayoutItem]:
        canvas_item = self.__columns[x][y]
        if canvas_item is not None:
            index = self.__canvas_items.index(canvas_item)
            return canvas_items[index]
        return None

    def layout(self, canvas_origin: Geometry.IntPoint, canvas_size: Geometry.IntSize, canvas_items: typing.Sequence[LayoutItem]) -> None:
        canvas_items = list(canvas_items)
        # calculate the horizontal placement
        # calculate the sizing (x, width) for each column
        canvas_item_count = self.__size.width
        spacing_count = canvas_item_count - 1
        content_left = canvas_origin.x + self.margins.left
        content_width = canvas_size.width - self.margins.left - self.margins.right - self.spacing * spacing_count
        constraints = list()
        for x in range(self.__size.width):
            sizing = self._get_overlap_sizing([visible_layout_sizing_item(self.__layout_item_at(canvas_items, x, y)) for y in range(self.__size.height)])
            constraints.append(sizing.get_width_constraint(content_width))
        # run the layout engine
        row_layout = constraint_solve(content_left, content_width, constraints, self.spacing)
        # calculate the vertical placement
        # calculate the sizing (y, height) for each row
        canvas_item_count = self.__size.height
        spacing_count = canvas_item_count - 1
        content_top = canvas_origin.y + self.margins.top
        content_height = canvas_size.height - self.margins.top - self.margins.bottom - self.spacing * spacing_count
        constraints = list()
        for y in range(self.__size.height):
            sizing = self._get_overlap_sizing([visible_layout_sizing_item(self.__layout_item_at(canvas_items, x, y)) for x in range(self.__size.width)])
            constraints.append(sizing.get_height_constraint(content_height))
        # run the layout engine
        column_layout = constraint_solve(content_top, content_height, constraints, self.spacing)
        # do the layout
        combined_xs = list()
        combined_ys = list()
        combined_widths = list()
        combined_heights = list()
        combined_canvas_items = list()
        for x in range(self.__size.width):
            for y in range(self.__size.height):
                canvas_item = visible_layout_item(self.__layout_item_at(canvas_items, x, y))
                if canvas_item is not None:
                    combined_xs.append(row_layout.origins[x])
                    combined_ys.append(column_layout.origins[y])
                    combined_widths.append(row_layout.sizes[x])
                    combined_heights.append(column_layout.sizes[y])
                    combined_canvas_items.append(canvas_item)
        self.layout_canvas_items(combined_xs, combined_ys, combined_widths, combined_heights, combined_canvas_items)

    def get_sizing(self, canvas_items: typing.Sequence[LayoutSizingItem]) -> Sizing:
        """
            Calculate the sizing for the grid. Treat columns and rows independently.

            Override from abstract layout.
        """
        canvas_items = list(canvas_items)
        sizing_data = SizingData()
        sizing_data.maximum_width = 0
        sizing_data.maximum_height = 0
        sizing_data.preferred_height = 0
        # the widths
        canvas_item_sizings = list()
        for x in range(self.__size.width):
            canvas_items_ = [visible_layout_sizing_item(self.__layout_sizing_item_at(canvas_items, x, y)) for y in range(self.__size.height)]
            canvas_item_sizings.append(self._get_overlap_sizing(canvas_items_))
        for canvas_item_sizing in canvas_item_sizings:
            self._combine_sizing_property(sizing_data, canvas_item_sizing, "preferred_width", operator.add)
            self._combine_sizing_property(sizing_data, canvas_item_sizing, "minimum_width", operator.add)
            self._combine_sizing_property(sizing_data, canvas_item_sizing, "maximum_width", operator.add, True)
        # the heights
        canvas_item_sizings = list()
        for y in range(self.__size.height):
            canvas_items_ = [visible_layout_sizing_item(self.__layout_sizing_item_at(canvas_items, x, y)) for x in range(self.__size.width)]
            canvas_item_sizings.append(self._get_overlap_sizing(canvas_items_))
        for canvas_item_sizing in canvas_item_sizings:
            self._combine_sizing_property(sizing_data, canvas_item_sizing, "preferred_height", operator.add)
            self._combine_sizing_property(sizing_data, canvas_item_sizing, "minimum_height", operator.add)
            self._combine_sizing_property(sizing_data, canvas_item_sizing, "maximum_height", operator.add, True)
        if sizing_data.maximum_width == MAX_VALUE or len(canvas_items_) == 0:
            sizing_data.maximum_width = None
        if sizing_data.maximum_height == MAX_VALUE or len(canvas_items_) == 0:
            sizing_data.maximum_height = None
        if sizing_data.maximum_width == 0 or len(canvas_items_) == 0:
            sizing_data.maximum_width = None
        if sizing_data.preferred_width == 0 or len(canvas_items_) == 0:
            sizing_data.preferred_width = None
        if sizing_data.maximum_height == 0 or len(canvas_items_) == 0:
            sizing_data.maximum_height = None
        if sizing_data.preferred_height == 0 or len(canvas_items_) == 0:
            sizing_data.preferred_height = None
        self._adjust_sizing(sizing_data, self.spacing * (self.__size.width - 1), self.spacing * (self.__size.height - 1))
        return Sizing(sizing_data)


class CanvasItemCompositionComposer(BaseComposer):
    def __init__(self,
                 canvas_item: AbstractCanvasItem,
                 layout_sizing: Sizing,
                 composer_cache: ComposerCache,
                 layout: CanvasItemAbstractLayout,
                 child_composers: typing.Sequence[BaseComposer],
                 background_color: typing.Optional[typing.Union[str, DrawingContext.LinearGradient]],
                 border_color: typing.Optional[str],
                 border_width: typing.Optional[float] = None,
                 corner_radius: typing.Optional[float] = None) -> None:
        super().__init__(canvas_item, layout_sizing, composer_cache)
        self.__layout = layout
        self.__child_composers = child_composers
        self.__background_color = background_color
        self.__border_color = border_color
        self.__border_width = border_width
        self.__corner_radius = corner_radius

    def _update_layout(self, canvas_bounds: Geometry.IntRect) -> None:
        self.__layout.layout(Geometry.IntPoint(), canvas_bounds.size, self.__child_composers)

    def _repaint_visible(self, drawing_context: DrawingContext.DrawingContext, canvas_rect: Geometry.IntRect, visible_rect: Geometry.IntRect, composer_cache: ComposerCache) -> None:
        self.__draw_background(drawing_context, canvas_rect, self.__background_color)
        self._repaint_children(drawing_context, canvas_rect, visible_rect, self.__child_composers)
        self.__draw_border(drawing_context, canvas_rect, self.__border_color, self.__border_width)
        self._draw_unique_marker(drawing_context, canvas_rect)

    def _repaint_children(self, drawing_context: DrawingContext.DrawingContext, canvas_rect: Geometry.IntRect, visible_rect: Geometry.IntRect, child_composers: typing.Sequence[BaseComposer]) -> None:
        with drawing_context.saver():
            drawing_context.translate(canvas_rect.left, canvas_rect.top)
            visible_rect -= canvas_rect.origin
            for child_composer in child_composers:
                child_canvas_rect = child_composer._canvas_bounds
                if visible_rect.intersects_rect(child_canvas_rect):
                    child_composer.repaint(drawing_context, child_canvas_rect, visible_rect)

    def __path_rounded_rect(self, drawing_context: DrawingContext.DrawingContext, canvas_bounds: Geometry.IntRect) -> None:
        drawing_context.begin_path()
        if self.__corner_radius:
            drawing_context.round_rect(canvas_bounds.left, canvas_bounds.top, canvas_bounds.width, canvas_bounds.height, self.__corner_radius)
        else:
            drawing_context.rect(canvas_bounds.left, canvas_bounds.top, canvas_bounds.width, canvas_bounds.height)

    def __draw_background(self, drawing_context: DrawingContext.DrawingContext, canvas_bounds: Geometry.IntRect, background_color: typing.Optional[typing.Union[str, DrawingContext.LinearGradient]]) -> None:
        if background_color:
            with drawing_context.saver():
                self.__path_rounded_rect(drawing_context, canvas_bounds)
                drawing_context.fill_style = background_color
                drawing_context.fill()

    def __draw_border(self, drawing_context: DrawingContext.DrawingContext, canvas_bounds: Geometry.IntRect, border_color: typing.Optional[str], border_width: typing.Optional[float] = None) -> None:
        if border_color:
            with drawing_context.saver():
                self.__path_rounded_rect(drawing_context, canvas_bounds)
                drawing_context.stroke_style = border_color
                if border_width is not None:
                    drawing_context.line_width = border_width
                drawing_context.stroke()


class CanvasItemComposition(AbstractCanvasItem):
    """A composite canvas item comprised of other canvas items.

    Optionally includes a layout. Compositions without an explicit layout are stacked to fit this container.

    Access child canvas items using canvas_items.

    Child canvas items with higher indexes are considered to be foremost.
    """

    def __init__(self) -> None:
        super().__init__()
        self.__canvas_items: typing.List[AbstractCanvasItem] = list()
        self.__canvas_items_lock = threading.RLock()
        self.layout: CanvasItemAbstractLayout = CanvasItemLayout()

    def close(self) -> None:
        canvas_items = self.canvas_items
        for canvas_item in canvas_items:
            canvas_item.close()
        # this goes after closing; if this goes before closing, threaded canvas items don't get closed properly
        # since they notify their container (to cull). to reproduce the bug, create a 1x2, then a 4x3 in the bottom.
        # then close several panels and undo. not sure if this is  the permanent fix or not. reset to a list rather
        # than None so that pending uses of canvas_items don't fail.
        self._remove_all_canvas_items()
        super().close()

    def _remove_all_canvas_items(self) -> None:
        with self.__canvas_items_lock:
            self.__canvas_items.clear()

    def _base_insert_canvas_item(self, before_index: int, canvas_item: AbstractCanvasItem) -> None:
        with self.__canvas_items_lock:
            self.__canvas_items.insert(before_index, canvas_item)

    def _base_remove_canvas_item(self, canvas_item: AbstractCanvasItem, index: int | None = None) -> None:
        # _remove_canvas_item checks the index, since a wrong one removes a different canvas item.
        with self.__canvas_items_lock:
            if index is not None:
                del self.__canvas_items[index]
            else:
                self.__canvas_items.remove(canvas_item)

    @property
    def canvas_items_count(self) -> int:
        """Return count of canvas items managed by this composition."""
        with self.__canvas_items_lock:
            return len(self.__canvas_items)

    @property
    def canvas_items(self) -> typing.Sequence[AbstractCanvasItem]:
        """ Return a copy of the canvas items managed by this composition. """
        with self.__canvas_items_lock:
            return copy.copy(self.__canvas_items)

    def _description(self) -> str:
        return self.__class__.__name__ + "/" + self.layout.__class__.__name__

    def _summary(self, indent: typing.Optional[str] = None) -> str:
        indent = indent or str()
        canvas_items = self.canvas_items
        if canvas_items:
            return super()._summary(indent) + f" [{len(canvas_items)}]" + "\n" + "\n".join(canvas_item._summary(indent + "  ") for canvas_item in canvas_items)
        else:
            return super()._summary(indent) + f" [{len(canvas_items)}]"

    @property
    def visible_canvas_items(self) -> typing.Sequence[AbstractCanvasItem]:
        return [canvas_item for canvas_item in self.canvas_items if canvas_item and canvas_item.visible]

    def layout_immediate(self, canvas_size: Geometry.IntSize) -> None:
        # TEST ONLY
        self.update_layout_immediate(Geometry.IntPoint(), canvas_size)

    # override sizing information. let layout provide it.
    @property
    def layout_sizing(self) -> Sizing:
        sizing = self.sizing
        canvas_items = self.visible_canvas_items if sizing.collapsible else self.canvas_items
        layout_sizing = self.layout.get_sizing(canvas_items)
        layout_sizing_data = layout_sizing.sizing_data
        if sizing.minimum_width is not None:
            layout_sizing_data.minimum_width = sizing.minimum_width if isinstance(sizing.minimum_width, (int, float)) else None
        if sizing.maximum_width is not None:
            layout_sizing_data.maximum_width = sizing.maximum_width if isinstance(sizing.maximum_width, (int, float)) else None
        if sizing.preferred_width is not None:
            layout_sizing_data.preferred_width = sizing.preferred_width if isinstance(sizing.preferred_width, (int, float)) else None
        if sizing.minimum_height is not None:
            layout_sizing_data.minimum_height = sizing.minimum_height if isinstance(sizing.minimum_height, (int, float)) else None
        if sizing.maximum_height is not None:
            layout_sizing_data.maximum_height = sizing.maximum_height if isinstance(sizing.maximum_height, (int, float)) else None
        if sizing.preferred_height is not None:
            layout_sizing_data.preferred_height = sizing.preferred_height if isinstance(sizing.preferred_height, (int, float)) else None
        if sizing.minimum_aspect_ratio is not None:
            layout_sizing_data.minimum_aspect_ratio = sizing.minimum_aspect_ratio
        if sizing.maximum_aspect_ratio is not None:
            layout_sizing_data.maximum_aspect_ratio = sizing.maximum_aspect_ratio
        if sizing.preferred_aspect_ratio is not None:
            layout_sizing_data.preferred_aspect_ratio = sizing.preferred_aspect_ratio
        if len(canvas_items) == 0 and sizing.collapsible:
            layout_sizing_data.minimum_width = 0
            layout_sizing_data.preferred_width = 0
            layout_sizing_data.maximum_width = 0
            layout_sizing_data.minimum_height = 0
            layout_sizing_data.preferred_height = 0
            layout_sizing_data.maximum_height = 0
        return Sizing(layout_sizing_data)

    def size_to_content(self) -> None:
        # I'm not sure if this is the right implementation. It works for now.
        self.update_sizing(self.layout.get_sizing(self.visible_canvas_items))

    def insert_canvas_item(self, before_index: int, canvas_item: AbstractCanvasItem,
                           pos: typing.Optional[typing.Any] = None) -> AbstractCanvasItem:
        """ Insert canvas item into layout. pos parameter is layout specific. """
        self._base_insert_canvas_item(before_index, canvas_item)
        canvas_item.container = self
        canvas_item._inserted(self)
        # tell the layout about the canvas item. layout does not occur here.
        self.layout.add_canvas_item(canvas_item, pos)
        # trigger layout of both this item and the container.
        self.update()
        return canvas_item

    def insert_spacing(self, before_index: int, spacing: int) -> AbstractCanvasItem:
        spacing_item = self.layout.create_spacing_item(spacing)
        return self.insert_canvas_item(before_index, spacing_item)

    def insert_stretch(self, before_index: int) -> AbstractCanvasItem:
        stretch_item = self.layout.create_stretch_item()
        return self.insert_canvas_item(before_index, stretch_item)

    def add_canvas_item(self, canvas_item: AbstractCanvasItem, pos: typing.Optional[typing.Any] = None) -> AbstractCanvasItem:
        """ Add canvas item to layout. pos parameter is layout specific. """
        return self.insert_canvas_item(self.canvas_items_count, canvas_item, pos)

    def add_spacing(self, spacing: int) -> AbstractCanvasItem:
        return self.insert_spacing(self.canvas_items_count, spacing)

    def add_stretch(self) -> AbstractCanvasItem:
        return self.insert_stretch(self.canvas_items_count)

    def _remove_canvas_item(self, canvas_item: AbstractCanvasItem, index: int | None = None) -> None:
        with self.__canvas_items_lock:
            # guard against a race where another thread (e.g. ThreadedCanvasItem.on_will_repaint,
            # which is documented to be allowed to mutate the hierarchy from the background repaint
            # thread) is concurrently removing this same canvas item. atomically claim the removal
            # from the list first -- this is a fast, non-blocking operation. if the item is already
            # gone, treat this as a no-op instead of raising or double-closing the canvas item below.
            if index is None or not 0 <= index < len(self.__canvas_items) or self.__canvas_items[index] is not canvas_item:
                try:
                    index = self.__canvas_items.index(canvas_item)
                except ValueError:
                    return
            self._base_remove_canvas_item(canvas_item, index)
        # perform the teardown outside the lock. canvas_item.close() can be arbitrarily slow or even
        # block (e.g. LayerCanvasItem.close() waits for its background repaint thread to finish), and
        # _removed() is an overridable subclass hook; calling back out to code like this while still
        # holding __canvas_items_lock risks an AB-BA deadlock with another thread that is waiting on
        # this same lock (see _begin_batch_update/_end_batch_update for the same reasoning).
        canvas_item._removed(self)
        canvas_item.close()
        self.layout.remove_canvas_item(canvas_item)
        canvas_item.container = None
        # trigger layout of both this item and the container.
        self.update()

    def remove_canvas_item(self, canvas_item: AbstractCanvasItem, *, index: int | None = None) -> None:
        """Remove canvas item from layout. Canvas item is closed.

        index is the optional index of canvas_item in canvas_items, which saves a search of a large composition. The
        composition searches for canvas_item when index doesn't refer to it.
        """
        self._remove_canvas_item(canvas_item, index)

    def remove_all_canvas_items(self) -> None:
        """ Remove all canvas items from layout. Canvas items are closed. """
        # removing from the end keeps the index of each remaining canvas item valid.
        canvas_items = self.canvas_items
        with self.batch_update():
            for index in reversed(range(len(canvas_items))):
                self._remove_canvas_item(canvas_items[index], index)

    def replace_canvas_item(self, old_canvas_item: AbstractCanvasItem, new_canvas_item: AbstractCanvasItem) -> None:
        """ Replace the given canvas item with the new one. Canvas item is closed. """
        with self.__canvas_items_lock:
            index = self.__canvas_items.index(old_canvas_item)
        with self.batch_update():
            self.remove_canvas_item(old_canvas_item, index=index)
            self.insert_canvas_item(index, new_canvas_item)

    def replace_canvas_items(self, canvas_items: typing.Sequence[AbstractCanvasItem]) -> None:
        """ Replace all canvas items with the given ones. Canvas items are closed. """
        for canvas_item in reversed(self.canvas_items):
            canvas_item._set_owner_thread(threading.current_thread())
        with self.batch_update():
            self.remove_all_canvas_items()
            for canvas_item in canvas_items:
                self.add_canvas_item(canvas_item)

    def _will_wrap_child_canvas_item(self) -> typing.Any:
        return None

    def _did_wrap_child_canvas_item(self, state: typing.Any) -> typing.Any:
        pass

    def _will_unwrap_child_canvas_item(self) -> typing.Any:
        return None

    def _did_unwrap_child_canvas_item(self, state: typing.Any) -> typing.Any:
        pass

    def wrap_canvas_item(self, canvas_item: AbstractCanvasItem, canvas_item_container: CanvasItemComposition) -> None:
        """ Replace the given canvas item with the container and move the canvas item into the container. """
        wrap_state = self._will_wrap_child_canvas_item()
        canvas_origin = canvas_item.canvas_origin
        canvas_size = canvas_item.canvas_size
        index = self.canvas_items.index(canvas_item)
        # remove the existing canvas item, but without closing it.
        self.layout.remove_canvas_item(canvas_item)
        canvas_item.container = None
        canvas_item._set_canvas_size(None)
        canvas_item._set_canvas_origin(None)
        self._base_remove_canvas_item(canvas_item)
        # insert the canvas item container
        self.insert_canvas_item(index, canvas_item_container)
        # insert the canvas item into the container
        canvas_item_container.add_canvas_item(canvas_item)
        # perform the layout using existing origin/size.
        if canvas_origin is not None and canvas_size is not None:
            canvas_item_container._set_canvas_origin(canvas_origin)
            canvas_item_container._set_canvas_size(canvas_size)
            canvas_item._set_canvas_origin(Geometry.IntPoint())
        # allow subclasses to restore state
        self._did_wrap_child_canvas_item(wrap_state)
        self.update()

    def unwrap_canvas_item(self, canvas_item: AbstractCanvasItem) -> None:
        """ Replace the canvas item container with the canvas item. """
        container = canvas_item.container
        assert container
        assert len(container.canvas_items) == 1
        assert container.canvas_items[0] == canvas_item
        self_container = self.container
        assert self_container
        wrap_state = self_container._will_unwrap_child_canvas_item()
        enclosing_container = container.container
        assert enclosing_container
        index = enclosing_container.canvas_items.index(container)
        # remove the existing canvas item from the container, but without closing it.
        container.layout.remove_canvas_item(canvas_item)
        canvas_item.container = None
        canvas_item._set_canvas_size(None)
        canvas_item._set_canvas_origin(None)
        container._base_remove_canvas_item(canvas_item)
        # remove container from enclosing container
        enclosing_container._base_remove_canvas_item(container)
        # insert canvas item into the enclosing container
        enclosing_container.insert_canvas_item(index, canvas_item)
        # allow subclasses to restore state
        self_container._did_unwrap_child_canvas_item(wrap_state)
        # update the layout if origin and size already known
        self.update()

    def _get_composer(self, composer_cache: ComposerCache) -> typing.Optional[BaseComposer]:
        child_composers = list[BaseComposer]()
        for canvas_item in self.visible_canvas_items:
            composer = canvas_item.get_composer(composer_cache)
            if composer:
                child_composers.append(composer)
            else:
                return None
        return self._get_composition_composer(child_composers, composer_cache)

    def _get_composition_composer(self, child_composers: typing.Sequence[BaseComposer], composer_cache: ComposerCache) -> BaseComposer:
        return CanvasItemCompositionComposer(self, self.layout_sizing, composer_cache, self.layout.copy(), child_composers, self.background_color, self.border_color, self.border_width, self.corner_radius)

    def get_composer_immediate(self, composer_cache: ComposerCache) -> typing.Optional[BaseComposer]:
        child_composers = list[BaseComposer]()
        for canvas_item in self.visible_canvas_items:
            composer = canvas_item.get_composer_immediate(composer_cache)
            if composer:
                child_composers.append(composer)
            else:
                return None
        return self._get_composition_composer(child_composers, composer_cache)

    def repaint_immediate(self, drawing_context: DrawingContext.DrawingContext, canvas_size: Geometry.IntSize) -> None:
        # repaint assumes that the canvas item being repainted already has a canvas rect.
        # to ensure it does, call _update_layout here.
        canvas_rect = Geometry.IntRect(Geometry.IntPoint(), canvas_size)
        self.update_layout_using_composer(canvas_rect)
        self._repaint(drawing_context)

    def _canvas_items_at_point(self, visible_canvas_items: typing.Sequence[AbstractCanvasItem], x: int, y: int) -> typing.List[AbstractCanvasItem]:
        """Returns list of canvas items under x, y, ordered from back to front."""
        canvas_items: typing.List[AbstractCanvasItem] = []
        point = Geometry.IntPoint(x=x, y=y)
        for canvas_item in reversed(visible_canvas_items):
            # the visible items can be changed while this method is running from the layout thread.
            # and yet we don't want to allow this to occur; maybe the layout thread should have some
            # sort of pending system, where once methods like this exit, they're allowed to update...?
            canvas_item_rect = canvas_item.canvas_rect
            if canvas_item_rect and canvas_item_rect.contains_point(point):
                canvas_origin = typing.cast(Geometry.IntPoint, canvas_item.canvas_origin)
                canvas_point = point - canvas_origin
                canvas_items.extend(canvas_item.canvas_items_at_point(canvas_point.x, canvas_point.y))
        canvas_items.extend(super().canvas_items_at_point(x, y))
        return canvas_items

    def canvas_items_at_point(self, x: int, y: int) -> typing.List[AbstractCanvasItem]:
        """Returns list of canvas items under x, y, ordered from back to front."""
        return self._canvas_items_at_point(self.visible_canvas_items, x, y)

    def _update_layout_from_composer(self, canvas_bounds: Geometry.IntRect) -> None:
        old_canvas_origin = self.canvas_origin
        super()._update_layout_from_composer(canvas_bounds)
        if not self.is_root_opaque and old_canvas_origin is not None and old_canvas_origin != self.canvas_origin:
            # a root opaque layer draws into its own canvas widget section at its position in the base container, so it
            # must draw the section again when an ancestor moves it, even when its own layout within its container is
            # unchanged.
            for canvas_item in self.canvas_items:
                for root_opaque_canvas_item in canvas_item.get_root_opaque_canvas_items():
                    if isinstance(root_opaque_canvas_item, LayerCanvasItem):
                        root_opaque_canvas_item._ancestor_moved()

    def get_root_opaque_canvas_items(self) -> typing.List[AbstractCanvasItem]:
        if self.is_root_opaque:
            return [self]
        canvas_items = list()
        for canvas_item in self.canvas_items:
            canvas_items.extend(canvas_item.get_root_opaque_canvas_items())
        return canvas_items

    def pan_gesture(self, dx: int, dy: int) -> bool:
        for canvas_item in reversed(self.visible_canvas_items):
            if canvas_item.pan_gesture(dx, dy):
                return True
        return False


class DrawingContextCanvasItemComposer(BaseComposer):
    """A composer that composites an already finished drawing context.

    The drawing context must be in the coordinate system of the canvas item's container, i.e. it must already
    include the canvas item's own origin.
    """

    def __init__(self, canvas_item: AbstractCanvasItem, layout_sizing: Sizing, cache: ComposerCache, drawing_context: DrawingContext.DrawingContext | None) -> None:
        super().__init__(canvas_item, layout_sizing, cache)
        self.__drawing_context = drawing_context

    @property
    def _finished_drawing_context(self) -> DrawingContext.DrawingContext | None:
        """Return the finished drawing context, or None if the canvas item has not produced one.

        This is available to subclasses so that they can composite the drawing in another coordinate system.
        """
        return self.__drawing_context

    def _repaint(self, drawing_context: DrawingContext.DrawingContext, canvas_rect: Geometry.IntRect, composer_cache: ComposerCache) -> None:
        if self.__drawing_context:
            with drawing_context.saver():
                drawing_context.add(self.__drawing_context)

    def _update_repaint_count(self) -> None:
        # override this to prevent the repaint count from being updated since this is a passthrough for the layer
        # and doesn't represent a real repaint.
        pass


class LocalDrawingContextCanvasItemComposer(DrawingContextCanvasItemComposer):
    """A composer that composites an already finished drawing context that is in local coordinates.

    The drawing context is in the coordinate system of the canvas item itself, so it is translated to the canvas
    item's origin within its container.
    """

    def _repaint(self, drawing_context: DrawingContext.DrawingContext, canvas_rect: Geometry.IntRect, composer_cache: ComposerCache) -> None:
        finished_drawing_context = self._finished_drawing_context
        if finished_drawing_context:
            with drawing_context.saver():
                drawing_context.translate(canvas_rect.left, canvas_rect.top)
                drawing_context.add(finished_drawing_context)


_threaded_rendering_enabled = True


class LayerCanvasItem(CanvasItemComposition):
    """A composite canvas item that does layout and repainting in a thread."""

    _executor = concurrent.futures.ThreadPoolExecutor()

    def __init__(self) -> None:
        super().__init__()
        self.__executing = False
        self.__cancel = False
        self.__needs_repaint = False  # keep track of repaint requests that arrive during an existing repaint
        self.__layer_drawing_context: typing.Optional[DrawingContext.DrawingContext] = None
        self.__layer_thread_lock = threading.RLock()
        self.__repaint_one_future: typing.Optional[concurrent.futures.Future[typing.Any]] = None
        self.__canvas_widget_section_ref: typing.Optional[CanvasWidgetSection] = None

        # called on the repaint thread after the repaint reads the layer's bounds and before it lays out with them. it
        # is a direct callback because its one client is a test, which pauses the repaint at that point.
        self._on_repaint_bounds_read: typing.Optional[typing.Callable[[], None]] = None

        # the id of the thread which runs the layer's own repaint, or None between repaints. only that thread writes
        # it, and other threads only compare it with their own id, so it needs no lock.
        self.__repaint_thread_id: int | None = None

        # the size at which the layer last drew its canvas widget section, or None before it draws one. the repaint
        # thread writes it, and other threads only read it, so it needs no lock.
        self.__section_size: Geometry.IntSize | None = None

    def close(self) -> None:
        self._stop_render_behavior()
        if self.__canvas_widget_section_ref:
            self.__canvas_widget_section_ref = None
        super().close()

    def _stop_render_behavior(self) -> None:
        self.__cancel = True
        done_event = threading.Event()
        with self.__layer_thread_lock:
            if self.__repaint_one_future:
                def repaint_done(future: typing.Optional[concurrent.futures.Future[typing.Any]]) -> None:
                    done_event.set()

                self.__repaint_one_future.add_done_callback(repaint_done)
            else:
                done_event.set()
        done_event.wait()

    def __repaint_done(self, future: typing.Optional[concurrent.futures.Future[typing.Any]]) -> None:
        with self.__layer_thread_lock:
            self.__repaint_one_future = None
            if self.__needs_repaint:
                self.__queue_repaint()

    def __queue_repaint(self) -> None:
        with self.__layer_thread_lock:
            # this will not launch another repaint layer if one is already running. updates will stack up and
            # be processed at the end of the current update in repaint done.
            if not self.__cancel and not self.__repaint_one_future:
                self.__needs_repaint = False
                self.__repaint_one_future = LayerCanvasItem._executor.submit(self.__repaint_layer)
                self.__repaint_one_future.add_done_callback(self.__repaint_done)
            else:
                self.__needs_repaint = True

    def _repaint_finished(self, drawing_context: DrawingContext.DrawingContext) -> None:
        # when the thread finishes the repaint, this method gets called. the normal container update
        # has not been called yet since the repaint wasn't finished until now. this method performs
        # the container update. it does not call the regular update again because that would re-invalidate
        # this canvas item itself and cause another repaint.
        self.__layer_drawing_context = drawing_context
        self._invalidate_composer()
        super()._updated()

    def _updated(self) -> None:
        # thread-safe
        with self.__layer_thread_lock:
            if _threaded_rendering_enabled:
                self.__queue_repaint()
        # normally, this method would mark a pending update and forward the update to the container;
        # however with the layer, since drawing occurs on a thread, this must occur after the thread
        # is finished. if the thread is suppressed (typically during testing), use the regular flow.
        if not _threaded_rendering_enabled:
            # pass through updates in the thread is suppressed, so that updates actually occur.
            super()._updated()

    def get_composer(self, cache: ComposerCache) -> typing.Optional[BaseComposer]:
        if self.__layer_drawing_context:
            return DrawingContextCanvasItemComposer(self, self.layout_sizing, cache, self.__layer_drawing_context)
        else:
            return EmptyCanvasItemComposer(self, self.layout_sizing, cache)

    def _layout_changed(self) -> None:
        self._updated()

    def _update_layout_from_composer(self, canvas_bounds: Geometry.IntRect) -> None:
        # the container lays out the layer, so the layer ignores a layout which its own repaint writes. that repaint
        # lays out the children within the bounds it read when it started, and writing those bounds back to the layer
        # would undo a newer layout from the container.
        if self.__repaint_thread_id != threading.get_ident():
            super()._update_layout_from_composer(canvas_bounds)

    def _ancestor_moved(self) -> None:
        """Repaint the layer after an ancestor moves it, if it has drawn a canvas widget section of the same size.

        A layer whose size changed too has already requested a repaint for its new layout, so it is skipped.
        """
        if self.__section_size is not None and self.__section_size == self.canvas_size:
            self.update()

    def _repaint_layer_inner(self, drawing_context: DrawingContext.DrawingContext) -> None:
        assert self.canvas_size is not None
        composer = self._get_composer_inner(self._get_composer_cache())
        canvas_rect = self.canvas_rect
        if callable(self._on_repaint_bounds_read):
            self._on_repaint_bounds_read()
        if composer and canvas_rect:
            composer.repaint(drawing_context, canvas_rect, canvas_rect)

    def repaint_immediate(self, drawing_context: DrawingContext.DrawingContext, canvas_size: Geometry.IntSize) -> None:
        # repaint assumes that the canvas item being repainted already has a canvas rect.
        # to ensure it does, call _update_layout here.
        composer = self.get_composer_immediate(self._get_composer_cache())
        if composer:
            # the "immediate" composer has composer for all children, including those of any layers in the hierarchy,
            # so it can be used to repaint immediate.
            composer.update_layout(Geometry.IntPoint(), canvas_size)
            if canvas_rect := self.canvas_rect:
                composer.repaint(drawing_context, canvas_rect, canvas_rect)

    def __map_origin_to_base_container(self) -> Geometry.IntPoint | None:
        """ Map the point to the coordinates of the base container.

        This is different from default implementation in that it returns None if it fails.
        """
        p = Geometry.IntPoint()
        canvas_item: typing.Optional[AbstractCanvasItem] = self
        # until BaseContainer is a base class, cast explicitly to abstract canvas item
        base_container = typing.cast(AbstractCanvasItem | None, self._base_container)
        while canvas_item and canvas_item is not base_container:  # handle case where last canvas item was base
            canvas_item_origin = canvas_item.canvas_origin
            if canvas_item_origin is not None:  # handle case where canvas item is not base but has no parent
                p = canvas_item.map_to_container(p)
                canvas_item = canvas_item.container
            else:
                return None
        return p

    def __repaint_layer(self) -> None:
        if not self.__cancel:
            if self._has_layout:
                try:
                    with Process.audit("repaint_layer"):
                        canvas_rect = self.canvas_rect
                        base_container = self._base_container
                        canvas_widget = typing.cast(CanvasWidgetCanvasItem, base_container) if isinstance(base_container, CanvasWidgetCanvasItem) else None
                        drawing_context = DrawingContext.DrawingContext()
                        is_root_opaque = self.is_root_opaque
                        if is_root_opaque and canvas_widget and canvas_rect:
                            # if direct drawing is used, configure the drawing context to draw directly to the canvas
                            # widget section at the location 0,0.
                            drawing_context.translate(-canvas_rect.left, -canvas_rect.top)
                        # record the repaint thread, which the layer checks before it accepts a layout.
                        self.__repaint_thread_id = threading.get_ident()
                        try:
                            self._repaint_layer_inner(drawing_context)
                        finally:
                            self.__repaint_thread_id = None
                        if not self.__cancel:
                            if is_root_opaque and canvas_widget and canvas_rect:
                                # if direct drawing is used, draw the drawing context to the canvas widget section.
                                if not self.__canvas_widget_section_ref:
                                    # create a section ref, which allows direct drawing for top level opaque items.
                                    # the section is automatically deallocated (via finalize) when the last python
                                    # reference to the section is released.
                                    self.__canvas_widget_section_ref = canvas_widget.get_section_ref()
                                # draw top level opaque item directly. ensure the proper canvas rect.
                                assert self.__canvas_widget_section_ref
                                # get the canvas origin; but wait until the base container is ready.
                                # this layout may occur faster than the base layout.
                                canvas_origin = self.__map_origin_to_base_container()
                                while not canvas_origin:
                                    time.sleep(0.01)
                                    canvas_origin = self.__map_origin_to_base_container()
                                canvas_rect = Geometry.IntRect(origin=canvas_origin, size=canvas_rect.size)
                                self.__canvas_widget_section_ref.draw(drawing_context, canvas_rect)
                                self.__section_size = canvas_rect.size
                            else:
                                # if this is a normal layer that is not top level opaque, then the drawing context
                                # is saved and the container is asked to update after which it will return a composer
                                # with the drawing context. if this is a base layer, then the drawing context is
                                # directly updated to the canvas widget.
                                self._repaint_finished(drawing_context)
                except Exception as e:
                    import traceback
                    logging.debug("CanvasItem Render Error: %s", e)
                    traceback.print_exc()
                    traceback.print_stack()


class ScrollAreaLayout(CanvasItemLayout):
    def __init__(self, auto_resize_contents: bool = False) -> None:
        super().__init__()
        self.auto_resize_contents = auto_resize_contents

    def copy(self) -> CanvasItemAbstractLayout:
        return ScrollAreaLayout(self.auto_resize_contents)

    def layout(self, canvas_origin: Geometry.IntPoint, canvas_size: Geometry.IntSize, canvas_items: typing.Sequence[LayoutItem]) -> None:
        content = canvas_items[0] if canvas_items else None
        if content:
            if self.auto_resize_contents:
                self.update_canvas_item_layout(canvas_origin, canvas_size, content)
            elif not content._has_layout:
                preferred_size = content.layout_sizing.get_preferred_size()
                if not preferred_size.width:
                    preferred_size = Geometry.IntSize(width=canvas_size.width, height=preferred_size.height)
                if not preferred_size.height:
                    preferred_size = Geometry.IntSize(width=preferred_size.width, height=canvas_size.height)
                self.update_canvas_item_layout(canvas_origin, preferred_size, content)


class ScrollAreaCanvasItemComposer(CanvasItemCompositionComposer):
    def __init__(self,
                 canvas_item: AbstractCanvasItem,
                 layout_sizing: Sizing,
                 composer_cache: ComposerCache,
                 layout: CanvasItemAbstractLayout,
                 child_composers: typing.Sequence[BaseComposer],
                 background_color: typing.Optional[typing.Union[str, DrawingContext.LinearGradient]],
                 border_color: typing.Optional[str],
                 content_origin: Geometry.IntPoint) -> None:
        super().__init__(canvas_item, layout_sizing, composer_cache, layout, child_composers, background_color, border_color)
        self.__content_origin = content_origin

    def _repaint_children(self, drawing_context: DrawingContext.DrawingContext, canvas_rect: Geometry.IntRect, visible_rect: Geometry.IntRect, child_composers: typing.Sequence[BaseComposer]) -> None:
        with drawing_context.saver():
            content_origin = self.__content_origin
            drawing_context.clip_rect(canvas_rect.left, canvas_rect.top, canvas_rect.width, canvas_rect.height)
            super()._repaint_children(drawing_context, canvas_rect + content_origin, visible_rect, child_composers)


class ScrollAreaCanvasItem(CanvasItemComposition):
    """A scroll area canvas item with content.

    This scroll area has the content_origin property, which controls where the content will be drawn, but not the
    size. When the scroll area is resized, update_layout will be called on the content (via the ScrollAreaLayout).
    The content is free to adjust its canvas size at any time.

    The content_origin will typically be negative if the content canvas_size is larger than the scroll area canvas
    size, and zero otherwise.
    """

    def __init__(self, content: typing.Optional[AbstractCanvasItem] = None) -> None:
        super().__init__()
        self.__content_origin = Geometry.IntPoint()

        # whether to keep the end of the content in view when the content or the scroll area changes size. it is set on
        # the main thread and read during layout, which may run on a thread; a single assignment of a bool is atomic, so
        # it needs no lock.
        self.__is_following_end = False

        self.__scroll_area_layout = ScrollAreaLayout()
        self.layout = self.__scroll_area_layout
        # the content_updated_event is used by scroll bars to update their size and position.
        self.content_updated_event = Event.Event()
        # set up listener for canvas size changes
        self.__canvas_size_changed_action = Stream.ValueStreamAction(self._canvas_size_stream, ReferenceCounting.weak_partial(ScrollAreaCanvasItem.__handle_canvas_size_changed, self))
        # update the content if it was passed in.
        if content:
            self.content = content
        self.__handle_canvas_size_changed(self.canvas_size)

    def __handle_canvas_size_changed(self, canvas_size: typing.Optional[Geometry.IntSizeTuple]) -> None:
        # if update_content_origin returns False, the content_updated_event was not fired and update was
        # not performed. However, since the size changed, those need to be done.
        if not self.__update_content_origin(self.content_origin):
            self.content_updated_event.fire()
            self.update()

    @property
    def auto_resize_contents(self) -> bool:
        """Return whether the content should be resized when the scroll area is resized."""
        return self.__scroll_area_layout.auto_resize_contents

    @auto_resize_contents.setter
    def auto_resize_contents(self, value: bool) -> None:
        """Set whether the content should be resized when the scroll area is resized."""
        self.__scroll_area_layout.auto_resize_contents = value
        self.update()

    @property
    def content(self) -> typing.Optional[AbstractCanvasItem]:
        """ Return the content of the scroll area. """
        return self.canvas_items[0] if self.canvas_items else None

    @content.setter
    def content(self, content: AbstractCanvasItem) -> None:
        """ Set the content of the scroll area. """
        self.__content_canvas_size_changed_action = Stream.ValueStreamAction(content._canvas_size_stream, ReferenceCounting.weak_partial(ScrollAreaCanvasItem.__content_layout_updated, self))
        self.replace_canvas_items([content])

    @property
    def content_origin(self) -> Geometry.IntPoint:
        """Return the content origin (i.e. the scroll position)."""
        return self.__content_origin

    @property
    def content_size(self) -> typing.Optional[Geometry.IntSize]:
        """Return the content size. This is the size of the content canvas, not the scroll area canvas."""
        content = self.content
        return content.canvas_size if content else None

    @property
    def _content_rect(self) -> Geometry.IntRect:
        # for testing.
        return Geometry.IntRect(origin=self.content_origin, size=self.content_size or Geometry.IntSize())

    def update_content_origin(self, new_content_origin: Geometry.IntPoint) -> bool:
        """Update the content origin, restricting it to a valid range, and stop following the end of the content.

        Returns whether the content origin changed.
        """
        self.__is_following_end = False
        return self.__update_content_origin(new_content_origin)

    def scroll_to_end(self) -> None:
        """Scroll vertically to the end of the content, and keep the end in view until something else scrolls.

        The end stays in view when the content or the scroll area changes size, so that a client can scroll to the end
        before the next layout gives the content its new size.
        """
        self.__is_following_end = True
        self.__update_content_origin(self.__content_origin)

    def __update_content_origin(self, new_content_origin: Geometry.IntPoint) -> bool:
        content_size = self.content_size or Geometry.IntSize()
        canvas_size = self.canvas_size or Geometry.IntSize()
        cx = max(-(content_size.width - canvas_size.width), min(0, new_content_origin.x)) if content_size.width > canvas_size.width else 0
        new_content_origin_y = -content_size.height if self.__is_following_end else new_content_origin.y
        cy = max(-(content_size.height - canvas_size.height), min(0, new_content_origin_y)) if content_size.height > canvas_size.height else 0
        content_origin = Geometry.IntPoint(x=cx, y=cy)
        if self.__content_origin != content_origin:
            self.__content_origin = content_origin
            self.content_updated_event.fire()
            self.update()
            return True
        return False

    @property
    def visible_rect(self) -> Geometry.IntRect | None:
        canvas_origin = self.canvas_origin
        canvas_size = self.canvas_size
        if canvas_origin and canvas_size:
            content_origin = self.content_origin
            if content_origin:
                visible_rect = Geometry.IntRect(origin=-content_origin, size=canvas_size)
                return visible_rect
        return None

    def make_selection_visible(self, min_rect: Geometry.IntRect, max_rect: Geometry.IntRect, adjust_horizontal: bool, adjust_vertical: bool, prefer_min: bool) -> None:
        canvas_origin = self.canvas_origin
        canvas_size = self.canvas_size
        if canvas_origin and canvas_size:
            content_origin = self.content_origin
            if content_origin:
                new_content_origin = content_origin
                visible_rect = Geometry.IntRect(origin=-content_origin, size=canvas_size)
                if adjust_vertical:
                    if prefer_min:
                        if min_rect.top < visible_rect.top:
                            new_content_origin = Geometry.IntPoint(y=-min_rect.top, x=new_content_origin.x)
                        elif min_rect.bottom > visible_rect.bottom:
                            new_content_origin = Geometry.IntPoint(y=-min_rect.bottom + visible_rect.height, x=new_content_origin.x)
                    else:
                        if max_rect.bottom > visible_rect.bottom:
                            new_content_origin = Geometry.IntPoint(y=-max_rect.bottom + visible_rect.height, x=new_content_origin.x)
                        elif max_rect.top < visible_rect.top:
                            new_content_origin = Geometry.IntPoint(y=-max_rect.top, x=new_content_origin.x)
                if adjust_horizontal:
                    if prefer_min:
                        if min_rect.left < visible_rect.left:
                            new_content_origin = Geometry.IntPoint(y=new_content_origin.y, x=-min_rect.left)
                        elif min_rect.right > visible_rect.right:
                            new_content_origin = Geometry.IntPoint(y=new_content_origin.y, x=-min_rect.right + visible_rect.width)
                    else:
                        if max_rect.right > visible_rect.right:
                            new_content_origin = Geometry.IntPoint(y=new_content_origin.y, x=-max_rect.right + visible_rect.width)
                        elif max_rect.left < visible_rect.left:
                            new_content_origin = Geometry.IntPoint(y=new_content_origin.y, x=-max_rect.left)
                self.update_content_origin(new_content_origin)

    @property
    def layout_sizing(self) -> Sizing:
        return self.sizing

    def __content_layout_updated(self, canvas_size: typing.Optional[Geometry.IntSize]) -> None:
        # whenever the content layout changes, this method gets called. adjust the canvas_origin of the content if
        # necessary. pass the canvas_origin, canvas_size of the content. this method is used in the scroll bar canvas
        # item to ensure that the content stays within view and consistent with the scroll bar when the scroll area
        # gets a new layout.
        if self._has_layout:
            # when the scroll area content layout changes, this method will get called. ensure that the content
            # matches the scroll position.
            if not self.__update_content_origin(self.__content_origin):
                self.content_updated_event.fire()
                self.update()

    def _get_composition_composer(self, child_composers: typing.Sequence[BaseComposer], composer_cache: ComposerCache) -> BaseComposer:
        return ScrollAreaCanvasItemComposer(self, self.layout_sizing, composer_cache, self.layout, child_composers, self.background_color, self.border_color, self.__content_origin)

    def map_to_container(self, p: Geometry.IntPoint) -> Geometry.IntPoint:
        return super().map_to_container(p + self.content_origin)

    def canvas_items_at_point(self, x: int, y: int) -> typing.List[AbstractCanvasItem]:
        canvas_items: typing.List[AbstractCanvasItem] = []
        point = Geometry.IntPoint(x=x, y=y)
        canvas_point = point - self.content_origin
        content = self.content
        if content and content.canvas_rect and content.canvas_rect.contains_point(canvas_point):
            canvas_items.extend(content.canvas_items_at_point(canvas_point.x, canvas_point.y))
        canvas_items.extend(super().canvas_items_at_point(x, y))
        return canvas_items

    def wheel_changed(self, x: int, y: int, dx: int, dy: int, is_horizontal: bool) -> bool:
        canvas_origin = self.canvas_origin
        canvas_size = self.canvas_size
        if canvas_origin and canvas_size:
            x -= canvas_origin.x
            y -= canvas_origin.y
            content = self.content
            content_size = self.content_size
            if content and content_size:
                # give the content a chance to handle the wheel changed itself.
                if content.wheel_changed(x, y, dx, dy, is_horizontal):
                    return True
                # if the content didn't handle the wheel changed, then scroll the content here.
                dx = dx if is_horizontal else 0
                dy = dy if not is_horizontal else 0
                self.update_content_origin(self.__content_origin + Geometry.IntPoint(x=dx, y=dy))
                return True
        return False

    def pan_gesture(self, dx: int, dy: int) -> bool:
        content = self.content
        if content:
            return content.pan_gesture(dx, dy)
        return False


# how far past its limit a divider must be dragged before the child on that side collapses. matches the threshold
# used by the widget splitter.
COLLAPSE_THRESHOLD = 40

# the minimum size used for a splitter child that does not declare one of its own, as a fraction of the splitter.
DEFAULT_MINIMUM = 0.1


def _is_splitter_fraction(minimum: SizingSpecifierType) -> typing.TypeGuard[float]:
    """Return whether a splitter child's minimum is a fraction of the splitter size.

    A float of 1.0 or less is a fraction, matching Sizing.get_width_constraint and Sizing.get_height_constraint. Any
    other number is a size in pixels.
    """
    return isinstance(minimum, float) and minimum <= 1.0


@dataclasses.dataclass(frozen=True)
class _LayoutSizingRecord:
    """The visibility and layout sizing of a canvas item, read once so that a layout can consult them repeatedly.

    is_visible: whether the canvas item is visible.
    layout_sizing: the layout sizing of the canvas item.
    """
    is_visible: bool
    layout_sizing: Sizing


def constrain_splitter_sizings(orientation: str, sizings: typing.Sequence[Sizing],
                               layout_items: typing.Sequence[LayoutSizingItem]) -> typing.Sequence[Sizing]:
    """Apply each child's own minimum size to the splitter sizings.

    The splitter tracks preferred sizes for its children but takes the minimum from each child, so that a child is
    laid out no smaller than its content needs while the minimums fit. A child that has been collapsed keeps a minimum
    of zero so that it stays collapsed until it is dragged back open.
    """
    constrained: typing.List[Sizing] = list()
    for sizing, layout_item in zip(sizings, layout_items):
        item_sizing = layout_item.layout_sizing
        if orientation == "vertical":
            preferred = sizing.preferred_height
            minimum = item_sizing.minimum_height
        else:
            preferred = sizing.preferred_width
            minimum = item_sizing.minimum_width
        if minimum is None or isinstance(minimum, SizingEnum) or (isinstance(preferred, (int, float)) and preferred <= 0):
            constrained.append(sizing)
        elif orientation == "vertical":
            constrained.append(sizing.with_minimum_height(minimum))
        else:
            constrained.append(sizing.with_minimum_width(minimum))
    return constrained


def shrink_splitter_minimums(orientation: str, sizings: typing.Sequence[Sizing], canvas_size: Geometry.IntSize) -> typing.Sequence[Sizing]:
    """Return the sizings with their minimums scaled down in proportion when together they exceed the splitter size.

    A minimum which is a fraction of the splitter size counts as that share of it. The scaled minimums are integers,
    so that each of them is read as pixels. Sizings whose minimums fit are returned as they are.
    """
    is_vertical = orientation == "vertical"
    content_size = canvas_size.height if is_vertical else canvas_size.width
    minimum_sizes = list[float]()
    for sizing in sizings:
        minimum = sizing.minimum_height if is_vertical else sizing.minimum_width
        if _is_splitter_fraction(minimum):
            minimum_sizes.append(content_size * minimum)
        elif isinstance(minimum, (int, float)):
            minimum_sizes.append(minimum)
        else:
            minimum_sizes.append(0)
    minimum_total = sum(minimum_sizes)
    if minimum_total <= content_size:
        return sizings
    shrunk: typing.List[Sizing] = list()
    for sizing, minimum_size in zip(sizings, minimum_sizes):
        minimum_pixels = int(minimum_size * content_size / minimum_total)
        shrunk.append(sizing.with_minimum_height(minimum_pixels) if is_vertical else sizing.with_minimum_width(minimum_pixels))
    return shrunk


class SplitterLayout(CanvasItemLayout):
    def __init__(self, orientation: str, margins: typing.Optional[Geometry.Margins] = None, spacing: typing.Optional[int] = None, sizings: typing.Optional[typing.Sequence[Sizing]] = None) -> None:
        super().__init__(margins, spacing)
        self.__orientation = orientation
        self.__sizings = list(sizings) if sizings else list[Sizing]()

    def copy(self) -> CanvasItemAbstractLayout:
        return SplitterLayout(self.__orientation, self.margins, self.spacing, self.__sizings)

    @property
    def sizings(self) -> typing.Sequence[Sizing]:
        return self.__sizings

    def with_sizings(self, sizings: typing.Sequence[Sizing]) -> SplitterLayout:
        return SplitterLayout(self.__orientation, self.margins, self.spacing, sizings)

    def layout(self, canvas_origin: Geometry.IntPoint, canvas_size: Geometry.IntSize, canvas_items: typing.Sequence[LayoutItem]) -> None:
        sizings = self.sizings
        assert len(canvas_items) == len(sizings)
        if canvas_size:
            sizings = constrain_splitter_sizings(self.__orientation, sizings, canvas_items)
            sizings = shrink_splitter_minimums(self.__orientation, sizings, canvas_size)
            layout = SplitterCanvasItem.calculate_layout(self.__orientation, canvas_size, sizings)
            if self.__orientation == "vertical":
                for canvas_item, (origin, size) in zip(canvas_items, zip(layout.origins, layout.sizes)):
                    canvas_item_origin = Geometry.IntPoint(y=origin, x=0)  # origin within the splitter
                    canvas_item_size = Geometry.IntSize(height=size, width=canvas_size.width)
                    canvas_item.update_layout(canvas_item_origin, canvas_item_size)
                    assert canvas_item._has_layout
            else:
                for canvas_item, (origin, size) in zip(canvas_items, zip(layout.origins, layout.sizes)):
                    canvas_item_origin = Geometry.IntPoint(y=0, x=origin)  # origin within the splitter
                    canvas_item_size = Geometry.IntSize(height=canvas_size.height, width=size)
                    canvas_item.update_layout(canvas_item_origin, canvas_item_size)
                    assert canvas_item._has_layout

    def get_sizing(self, canvas_items: typing.Sequence[LayoutSizingItem]) -> Sizing:
        """Return the sizing of the splitter, whose minimum along its axis is the sum of its children's minimums.

        Only the minimums which the layout enforces count, and a minimum which is a fraction of the splitter size does
        not add to the total. A splitter whose children have no such minimum takes the largest minimum of its children.
        """
        # each child's layout sizing is read once, since reading it recurses through any splitter nested in the child.
        layout_sizing_items = [_LayoutSizingRecord(canvas_item.is_visible, canvas_item.layout_sizing) for canvas_item in canvas_items]
        sizing_data = self._get_overlap_sizing(layout_sizing_items).sizing_data
        # the sizings match the children only once both have been updated, which is not the case during an insert or a removal.
        if len(layout_sizing_items) == len(self.__sizings):
            is_vertical = self.__orientation == "vertical"
            # an integer total stays an integer, so that a total of 1 is read as pixels.
            minimum_total: int | float = 0
            for sizing in constrain_splitter_sizings(self.__orientation, self.__sizings, layout_sizing_items):
                minimum = sizing.minimum_height if is_vertical else sizing.minimum_width
                if isinstance(minimum, (int, float)) and not _is_splitter_fraction(minimum):
                    minimum_total += minimum
            if minimum_total > 0:
                if is_vertical:
                    sizing_data.minimum_height = minimum_total
                else:
                    sizing_data.minimum_width = minimum_total
        return Sizing(self._adjust_sizing(sizing_data, 0, 0))


class SplitterCanvasItemComposer(CanvasItemCompositionComposer):
    def __init__(self,
                 canvas_item: AbstractCanvasItem,
                 layout_sizing: Sizing,
                 composer_cache: ComposerCache,
                 layout: CanvasItemAbstractLayout,
                 child_composers: typing.Sequence[BaseComposer],
                 background_color: typing.Optional[typing.Union[str, DrawingContext.LinearGradient]],
                 border_color: typing.Optional[str],
                 orientation: str) -> None:
        super().__init__(canvas_item, layout_sizing, composer_cache, layout, child_composers, background_color, border_color)
        self.__child_composers = child_composers
        self.__orientation = orientation

    def _repaint_children(self, drawing_context: DrawingContext.DrawingContext, canvas_rect: Geometry.IntRect, visible_rect: Geometry.IntRect, child_composers: typing.Sequence[BaseComposer]) -> None:
        # each child is clipped to its own bounds so that content too large for its section is cut off at the
        # divider rather than drawn over the neighboring section.
        with drawing_context.saver():
            drawing_context.translate(canvas_rect.left, canvas_rect.top)
            child_visible_rect = visible_rect - canvas_rect.origin
            for child_composer in child_composers:
                child_canvas_rect = child_composer._canvas_bounds
                if child_visible_rect.intersects_rect(child_canvas_rect):
                    with drawing_context.saver():
                        drawing_context.clip_rect(child_canvas_rect.left, child_canvas_rect.top,
                                                  child_canvas_rect.width, child_canvas_rect.height)
                        child_composer.repaint(drawing_context, child_canvas_rect, child_visible_rect)

    def _repaint_visible(self, drawing_context: DrawingContext.DrawingContext, canvas_rect: Geometry.IntRect, visible_rect: Geometry.IntRect, composer_cache: ComposerCache) -> None:
        super()._repaint_visible(drawing_context, canvas_rect, visible_rect, composer_cache)
        # this section is only to draw the splitter lines.
        with drawing_context.saver():
            drawing_context.begin_path()
            for child_composer in self.__child_composers[1:]:
                # the child canvas bounds are relative to this splitter, but the lines are drawn in the coordinate
                # space of the parent (the drawing context is not translated here as it is in _repaint_children), so
                # the origin of this splitter has to be added in.
                child_canvas_origin = child_composer._canvas_bounds.origin + canvas_rect.origin
                if self.__orientation == "vertical":
                    drawing_context.move_to(canvas_rect.left, child_canvas_origin.y)
                    drawing_context.line_to(canvas_rect.right, child_canvas_origin.y)
                else:
                    drawing_context.move_to(child_canvas_origin.x, canvas_rect.top)
                    drawing_context.line_to(child_canvas_origin.x, canvas_rect.bottom)
            drawing_context.line_width = 0.5
            drawing_context.stroke_style = "#666"
            drawing_context.stroke()


class SplitterCanvasItem(CanvasItemComposition):
    """A canvas item that arranges its children along an axis with draggable dividers between them.

    The orientation names the axis along which the children are arranged, matching the user interface splitter
    widget: "horizontal" places the children side by side with dividers that move left and right, and "vertical"
    stacks the children with dividers that move up and down. The default is "vertical".

    A divider is limited by the minimum size of the children on either side of it. If collapsible is True, dragging
    a divider well past that limit collapses the child on that side to nothing. A splitter which is smaller than the
    minimum sizes of its children together shrinks each child in proportion to its minimum.
    """

    def __init__(self, orientation: typing.Optional[str] = None) -> None:
        super().__init__()
        self.orientation = orientation if orientation else "vertical"
        self.collapsible = True
        self.__splitter_layout = SplitterLayout(self.orientation)
        self.layout = self.__splitter_layout
        self.wants_mouse_events = True
        self.__lock = threading.RLock()
        self.__sizings: typing.List[Sizing] = []
        self.__tracking = False
        self.__tracking_start_pos = Geometry.IntPoint()
        self.__tracking_start_adjust = 0
        self.__tracking_start_index = 0
        self.__tracking_start_preferred = 0
        self.__tracking_start_preferred_next = 0
        self.__tracking_minimum = 0
        self.__tracking_minimum_next = 0
        self.on_splits_will_change: typing.Optional[typing.Callable[[], None]] = None
        self.on_splits_changed: typing.Optional[typing.Callable[[], None]] = None

    def _description(self) -> str:
        return super()._description() + f" {self.orientation} {self.splits}"

    # for debugging
    # def _summary(self, indent: typing.Optional[str] = None) -> str:
    #     indent = indent or str()
    #     return indent + self._description() + f"+0x{id(self):x}" + " [" + str(self.canvas_rect) + "]" + " (" + str(self.sizing) + ")"

    @classmethod
    def calculate_layout(self, orientation: str, canvas_size: Geometry.IntSize, sizings: typing.Sequence[Sizing]) -> ConstraintResultType:
        if orientation == "vertical":
            content_origin = 0
            content_size = canvas_size.height
            constraints = [sizing.get_height_constraint(content_size) for sizing in sizings]
        else:
            content_origin = 0
            content_size = canvas_size.width
            constraints = [sizing.get_width_constraint(content_size) for sizing in sizings]
        return constraint_solve(content_origin, content_size, constraints)

    @property
    def splits(self) -> typing.Sequence[float]:
        """ Return the canvas item splits, which represent the relative size of each child. """
        if self.canvas_size:
            canvas_size = self.canvas_size
        else:
            canvas_size = Geometry.IntSize(w=640, h=480)

        if self.orientation == "vertical":
            content_size = canvas_size.height
        else:
            content_size = canvas_size.width

        with self.__lock:
            sizings = copy.copy(self.__sizings)

        layout = SplitterCanvasItem.calculate_layout(self.orientation, canvas_size, sizings)

        return [float(size) / content_size for size in layout.sizes]

    @splits.setter
    def splits(self, splits: typing.Sequence[float]) -> None:
        with self.__lock:
            sizings = copy.copy(self.__sizings)
        assert len(splits) == len(sizings)
        for index, (split, sizing) in enumerate(zip(splits, sizings)):
            if self.orientation == "vertical":
                sizings[index] = sizing.with_preferred_height(split)
            else:
                sizings[index] = sizing.with_preferred_width(split)
        with self.__lock:
            self.__sizings = sizings
            self.__splitter_layout = self.__splitter_layout.with_sizings(self.__sizings)
            self.layout = self.__splitter_layout
        self.update()

    def _base_insert_canvas_item(self, before_index: int, canvas_item: AbstractCanvasItem) -> None:
        sizing_data = SizingData()
        if self.orientation == "vertical":
            sizing_data.preferred_height = None
            if sizing_data.minimum_height is None:
                sizing_data.minimum_height = DEFAULT_MINIMUM
        else:
            sizing_data.preferred_width = None
            if sizing_data.minimum_width is None:
                sizing_data.minimum_width = DEFAULT_MINIMUM
        with self.__lock:
            self.__sizings.insert(before_index, Sizing(sizing_data))
            self.__splitter_layout = self.__splitter_layout.with_sizings(self.__sizings)
            self.layout = self.__splitter_layout
        super()._base_insert_canvas_item(before_index, canvas_item)
        self.update()

    def _base_remove_canvas_item(self, canvas_item: AbstractCanvasItem, index: int | None = None) -> None:
        with self.__lock:
            del self.__sizings[self.canvas_items.index(canvas_item) if index is None else index]
            self.__splitter_layout = self.__splitter_layout.with_sizings(self.__sizings)
            self.layout = self.__splitter_layout
        super()._base_remove_canvas_item(canvas_item, index)
        self.update()

    def canvas_items_at_point(self, x: int, y: int) -> typing.List[AbstractCanvasItem]:
        if self.orientation == "vertical":
            for canvas_item in self.canvas_items[1:]:  # don't check the '0' origin
                if canvas_item.canvas_origin and abs(y - canvas_item.canvas_origin.y) < 6:
                    return [self]
        else:
            for canvas_item in self.canvas_items[1:]:  # don't check the '0' origin
                if canvas_item.canvas_origin and abs(x - canvas_item.canvas_origin.x) < 6:
                    return [self]
        return super().canvas_items_at_point(x, y)

    def _will_wrap_child_canvas_item(self) -> typing.Any:
        return self.splits

    def _did_wrap_child_canvas_item(self, state: typing.Any) -> typing.Any:
        self.splits = typing.cast(typing.Sequence[float], state)

    def _will_unwrap_child_canvas_item(self) -> typing.Any:
        return self.splits

    def _did_unwrap_child_canvas_item(self, state: typing.Any) -> typing.Any:
        self.splits = typing.cast(typing.Sequence[float], state)

    def _get_composition_composer(self, child_composers: typing.Sequence[BaseComposer], composer_cache: ComposerCache) -> BaseComposer:
        return SplitterCanvasItemComposer(self, self.layout_sizing, composer_cache, self.__splitter_layout, child_composers, self.background_color, self.border_color, self.orientation)

    def __hit_test(self, x: int, y: int, modifiers: UserInterface.KeyboardModifiers) -> typing.Tuple[str, int, int]:
        if self._has_layout:
            for index, canvas_item in enumerate(self.canvas_items[1:]):  # don't check the '0' origin
                if canvas_item.canvas_origin:
                    if self.orientation == "vertical" and abs(y - canvas_item.canvas_origin.y) < 6:
                        return "vertical", index + 1, y - canvas_item.canvas_origin.y
                    elif self.orientation == "horizontal" and abs(x - canvas_item.canvas_origin.x) < 6:
                        return  "horizontal", index + 1, x - canvas_item.canvas_origin.x
        return "vertical", 0, 0

    def __minimum_size(self, index: int) -> int:
        """Return the effective minimum size of a child along the splitting axis, in pixels.

        A child that declares its own minimum determines its limit. A child that declares none falls back to
        DEFAULT_MINIMUM, a fraction of the splitter size. The sizings the splitter holds are not consulted, since
        they are rewritten while a divider is being dragged.
        """
        canvas_size = self.canvas_size or Geometry.IntSize()
        is_vertical = self.orientation == "vertical"
        content_size = canvas_size.height if is_vertical else canvas_size.width
        layout_sizing = self.canvas_items[index].layout_sizing
        minimum = layout_sizing.minimum_height if is_vertical else layout_sizing.minimum_width
        if minimum is None or isinstance(minimum, SizingEnum):
            minimum = DEFAULT_MINIMUM
        if _is_splitter_fraction(minimum):
            return int(content_size * minimum)
        return int(minimum)

    def __adjust_offset(self, offset: int) -> int:
        """Limit a drag offset to the space the two adjacent children allow, collapsing one if dragged far enough.

        This follows the rule used by the widget splitter. The divider is confined to the range left by the minimum
        sizes of the two children it separates. Dragging past that range does nothing until the overshoot passes
        both half of the remaining space and COLLAPSE_THRESHOLD, at which point the child on that side collapses.
        """
        first = self.__tracking_start_preferred
        second = self.__tracking_start_preferred_next
        total = first + second
        # the position is expressed as the size of the first of the two children.
        position = first + offset
        low = min(self.__tracking_minimum, total)
        high = max(total - self.__tracking_minimum_next, low)
        far_low = 0 if self.collapsible else low
        far_high = total if self.collapsible else high
        if position < low:
            width = low - far_low
            delta = low - position
            if width > 0 and delta > width // 2 and delta >= min(COLLAPSE_THRESHOLD, width):
                position = far_low
            else:
                position = low
        elif position > high:
            width = far_high - high
            delta = position - high
            if width > 0 and delta > width // 2 and delta >= min(COLLAPSE_THRESHOLD, width):
                position = far_high
            else:
                position = high
        return position - first

    def mouse_pressed(self, x: int, y: int, modifiers: UserInterface.KeyboardModifiers) -> bool:
        orientation, index, adjust = self.__hit_test(x, y, modifiers)
        if index > 0:
            canvas_items = self.canvas_items
            canvas_item = canvas_items[index - 1]
            next_canvas_item = canvas_items[index]
            canvas_size = canvas_item.canvas_size or Geometry.IntSize()
            next_canvas_size = next_canvas_item.canvas_size or Geometry.IntSize()
            with self.__lock:
                sizings = copy.copy(self.__sizings)
            self.__tracking = True
            self.__tracking_start_pos = Geometry.IntPoint(y=y, x=x)
            self.__tracking_start_adjust = adjust
            self.__tracking_start_index = index - 1
            self.__tracking_start_preferred = canvas_size.height if orientation == "vertical" else canvas_size.width
            self.__tracking_start_preferred_next = next_canvas_size.height if orientation == "vertical" else next_canvas_size.width
            # capture the minimums now: the drag replaces the stored sizings, so they cannot be read from there later.
            self.__tracking_minimum = self.__minimum_size(index - 1)
            self.__tracking_minimum_next = self.__minimum_size(index)
            # the layout shrinks minimums which do not fit, so the divider is limited by the shrunk minimums; with the
            # full ones, the limits on either side would meet and a drag would give one child all of the space.
            minimum_total = self.__tracking_minimum + self.__tracking_minimum_next
            pair_size = self.__tracking_start_preferred + self.__tracking_start_preferred_next
            if minimum_total > pair_size:
                self.__tracking_minimum = self.__tracking_minimum * pair_size // minimum_total
                self.__tracking_minimum_next = self.__tracking_minimum_next * pair_size // minimum_total
            if callable(self.on_splits_will_change):
                self.on_splits_will_change()
            # fix the size of all children except for the two in question
            new_sizings: typing.List[Sizing] = list()
            for index, (canvas_item, sizing) in enumerate(zip(canvas_items, sizings)):
                if index != self.__tracking_start_index and index != self.__tracking_start_index + 1:
                    canvas_size = canvas_item.canvas_size or Geometry.IntSize()
                    if self.orientation == "vertical":
                        new_sizings.append(sizing.with_fixed_height(canvas_size.height))
                    else:
                        new_sizings.append(sizing.with_fixed_width(canvas_size.width))
                else:
                    new_sizings.append(sizing)
            # update the layout
            with self.__lock:
                self.__sizings = new_sizings
                self.__splitter_layout = self.__splitter_layout.with_sizings(self.__sizings)
                self.layout = self.__splitter_layout
            self.update()
            return True
        return super().mouse_pressed(x, y, modifiers)

    def mouse_released(self, x: int, y: int, modifiers: UserInterface.KeyboardModifiers) -> bool:
        self.__tracking = False
        # restore the freedom of the others
        with self.__lock:
            sizings = self.__sizings
        new_sizings: typing.List[Sizing] = list()
        canvas_size = self.canvas_size
        assert canvas_size
        layout = SplitterCanvasItem.calculate_layout(self.orientation, canvas_size, sizings)
        for index, layout_size in enumerate(layout.sizes):
            sizing_data = SizingData()
            # a child that ended up collapsed keeps a minimum of zero so that it stays collapsed; the others take
            # their minimum from their own content.
            minimum = self.__minimum_size(index) if layout_size > 0 else 0
            if self.orientation == "vertical":
                sizing_data.minimum_height = minimum
                sizing_data.preferred_height = layout_size
            else:
                sizing_data.minimum_width = minimum
                sizing_data.preferred_width = layout_size
            new_sizings.append(Sizing(sizing_data))
        with self.__lock:
            self.__sizings = new_sizings
            self.__splitter_layout = self.__splitter_layout.with_sizings(self.__sizings)
            self.layout = self.__splitter_layout
        self.update()
        if callable(self.on_splits_changed):
            self.on_splits_changed()
        return True

    def mouse_position_changed(self, x: int, y: int, modifiers: UserInterface.KeyboardModifiers) -> bool:
        if self.__tracking:
            with self.__lock:
                new_sizings = copy.copy(self.__sizings)
            tracking_start_preferred_next = self.__tracking_start_preferred_next
            tracking_start_preferred = self.__tracking_start_preferred
            snaps: typing.List[int] = list()
            canvas_bounds = self.canvas_bounds
            if canvas_bounds:
                if self.orientation == "vertical":
                    offset = y - self.__tracking_start_pos.y
                    if not modifiers.shift:
                        snaps.append((tracking_start_preferred_next - tracking_start_preferred) // 2)
                        snaps.append(canvas_bounds.height // 3 - self.__tracking_start_pos.y - self.__tracking_start_adjust)
                        snaps.append(2 * canvas_bounds.height // 3 - self.__tracking_start_pos.y - self.__tracking_start_adjust)
                        for snap in snaps:
                            if abs(offset - snap) < 12:
                                offset = snap
                                break
                    offset = self.__adjust_offset(offset)
                    size = tracking_start_preferred + offset
                    size_next = tracking_start_preferred_next - offset
                    # a collapsed child keeps a minimum of zero so that the layout does not push it back open.
                    new_sizings[self.__tracking_start_index] = new_sizings[self.__tracking_start_index].with_preferred_height(size).with_minimum_height(self.__tracking_minimum if size > 0 else 0)
                    new_sizings[self.__tracking_start_index + 1] = new_sizings[self.__tracking_start_index + 1].with_preferred_height(size_next).with_minimum_height(self.__tracking_minimum_next if size_next > 0 else 0)
                else:
                    offset = x - self.__tracking_start_pos.x
                    if not modifiers.shift:
                        snaps.append((tracking_start_preferred_next - tracking_start_preferred) // 2)
                        snaps.append(canvas_bounds.width // 3 - self.__tracking_start_pos.x - self.__tracking_start_adjust)
                        snaps.append(2 * canvas_bounds.width // 3 - self.__tracking_start_pos.x - self.__tracking_start_adjust)
                        for snap in snaps:
                            if abs(offset - snap) < 12:
                                offset = snap
                                break
                    offset = self.__adjust_offset(offset)
                    size = tracking_start_preferred + offset
                    size_next = tracking_start_preferred_next - offset
                    # a collapsed child keeps a minimum of zero so that the layout does not push it back open.
                    new_sizings[self.__tracking_start_index] = new_sizings[self.__tracking_start_index].with_preferred_width(size).with_minimum_width(self.__tracking_minimum if size > 0 else 0)
                    new_sizings[self.__tracking_start_index + 1] = new_sizings[self.__tracking_start_index + 1].with_preferred_width(size_next).with_minimum_width(self.__tracking_minimum_next if size_next > 0 else 0)
            with self.__lock:
                self.__sizings = new_sizings
                self.__splitter_layout = self.__splitter_layout.with_sizings(self.__sizings)
                self.layout = self.__splitter_layout
            self.update()
            return True
        else:
            control, _, _ = self.__hit_test(x, y, modifiers)
            if control == "vertical":
                self.cursor_shape = "split_vertical"
            elif control == "horizontal":
                self.cursor_shape = "split_horizontal"
            else:
                self.cursor_shape = None
            return super().mouse_position_changed(x, y, modifiers)


class StackCanvasItem(CanvasItemComposition):
    def __init__(self) -> None:
        super().__init__()
        self.__current_index: int | None = None

    def __update_visibility(self) -> None:
        for index, canvas_item in enumerate(self.canvas_items):
            canvas_item.visible = index == self.__current_index

    @property
    def current_index(self) -> int | None:
        return self.__current_index

    @current_index.setter
    def current_index(self, index: int | None) -> None:
        if self.__current_index != index:
            self.__current_index = index
            self.__update_visibility()
            self.update()


# the appearance of the ring which shows that a canvas item has the keyboard focus. a control with nothing
# selected to show the focus on -- a button, a check box, a slider -- shows it as a ring around itself instead.
FOCUS_RING_COLOR = "#3875D6"
FOCUS_RING_WIDTH = 1.5


def draw_focus_ring(drawing_context: DrawingContext.DrawingContext, canvas_rect: Geometry.IntRect) -> None:
    """Draw the ring showing that the canvas item occupying canvas_rect has the keyboard focus."""
    with drawing_context.saver():
        drawing_context.begin_path()
        # inset by half the width so the ring is drawn inside the item rather than half outside it.
        inset = FOCUS_RING_WIDTH / 2
        drawing_context.round_rect(canvas_rect.left + inset, canvas_rect.top + inset,
                                   canvas_rect.width - FOCUS_RING_WIDTH, canvas_rect.height - FOCUS_RING_WIDTH, 3.0)
        drawing_context.stroke_style = FOCUS_RING_COLOR
        drawing_context.line_width = FOCUS_RING_WIDTH
        drawing_context.stroke()


SLIDER_THUMB_WIDTH = 8
SLIDER_THUMB_HEIGHT = 16
SLIDER_BAR_OFFSET = 1
SLIDER_BAR_HEIGHT = 4
RANGE_SLIDER_BAR_HEIGHT = 8

def get_slider_bar_width(canvas_size: typing.Optional[Geometry.IntSize]) -> float:
    if canvas_size:
        return canvas_size.width - SLIDER_THUMB_WIDTH - SLIDER_BAR_OFFSET * 2
    return 0.0

def get_slider_bar_rect(canvas_size: typing.Optional[Geometry.IntSize]) -> Geometry.FloatRect:
    if canvas_size:
        bar_width = get_slider_bar_width(canvas_size)
        return Geometry.FloatRect.from_tlhw(canvas_size.height / 2 - SLIDER_BAR_HEIGHT / 2, SLIDER_BAR_OFFSET + SLIDER_THUMB_WIDTH / 2, SLIDER_BAR_HEIGHT, bar_width)
    return Geometry.FloatRect.empty_rect()

def get_range_slider_drag_bar_rect(canvas_size: typing.Optional[Geometry.IntSize], normalized_min: float, normalized_max: float) -> Geometry.FloatRect:
    if canvas_size:
        bar_width = get_slider_bar_width(canvas_size)
        range_bar_width = bar_width * (normalized_max - normalized_min)
        range_bar_offset = bar_width * normalized_min
        return Geometry.FloatRect.from_tlhw(canvas_size.height / 2 - RANGE_SLIDER_BAR_HEIGHT / 2, SLIDER_BAR_OFFSET + SLIDER_THUMB_WIDTH / 2 + range_bar_offset, RANGE_SLIDER_BAR_HEIGHT, range_bar_width)
    return Geometry.FloatRect.empty_rect()

def get_slider_thumb_rect(canvas_size: typing.Optional[Geometry.IntSize], value: float, align: str = "Centre") -> Geometry.IntRect:
    if canvas_size:
        bar_width = get_slider_bar_width(canvas_size)
        # use tracking value to avoid thumb jumping around while dragging, which occurs when value gets integerized and set.
        if align == "Left":
            # Handle is to the left of the value
            return Geometry.FloatRect.from_tlhw(canvas_size.height / 2 - SLIDER_THUMB_HEIGHT / 2,
                                                value * bar_width + SLIDER_BAR_OFFSET - SLIDER_THUMB_WIDTH / 2, SLIDER_THUMB_HEIGHT,
                                                SLIDER_THUMB_WIDTH).to_int_rect()
        elif align == "Right":
            # Handle is to the right of the value
            return Geometry.FloatRect.from_tlhw(canvas_size.height / 2 - SLIDER_THUMB_HEIGHT / 2,
                                                value * bar_width + SLIDER_BAR_OFFSET + SLIDER_THUMB_WIDTH / 2, SLIDER_THUMB_HEIGHT,
                                                SLIDER_THUMB_WIDTH).to_int_rect()
        else:
            # Value is the centre of the handle
            return Geometry.FloatRect.from_tlhw(canvas_size.height / 2 - SLIDER_THUMB_HEIGHT / 2, value * bar_width + SLIDER_BAR_OFFSET, SLIDER_THUMB_HEIGHT, SLIDER_THUMB_WIDTH).to_int_rect()
    return Geometry.IntRect.empty_rect()


class SliderCanvasItemComposer(BaseComposer):
    def __init__(self, canvas_item: AbstractCanvasItem, layout_sizing: Sizing, cache: ComposerCache, value: float,
                 focused: bool) -> None:
        super().__init__(canvas_item, layout_sizing, cache)
        self.__value = value
        self.__focused = focused

    def _repaint(self, drawing_context: DrawingContext.DrawingContext, canvas_rect: Geometry.IntRect, composer_cache: ComposerCache) -> None:
        thumb_rect = get_slider_thumb_rect(canvas_rect.size, self.__value)
        bar_rect = get_slider_bar_rect(canvas_rect.size)
        with drawing_context.saver():
            drawing_context.translate(canvas_rect.left, canvas_rect.top)
            drawing_context.begin_path()
            drawing_context.rect(bar_rect.left, bar_rect.top, bar_rect.width, bar_rect.height)
            drawing_context.fill_style = "#CCC"
            drawing_context.fill()
            drawing_context.stroke_style = "#888"
            drawing_context.stroke()
            drawing_context.begin_path()
            drawing_context.rect(thumb_rect.left, thumb_rect.top, thumb_rect.width, thumb_rect.height)
            drawing_context.fill_style = "#007AD8"
            drawing_context.fill()
        if self.__focused:
            draw_focus_ring(drawing_context, canvas_rect)


class SliderCanvasItem(AbstractCanvasItem, Observable.Observable):
    """A slider whose thumb can be dragged by the mouse, and moved by the arrow keys once it is focusable.

    It is not focusable to begin with, for the same reason a check box is not: a slider drawn over other content
    takes the focus, and the arrow keys, away from that content when it is clicked, which is right for a slider
    standing on its own as a control and wrong for one drawn over something else. Whatever draws it says which it is.
    """
    def __init__(self) -> None:
        super().__init__()
        self.wants_mouse_events = True
        self.__tracking = False
        self.__tracking_start = Geometry.IntPoint()
        self.__tracking_value = 0.0
        self.update_sizing(self.sizing.with_fixed_height(20))
        self.value_stream = Stream.ValueStream[float]().add_ref()
        self.value_change_stream = Stream.ValueChangeStream(self.value_stream).add_ref()

    def close(self) -> None:
        self.value_change_stream.remove_ref()
        self.value_change_stream = typing.cast(typing.Any, None)
        self.value_stream.remove_ref()
        self.value_stream = typing.cast(typing.Any, None)
        super().close()

    @property
    def value(self) -> float:
        return self.value_stream.value or 0.0

    @value.setter
    def value(self, value: float) -> None:
        if self.value != value:
            self.value_stream.value = max(0.0, min(1.0, value))
            self.update()
            self.notify_property_changed("value")

    def _get_composer(self, composer_cache: ComposerCache) -> typing.Optional[BaseComposer]:
        value = self.value if not self.__tracking else self.__tracking_value
        return SliderCanvasItemComposer(self, self.layout_sizing, composer_cache, value, self.focused)

    def mouse_pressed(self, x: int, y: int, modifiers: UserInterface.KeyboardModifiers) -> bool:
        thumb_rect = get_slider_thumb_rect(self.canvas_size, self.value)
        pos = Geometry.IntPoint(x=x, y=y)
        if thumb_rect.inset(-2, -2).contains_point(pos):
            self.__tracking = True
            self.__tracking_start = pos
            self.__tracking_value = self.value
            self.value_change_stream.begin()
            self.update()
            return True
        elif x < thumb_rect.left:
            self.__adjust_thumb(-1)
            return True
        elif x > thumb_rect.right:
            self.__adjust_thumb(1)
            return True
        return super().mouse_pressed(x, y, modifiers)

    def mouse_released(self, x: int, y: int, modifiers: UserInterface.KeyboardModifiers) -> bool:
        if self.__tracking:
            self.__tracking = False
            self.value_change_stream.end()
            self.update()
            return True
        return super().mouse_released(x, y, modifiers)

    def mouse_position_changed(self, x: int, y: int, modifiers: UserInterface.KeyboardModifiers) -> bool:
        if self.__tracking:
            pos = Geometry.FloatPoint(x=x, y=y)
            bar_rect = get_slider_bar_rect(self.canvas_size)
            value = (pos.x - bar_rect.left) / bar_rect.width
            self.__tracking_value = max(0.0, min(1.0, value))
            self.value = value
        return super().mouse_position_changed(x, y, modifiers)

    def key_pressed(self, key: UserInterface.Key) -> bool:
        # the arrow keys move the thumb along the bar, a step at a time. this only happens if the slider has been
        # made focusable, which is for whatever is drawing it to decide -- see the class comment.
        if key.is_left_arrow or key.is_down_arrow:
            self.__adjust_thumb(-1.0)
            return True
        if key.is_right_arrow or key.is_up_arrow:
            self.__adjust_thumb(1.0)
            return True
        return super().key_pressed(key)

    def __adjust_thumb(self, amount: float) -> None:
        self.value_change_stream.begin()
        self.value = max(0.0, min(1.0, self.value + amount * 0.1))
        self.value_change_stream.end()


class RangeSliderCanvasItemComposer(BaseComposer):
    def __init__(self, canvas_item: AbstractCanvasItem, layout_sizing: Sizing, cache: ComposerCache,
                 min_value_norm: float, max_value_norm: float) -> None:
        super().__init__(canvas_item, layout_sizing, cache)
        self.__min_value_norm = min_value_norm
        self.__max_value_norm = max_value_norm
        self.min_rect = Geometry.IntRect.empty_rect()
        self.max_rect = Geometry.IntRect.empty_rect()
        self.range_bar_rect = Geometry.FloatRect.empty_rect()
        self.bar_rect = Geometry.FloatRect.empty_rect()

    def _repaint(self, drawing_context: DrawingContext.DrawingContext, canvas_rect: Geometry.IntRect,
                 composer_cache: ComposerCache) -> None:
        self.min_rect = get_slider_thumb_rect(canvas_rect.size, self.__min_value_norm, align="Left")
        self.max_rect = get_slider_thumb_rect(canvas_rect.size, self.__max_value_norm, align="Right")

        self.bar_rect = get_slider_bar_rect(canvas_rect.size)
        self.range_bar_rect = get_range_slider_drag_bar_rect(canvas_rect.size, self.__min_value_norm, self.__max_value_norm)
        with drawing_context.saver():
            drawing_context.translate(canvas_rect.left, canvas_rect.top)
            drawing_context.begin_path()
            drawing_context.rect(self.bar_rect.left, self.bar_rect.top, self.bar_rect.width, self.bar_rect.height)
            drawing_context.fill_style = "#CCC"
            drawing_context.fill()
            drawing_context.stroke_style = "#888"
            drawing_context.stroke()

            drawing_context.begin_path()
            drawing_context.rect(self.range_bar_rect.left, self.range_bar_rect.top, self.range_bar_rect.width, self.range_bar_rect.height)
            drawing_context.fill_style = "#AAA"
            drawing_context.fill()
            drawing_context.stroke_style = "#888"
            drawing_context.stroke()

            drawing_context.stroke_style = "#007AD8"
            drawing_context.begin_path()
            # drawing_context.rect(self.min_rect.left, self.min_rect.top, self.min_rect.width, self.min_rect.height)
            drawing_context.move_to(self.min_rect.left, self.min_rect.bottom)
            drawing_context.line_to(self.min_rect.right, (2 * self.min_rect.bottom + 3 * self.min_rect.top)/5)
            drawing_context.line_to(self.min_rect.right, self.min_rect.bottom)
            drawing_context.line_to(self.min_rect.left, self.min_rect.bottom)
            drawing_context.close_path()
            drawing_context.fill_style = "#007AD8"
            drawing_context.fill()
            #drawing_context.stroke()
            drawing_context.begin_path()
            drawing_context.move_to(self.min_rect.right, self.min_rect.bottom)
            drawing_context.line_to(self.min_rect.right, self.min_rect.top)
            drawing_context.close_path()
            drawing_context.stroke()

            #drawing_context.begin_path()
            #drawing_context.rect(self.max_rect.left, self.max_rect.top, self.max_rect.width, self.max_rect.height)
            #drawing_context.fill_style = "#007AD8"
            #drawing_context.fill()
            #drawing_context.stroke()
            drawing_context.begin_path()
            # drawing_context.rect(self.min_rect.left, self.min_rect.top, self.min_rect.width, self.min_rect.height)
            drawing_context.move_to(self.max_rect.right, self.max_rect.bottom)
            drawing_context.line_to(self.max_rect.left, (2 * self.max_rect.bottom + 3 * self.max_rect.top) / 5)
            drawing_context.line_to(self.max_rect.left, self.max_rect.bottom)
            drawing_context.line_to(self.max_rect.right, self.max_rect.bottom)
            drawing_context.close_path()
            drawing_context.fill_style = "#007AD8"
            drawing_context.fill()
            # drawing_context.stroke()
            drawing_context.begin_path()
            drawing_context.move_to(self.max_rect.left, self.max_rect.bottom)
            drawing_context.line_to(self.max_rect.left, self.max_rect.top)
            drawing_context.close_path()
            drawing_context.stroke()


class RangeSliderCanvasItem(AbstractCanvasItem, Observable.Observable):

    def __init__(self) -> None:
        super().__init__()
        self.wants_mouse_events = True
        self.__tracking_min = False
        self.__tracking_max = False
        self.__tracking_start = Geometry.FloatPoint()
        self.__tracking_min_value = 0.0
        self.__tracking_max_value = 1.0
        self.__tracking_range_width = 0.0
        self.update_sizing(self.sizing.with_fixed_height(20))
        self.min_value_stream = Stream.ValueStream[float]().add_ref()
        self.max_value_stream = Stream.ValueStream[float]().add_ref()
        self.min_value_change_stream = Stream.ValueChangeStream(self.min_value_stream).add_ref()
        self.max_value_change_stream = Stream.ValueChangeStream(self.max_value_stream).add_ref()
        self.composer: RangeSliderCanvasItemComposer | None = None
        self.change_begin: Event.Event = Event.Event()
        self.change_complete: Event.Event = Event.Event()

    def close(self) -> None:
        self.min_value_change_stream.remove_ref()
        self.min_value_change_stream = typing.cast(typing.Any, None)
        self.min_value_stream.remove_ref()
        self.min_value_stream = typing.cast(typing.Any, None)
        self.max_value_change_stream.remove_ref()
        self.max_value_change_stream = typing.cast(typing.Any, None)
        self.max_value_stream.remove_ref()
        self.max_value_stream = typing.cast(typing.Any, None)
        super().close()

    @property
    def min_value(self) -> float:
        if self.min_value_stream is None:
            return 0.0
        return self.min_value_stream.value or 0.0

    @min_value.setter
    def min_value(self, value: float) -> None:
        if self.min_value != value:
            new_value = max(0.0, min(1.0, value))
            self.min_value_stream.value = new_value
            self.update()
            self.notify_property_changed("min_value")

    @property
    def max_value(self) -> float:
        if self.max_value_stream is None:
            return 1.0
        return self.max_value_stream.value if self.max_value_stream.value is not None else 1.0

    @max_value.setter
    def max_value(self, value: float) -> None:
        if self.max_value != value:
            new_value = max(0.0, min(1.0, value))
            self.max_value_stream.value = new_value
            self.update()
            self.notify_property_changed("max_value")

    def set_min_max(self, new_min: float, new_max: float) -> None:
        if self.min_value != new_min:
            new_value = max(0.0, min(1.0, new_min))
            self.min_value_stream.value = new_value
        if self.max_value != new_max:
            new_value = max(0.0, min(1.0, new_max))
            self.max_value_stream.value = new_value
        self.update()
        self.notify_property_changed("both_value")

    def _get_composer(self, composer_cache: ComposerCache) -> typing.Optional[BaseComposer]:
        min_value = self.min_value if not self.__tracking_min else self.__tracking_min_value
        max_value = self.max_value if not self.__tracking_max else self.__tracking_max_value
        composer = RangeSliderCanvasItemComposer(self, self.layout_sizing, composer_cache, min_value, max_value)
        self.composer = composer
        return composer

    def mouse_pressed(self, x: int, y: int, modifiers: UserInterface.KeyboardModifiers) -> bool:
        min_thumb_rect = get_slider_thumb_rect(self.canvas_size, self.min_value, align="Left")
        max_thumb_rect = get_slider_thumb_rect(self.canvas_size, self.max_value, align="Right")
        bar_rect = get_slider_bar_rect(self.canvas_size)
        range_rect = get_range_slider_drag_bar_rect(self.canvas_size, self.min_value, self.max_value)
        pos = Geometry.IntPoint(x=x, y=y)

        mode = str()
        if min_thumb_rect.inset(-1, -1).contains_point(pos) and not modifiers.shift:
            self.__tracking_min = True
            self.__tracking_min_value = self.min_value
            self.min_value_change_stream.begin()
            self.change_begin.fire("min")
        elif max_thumb_rect.inset(-1, -1).contains_point(pos) and not modifiers.shift:
            self.__tracking_max = True
            self.__tracking_max_value = self.max_value
            self.max_value_change_stream.begin()
            self.change_begin.fire("max")
        elif range_rect.contains_point(pos.to_float_point()) or modifiers.shift:
            self.__tracking_min = True
            self.__tracking_max = True
            self.__tracking_min_value = self.min_value
            self.__tracking_max_value = self.max_value
            self.__tracking_range_width = self.max_value - self.min_value
            self.min_value_change_stream.begin()
            self.max_value_change_stream.begin()
            self.change_begin.fire("min,max")
        elif bar_rect.contains_point(pos.to_float_point()):
            if x < min_thumb_rect.left:
                self.__adjust_combined_thumb(-1)
            elif x > max_thumb_rect.right:
                self.__adjust_combined_thumb(1)
            else:
                # Not sure what this equates to
                return super().mouse_pressed(x, y, modifiers)
        else:
            return super().mouse_pressed(x, y, modifiers)

        self.__tracking_start = Geometry.FloatPoint(y=pos.y, x=pos.x)
        self.update()
        return True

    def mouse_released(self, x: int, y: int, modifiers: UserInterface.KeyboardModifiers) -> bool:
        if self.__tracking_min or self.__tracking_max:
            mode = str()
            if self.__tracking_min:
                self.min_value_change_stream.end()
                mode = "min"
            if self.__tracking_max:
                self.max_value_change_stream.end()
                mode = "max"

            if self.__tracking_min and self.__tracking_max:
                mode = "min,max"
            self.__tracking_min = False
            self.__tracking_max = False
            self.update()
            self.change_complete.fire(mode)
            return True
        return super().mouse_released(x, y, modifiers)

    def mouse_position_changed(self, x: int, y: int, modifiers: UserInterface.KeyboardModifiers) -> bool:
        if not self.__tracking_min and not self.__tracking_max:
            return super().mouse_position_changed(x, y, modifiers)

        pos = Geometry.FloatPoint(x=x, y=y)
        bar_rect = get_slider_bar_rect(self.canvas_size)

        # Prevent dragging past edges
        if pos.x < bar_rect.left and self.min_value <= 0.0:
            return super().mouse_position_changed(x, y, modifiers)
        if pos.x > bar_rect.right and self.max_value >= 1.0:
            return super().mouse_position_changed(x, y, modifiers)

        # Compute delta relative to the initial drag start position
        new_normalized_value = (pos.x - bar_rect.left) / bar_rect.width
        prev_normalized_value = (self.__tracking_start.x - bar_rect.left) / bar_rect.width
        delta = new_normalized_value - prev_normalized_value

        # --- Track min/max start values separately to avoid cumulative rounding errors ---
        if self.__tracking_min and self.__tracking_max:
            # Dragging the whole range (Shift)
            # range_width = self.max_value - self.min_value
            new_min = self.__tracking_min_value + delta
            # new_max = self.__tracking_max_value + delta
            new_max = new_min + self.__tracking_range_width

            # Clamp while maintaining range width
            if new_min < 0.0:
                new_min = 0.0
                new_max = new_min + self.__tracking_range_width
            elif new_max > 1.0:
                new_max = 1.0
                new_min = new_max - self.__tracking_range_width

            # Update only tracking values; flush to streams once
            self.__tracking_min_value = new_min
            self.__tracking_max_value = new_max
            self.set_min_max(new_min, new_max)
            print(f"Min: {new_min}, Max: {new_max}, Range: {new_max-new_min}")

        elif self.__tracking_min:
            # Dragging only the min thumb
            new_min = self.__tracking_min_value + delta
            new_min = max(0.0, min(new_min, self.max_value))  # Clamp to [0, max]
            self.__tracking_min_value = new_min
            self.min_value = new_min

        elif self.__tracking_max:
            # Dragging only the max thumb
            new_max = self.__tracking_max_value + delta
            new_max = min(1.0, max(new_max, self.min_value))  # Clamp to [min, 1]
            self.__tracking_max_value = new_max
            self.max_value = new_max

        # Update tracking start position for smooth incremental delta
        self.__tracking_start = pos# .to_int_point()

        return super().mouse_position_changed(x, y, modifiers)

    def __adjust_combined_thumb(self, amount: float) -> None:
        self.min_value_change_stream.begin()
        self.max_value_change_stream.begin()
        self.min_value = max(0.0, min(1.0, self.min_value + amount * 0.1))
        self.max_value = max(0.0, min(1.0, self.max_value + amount * 0.1))
        self.min_value_change_stream.end()
        self.max_value_change_stream.end()


@dataclasses.dataclass
class PositionLength:
    position: int
    length: int


def get_thumb_position_and_length(canvas_length: int, visible_length: int, content_length: int, content_offset: int) -> PositionLength:
    """
        Return the thumb position and length as a tuple of ints.

        The canvas_length is the size of the canvas of the scroll bar.

        The visible_length is the size of the visible area of the scroll area.

        The content_length is the size of the content of the scroll area.

        The content_offset is the position of the content within the scroll area. It
        will always be negative or zero.
    """
    # the scroll_range defines the maximum negative value of the content_offset.
    scroll_range = max(content_length - visible_length, 0)
    # content_offset should be negative, but not more negative than the scroll_range.
    content_offset = max(-scroll_range, min(0, content_offset))
    # assert content_offset <= 0 and content_offset >= -scroll_range
    # the length of the thumb is the visible_length multiplied by the ratio of
    # visible_length to the content_length. however, a minimum height is enforced
    # so that the user can always grab it. if the thumb is invisible (the content_length
    # is less than or equal to the visible_length) then the thumb will have a length of zero.
    if content_length > visible_length:
        thumb_length = int(canvas_length * (float(visible_length) / content_length))
        thumb_length = max(thumb_length, 32)
        # the position of the thumb is the content_offset over the content_length multiplied by
        # the free-range of the thumb which is the canvas_length minus the thumb_length.
        thumb_position = int((canvas_length - thumb_length) * (float(-content_offset) / scroll_range))
    else:
        thumb_length = 0
        thumb_position = 0
    return PositionLength(thumb_position, thumb_length)


def get_thumb_rect(canvas_size: Geometry.IntSize, orientation: Orientation, content_rect: Geometry.IntRect) -> Geometry.IntRect:
    # return the thumb rect for the given canvas_size
    index = 0 if orientation == Orientation.Vertical else 1
    scroll_area_content_origin = content_rect.origin
    scroll_area_content_size = content_rect.size
    if scroll_area_content_size.width and scroll_area_content_size.height:
        visible_length = canvas_size[index]
        content_length = scroll_area_content_size[index]
        content_offset = scroll_area_content_origin[index]
        thumb_position_length = get_thumb_position_and_length(canvas_size[index], visible_length, content_length, content_offset)
        if orientation == Orientation.Vertical:
            thumb_origin = Geometry.IntPoint(x=0, y=thumb_position_length.position)
            thumb_size = Geometry.IntSize(width=canvas_size.width, height=thumb_position_length.length)
        else:
            thumb_origin = Geometry.IntPoint(x=thumb_position_length.position, y=0)
            thumb_size = Geometry.IntSize(width=thumb_position_length.length, height=canvas_size.height)
        return Geometry.IntRect(origin=thumb_origin, size=thumb_size)
    return Geometry.IntRect.empty_rect()


class ScrollBarCanvasItemComposer(BaseComposer):
    def __init__(self, canvas_item: AbstractCanvasItem, layout_sizing: Sizing, cache: ComposerCache, orientation: Orientation, content_rect: Geometry.IntRect, is_tracking: bool) -> None:
        super().__init__(canvas_item, layout_sizing, cache)
        self.__orientation = orientation
        self.__content_rect = content_rect
        self.__is_tracking = is_tracking

    def _repaint(self, drawing_context: DrawingContext.DrawingContext, canvas_rect: Geometry.IntRect, composer_cache: ComposerCache) -> None:
        # canvas size, thumb rect
        orientation = self.__orientation
        is_tracking = self.__is_tracking
        thumb_rect = get_thumb_rect(canvas_rect.size, self.__orientation, self.__content_rect)
        # draw it
        with drawing_context.saver():
            # draw the border of the scroll bar
            drawing_context.translate(canvas_rect.left, canvas_rect.top)
            drawing_context.begin_path()
            drawing_context.rect(0, 0, canvas_rect.width, canvas_rect.height)
            if orientation == Orientation.Vertical:
                gradient = drawing_context.create_linear_gradient(canvas_rect.width, canvas_rect.height, 0, 0, canvas_rect.width, 0)
            else:
                gradient = drawing_context.create_linear_gradient(canvas_rect.width, canvas_rect.height, 0, 0, 0, canvas_rect.height)
            gradient.add_color_stop(0.0, "#F2F2F2")
            gradient.add_color_stop(0.35, "#FDFDFD")
            gradient.add_color_stop(0.65, "#FDFDFD")
            gradient.add_color_stop(1.0, "#F2F2F2")
            drawing_context.fill_style = gradient
            drawing_context.fill()
            # draw the thumb, if any
            if thumb_rect.height > 0 and thumb_rect.width > 0:
                with drawing_context.saver():
                    drawing_context.begin_path()
                    if orientation == Orientation.Vertical:
                        drawing_context.move_to(thumb_rect.width - 8, thumb_rect.top + 6)
                        drawing_context.line_to(thumb_rect.width - 8, thumb_rect.bottom - 6)
                    else:
                        drawing_context.move_to(thumb_rect.left + 6, thumb_rect.height - 8)
                        drawing_context.line_to(thumb_rect.right - 6, thumb_rect.height - 8)
                    drawing_context.line_width = 8.0
                    drawing_context.line_cap = "round"
                    drawing_context.stroke_style = "#888" if is_tracking else "#CCC"
                    drawing_context.stroke()
            # draw inside edge
            drawing_context.begin_path()
            drawing_context.move_to(0, 0)
            if orientation == Orientation.Vertical:
                drawing_context.line_to(0, canvas_rect.height)
            else:
                drawing_context.line_to(canvas_rect.width, 0)
            drawing_context.line_width = 0.5
            drawing_context.stroke_style = "#E3E3E3"
            drawing_context.stroke()
            # draw outside
            drawing_context.begin_path()
            if orientation == Orientation.Vertical:
                drawing_context.move_to(canvas_rect.width, 0)
            else:
                drawing_context.move_to(0, canvas_rect.height)
            drawing_context.line_to(canvas_rect.width, canvas_rect.height)
            drawing_context.line_width = 0.5
            drawing_context.stroke_style = "#999999"
            drawing_context.stroke()


class ScrollBarCanvasItem(AbstractCanvasItem):
    """A scroll bar for a scroll area."""

    def __init__(self, scroll_area_canvas_item: ScrollAreaCanvasItem, orientation: typing.Optional[Orientation] = None) -> None:
        super().__init__()
        orientation = orientation if orientation is not None else Orientation.Vertical
        self.wants_mouse_events = True
        self.__scroll_area_canvas_item = scroll_area_canvas_item
        self.__scroll_area_canvas_item_content_updated_listener = self.__scroll_area_canvas_item.content_updated_event.listen(self.update)
        self.__tracking = False
        self.__orientation = orientation
        if self.__orientation == Orientation.Vertical:
            self.update_sizing(self.sizing.with_fixed_width(16))
        else:
            self.update_sizing(self.sizing.with_fixed_height(16))

    def close(self) -> None:
        self.__scroll_area_canvas_item_content_updated_listener.close()
        self.__scroll_area_canvas_item_content_updated_listener = typing.cast(typing.Any, None)
        super().close()

    def _get_composer(self, composer_cache: ComposerCache) -> typing.Optional[BaseComposer]:
        return ScrollBarCanvasItemComposer(self, self.layout_sizing, composer_cache, self.__orientation, self.__scroll_area_canvas_item._content_rect, self.__tracking)

    def __change_tracking(self, tracking: bool) -> None:
        if self.__tracking != tracking:
            self.__tracking = tracking
            self.update()

    @property
    def thumb_rect(self) -> Geometry.IntRect:
        # return the thumb rect for the given canvas_size
        canvas_size = self.canvas_size
        if canvas_size:
            return get_thumb_rect(canvas_size, self.__orientation, self.__scroll_area_canvas_item._content_rect)
        return Geometry.IntRect.empty_rect()

    def mouse_pressed(self, x: int, y: int, modifiers: UserInterface.KeyboardModifiers) -> bool:
        thumb_rect = self.thumb_rect
        pos = Geometry.IntPoint(x=x, y=y)
        if thumb_rect.contains_point(pos):
            self.__change_tracking(True)
            self.__tracking_start = pos
            self.__tracking_content_origin = self.__scroll_area_canvas_item.content_origin or Geometry.IntPoint()
            return True
        elif self.__orientation == Orientation.Vertical and y < thumb_rect.top:
            self.__adjust_thumb(-1)
            return True
        elif self.__orientation == Orientation.Vertical and y > thumb_rect.bottom:
            self.__adjust_thumb(1)
            return True
        elif self.__orientation != Orientation.Vertical and x < thumb_rect.left:
            self.__adjust_thumb(-1)
            return True
        elif self.__orientation != Orientation.Vertical and x > thumb_rect.right:
            self.__adjust_thumb(1)
            return True
        return super().mouse_pressed(x, y, modifiers)

    def mouse_released(self, x: int, y: int, modifiers: UserInterface.KeyboardModifiers) -> bool:
        self.__change_tracking(False)
        return super().mouse_released(x, y, modifiers)

    def __adjust_thumb(self, amount: float) -> None:
        # adjust the position up or down one visible screen worth
        index = 0 if self.__orientation == Orientation.Vertical else 1
        scroll_area_rect = self.__scroll_area_canvas_item.canvas_rect
        if scroll_area_rect:
            visible_length = scroll_area_rect.size[index]
            content_canvas_origin = self.__scroll_area_canvas_item.content_origin
            if content_canvas_origin:
                if self.__orientation == Orientation.Vertical:
                    new_content_origin = Geometry.IntPoint(y=round(content_canvas_origin[0] - visible_length * amount), x=content_canvas_origin[1])
                else:
                    new_content_origin = Geometry.IntPoint(y=content_canvas_origin[0], x=round(content_canvas_origin[1] - visible_length * amount))
                self.__scroll_area_canvas_item.update_content_origin(new_content_origin)

    def adjust_content_origin(self, canvas_length: int, visible_length: int, content_length: int, content_origin: int, mouse_offset: int) -> int:
        """
            Return the adjusted content offset.

            The canvas_length is the size of the canvas of the scroll bar.

            The visible_length is the size of the visible area of the scroll area.

            The content_length is the size of the content of the scroll area.

            The content_origin is the position of the content within the scroll area. It
            will always be negative or zero.

            The mouse_offset is the offset of the mouse.
        """
        scroll_range = max(content_length - visible_length, 0)
        thumb_position_length = get_thumb_position_and_length(canvas_length, visible_length, content_length, content_origin)
        offset_rel = int(scroll_range * float(mouse_offset) / (canvas_length - thumb_position_length.length))
        return max(min(content_origin - offset_rel, 0), -scroll_range)

    def mouse_position_changed(self, x: int, y: int, modifiers: UserInterface.KeyboardModifiers) -> bool:
        if self.__tracking:
            pos = Geometry.IntPoint(x=x, y=y)
            canvas_size = self.canvas_size
            scroll_area_canvas_size = self.__scroll_area_canvas_item.canvas_size
            if canvas_size and scroll_area_canvas_size:
                scroll_area_content_canvas_size = self.__scroll_area_canvas_item.content_size
                if scroll_area_content_canvas_size:
                    tracking_content_origin = self.__tracking_content_origin
                    if tracking_content_origin and scroll_area_content_canvas_size:
                        if self.__orientation == Orientation.Vertical:
                            mouse_offset_v = pos.y - self.__tracking_start.y
                            visible_height = scroll_area_canvas_size[0]
                            content_height = scroll_area_content_canvas_size[0]
                            new_content_origin_v = self.adjust_content_origin(canvas_size[0], visible_height, content_height, tracking_content_origin[0], mouse_offset_v)
                            new_content_origin = Geometry.IntPoint(x=tracking_content_origin[1], y=new_content_origin_v)
                        else:
                            mouse_offset_h = pos.x - self.__tracking_start.x
                            visible_width = scroll_area_canvas_size[1]
                            content_width = scroll_area_content_canvas_size[1]
                            new_content_origin_h = self.adjust_content_origin(canvas_size[1], visible_width, content_width, tracking_content_origin[1], mouse_offset_h)
                            new_content_origin = Geometry.IntPoint(x=new_content_origin_h, y=tracking_content_origin[0])
                        if self.__scroll_area_canvas_item.update_content_origin(new_content_origin):
                            self.update()
        return super().mouse_position_changed(x, y, modifiers)


def next_focus_chain_item(focus_chain: typing.Sequence[AbstractCanvasItem],
                          focused_item: typing.Optional[AbstractCanvasItem],
                          backwards: bool, wraps: bool) -> typing.Optional[AbstractCanvasItem]:
    """Return the item of the focus chain which follows the focused item, or precedes it when walking backwards.

    When nothing in the chain is focused, the focus starts at the first item of the chain, or at the last one when
    walking backwards.

    Returns None when the focus is already at the end of the chain being walked towards and the chain does not come
    back around to its other end, which means the focus has nowhere to go within this chain and whatever contains it
    should be given the chance to move it instead.
    """
    if not focus_chain:
        return None
    if focused_item not in focus_chain:
        return focus_chain[-1] if backwards else focus_chain[0]
    index = focus_chain.index(focused_item) + (-1 if backwards else 1)
    if wraps:
        index = index % len(focus_chain)
    elif not 0 <= index < len(focus_chain):
        return None
    return focus_chain[index]


class CanvasWidgetSection:

    def draw(self, drawing_context: DrawingContext.DrawingContext, canvas_rect: Geometry.IntRect) -> None:
        raise NotImplementedError()


class CanvasWidgetCanvasItem(LayerCanvasItem):
    """Internal class to represent a composition with a canvas widget."""

    @property
    @abc.abstractmethod
    def canvas_widget(self) -> UserInterface.CanvasWidget: ...

    @property
    @abc.abstractmethod
    def focused_item(self) -> typing.Optional[AbstractCanvasItem]: ...

    @abc.abstractmethod
    def size_changed(self, width: int, height: int) -> None: ...

    @abc.abstractmethod
    def get_section_ref(self) -> CanvasWidgetSection: ...


class ThreadedCanvasItemContentWrapperCanvasItem(CanvasItemComposition):
    """A canvas item that wraps the content of a threaded canvas item.

    This is used as a base container and to forward some calls to the threaded canvas item.
    """

    def __init__(self, threaded_canvas_item: ThreadedCanvasItem) -> None:
        super().__init__()
        self.__threaded_canvas_item = threaded_canvas_item

    def _updated(self) -> None:
        # When the content is updated, we need to trigger an update on the threaded canvas item to ensure that the
        # new content gets rendered.
        self.__threaded_canvas_item.update()

    @property
    def _base_container(self) -> _BaseContainerInterface | None:
        return self

    def show_tool_tip_text(self, text: str, gx: int, gy: int) -> None:
        self.__threaded_canvas_item.show_tool_tip_text(text, gx, gy)

    def hide_tool_tip_text(self) -> None:
        self.__threaded_canvas_item.hide_tool_tip_text()

    def _cursor_shape_changed(self, item: AbstractCanvasItem) -> None:
        self.__threaded_canvas_item.cursor_shape = item.cursor_shape

    def map_to_global(self, p: Geometry.IntPoint) -> Geometry.IntPoint:
        return self.__threaded_canvas_item.map_to_global(p)

    def drag(self, mime_data: UserInterface.MimeData, thumbnail: Bitmap.BitmapOrArray | None = None,
             hot_spot_x: int | None = None, hot_spot_y: int | None = None,
             drag_finished_fn: typing.Callable[[str], None] | None = None) -> None:
        self.__threaded_canvas_item.drag(mime_data, thumbnail, hot_spot_x, hot_spot_y, drag_finished_fn)

    def _request_base_focus(self, focused_item: AbstractCanvasItem | None,
                            p: Geometry.IntPoint | None,
                            modifiers: UserInterface.KeyboardModifiers | None) -> None:
        self.__threaded_canvas_item._request_base_focus(focused_item, p, modifiers)

    def _set_focused_item(self, focused_item: AbstractCanvasItem | None,
                          p: Geometry.IntPoint | None = None,
                          modifiers: UserInterface.KeyboardModifiers | None = None) -> None:
        self.__threaded_canvas_item._set_focused_item(focused_item, p, modifiers)

    def _bypass_request_focus(self) -> None:
        self.__threaded_canvas_item._bypass_request_focus()

    def _release_canvas_item(self, canvas_item: AbstractCanvasItem) -> None:
        self.__threaded_canvas_item._release_canvas_item(canvas_item)

    def _grab_mouse(self, canvas_item: AbstractCanvasItem) -> None:
        self.__threaded_canvas_item._grab_mouse(canvas_item)


class ThreadedCanvasItem(AbstractCanvasItem):
    """A canvas item that wraps another canvas item to do layout and repainting in a thread.

    The wrapped canvas item (the content) will layout and repaint in a thread, producing a drawing context that
    serves as the content of this threaded canvas item. Updates are independent, meaning that requesting an update or
    layout on the content will trigger the thread to produce a new drawing context. When that is finished it will
    then trigger an update on this canvas item using that latest drawing context produced by the thread.
    """

    _executor = concurrent.futures.ThreadPoolExecutor()

    def __init__(self, canvas_item: AbstractCanvasItem) -> None:
        super().__init__()
        self.__cancel = False
        self.__needs_repaint = False  # keep track of repaint requests that arrive during an existing repaint
        self.__layer_drawing_context: DrawingContext.DrawingContext | None = None
        self.__layer_thread_lock = threading.RLock()
        self.__repaint_one_future: concurrent.futures.Future[None] | None = None
        self.__wrapper_canvas_item = ThreadedCanvasItemContentWrapperCanvasItem(self)
        self.__canvas_item = canvas_item
        self.__wrapper_canvas_item.add_canvas_item(self.__canvas_item)
        self.on_will_repaint: typing.Callable[[], None] | None = None
        self.__wrapper_canvas_item.wants_mouse_events = self.__canvas_item.wants_mouse_events
        self.wants_mouse_events = True
        self.__focused_item: AbstractCanvasItem | None = None
        self.__last_focused_item: AbstractCanvasItem | None = None
        self.__key_pressed_item: AbstractCanvasItem | None = None
        self.__key_pressed_key: UserInterface.Key | None = None
        self.__mouse_canvas_item: AbstractCanvasItem | None = None  # not None when the mouse is pressed
        self.__mouse_tracking = False
        self.__mouse_tracking_canvas_item: AbstractCanvasItem | None = None
        self.__request_focus_canvas_item: AbstractCanvasItem | None = None
        self.__request_focus_modifiers: UserInterface.KeyboardModifiers | None = None  # modifiers at the time of mouse press
        self.__drag_tracking = False
        self.__drag_tracking_canvas_item: AbstractCanvasItem | None = None
        self.__in_repaint_layer = False

    def close(self) -> None:
        self._stop_render_behavior()
        self.__wrapper_canvas_item.close()
        super().close()

    def _stop_render_behavior(self) -> None:
        self.__cancel = True  # This is outside the lock to prevent blocking.
        done_event = threading.Event()
        with self.__layer_thread_lock:
            if self.__repaint_one_future:
                def repaint_done(future: concurrent.futures.Future[None]) -> None:
                    done_event.set()

                self.__repaint_one_future.add_done_callback(repaint_done)
            else:
                done_event.set()
        done_event.wait()

    def __repaint_done(self, future: concurrent.futures.Future[None]) -> None:
        with self.__layer_thread_lock:
            self.__repaint_one_future = None
            if self.__needs_repaint:
                self.__queue_repaint()

    def __queue_repaint(self) -> None:
        with self.__layer_thread_lock:
            # this will not launch another repaint layer if one is already running. updates will stack up and
            # be processed at the end of the current update in repaint done.
            if not self.__cancel and not self.__repaint_one_future:
                self.__needs_repaint = False
                self.__repaint_one_future = self.__class__._executor.submit(self.__repaint_layer)
                self.__repaint_one_future.add_done_callback(self.__repaint_done)
            else:
                self.__needs_repaint = True

    def _repaint_finished(self, drawing_context: DrawingContext.DrawingContext) -> None:
        # when the thread finishes the repaint, this method gets called. the normal container update
        # has not been called yet since the repaint wasn't finished until now. this method performs
        # the container update. it does not call the regular update again because that would re-invalidate
        # this canvas item itself and cause another repaint.
        self.__layer_drawing_context = drawing_context
        self._invalidate_composer()
        super()._updated()

    def _updated(self) -> None:
        # thread-safe
        with self.__layer_thread_lock:
            if _threaded_rendering_enabled:
                self.__queue_repaint()
        # normally, this method would mark a pending update and forward the update to the container;
        # however with the layer, since drawing occurs on a thread, this must occur after the thread
        # is finished. if the thread is suppressed (typically during testing), use the regular flow.
        if not _threaded_rendering_enabled:
            # Pass through updates in the thread are suppressed, so that updates actually occur.
            super()._updated()

    def get_composer(self, cache: ComposerCache) -> BaseComposer | None:
        if self.__layer_drawing_context:
            # the thread lays the content out at the origin, so the drawing context is in local coordinates.
            return LocalDrawingContextCanvasItemComposer(self, self.layout_sizing, cache, self.__layer_drawing_context)
        else:
            return EmptyCanvasItemComposer(self, self.layout_sizing, cache)

    def _layout_changed(self) -> None:
        self._updated()

    def __call_will_repaint(self) -> None:
        if callable(self.on_will_repaint):
            self.on_will_repaint()
            # will_repaint may change the canvas item hierarchy, so update the owner of the wrapper canvas item to
            # ensure it is correct for the new hierarchy.
            self.__wrapper_canvas_item._set_owner_thread(self.owner_thread)

    def _repaint_layer_inner(self, drawing_context: DrawingContext.DrawingContext) -> None:
        assert not self.__in_repaint_layer
        self.__in_repaint_layer = True
        try:
            canvas_size = self.canvas_size
            assert canvas_size is not None
            self.__call_will_repaint()
            self.__wrapper_canvas_item.repaint_immediate(drawing_context, canvas_size)
        finally:
            self.__in_repaint_layer = False

    def repaint_immediate(self, drawing_context: DrawingContext.DrawingContext, canvas_size: Geometry.IntSize) -> None:
        self.__call_will_repaint()
        self.__wrapper_canvas_item.repaint_immediate(drawing_context, canvas_size)

    def refresh_layout_immediate(self) -> None:
        # TEST ONLY
        self.__wrapper_canvas_item.refresh_layout_immediate()

    def get_composer_immediate(self, composer_cache: ComposerCache) -> BaseComposer | None:
        self.__call_will_repaint()
        return self.__wrapper_canvas_item.get_composer_immediate(composer_cache)

    def __repaint_layer(self) -> None:
        if not self.__cancel:
            if self._has_layout:
                try:
                    with Process.audit("repaint_layer"):
                        drawing_context = DrawingContext.DrawingContext()
                        self._repaint_layer_inner(drawing_context)
                        if not self.__cancel:
                            # if this is a normal layer that is not top level opaque, then the drawing context
                            # is saved and the container is asked to update after which it will return a composer
                            # with the drawing context. if this is a root layer, then the drawing context is
                            # directly updated to the canvas widget.
                            self._repaint_finished(drawing_context)
                except Exception as e:
                    import traceback
                    logging.debug("CanvasItem Render Error: %s", e)
                    traceback.print_exc()
                    traceback.print_stack()

    def mouse_clicked(self, x: int, y: int, modifiers: UserInterface.KeyboardModifiers) -> bool:
        return self.__mouse_clicked(x, y, modifiers)

    def mouse_double_clicked(self, x: int, y: int, modifiers: UserInterface.KeyboardModifiers) -> bool:
        return self.__mouse_double_clicked(x, y, modifiers)

    def mouse_entered(self) -> bool:
        self.__mouse_entered()
        return True

    def mouse_exited(self) -> bool:
        self.__mouse_exited()
        return True

    def mouse_pressed(self, x: int, y: int, modifiers: UserInterface.KeyboardModifiers) -> bool:
        return self.__mouse_pressed(x, y, modifiers)

    def mouse_released(self, x: int, y: int, modifiers: UserInterface.KeyboardModifiers) -> bool:
        return self.__mouse_released(x, y, modifiers)

    def mouse_position_changed(self, x: int, y: int, modifiers: UserInterface.KeyboardModifiers) -> bool:
        self.__mouse_position_changed(x, y, modifiers)
        return True

    def wheel_changed(self, x: int, y: int, dx: int, dy: int, is_horizontal: bool) -> bool:
        return self.__canvas_item.wheel_changed(x, y, dx, dy, is_horizontal)

    def context_menu_event(self, x: int, y: int, gx: int, gy: int) -> bool:
        return self.__context_menu_event(x, y, gx, gy)

    def key_pressed(self, key: UserInterface.Key) -> bool:
        return self.__key_pressed(key)

    def key_released(self, key: UserInterface.Key) -> bool:
        return self.__key_released(key)

    def wants_drag_event(self, mime_data: UserInterface.MimeData, x: int, y: int) -> bool:
        return self.__canvas_item.wants_drag_event(mime_data, x, y)

    def drag_enter(self, mime_data: UserInterface.MimeData) -> str:
        return self.__drag_enter(mime_data)

    def drag_leave(self) -> str:
        return self.__drag_leave()

    def drag_move(self, mime_data: UserInterface.MimeData, x: int, y: int) -> str:
        return self.__drag_move(mime_data, x, y)

    def drop(self, mime_data: UserInterface.MimeData, x: int, y: int) -> str:
        return self.__drop(mime_data, x, y)

    def handle_tool_tip(self, x: int, y: int, gx: int, gy: int) -> bool:
        return self.__handle_tool_tip(x, y, gx, gy)

    def _dispatch_any(self, method: str, *args: typing.Any, **kwargs: typing.Any) -> bool:
        return self.__dispatch_any(method, *args, **kwargs)

    def _can_dispatch_any(self, method: str) -> bool:
        return self.__can_dispatch_any(method)

    def _get_menu_item_state(self, command_id: str) -> UserInterface.MenuItemState | None:
        return self.__get_menu_item_state(command_id)

    def _get_action(self, command_id: str) -> Window.BoundAction | None:
        return self.__get_action(command_id)

    def __mouse_entered(self) -> None:
        self.__mouse_tracking = True

    def __mouse_exited(self) -> None:
        if self.__mouse_tracking_canvas_item:
            self.__mouse_tracking_canvas_item.mouse_exited()
        self.__mouse_tracking = False
        self.__mouse_tracking_canvas_item = None
        self.cursor_shape = None
        self.tool_tip = None

    def __mouse_canvas_item_at_point(self, x: int, y: int) -> AbstractCanvasItem | None:
        if self.__mouse_canvas_item:
            return self.__mouse_canvas_item
        canvas_items = self.__wrapper_canvas_item.canvas_items_at_point(x, y)
        for canvas_item in canvas_items:
            if canvas_item.wants_mouse_events:
                return canvas_item
        return None

    def __mouse_clicked(self, x: int, y: int, modifiers: UserInterface.KeyboardModifiers) -> bool:
        canvas_item = self.__mouse_canvas_item_at_point(x, y)
        if canvas_item:
            canvas_item_point = self.__wrapper_canvas_item.map_to_canvas_item(Geometry.IntPoint(y=y, x=x), canvas_item)
            return canvas_item.mouse_clicked(canvas_item_point.x, canvas_item_point.y, modifiers)
        return False

    def __mouse_double_clicked(self, x: int, y: int, modifiers: UserInterface.KeyboardModifiers) -> bool:
        canvas_item = self.__mouse_canvas_item_at_point(x, y)
        if canvas_item:
            self.__request_focus(canvas_item, Geometry.IntPoint(x=x, y=y), modifiers)
            canvas_item_point = self.__wrapper_canvas_item.map_to_canvas_item(Geometry.IntPoint(y=y, x=x), canvas_item)
            # unlike mouse_pressed, a double click does not automatically grab the mouse -- see
            # AbstractCanvasItem.grab_mouse for when canvas_item.mouse_double_clicked should call it.
            return canvas_item.mouse_double_clicked(canvas_item_point.x, canvas_item_point.y, modifiers)
        return False

    def _grab_mouse(self, canvas_item: AbstractCanvasItem) -> None:
        self.__mouse_canvas_item = canvas_item

    def __mouse_pressed(self, x: int, y: int, modifiers: UserInterface.KeyboardModifiers) -> bool:
        self.__mouse_position_changed(x, y, modifiers)
        if not self.__mouse_tracking_canvas_item:
            self.__mouse_tracking_canvas_item = self.__mouse_canvas_item_at_point(x, y)
            if self.__mouse_tracking_canvas_item:
                self.__mouse_tracking_canvas_item.mouse_entered()
                self.cursor_shape = self.__mouse_tracking_canvas_item.cursor_shape
                self.tool_tip = self.__mouse_tracking_canvas_item.tool_tip
        if mouse_tracking_canvas_item := self.__mouse_tracking_canvas_item:
            self.__mouse_canvas_item = mouse_tracking_canvas_item
            canvas_item_point = self.__wrapper_canvas_item.map_to_canvas_item(Geometry.IntPoint(y=y, x=x), mouse_tracking_canvas_item)
            self.__request_focus_canvas_item = self.__mouse_canvas_item
            self.__request_focus_modifiers = modifiers
            return self.__mouse_canvas_item.mouse_pressed(canvas_item_point.x, canvas_item_point.y, modifiers)
        return False

    def __mouse_released(self, x: int, y: int, modifiers: UserInterface.KeyboardModifiers) -> bool:
        result = False
        if self.__mouse_canvas_item:
            if self.__request_focus_canvas_item:
                # pass the modifiers at the time of the mouse press to request focus. this avoids issues where
                # the user clicks to start a drag operation such as creating a rectangle and then holds shift
                # to modify that drag operation, i.e. shift to make rectangle square. if this code is reached,
                # it means no tool has claimed the mouse released operation and so focus should be requested, but
                # the request focus should only utilize the modifiers down at the start of the operation.
                assert self.__request_focus_modifiers is not None  # this is the result of a mouse click, so should always be set
                self.__request_focus(self.__request_focus_canvas_item, Geometry.IntPoint(x=x, y=y), self.__request_focus_modifiers)
                self.__request_focus_canvas_item = None
            canvas_item_point = self.__wrapper_canvas_item.map_to_canvas_item(Geometry.IntPoint(y=y, x=x), self.__mouse_canvas_item)
            result = self.__mouse_canvas_item.mouse_released(canvas_item_point.x, canvas_item_point.y, modifiers)
            self.__mouse_canvas_item = None
            self.__mouse_position_changed(x, y, modifiers)
        return result

    def __mouse_position_changed(self, x: int, y: int, modifiers: UserInterface.KeyboardModifiers) -> None:
        if not self.__mouse_tracking:
            # handle case where mouse is suddenly within this canvas item but it never entered. this can happen when
            # the user activates the application.
            self.mouse_entered()
        if self.__mouse_tracking and not self.__mouse_tracking_canvas_item:
            # find the existing canvas item that is or wants to track the mouse. if it's new, call entered and update
            # the cursor.
            self.__mouse_tracking_canvas_item = self.__mouse_canvas_item_at_point(x, y)
            if self.__mouse_tracking_canvas_item:
                self.__mouse_tracking_canvas_item.mouse_entered()
                self.cursor_shape = self.__mouse_tracking_canvas_item.cursor_shape
                self.tool_tip = self.__mouse_tracking_canvas_item.tool_tip
        new_mouse_canvas_item = self.__mouse_canvas_item_at_point(x, y)
        if self.__mouse_tracking_canvas_item != new_mouse_canvas_item:
            # if the mouse tracking canvas item changes, exit the old one and enter the new one.
            if self.__mouse_tracking_canvas_item:
                # there may be a case where the mouse has moved outside the canvas item and the canvas
                # item has also been closed. for instance, context menu item which closes the canvas item.
                # so double check whether the mouse tracking canvas item is still in the hierarchy by checking
                # its container. only call mouse exited if the item is still in the hierarchy.
                if self.__mouse_tracking_canvas_item.container:
                    self.__mouse_tracking_canvas_item.mouse_exited()
                self.cursor_shape = None
                self.tool_tip = None
            self.__mouse_tracking_canvas_item = new_mouse_canvas_item
            if self.__mouse_tracking_canvas_item:
                self.__mouse_tracking_canvas_item.mouse_entered()
                self.cursor_shape = self.__mouse_tracking_canvas_item.cursor_shape
                self.tool_tip = self.__mouse_tracking_canvas_item.tool_tip
        # finally, send out the actual position changed message to the (possibly new) current mouse tracking canvas
        # item. also make note of the last time the cursor changed for tool tip tracking.
        if self.__mouse_tracking_canvas_item:
            canvas_item_point = self.__wrapper_canvas_item.map_to_canvas_item(Geometry.IntPoint(y=y, x=x), self.__mouse_tracking_canvas_item)
            self.__mouse_tracking_canvas_item.mouse_position_changed(canvas_item_point.x, canvas_item_point.y, modifiers)

    def __context_menu_event(self, x: int, y: int, gx: int, gy: int) -> bool:
        canvas_items = self.__wrapper_canvas_item.canvas_items_at_point(x, y)
        for canvas_item in canvas_items:
            canvas_item_point = self.__wrapper_canvas_item.map_to_canvas_item(Geometry.IntPoint(y=y, x=x), canvas_item)
            if canvas_item.context_menu_event(canvas_item_point.x, canvas_item_point.y, gx, gy):
                return True
        return False

    def _bypass_request_focus(self) -> None:
        self.__request_focus_canvas_item = None

    def _release_canvas_item(self, canvas_item: AbstractCanvasItem) -> None:
        if self.__focused_item is canvas_item:
            self.__focused_item = None
        if self.__last_focused_item is canvas_item:
            self.__last_focused_item = None
        if self.__mouse_canvas_item is canvas_item:
            self.__mouse_canvas_item = None
        if self.__mouse_tracking_canvas_item is canvas_item:
            self.__mouse_tracking_canvas_item = None
        if self.__request_focus_canvas_item is canvas_item:
            self.__request_focus_canvas_item = None

    def __request_focus(self, canvas_item: AbstractCanvasItem, p: Geometry.IntPoint, modifiers: UserInterface.KeyboardModifiers) -> None:
        canvas_item_: AbstractCanvasItem | None = canvas_item
        while canvas_item_:
            if canvas_item_.focusable:
                # an item which does not take the focus when it is clicked leaves the focus where it is: the click
                # operates the control, and moving the focus would take it away from wherever the user was working.
                if canvas_item_.takes_focus_on_click:
                    canvas_item_._request_focus(p, modifiers)
                break
            canvas_item_ = canvas_item_.container

    def _request_base_focus(self, canvas_item: AbstractCanvasItem | None, p: Geometry.IntPoint | None, modifiers: UserInterface.KeyboardModifiers | None) -> None:
        if canvas_item is not None and p is not None and modifiers is not None:
            self._set_focused_item(canvas_item, p, modifiers)
            # use _request_focus (not the public request_focus) since this threaded canvas item is
            # itself a focus scope boundary (it forwards focus to/from its content wrapper's own
            # local focused item tracking) and must become the base container's focused item
            # directly, regardless of whether it is itself marked focusable.
            self._request_focus()

    @property
    def focused_item(self) -> AbstractCanvasItem | None:
        """Return the focused canvas item or None."""
        return self.__focused_item

    def _set_focused_item(self, focused_item: AbstractCanvasItem | None, p: Geometry.IntPoint | None = None, modifiers: UserInterface.KeyboardModifiers | None = None) -> None:
        """Set the canvas focused item.

        This will also update the focused property of both old item (if any) and new item (if any).
        """
        if not modifiers or not modifiers.any_modifier:
            if focused_item != self.__focused_item:
                # send the un-focused message to the old focused item
                if self.__focused_item:
                    self.__focused_item._set_focused(False)
                # if the focus changes while a key is pressed, release the key
                if self.__key_pressed_item:
                    assert self.__key_pressed_key
                    self.__key_pressed_item.key_released(self.__key_pressed_key)
                    self.__key_pressed_item = None
                    self.__key_pressed_key = None
                # update the focused item
                self.__focused_item = focused_item
                # send the focused message to the new focused item
                if self.__focused_item:
                    self.__focused_item._set_focused(True)
            if self.__focused_item:
                self.__last_focused_item = self.__focused_item
        elif focused_item:
            focused_item.adjust_secondary_focus(p or Geometry.IntPoint(), modifiers)

    def _focus_chain(self) -> typing.Sequence[AbstractCanvasItem]:
        # this item is a focus scope boundary: it takes the focus on behalf of its content and then passes it on to
        # the item within, so it, and not that item, is the single stop the chain outside sees. walking its content
        # is its own business, and the content is held in the wrapper rather than as a child of this item.
        return [self] if self.__wrapper_canvas_item._focus_chain() else list()

    def _set_focused(self, focused: bool) -> None:
        """Called when focus changes."""
        if focused and not self.focused_item:
            # as in the root canvas item, the focus can arrive without saying which item is to have it, by tabbing
            # into the widget. the item focused last time is the one to return to, and the first item which can take
            # the focus is the one to start with.
            self._set_focused_item(self.__last_focused_item or self.__wrapper_canvas_item._first_focusable_item())
        elif not focused and self.focused_item:
            self._set_focused_item(None)
        super()._set_focused(focused)

    def __key_pressed(self, key: UserInterface.Key) -> bool:
        focused_item = self.focused_item
        if focused_item:
            # save the key pressed item and key so that we can release the key if focus changes while the key is down
            self.__key_pressed_item = focused_item
            self.__key_pressed_key = key
            if self.__key_pressed_item.key_pressed(key):
                return True
        # the content of this item is a focus chain of its own; the focus leaves it by leaving the key unhandled,
        # which lets the chain containing this item move the focus past it.
        return self.__move_focus(key)

    def __move_focus(self, key: UserInterface.Key) -> bool:
        if key.is_tab or key.is_backtab:
            next_focused_item = next_focus_chain_item(self.__wrapper_canvas_item._focus_chain(), self.focused_item,
                                                     key.is_backtab, False)
            if next_focused_item:
                self._set_focused_item(next_focused_item)
                return True
        return False

    def __key_released(self, key: UserInterface.Key) -> bool:
        result = False
        if self.__key_pressed_item:
            # the key pressed and the focus item should match here, but count on the rest of the logic to keep
            # key_pressed_item in sync with the focused item.
            result = self.__key_pressed_item.key_released(key)
            self.__key_pressed_item = None
            self.__key_pressed_key = None
        return result

    def __handle_tool_tip(self, x: int, y: int, gx: int, gy: int) -> bool:
        canvas_items = self.__wrapper_canvas_item.canvas_items_at_point(x, y)
        for canvas_item in reversed(canvas_items):
            if canvas_item != self:
                canvas_item_point = self.__wrapper_canvas_item.map_to_canvas_item(Geometry.IntPoint(y=y, x=x), canvas_item)
                if canvas_item.handle_tool_tip(canvas_item_point.x, canvas_item_point.y, gx, gy):
                    return True
        return False

    def __dispatch_any(self, method: str, *args: typing.Any, **kwargs: typing.Any) -> bool:
        focused_item = self.focused_item
        if focused_item:
            return focused_item._dispatch_any(method, *args, **kwargs)
        return False

    def __can_dispatch_any(self, method: str) -> bool:
        focused_item = self.focused_item
        if focused_item:
            return focused_item._can_dispatch_any(method)
        return False

    def __get_menu_item_state(self, command_id: str) -> UserInterface.MenuItemState | None:
        focused_item = self.focused_item
        if focused_item:
            menu_item_state = focused_item._get_menu_item_state(command_id)
            if menu_item_state:
                return menu_item_state
        return None

    def __get_action(self, command_id: str) -> Window.BoundAction | None:
        focused_item = self.focused_item
        if focused_item:
            return focused_item._get_action(command_id)
        return None

    def __drag_enter(self, mime_data: UserInterface.MimeData) -> str:
        self.__drag_tracking = True
        return "accept"

    def __drag_leave(self) -> str:
        if self.__drag_tracking_canvas_item:
            self.__drag_tracking_canvas_item.drag_leave()
        self.__drag_tracking = False
        self.__drag_tracking_canvas_item = None
        return "accept"

    def __drag_canvas_item_at_point(self, x: int, y: int, mime_data: UserInterface.MimeData) -> AbstractCanvasItem | None:
        canvas_items = self.__wrapper_canvas_item.canvas_items_at_point(x, y)
        for canvas_item in canvas_items:
            if canvas_item.wants_drag_event(mime_data, x, y):
                return canvas_item
        return None

    def __drag_move(self, mime_data: UserInterface.MimeData, x: int, y: int) -> str:
        response = "ignore"
        if self.__drag_tracking and not self.__drag_tracking_canvas_item:
            self.__drag_tracking_canvas_item = self.__drag_canvas_item_at_point(x, y, mime_data)
            if self.__drag_tracking_canvas_item:
                self.__drag_tracking_canvas_item.drag_enter(mime_data)
        new_drag_canvas_item = self.__drag_canvas_item_at_point(x, y, mime_data)
        if self.__drag_tracking_canvas_item != new_drag_canvas_item:
            if self.__drag_tracking_canvas_item:
                self.__drag_tracking_canvas_item.drag_leave()
            self.__drag_tracking_canvas_item = new_drag_canvas_item
            if self.__drag_tracking_canvas_item:
                self.__drag_tracking_canvas_item.drag_enter(mime_data)
        if self.__drag_tracking_canvas_item:
            canvas_item_point = self.__wrapper_canvas_item.map_to_canvas_item(Geometry.IntPoint(y=y, x=x), self.__drag_tracking_canvas_item)
            # the return value for drag_move is broken. for backwards compatibility, ignore it and always return
            # 'accept' if at this point since the check for wanting drag events already returned a positive result in
            # '__drag_canvas_item_at_point'. this approach gives 'drag_move' a chance to do something keeps the
            # decision about whether to 'accept' or 'ignore' here. that decision affects whether the cursor shows a
            # drop cursor or not. this goes along with changes to drag event handling in nionui-tool 5.1.4,
            # but this change is backwards compatible with older nionui-tool.
            self.__drag_tracking_canvas_item.drag_move(mime_data, canvas_item_point.x, canvas_item_point.y)
            response = "accept"
        return response

    def __drop(self, mime_data: UserInterface.MimeData, x: int, y: int) -> str:
        response = "ignore"
        if self.__drag_tracking_canvas_item:
            canvas_item_point = self.__wrapper_canvas_item.map_to_canvas_item(Geometry.IntPoint(y=y, x=x), self.__drag_tracking_canvas_item)
            response = self.__drag_tracking_canvas_item.drop(mime_data, canvas_item_point.x, canvas_item_point.y)
        self.__drag_leave()
        return response


RootLayoutRender = "root"


class RootCanvasItem(CanvasWidgetCanvasItem):
    """A root layer to interface to the widget world.

    The root canvas item acts as a bridge between the higher level ui widget and a canvas hierarchy. It connects size
    notifications, mouse activity, keyboard activity, focus activity, and drag and drop actions to the canvas item.

    The root canvas item provides a canvas_widget property which is the canvas widget associated with this root item.

    The root canvas may be focusable or not. There are two focus states that this root canvas item handles: the widget
    focus and the canvas item focus. The widget focus comes from the enclosing widget. If this root canvas item has a
    widget focus, then it can also have a canvas item focus to specify which specific canvas item is the focus in this
    root canvas item's hierarchy.
    """

    next_section_id = 0

    def __init__(self, canvas_widget: UserInterface.CanvasWidget, **kwargs: typing.Any) -> None:
        super().__init__()
        self.__canvas_widget = canvas_widget
        self.__canvas_widget.on_size_changed = self.size_changed
        self.__canvas_widget.on_mouse_clicked = self.__mouse_clicked
        self.__canvas_widget.on_mouse_double_clicked = self.__mouse_double_clicked
        self.__canvas_widget.on_mouse_entered = self.__mouse_entered
        self.__canvas_widget.on_mouse_exited = self.__mouse_exited
        self.__canvas_widget.on_mouse_pressed = self.__mouse_pressed
        self.__canvas_widget.on_mouse_released = self.__mouse_released
        self.__canvas_widget.on_mouse_position_changed = self.__mouse_position_changed
        self.__canvas_widget.on_wheel_changed = self.wheel_changed
        self.__canvas_widget.on_context_menu_event = self.__context_menu_event
        self.__canvas_widget.on_key_pressed = self.__key_pressed
        self.__canvas_widget.on_key_released = self.__key_released
        self.__canvas_widget.on_focus_changed = self.__focus_changed
        self.__canvas_widget.on_drag_enter = self.__drag_enter
        self.__canvas_widget.on_drag_leave = self.__drag_leave
        self.__canvas_widget.on_drag_move = self.__drag_move
        self.__canvas_widget.on_drop = self.__drop
        self.__canvas_widget.on_tool_tip = self.handle_tool_tip
        self.__canvas_widget.on_pan_gesture = self.pan_gesture
        self.__canvas_widget.on_dispatch_any = self.__dispatch_any
        self.__canvas_widget.on_can_dispatch_any = self.__can_dispatch_any
        self.__canvas_widget.on_get_menu_item_state = self.__get_menu_item_state
        self.__canvas_widget.on_get_action = self.__get_action
        setattr(self.__canvas_widget, "_root_canvas_item", weakref.ref(self))  # for debugging
        self.__drawing_context_updated = False
        self.__interaction_count = 0
        # whether the focus comes back around to the first item of this hierarchy when it moves past the last one.
        # a canvas widget drawing only part of a window hands the focus on to whatever is drawn beside it, by
        # leaving the key unhandled; one drawing an entire window has nothing to hand it to and so comes around.
        self.focus_chain_wraps = False
        self.__focused_item: typing.Optional[AbstractCanvasItem] = None
        self.__last_focused_item: typing.Optional[AbstractCanvasItem] = None
        self.__key_pressed_item: typing.Optional[AbstractCanvasItem] = None
        self.__key_pressed_key: typing.Optional[UserInterface.Key] = None
        self.__mouse_canvas_item: typing.Optional[AbstractCanvasItem] = None  # not None when the mouse is pressed
        self.__mouse_tracking = False
        self.__mouse_tracking_canvas_item: typing.Optional[AbstractCanvasItem] = None
        self.__request_focus_canvas_item: typing.Optional[AbstractCanvasItem] = None
        self.__request_focus_modifiers: typing.Optional[UserInterface.KeyboardModifiers] = None  # modifiers at the time of mouse press
        self.__drag_tracking = False
        self.__drag_tracking_canvas_item: typing.Optional[AbstractCanvasItem] = None
        self._set_canvas_origin(Geometry.IntPoint())

    def close(self) -> None:
        # shut down the repaint thread first
        self._stop_render_behavior()  # call first so that it doesn't use canvas widget
        self.__mouse_tracking_canvas_item = None
        self.__drag_tracking_canvas_item = None
        self.__focused_item = None
        self.__last_focused_item = None
        self.__key_pressed_item = None
        self.__key_pressed_key = None
        self.__canvas_widget.on_size_changed = None
        self.__canvas_widget.on_mouse_clicked = None
        self.__canvas_widget.on_mouse_double_clicked = None
        self.__canvas_widget.on_mouse_entered = None
        self.__canvas_widget.on_mouse_exited = None
        self.__canvas_widget.on_mouse_pressed = None
        self.__canvas_widget.on_mouse_released = None
        self.__canvas_widget.on_mouse_position_changed = None
        self.__canvas_widget.on_wheel_changed = None
        self.__canvas_widget.on_context_menu_event = None
        self.__canvas_widget.on_key_pressed = None
        self.__canvas_widget.on_key_released = None
        self.__canvas_widget.on_focus_changed = None
        self.__canvas_widget.on_drag_enter = None
        self.__canvas_widget.on_drag_leave = None
        self.__canvas_widget.on_drag_move = None
        self.__canvas_widget.on_drop = None
        self.__canvas_widget.on_tool_tip = None
        self.__canvas_widget.on_pan_gesture = None
        super().close()
        # culling will require the canvas widget; clear it here (after close) so that it is availahle.
        self.__canvas_widget = typing.cast(typing.Any, None)

    def get_composer(self, cache: ComposerCache) -> typing.Optional[BaseComposer]:
        # layer overrides this; need to override here to implement it as it would be implemented in the parent class
        # of the layer.
        return self._get_composer_inner(cache)

    def _update_layout_from_composer(self, canvas_bounds: Geometry.IntRect) -> None:
        # for the root canvas item, the size is determined from the canvas widget. a race condition can occur when
        # the canvas widget changes size and triggers a layout and then during layout another size change occurs.
        # when the layout finishes, it will call this method and normally update the size of the canvas item,
        # overriding the second size change. to avoid this, we do not update the size from the composer.
        # for backwards compatibility with tests, also override the test-only methods below and explicitly
        # call the super method that has been bypassed here.
        pass

    def update_layout(self, canvas_origin: typing.Optional[Geometry.IntPoint], canvas_size: typing.Optional[Geometry.IntSize]) -> None:
        # TEST ONLY
        canvas_rect = Geometry.IntRect(canvas_origin or (0, 0), canvas_size or (0, 0))
        self.update_layout_using_composer(canvas_rect)
        super()._update_layout_from_composer(canvas_rect)

    def update_layout_using_composer_immediate(self, canvas_rect: Geometry.IntRect) -> None:
        # TEST ONLY
        super().update_layout_using_composer_immediate(canvas_rect)
        super()._update_layout_from_composer(canvas_rect)

    def _repaint_layer_inner(self, drawing_context: DrawingContext.DrawingContext) -> None:
        # layer introduces this; need to override here so that root items use regular repaint and not the non-root
        # layer painting. items under non-root layer have layout specific to the layer, but root children can use
        # regular layout.
        super()._repaint(drawing_context)

    def _repaint_finished(self, drawing_context: DrawingContext.DrawingContext) -> None:
        self.__canvas_widget.draw(drawing_context)

    def get_section_ref(self) -> CanvasWidgetSection:
        """Return a section ref object for direct top level drawing.

        The section can be removed for efficiency by eliminating all references to the section ref.
        """

        class RootCanvasWidgetSection(CanvasWidgetSection):
            def __init__(self, root_canvas_item: RootCanvasItem, section_id: int) -> None:
                self.__root_canvas_item_ref = weakref.ref(root_canvas_item)
                self._section_id = section_id

                def finalize(root_canvas_item_ref: weakref.ReferenceType[RootCanvasItem]) -> None:
                    root_canvas_item = root_canvas_item_ref()
                    if root_canvas_item:
                        root_canvas_item.canvas_widget.remove_section(section_id)

                weakref.finalize(self, finalize, self.__root_canvas_item_ref)

            def draw(self, drawing_context: DrawingContext.DrawingContext, canvas_rect: Geometry.IntRect) -> None:
                root_canvas_item = self.__root_canvas_item_ref()
                if root_canvas_item:
                    root_canvas_item.canvas_widget.draw_section(self._section_id, drawing_context, canvas_rect)

        RootCanvasItem.next_section_id += 1

        return RootCanvasWidgetSection(self, RootCanvasItem.next_section_id)

    @property
    def _base_container(self) -> _BaseContainerInterface | None:
        return self

    @property
    def canvas_widget(self) -> UserInterface.CanvasWidget:
        """ Return the canvas widget. """
        return self.__canvas_widget

    def map_to_global(self, p: Geometry.IntPoint) -> Geometry.IntPoint:
        return self.__canvas_widget.map_to_global(p)

    @property
    def focusable(self) -> bool:
        """ Return whether the canvas widget is focusable. """
        return self.canvas_widget.focusable

    @focusable.setter
    def focusable(self, focusable: bool) -> None:
        """ Set whether the canvas widget is focusable. """
        self.canvas_widget.focusable = focusable

    def size_changed(self, width: int, height: int) -> None:
        """ Called when size changes. """
        if width > 0 and height > 0:
            self._set_canvas_origin(Geometry.IntPoint())
            self._set_canvas_size(Geometry.IntSize(height=height, width=width))

    @property
    def focused_item(self) -> typing.Optional[AbstractCanvasItem]:
        """
            Return the canvas focused item. May return None.

            The focused item is either this item itself or one of its
            children.
        """
        return self.__focused_item

    def _set_focused_item(self, focused_item: typing.Optional[AbstractCanvasItem], p: typing.Optional[Geometry.IntPoint] = None, modifiers: typing.Optional[UserInterface.KeyboardModifiers] = None) -> None:
        """ Set the canvas focused item. This will also update the focused property of both old item (if any) and new item (if any). """
        if not modifiers or not modifiers.any_modifier:
            if focused_item != self.__focused_item:
                # send the un-focused message to the old focused item
                if self.__focused_item:
                    self.__focused_item._set_focused(False)
                # if the focus changes while a key is pressed, release the key
                if self.__key_pressed_item:
                    assert self.__key_pressed_key
                    self.__key_pressed_item.key_released(self.__key_pressed_key)
                    self.__key_pressed_item = None
                    self.__key_pressed_key = None
                # update the focused item
                self.__focused_item = focused_item
                # send the focused message to the new focused item
                if self.__focused_item:
                    self.__focused_item._set_focused(True)
            if self.__focused_item:
                self.__last_focused_item = self.__focused_item
        elif focused_item:
            focused_item.adjust_secondary_focus(p or Geometry.IntPoint(), modifiers)

    def __focus_changed(self, focused: bool) -> None:
        """ Called when widget focus changes. """
        if focused and not self.focused_item:
            # the widget can be given the focus without saying which item is to have it, by tabbing into it. the
            # item focused last time is the one to return to, but a widget which has not been focused before has
            # none, and leaving the focus on the widget alone would send the keys nowhere and report nothing.
            self._set_focused_item(self.__last_focused_item or self._first_focusable_item())
        elif not focused and self.focused_item:
            self._set_focused_item(None)

    def _request_base_focus(self, focused_item: AbstractCanvasItem | None, p: Geometry.IntPoint | None, modifiers: UserInterface.KeyboardModifiers | None) -> None:
        """Requests that the base widget gets focus.

        The focus is external focus, different from the focus within the canvas system.

        If the canvas widget is already focused, this simply sets the focused item
        to be the requested one. Otherwise, the widget has to request focus. When
        it receives focus, a __focus_changed from the widget which will restore the
        last focused item to be the new focused canvas item.
        """
        if self.__canvas_widget.focused:
            self._set_focused_item(focused_item, p, modifiers)
        else:
            self._set_focused_item(None, p, modifiers)
            self.__last_focused_item = focused_item
            self.__canvas_widget.focused = True  # this will trigger focus changed to set the focus

    def wheel_changed(self, x: int, y: int, dx: int, dy: int, is_horizontal: bool) -> bool:
        # always give the mouse canvas item priority (for tracking outside bounds)
        canvas_items = self.canvas_items_at_point(x, y)
        for canvas_item in reversed(canvas_items):
            if canvas_item != self:
                canvas_item_point = self.map_to_canvas_item(Geometry.IntPoint(y=y, x=x), canvas_item)
                if canvas_item.wheel_changed(canvas_item_point.x, canvas_item_point.y, dx, dy, is_horizontal):
                    return True
        return False

    def handle_tool_tip(self, x: int, y: int, gx: int, gy: int) -> bool:
        canvas_items = self.canvas_items_at_point(x, y)
        for canvas_item in reversed(canvas_items):
            if canvas_item != self:
                canvas_item_point = self.map_to_canvas_item(Geometry.IntPoint(y=y, x=x), canvas_item)
                if canvas_item.handle_tool_tip(canvas_item_point.x, canvas_item_point.y, gx, gy):
                    return True
        return False

    def __dispatch_any(self, method: str, *args: typing.Any, **kwargs: typing.Any) -> bool:
        focused_item = self.focused_item
        if focused_item:
            return focused_item._dispatch_any(method, *args, **kwargs)
        return False

    def __can_dispatch_any(self, method: str) -> bool:
        focused_item = self.focused_item
        if focused_item:
            return focused_item._can_dispatch_any(method)
        return False

    def __get_menu_item_state(self, command_id: str) -> typing.Optional[UserInterface.MenuItemState]:
        focused_item = self.focused_item
        if focused_item:
            menu_item_state = focused_item._get_menu_item_state(command_id)
            if menu_item_state:
                return menu_item_state
        return None

    def __get_action(self, command_id: str) -> Window.BoundAction | None:
        focused_item = self.focused_item
        if focused_item:
            return focused_item._get_action(command_id)
        return None

    def _cursor_shape_changed(self, item: AbstractCanvasItem) -> None:
        if item == self.__mouse_tracking_canvas_item and self.__mouse_tracking_canvas_item:
            self.__canvas_widget.set_cursor_shape(self.__mouse_tracking_canvas_item.cursor_shape)

    def _restore_cursor_shape(self) -> None:
        # if self.__mouse_tracking_canvas_item:
        #     self.__canvas_widget.set_cursor_shape(self.__mouse_tracking_canvas_item.cursor_shape)
        # else:
        self.__canvas_widget.set_cursor_shape(None)

    def __mouse_entered(self) -> None:
        self.__mouse_tracking = True

    def __mouse_exited(self) -> None:
        if self.__mouse_tracking_canvas_item:
            self.__mouse_tracking_canvas_item.mouse_exited()
        self.__mouse_tracking = False
        self.__mouse_tracking_canvas_item = None
        self.__canvas_widget.set_cursor_shape(None)
        self.__canvas_widget.tool_tip = None

    def __mouse_canvas_item_at_point(self, x: int, y: int) -> typing.Optional[AbstractCanvasItem]:
        if self.__mouse_canvas_item:
            return self.__mouse_canvas_item
        canvas_items = self.canvas_items_at_point(x, y)
        for canvas_item in canvas_items:
            if canvas_item.wants_mouse_events:
                return canvas_item
        return None

    def __request_focus(self, canvas_item: AbstractCanvasItem, p: Geometry.IntPoint, modifiers: UserInterface.KeyboardModifiers) -> None:
        canvas_item_: typing.Optional[AbstractCanvasItem] = canvas_item
        while canvas_item_:
            if canvas_item_.focusable:
                # an item which does not take the focus when it is clicked leaves the focus where it is: the click
                # operates the control, and moving the focus would take it away from wherever the user was working.
                if canvas_item_.takes_focus_on_click:
                    canvas_item_._request_focus(p, modifiers)
                break
            canvas_item_ = canvas_item_.container

    def __mouse_clicked(self, x: int, y: int, modifiers: UserInterface.KeyboardModifiers) -> bool:
        canvas_item = self.__mouse_canvas_item_at_point(x, y)
        if canvas_item:
            canvas_item_point = self.map_to_canvas_item(Geometry.IntPoint(y=y, x=x), canvas_item)
            return canvas_item.mouse_clicked(canvas_item_point.x, canvas_item_point.y, modifiers)
        return False

    def __mouse_double_clicked(self, x: int, y: int, modifiers: UserInterface.KeyboardModifiers) -> bool:
        canvas_item = self.__mouse_canvas_item_at_point(x, y)
        if canvas_item:
            self.__request_focus(canvas_item, Geometry.IntPoint(x=x, y=y), modifiers)
            canvas_item_point = self.map_to_canvas_item(Geometry.IntPoint(y=y, x=x), canvas_item)
            # unlike mouse_pressed, a double click does not automatically grab the mouse -- see
            # AbstractCanvasItem.grab_mouse for when canvas_item.mouse_double_clicked should call it.
            return canvas_item.mouse_double_clicked(canvas_item_point.x, canvas_item_point.y, modifiers)
        return False

    def _grab_mouse(self, canvas_item: AbstractCanvasItem) -> None:
        self.__mouse_canvas_item = canvas_item

    def __mouse_pressed(self, x: int, y: int, modifiers: UserInterface.KeyboardModifiers) -> bool:
        self.__mouse_position_changed(x, y, modifiers)
        if not self.__mouse_tracking_canvas_item:
            self.__mouse_tracking_canvas_item = self.__mouse_canvas_item_at_point(x, y)
            if self.__mouse_tracking_canvas_item:
                self.__mouse_tracking_canvas_item.mouse_entered()
                self.__canvas_widget.set_cursor_shape(self.__mouse_tracking_canvas_item.cursor_shape)
                self.__canvas_widget.tool_tip = self.__mouse_tracking_canvas_item.tool_tip
        if self.__mouse_tracking_canvas_item:
            self.__mouse_canvas_item = self.__mouse_tracking_canvas_item
            canvas_item_point = self.map_to_canvas_item(Geometry.IntPoint(y=y, x=x), self.__mouse_canvas_item)
            self.__request_focus_canvas_item = self.__mouse_canvas_item
            self.__request_focus_modifiers = modifiers
            return self.__mouse_canvas_item.mouse_pressed(canvas_item_point.x, canvas_item_point.y, modifiers)
        return False

    def __mouse_released(self, x: int, y: int, modifiers: UserInterface.KeyboardModifiers) -> bool:
        result = False
        if self.__mouse_canvas_item:
            if self.__request_focus_canvas_item:
                # pass the modifiers at the time of the mouse press to request focus. this avoids issues where
                # the user clicks to start a drag operation such as creating a rectangle and then holds shift
                # to modify that drag operation, i.e. shift to make rectangle square. if this code is reached,
                # it means no tool has claimed the mouse released operation and so focus should be requested, but
                # the request focus should only utilize the modifiers down at the start of the operation.
                assert self.__request_focus_modifiers  # this is the result of a mouse click, so should always be set
                self.__request_focus(self.__request_focus_canvas_item, Geometry.IntPoint(x=x, y=y), self.__request_focus_modifiers)
                self.__request_focus_canvas_item = None
            canvas_item_point = self.map_to_canvas_item(Geometry.IntPoint(y=y, x=x), self.__mouse_canvas_item)
            result = self.__mouse_canvas_item.mouse_released(canvas_item_point.x, canvas_item_point.y, modifiers)
            self.__mouse_canvas_item = None
            self.__mouse_position_changed(x, y, modifiers)
        return result

    def _bypass_request_focus(self) -> None:
        self.__request_focus_canvas_item = None

    def _release_canvas_item(self, canvas_item: AbstractCanvasItem) -> None:
        if self.__focused_item is canvas_item:
            self.__focused_item = None
        if self.__last_focused_item is canvas_item:
            self.__last_focused_item = None
        if self.__mouse_canvas_item is canvas_item:
            self.__mouse_canvas_item = None
        if self.__mouse_tracking_canvas_item is canvas_item:
            self.__mouse_tracking_canvas_item = None
        if self.__request_focus_canvas_item is canvas_item:
            self.__request_focus_canvas_item = None

    def __mouse_position_changed(self, x: int, y: int, modifiers: UserInterface.KeyboardModifiers) -> None:
        if not self.__mouse_tracking:
            # handle case where mouse is suddenly within this canvas item but it never entered. this can happen when
            # the user activates the application.
            self.mouse_entered()
        if self.__mouse_tracking and not self.__mouse_tracking_canvas_item:
            # find the existing canvas item that is or wants to track the mouse. if it's new, call entered and update
            # the cursor.
            self.__mouse_tracking_canvas_item = self.__mouse_canvas_item_at_point(x, y)
            if self.__mouse_tracking_canvas_item:
                self.__mouse_tracking_canvas_item.mouse_entered()
                self.__canvas_widget.set_cursor_shape(self.__mouse_tracking_canvas_item.cursor_shape)
                self.__canvas_widget.tool_tip = self.__mouse_tracking_canvas_item.tool_tip
        new_mouse_canvas_item = self.__mouse_canvas_item_at_point(x, y)
        if self.__mouse_tracking_canvas_item != new_mouse_canvas_item:
            # if the mouse tracking canvas item changes, exit the old one and enter the new one.
            if self.__mouse_tracking_canvas_item:
                # there may be a case where the mouse has moved outside the canvas item and the canvas
                # item has also been closed. for instance, context menu item which closes the canvas item.
                # so double check whether the mouse tracking canvas item is still in the hierarchy by checking
                # its container. only call mouse exited if the item is still in the hierarchy.
                if self.__mouse_tracking_canvas_item.container:
                    self.__mouse_tracking_canvas_item.mouse_exited()
                self.__canvas_widget.set_cursor_shape(None)
                self.__canvas_widget.tool_tip = None
            self.__mouse_tracking_canvas_item = new_mouse_canvas_item
            if self.__mouse_tracking_canvas_item:
                self.__mouse_tracking_canvas_item.mouse_entered()
                self.__canvas_widget.set_cursor_shape(self.__mouse_tracking_canvas_item.cursor_shape)
                self.__canvas_widget.tool_tip = self.__mouse_tracking_canvas_item.tool_tip
        # finally, send out the actual position changed message to the (possibly new) current mouse tracking canvas
        # item. also make note of the last time the cursor changed for tool tip tracking.
        if self.__mouse_tracking_canvas_item:
            canvas_item_point = self.map_to_canvas_item(Geometry.IntPoint(y=y, x=x), self.__mouse_tracking_canvas_item)
            self.__mouse_tracking_canvas_item.mouse_position_changed(canvas_item_point.x, canvas_item_point.y, modifiers)

    def __context_menu_event(self, x: int, y: int, gx: int, gy: int) -> bool:
        canvas_items = self.canvas_items_at_point(x, y)
        for canvas_item in canvas_items:
            canvas_item_point = self.map_to_canvas_item(Geometry.IntPoint(y=y, x=x), canvas_item)
            if canvas_item.context_menu_event(canvas_item_point.x, canvas_item_point.y, gx, gy):
                return True
        return False

    def __key_pressed(self, key: UserInterface.Key) -> bool:
        focused_item = self.focused_item
        if focused_item:
            # save the key pressed item and key so that we can release the key if focus changes while the key is down
            self.__key_pressed_item = focused_item
            self.__key_pressed_key = key
            if self.__key_pressed_item.key_pressed(key):
                return True
        return self.__move_focus(key)

    def __move_focus(self, key: UserInterface.Key) -> bool:
        # the tab key moves the focus to the next item of the focus chain and backtab to the previous one. only a
        # key the focused item did not use itself moves the focus, so an item which uses tab for its own purposes
        # keeps it.
        if key.is_tab or key.is_backtab:
            next_focused_item = next_focus_chain_item(self._focus_chain(), self.focused_item, key.is_backtab,
                                                     self.focus_chain_wraps)
            if next_focused_item:
                self._set_focused_item(next_focused_item)
                return True
        return False

    def __key_released(self, key: UserInterface.Key) -> bool:
        result = False
        if self.__key_pressed_item:
            # the key pressed and the focus item should match here, but count on the rest of the logic to keep
            # key_pressed_item in sync with the focused item.
            result = self.__key_pressed_item.key_released(key)
            self.__key_pressed_item = None
            self.__key_pressed_key = None
        return result

    def __drag_enter(self, mime_data: UserInterface.MimeData) -> str:
        self.__drag_tracking = True
        return "accept"

    def __drag_leave(self) -> str:
        if self.__drag_tracking_canvas_item:
            self.__drag_tracking_canvas_item.drag_leave()
        self.__drag_tracking = False
        self.__drag_tracking_canvas_item = None
        return "accept"

    def __drag_canvas_item_at_point(self, x: int, y: int, mime_data: UserInterface.MimeData) -> typing.Optional[AbstractCanvasItem]:
        canvas_items = self.canvas_items_at_point(x, y)
        for canvas_item in canvas_items:
            if canvas_item.wants_drag_event(mime_data, x, y):
                return canvas_item
        return None

    def __drag_move(self, mime_data: UserInterface.MimeData, x: int, y: int) -> str:
        response = "ignore"
        if self.__drag_tracking and not self.__drag_tracking_canvas_item:
            self.__drag_tracking_canvas_item = self.__drag_canvas_item_at_point(x, y, mime_data)
            if self.__drag_tracking_canvas_item:
                self.__drag_tracking_canvas_item.drag_enter(mime_data)
        new_drag_canvas_item = self.__drag_canvas_item_at_point(x, y, mime_data)
        if self.__drag_tracking_canvas_item != new_drag_canvas_item:
            if self.__drag_tracking_canvas_item:
                self.__drag_tracking_canvas_item.drag_leave()
            self.__drag_tracking_canvas_item = new_drag_canvas_item
            if self.__drag_tracking_canvas_item:
                self.__drag_tracking_canvas_item.drag_enter(mime_data)
        if self.__drag_tracking_canvas_item:
            canvas_item_point = self.map_to_canvas_item(Geometry.IntPoint(y=y, x=x), self.__drag_tracking_canvas_item)
            # the return value for drag_move is broken. for backwards compatibility, ignore it the return value and
            # always return 'accept' if at this point since the check for wanting drag events already returned a
            # positive result in '__drag_canvas_item_at_point'. this approach gives 'drag_move' a chance to do something
            # keeps the decision about whether to 'accept' or 'ignore' here. that decision affects whether the cursor
            # shows a drop cursor or not. this goes along with changes to drag event handling in nionui-tool 5.1.4,
            # but this change is backwards compatible with older nionui-tool.
            self.__drag_tracking_canvas_item.drag_move(mime_data, canvas_item_point.x, canvas_item_point.y)
            response = "accept"
        return response

    def __drop(self, mime_data: UserInterface.MimeData, x: int, y: int) -> str:
        response = "ignore"
        if self.__drag_tracking_canvas_item:
            canvas_item_point = self.map_to_canvas_item(Geometry.IntPoint(y=y, x=x), self.__drag_tracking_canvas_item)
            response = self.__drag_tracking_canvas_item.drop(mime_data, canvas_item_point.x, canvas_item_point.y)
        self.__drag_leave()
        return response

    def drag(self, mime_data: UserInterface.MimeData, thumbnail: typing.Optional[Bitmap.BitmapOrArray] = None,
             hot_spot_x: typing.Optional[int] = None, hot_spot_y: typing.Optional[int] = None,
             drag_finished_fn: typing.Optional[typing.Callable[[str], None]] = None) -> None:
        self.__canvas_widget.drag(mime_data, thumbnail, hot_spot_x, hot_spot_y, drag_finished_fn)

    def grab_gesture(self, gesture_type: str) -> None:
        """ Grab gesture """
        self.__canvas_widget.grab_gesture(gesture_type)

    def release_gesture(self, gesture_type: str) -> None:
        """ Ungrab gesture """
        self.__canvas_widget.release_gesture(gesture_type)

    def show_tool_tip_text(self, text: str, gx: int, gy: int) -> None:
        self.__canvas_widget.show_tool_tip_text(text, gx, gy)

    def hide_tool_tip_text(self) -> None:
        self.__canvas_widget.hide_tool_tip_text()


class BackgroundCanvasItemComposer(BaseComposer):
    def __init__(self, canvas_item: AbstractCanvasItem, layout_sizing: Sizing, composer_cache: ComposerCache, background_color: typing.Optional[typing.Union[str, DrawingContext.LinearGradient]]) -> None:
        super().__init__(canvas_item, layout_sizing, composer_cache)
        self.__background_color = background_color

    def _repaint(self, drawing_context: DrawingContext.DrawingContext, canvas_rect: Geometry.IntRect, composer_cache: ComposerCache) -> None:
        if self.__background_color:
            with drawing_context.saver():
                drawing_context.begin_path()
                drawing_context.rect(canvas_rect.left, canvas_rect.top, canvas_rect.width, canvas_rect.height)
                drawing_context.fill_style = self.__background_color
                drawing_context.fill()


class BackgroundCanvasItem(AbstractCanvasItem):
    """ Canvas item to draw background_color.

    The fallback color is used if the background color is None. The fallback color may also be None, in which case
    nothing is drawn. However, for backwards compatibility, the default fallback color is gray.
    """
    def __init__(self, background_color: typing.Optional[typing.Union[str, DrawingContext.LinearGradient]] = None, fallback_color: typing.Optional[typing.Union[str, DrawingContext.LinearGradient]] = "#888") -> None:
        super().__init__()
        self.__background_color = background_color
        self.__fallback_color = fallback_color

    @property
    def background_color(self) -> typing.Optional[typing.Union[str, DrawingContext.LinearGradient]]:
        return self.__background_color

    @background_color.setter
    def background_color(self, value: typing.Optional[typing.Union[str, DrawingContext.LinearGradient]]) -> None:
        self.__background_color = value
        self.update()

    def _get_composer(self, composer_cache: ComposerCache) -> typing.Optional[BaseComposer]:
        return BackgroundCanvasItemComposer(self, self.layout_sizing, composer_cache, self.background_color or self.__fallback_color)


@dataclasses.dataclass
class CellBorderProperties:
    color: Color.Color = Color.Color()
    style: str = "solid"
    width: float = 1.0


class CellBorder:
    border: typing.Optional[CellBorderProperties] = None
    border_horizontal: typing.Optional[CellBorderProperties] = None
    border_vertical: typing.Optional[CellBorderProperties] = None
    border_top: typing.Optional[CellBorderProperties] = None
    border_left: typing.Optional[CellBorderProperties] = None
    border_bottom: typing.Optional[CellBorderProperties] = None
    border_right: typing.Optional[CellBorderProperties] = None

    def clear(self) -> None:
        self.border = None
        self.border_horizontal = None
        self.border_vertical = None
        self.border_top = None
        self.border_left = None
        self.border_bottom = None
        self.border_right = None


class CellLike(typing.Protocol):
    # PRIVATE CLASS. DO NOT USE OUTSIDE NIONUI

    update_event: Event.Event

    @property
    def background_color(self) -> typing.Optional[typing.Union[str, DrawingContext.LinearGradient]]: raise NotImplementedError()

    @background_color.setter
    def background_color(self, background_color: typing.Optional[typing.Union[str, DrawingContext.LinearGradient]]) -> None: ...

    @property
    def border_color(self) -> typing.Optional[str]: raise NotImplementedError()

    @border_color.setter
    def border_color(self, border_color: typing.Optional[str]) -> None: ...

    @property
    def border(self) -> CellBorder: raise NotImplementedError()

    @border.setter
    def border(self, border: CellBorder) -> None: ...

    @property
    def padding(self) -> Geometry.IntSize: raise NotImplementedError()

    @padding.setter
    def padding(self, padding: typing.Optional[Geometry.IntSize]) -> None: ...

    def size_to_content(self, get_font_metrics_fn: typing.Callable[[str, str], UserInterface.FontMetrics]) -> Geometry.IntSize: ...

    def paint_cell(self, drawing_context: DrawingContext.DrawingContext, rect: Geometry.FloatRect, style: typing.Set[str]) -> None: ...


class Cell(CellLike):
    # PRIVATE CLASS. DO NOT USE OUTSIDE NIONUI

    def __init__(self, background_color: typing.Optional[typing.Union[str, DrawingContext.LinearGradient]] = None, border: typing.Optional[CellBorder] = None,
                 padding: typing.Optional[Geometry.IntSize] = None) -> None:
        self.__background_color = background_color
        self.__border = border or CellBorder()
        self.__padding = padding or Geometry.IntSize(4, 4)
        self.update_event = Event.Event()

    def _update(self) -> None:
        self.update_event.fire()

    @property
    def background_color(self) -> typing.Optional[typing.Union[str, DrawingContext.LinearGradient]]:
        return self.__background_color

    @background_color.setter
    def background_color(self, background_color: typing.Optional[typing.Union[str, DrawingContext.LinearGradient]]) -> None:
        self.__background_color = background_color
        self._update()

    @property
    def border_color(self) -> typing.Optional[str]:
        return self.__border.border.color.color_str if self.__border.border else None

    @border_color.setter
    def border_color(self, border_color: typing.Optional[str]) -> None:
        self.__border.clear()
        if border_color:
            self.__border.border = CellBorderProperties(Color.Color(border_color))
        self._update()

    @property
    def border(self) -> CellBorder:
        return self.__border

    @border.setter
    def border(self, border: CellBorder) -> None:
        self.__border = border
        self._update()

    @property
    def padding(self) -> Geometry.IntSize:
        return self.__padding

    @padding.setter
    def padding(self, padding: typing.Optional[Geometry.IntSize]) -> None:
        self.__padding = padding or Geometry.IntSize()
        self._update()

    def _size_to_content(self, get_font_metrics_fn: typing.Callable[[str, str], UserInterface.FontMetrics]) -> Geometry.IntSize:
        raise NotImplementedError()

    def size_to_content(self, get_font_metrics_fn: typing.Callable[[str, str], UserInterface.FontMetrics]) -> Geometry.IntSize:
        return self._size_to_content(get_font_metrics_fn)

    def _get_background_and_overlay_colors(self, style: typing.Set[str]) -> typing.Tuple[typing.Optional[typing.Union[str, DrawingContext.LinearGradient]], typing.Optional[str]]:
        background_color = self.__background_color
        overlay_color = None
        # configure based on style
        if "disabled" in style:
            overlay_color = Color.Color("gray").to_color_with_alpha(0.33).color_str
            if "checked" in style:
                background_color = "rgb(64, 64, 64)"
        else:
            if "checked" in style:
                background_color = "rgb(192, 192, 192)"
            if "active" in style:
                overlay_color = "rgba(128, 128, 128, 0.5)"
            elif "hover" in style:
                overlay_color = "rgba(128, 128, 128, 0.1)"
        return background_color, overlay_color

    def _paint_cell(self, drawing_context: DrawingContext.DrawingContext, rect: Geometry.FloatRect, style: typing.Set[str]) -> None:
        pass

    def paint_cell(self, drawing_context: DrawingContext.DrawingContext, rect: Geometry.FloatRect, style: typing.Set[str]) -> None:
        background_color, overlay_color = self._get_background_and_overlay_colors(style)

        padding = self.__padding
        dest_rect = Geometry.FloatRect.from_tlbr(
            rect.top + padding.height,
            rect.left + padding.width,
            rect.bottom - padding.height,
            rect.right - padding.width
        )

        rect_args = rect.left, rect.top, rect.width, rect.height

        # draw the background
        if background_color:
            drawing_context.begin_path()
            drawing_context.rect(*rect_args)
            drawing_context.fill_style = background_color
            drawing_context.fill()

        self._paint_cell(drawing_context, dest_rect, style)

        # draw the overlay style
        if overlay_color:
            drawing_context.begin_path()
            drawing_context.rect(*rect_args)
            drawing_context.fill_style = overlay_color
            drawing_context.fill()

        # draw the border
        border_rect = rect
        if self.__border.border:
            border_width = self.__border.border.width
            drawing_context.begin_path()
            drawing_context.rect(border_rect.left, border_rect.top, border_rect.width, border_rect.height)
            drawing_context.line_width = border_width
            drawing_context.stroke_style = self.__border.border.color.color_str if self.__border.border.color else None
            drawing_context.stroke()
        else:
            if self.__border.border_horizontal:
                border_width = self.__border.border_horizontal.width
                drawing_context.begin_path()
                drawing_context.move_to(border_rect.left, border_rect.top)
                drawing_context.line_to(border_rect.right, border_rect.top)
                drawing_context.move_to(border_rect.left, border_rect.bottom)
                drawing_context.line_to(border_rect.right, border_rect.bottom)
                drawing_context.line_width = border_width
                drawing_context.stroke_style = self.__border.border_horizontal.color.color_str if self.__border.border_horizontal.color else None
                drawing_context.stroke()
            if self.__border.border_vertical:
                border_width = self.__border.border_vertical.width
                drawing_context.begin_path()
                drawing_context.move_to(border_rect.left, border_rect.top)
                drawing_context.line_to(border_rect.left, border_rect.bottom)
                drawing_context.move_to(border_rect.right, border_rect.top)
                drawing_context.line_to(border_rect.right, border_rect.bottom)
                drawing_context.line_width = border_width
                drawing_context.stroke_style = self.__border.border_vertical.color.color_str if self.__border.border_vertical.color else None
                drawing_context.stroke()
            if self.__border.border_top:
                border_width = self.__border.border_top.width
                drawing_context.begin_path()
                drawing_context.move_to(border_rect.left, border_rect.top)
                drawing_context.line_to(border_rect.right, border_rect.top)
                drawing_context.line_width = border_width
                drawing_context.stroke_style = self.__border.border_top.color.color_str if self.__border.border_top.color else None
                drawing_context.stroke()
            if self.__border.border_left:
                border_width = self.__border.border_left.width
                drawing_context.begin_path()
                drawing_context.move_to(border_rect.left, border_rect.top)
                drawing_context.line_to(border_rect.left, border_rect.bottom)
                drawing_context.line_width = border_width
                drawing_context.stroke_style = self.__border.border_left.color.color_str if self.__border.border_left.color else None
                drawing_context.stroke()
            if self.__border.border_bottom:
                border_width = self.__border.border_bottom.width
                drawing_context.begin_path()
                drawing_context.move_to(border_rect.left, border_rect.bottom)
                drawing_context.line_to(border_rect.right, border_rect.bottom)
                drawing_context.line_width = border_width
                drawing_context.stroke_style = self.__border.border_bottom.color.color_str if self.__border.border_bottom.color else None
                drawing_context.stroke()
            if self.__border.border_right:
                border_width = self.__border.border_right.width
                drawing_context.begin_path()
                drawing_context.move_to(border_rect.right, border_rect.top)
                drawing_context.line_to(border_rect.right, border_rect.bottom)
                drawing_context.line_width = border_width
                drawing_context.stroke_style = self.__border.border_right.color.color_str if self.__border.border_right.color else None
                drawing_context.stroke()

            if False:  # for debugging
                drawing_context.begin_path()
                drawing_context.rect(rect.left, rect.top, rect.width, rect.height)
                drawing_context.line_width = 1.0
                drawing_context.stroke_style = "red"
                drawing_context.stroke()


def blend_color_overlay(base_color: typing.Optional[typing.Union[str, DrawingContext.LinearGradient]], overlay_color: str, overlay_alpha: float) -> typing.Optional[typing.Union[str, DrawingContext.LinearGradient]]:
    """Return base_color with overlay_color blended on top of it at overlay_alpha.

    Used to produce a consistent-looking mouse-over/pressed tint regardless of a control's own
    background color -- including a fully or partially transparent background drawn over some other
    (e.g. colored) panel -- rather than only working for a hardcoded, known base color such as white.
    """
    if base_color is not None and not isinstance(base_color, str):
        # gradients (or other non-string backgrounds) can't be blended arithmetically; leave as-is.
        return base_color
    base = Color.Color(base_color) if base_color else None
    if base and base.is_valid:
        base_r, base_g, base_b, base_a = base.to_rgba()
    else:
        base_r, base_g, base_b, base_a = 0, 0, 0, 0.0
    overlay = Color.Color(overlay_color)
    overlay_r, overlay_g, overlay_b = overlay.to_rgb_255()
    out_a = overlay_alpha + base_a * (1.0 - overlay_alpha)
    if out_a <= 0.0:
        return None
    out_r = (overlay_r * overlay_alpha + base_r * base_a * (1.0 - overlay_alpha)) / out_a
    out_g = (overlay_g * overlay_alpha + base_g * base_a * (1.0 - overlay_alpha)) / out_a
    out_b = (overlay_b * overlay_alpha + base_b * base_a * (1.0 - overlay_alpha)) / out_a
    return f"rgba({int(round(out_r))}, {int(round(out_g))}, {int(round(out_b))}, {out_a:.3f})"


class CellCanvasItemComposer(BaseComposer):

    def __init__(self, canvas_item: AbstractCanvasItem, layout_sizing: Sizing, cache: ComposerCache, cell: CellLike, style: typing.Set[str]) -> None:
        super().__init__(canvas_item, layout_sizing, cache)
        self.__cell = cell
        self.__style = style

    def _repaint(self, drawing_context: DrawingContext.DrawingContext, canvas_rect: Geometry.IntRect, composer_cache: ComposerCache) -> None:
        with drawing_context.saver():
            self.__cell.paint_cell(drawing_context, canvas_rect.to_float_rect(), self.__style)


class CellGroupController:
    """Shares hover/pressed/click state across a group of CellCanvasItems.

    Useful when a control is composed of multiple separate cells (e.g. an icon cell and a text
    cell forming a push button, or a text cell and an arrow cell forming a combo box) but should
    behave and highlight as a single hoverable/pressable/clickable unit rather than each cell
    reacting independently to the mouse.

    `on_style_changed(hover, pressed)` can be used to drive additional appearance changes -- for
    example tinting the control's own background -- that live outside of any individual member cell.
    """

    def __init__(self) -> None:
        self.__members: typing.List[CellCanvasItem] = list()
        self.__mouse_inside = False
        self.__mouse_pressed = False
        self.on_clicked: typing.Optional[typing.Callable[[], None]] = None
        self.on_style_changed: typing.Optional[typing.Callable[[bool, bool], None]] = None

    def add(self, cell_canvas_item: CellCanvasItem) -> None:
        self.__members.append(cell_canvas_item)

    def remove(self, cell_canvas_item: CellCanvasItem) -> None:
        if cell_canvas_item in self.__members:
            self.__members.remove(cell_canvas_item)

    def mouse_entered(self) -> None:
        self.__mouse_inside = True
        self.__update()

    def mouse_exited(self) -> None:
        self.__mouse_inside = False
        self.__update()

    def mouse_pressed(self) -> None:
        self.__mouse_pressed = True
        self.__update()

    def mouse_released(self) -> None:
        self.__mouse_pressed = False
        self.__update()

    def mouse_clicked(self) -> None:
        if callable(self.on_clicked):
            self.on_clicked()

    def __update(self) -> None:
        for member in self.__members:
            member._mouse_inside = self.__mouse_inside
            member._mouse_pressed = self.__mouse_pressed
        if callable(self.on_style_changed):
            self.on_style_changed(self.__mouse_inside, self.__mouse_pressed)


class CellCanvasItem(AbstractCanvasItem):

    """ Canvas item to draw and respond to user events for a cell.

    A cell must implement the following interface:

        event: update_event() - fired when the canvas item needs an update
        method: paint_cell(drawing_context, rect, style) - called to draw the cell

    The style parameter passed to paint_cell is a list with zero or one strings from each of the aspects below:
        disabled (default is enabled)
        checked, partial (default is unchecked)
        hover, active (default is none)
    """

    def __init__(self, cell: typing.Optional[CellLike] = None, *, group_controller: typing.Optional[CellGroupController] = None) -> None:
        super().__init__()
        self.__enabled = True
        self.__check_state = "unchecked"
        self.__mouse_inside = False
        self.__mouse_pressed = False
        self.__cell: typing.Optional[CellLike] = None
        self.__cell_update_event_listener: typing.Optional[Event.EventListener] = None
        self.cell = cell
        self.style: typing.Set[str] = set()
        # on_button_clicked is deprecated; use on_clicked instead
        self.on_button_clicked: typing.Optional[typing.Callable[[], None]] = None
        self.on_clicked: typing.Optional[typing.Callable[[], None]] = None
        # mouse events are always routed through a group controller, so this cell's hover/pressed
        # state (and that of any other member cells) stay in sync as a single unit. when no
        # controller is explicitly shared with other cells, a private one is created so this cell
        # behaves exactly as it would on its own.
        # an explicitly shared controller means this cell is part of a composite control (e.g. an
        # icon+text button or a text+arrow combo box) whose own background already provides the
        # mouse-over/pressed visual feedback, so this cell's own hover/active style highlighting
        # (which would otherwise double up on top of that shared background) is suppressed.
        self.__suppress_own_hover_style = group_controller is not None
        self.__group_controller = group_controller if group_controller is not None else CellGroupController()
        self.__group_controller.add(self)

    def close(self) -> None:
        self.__group_controller.remove(self)
        self.on_button_clicked = None
        self.on_clicked = None
        self.cell = None
        super().close()

    @property
    def enabled(self) -> bool:
        return self.__enabled

    @enabled.setter
    def enabled(self, value: bool) -> None:
        if self.__enabled != value:
            self.__enabled = value
            self.__update_style()

    @property
    def check_state(self) -> str:
        return self.__check_state

    @check_state.setter
    def check_state(self, value: str) -> None:
        assert value in ["checked", "unchecked", "partial"]
        if self.__check_state != value:
            self.__check_state = value
            self.__update_style()

    @property
    def checked(self) -> bool:
        return self.check_state == "checked"

    @checked.setter
    def checked(self, value: bool) -> None:
        self.check_state = "checked" if value else "unchecked"

    @property
    def background_color(self) -> typing.Optional[typing.Union[str, DrawingContext.LinearGradient]]:
        return self.__cell.background_color if self.__cell else None

    @background_color.setter
    def background_color(self, background_color: typing.Optional[typing.Union[str, DrawingContext.LinearGradient]]) -> None:
        if self.__cell:
            self.__cell.background_color = background_color

    @property
    def border_color(self) -> typing.Optional[str]:
        return self.__cell.border_color if self.__cell else None

    @border_color.setter
    def border_color(self, border_color: typing.Optional[str]) -> None:
        if self.__cell:
            self.__cell.border_color = border_color

    @property
    def border(self) -> CellBorder:
        return self.__cell.border if self.__cell else CellBorder()

    @border.setter
    def border(self, border: CellBorder) -> None:
        if self.__cell:
            self.__cell.border = copy.deepcopy(border)

    @property
    def padding(self) -> Geometry.IntSize:
        return self.__cell.padding if self.__cell else Geometry.IntSize()

    @padding.setter
    def padding(self, padding: typing.Optional[Geometry.IntSize]) -> None:
        if self.__cell:
            self.__cell.padding = padding or Geometry.IntSize()

    @property
    def _mouse_inside(self) -> bool:
        return self.__mouse_inside

    @_mouse_inside.setter
    def _mouse_inside(self, value: bool) -> None:
        self.__mouse_inside = value
        self.__update_style()

    @property
    def _mouse_pressed(self) -> bool:
        return self.__mouse_pressed

    @_mouse_pressed.setter
    def _mouse_pressed(self, value: bool) -> None:
        self.__mouse_pressed = value
        self.__update_style()

    def __update_style(self) -> None:
        old_style = copy.copy(self.style)
        # enabled state
        self.style.discard('disabled')
        if not self.enabled:
            self.style.add('disabled')
        # checked state
        self.style.discard('checked')
        if self.check_state == "checked":
            self.style.add('checked')
        # hover state -- suppressed when this cell is a member of a shared group controller, since
        # the group's own background already provides the mouse-over/pressed visual feedback.
        self.style.discard('hover')
        self.style.discard('active')
        if not self.__suppress_own_hover_style:
            if self._mouse_inside and self._mouse_pressed:
                self.style.add('active')
            elif self.__mouse_inside:
                self.style.add('hover')
        if self.style != old_style:
            self.update()

    @property
    def cell(self) -> typing.Optional[CellLike]:
        return self.__cell

    @cell.setter
    def cell(self, new_cell: typing.Optional[CellLike]) -> None:
        if self.__cell_update_event_listener:
            self.__cell_update_event_listener.close()
            self.__cell_update_event_listener = None
        self.__cell = new_cell
        if self.__cell:
            self.__cell_update_event_listener = self.__cell.update_event.listen(self.update)

    def size_to_content(self, get_font_metrics_fn: typing.Callable[[str, str], UserInterface.FontMetrics]) -> None:
        """ Size the canvas item to the text content with padding."""
        new_size = self.cell.size_to_content(get_font_metrics_fn) if self.cell else Geometry.IntSize()
        padding = self.padding
        # if size is 0 in either dimension, do not pad that dimension. this is a backwards compatibility issue
        # to avoid drawing dimmed disabled items with no content ("Scan/Abort" in device control panels).
        new_width = new_size.width + (padding.width * 2 if new_size.width else 0)
        new_height = new_size.height + (padding.height * 2 if new_size.height else 0)
        self.intrinsic_size = Geometry.IntSize(new_height, new_width)

    def _get_composer(self, composer_cache: ComposerCache) -> typing.Optional[BaseComposer]:
        if cell := self.cell:
            return CellCanvasItemComposer(self, self.layout_sizing, composer_cache, cell, self.style)
        return None

    def mouse_entered(self) -> bool:
        if self.wants_mouse_events:
            self.__group_controller.mouse_entered()
            return True
        return super().mouse_entered()

    def mouse_exited(self) -> bool:
        if self.wants_mouse_events:
            self.__group_controller.mouse_exited()
            return True
        return super().mouse_exited()

    def mouse_pressed(self, x: int, y: int, modifiers: UserInterface.KeyboardModifiers) -> bool:
        if self.wants_mouse_events:
            self.__group_controller.mouse_pressed()
            return True
        return super().mouse_pressed(x, y, modifiers)

    def mouse_released(self, x: int, y: int, modifiers: UserInterface.KeyboardModifiers) -> bool:
        if self.wants_mouse_events:
            self.__group_controller.mouse_released()
            return True
        return super().mouse_released(x, y, modifiers)

    def mouse_clicked(self, x: int, y: int, modifiers: UserInterface.KeyboardModifiers) -> bool:
        if self.wants_mouse_events:
            if self.enabled:
                self.__group_controller.mouse_clicked()
                if callable(self.on_button_clicked):
                    self.on_button_clicked()
                if callable(self.on_clicked):
                    self.on_clicked()
            return True
        return super().mouse_clicked(x, y, modifiers)


class TextMeasure(typing.Protocol):
    """Text measure.

    Measures text and provides truncation.

    Note: this is similar to the methods in UserInterface but avoids enumerations, which results in a circular import.
    """
    def get_font_metrics(self, font: str, text: str) -> UserInterface.FontMetrics: ...
    def truncate_string_to_width(self, font_str: str, text: str, pixel_width: int, truncate_mode: str) -> str: ...


class TextButtonCell(Cell):
    """Text button cell.

    To use text align, baseline, and truncation mode, you must provide a text measure, otherwise the behavior defaults
    to the original behavior of always drawing centered and never truncating.
    """

    def __init__(self, text: str | None = None,
                 background_color: str | DrawingContext.LinearGradient | None = None,
                 border: CellBorder | None = None, padding: Geometry.IntSize | None = None, *,
                 text_font: str | None = None, text_color: str | None = None, text_baseline: str | None = None,
                 text_align: str | None = None, truncation_mode: str | None = None,
                 text_measure: TextMeasure | None = None) -> None:
        super().__init__(background_color, border, padding)
        self.__text = text if text is not None else str()
        self.__text_color = text_color
        self.__text_font = text_font
        self.__text_baseline = text_baseline
        self.__text_align = text_align
        self.__truncation_mode = truncation_mode
        self.__text_measure = text_measure

    @property
    def text(self) -> str:
        return self.__text

    @text.setter
    def text(self, text: str | None) -> None:
        text = text if text is not None else str()
        if self.__text != text:
            self.__text = text
            self._update()

    @property
    def text_color(self) -> str | None:
        return self.__text_color

    @text_color.setter
    def text_color(self, value: str | None) -> None:
        if self.__text_color != value:
            self.__text_color = value
            self._update()

    @property
    def text_font(self) -> str | None:
        return self.__text_font

    @text_font.setter
    def text_font(self, value: str | None) -> None:
        if self.__text_font != value:
            self.__text_font = value
            self._update()

    @property
    def text_baseline(self) -> str | None:
        return self.__text_baseline

    @text_baseline.setter
    def text_baseline(self, value: str | None) -> None:
        if self.__text_baseline != value:
            self.__text_baseline = value
            self._update()

    @property
    def text_align(self) -> str | None:
        return self.__text_align

    @text_align.setter
    def text_align(self, value: str | None) -> None:
        if self.__text_align != value:
            self.__text_align = value
            self._update()

    @property
    def truncation_mode(self) -> str | None:
        return self.__truncation_mode

    @truncation_mode.setter
    def truncation_mode(self, truncation_mode: str | None) -> None:
        if self.__truncation_mode != truncation_mode:
            self.__truncation_mode = truncation_mode
            self._update()

    @property
    def text_measure(self) -> TextMeasure | None:
        return self.__text_measure

    @text_measure.setter
    def text_measure(self, value: TextMeasure | None) -> None:
        self.__text_measure = value
        self._update()

    def _size_to_content(self, get_font_metrics_fn: typing.Callable[[str, str], UserInterface.FontMetrics]) -> Geometry.IntSize:
        """ Size the canvas item to the text content without padding."""
        text_font = self.text_font or "12px"
        font_metrics = get_font_metrics_fn(text_font, self.text)
        return Geometry.IntSize(width=font_metrics.width, height=font_metrics.height)

    def _get_background_and_overlay_colors(self, style: typing.Set[str]) -> typing.Tuple[typing.Optional[typing.Union[str, DrawingContext.LinearGradient]], typing.Optional[str]]:
        background_color, overlay_color = super()._get_background_and_overlay_colors(style)
        if "disabled" in style:
            overlay_color = None
        return background_color, overlay_color

    def _paint_cell(self, drawing_context: DrawingContext.DrawingContext, rect: Geometry.FloatRect, style: typing.Set[str]) -> None:
        text = self.__text
        if text:
            text_font = self.text_font or "12px"
            text_color = self.__text_color or "black"
            text_baseline = self.__text_baseline or "middle"
            text_align = self.__text_align or "center"
            drawing_context.font = text_font
            drawing_context.text_baseline = text_baseline
            drawing_context.text_align = text_align
            drawing_context.fill_style = text_color if "disabled" not in style else Color.Color(text_color).to_color_with_alpha(0.5).color_str
            if self.__truncation_mode and self.__text_measure:
                text = self.__text_measure.truncate_string_to_width(text_font, text, math.trunc(rect.width + 2), self.__truncation_mode)
            if self.__text_measure:
                text_width = self.__text_measure.get_font_metrics(text_font, text).width
                # the positions below are computed as the left edge of the text (not as anchors matching
                # text_align), so the drawing context's own text alignment must be forced to "left" here to
                # avoid the backend applying its own (redundant, and for "right" incorrect) alignment on top
                # of the already-resolved position.
                drawing_context.text_align = "left"
                if text_align == "left":
                    text_position = Geometry.FloatPoint(x=rect.left, y=rect.center.y + 1)
                elif text_align == "right":
                    text_position = Geometry.FloatPoint(x=rect.right - text_width, y=rect.center.y + 1)
                else:
                    text_position = Geometry.FloatPoint(x=rect.center.x - text_width / 2, y=rect.center.y + 1)
            else:
                text_position = Geometry.FloatPoint(x=rect.center.x, y=rect.center.y + 1)
            drawing_context.fill_text(text, text_position.x, text_position.y)


class TextCanvasItem(CellCanvasItem):
    """Text canvas item.

    To use text align, baseline, and truncation mode, you must provide a text measure, otherwise the behavior defaults
    to the original behavior of always drawing centered and never truncating.

    For sizing, using size_to_content will essentially negate the effects of align and truncate since the canvas item
    will be sized to the text content without padding.
    """

    def __init__(self, text: str | None = None,
                 background_color: str | DrawingContext.LinearGradient | None = None,
                 border_color: str | None = None, padding: Geometry.IntSize | None = None, *,
                 text_font: str | None = None, text_color: str | None = None, text_baseline: str | None = None,
                 text_align: str | None = None, truncation_mode: str | None = None,
                 text_measure: TextMeasure | None = None, group_controller: CellGroupController | None = None) -> None:
        super().__init__(group_controller=group_controller)
        border = CellBorder()
        if border_color:
            border.border = CellBorderProperties(Color.Color(border_color))
        self.__text_cell = TextButtonCell(text, background_color, border, padding, text_font=text_font,
                                          text_color=text_color, text_baseline=text_baseline, text_align=text_align,
                                          truncation_mode=truncation_mode, text_measure=text_measure)
        self.cell = self.__text_cell

    def _description(self) -> str:
        return self.__class__.__name__ + f" '{self.text}'"

    @property
    def _text_cell(self) -> TextButtonCell:
        return self.__text_cell

    @property
    def text(self) -> str:
        return self.__text_cell.text

    @text.setter
    def text(self, text: str | None) -> None:
        self.__text_cell.text = text or str()

    @property
    def text_color(self) -> str | None:
        return self.__text_cell.text_color

    @text_color.setter
    def text_color(self, text_color: str | None) -> None:
        self.__text_cell.text_color = text_color

    @property
    def text_font(self) -> str | None:
        return self.__text_cell.text_font

    @text_font.setter
    def text_font(self, text_font: str | None) -> None:
        self.__text_cell.text_font = text_font

    @property
    def text_baseline(self) -> str | None:
        return self.__text_cell.text_baseline

    @text_baseline.setter
    def text_baseline(self, value: str | None) -> None:
        self.__text_cell.text_baseline = value

    @property
    def text_align(self) -> str | None:
        return self.__text_cell.text_align

    @text_align.setter
    def text_align(self, value: str | None) -> None:
        self.__text_cell.text_align = value

    @property
    def truncation_mode(self) -> str | None:
        return self.__text_cell.truncation_mode

    @truncation_mode.setter
    def truncation_mode(self, truncation_mode: str | None) -> None:
        self.__text_cell.truncation_mode = truncation_mode

    @property
    def text_measure(self) -> TextMeasure | None:
        return self.__text_cell.text_measure

    @text_measure.setter
    def text_measure(self, value: TextMeasure | None) -> None:
        self.__text_cell.text_measure = value

    @property
    def border_enabled(self) -> bool:
        return self.border_color is not None

    @border_enabled.setter
    def border_enabled(self, value: bool) -> None:
        if value:
            self.border_color = self.border_color or "black"
        else:
            self.border_color = None


class TextButtonCanvasItem(TextCanvasItem):

    def __init__(self, text: typing.Optional[str] = None, background_color: typing.Optional[typing.Union[str, DrawingContext.LinearGradient]] = None,
                 border_color: typing.Optional[str] = None, padding: typing.Optional[Geometry.IntSize] = None, *,
                 group_controller: CellGroupController | None = None) -> None:
        super().__init__(text, background_color, border_color, padding, group_controller=group_controller)
        self.wants_mouse_events = True


class TwistDownCell(Cell):

    def __init__(self) -> None:
        super().__init__()

    def _size_to_content(self, get_font_metrics_fn: typing.Callable[[str, str], UserInterface.FontMetrics]) -> Geometry.IntSize:
        return Geometry.IntSize(height=18, width=16)

    def _get_background_and_overlay_colors(self, style: typing.Set[str]) -> typing.Tuple[typing.Optional[typing.Union[str, DrawingContext.LinearGradient]], typing.Optional[str]]:
        return None, super()._get_background_and_overlay_colors(style)[1]

    def _paint_cell(self, drawing_context: DrawingContext.DrawingContext, rect: Geometry.FloatRect, style: typing.Set[str]) -> None:
        # disabled (default is enabled)
        # checked, partial (default is unchecked)
        # hover, active (default is none)
        if "checked" in style:
            drawing_context.begin_path()
            drawing_context.move_to(rect.center.x, rect.center.y + 4)
            drawing_context.line_to(rect.center.x + 4.5, rect.center.y - 4)
            drawing_context.line_to(rect.center.x - 4.5, rect.center.y - 4)
            drawing_context.close_path()
        else:
            drawing_context.begin_path()
            drawing_context.move_to(rect.center.x + 4, rect.center.y)
            drawing_context.line_to(rect.center.x - 4, rect.center.y + 4.5)
            drawing_context.line_to(rect.center.x - 4, rect.center.y - 4.5)
            drawing_context.close_path()

        drawing_context.fill_style = "#444"
        drawing_context.fill()
        drawing_context.stroke_style = "#444"
        drawing_context.stroke()


class TwistDownCanvasItem(CellCanvasItem):

    def __init__(self) -> None:
        super().__init__(TwistDownCell())
        self.wants_mouse_events = True


class BitmapCell(Cell):

    def __init__(self, bitmap: typing.Optional[Bitmap.Bitmap],
                 background_color: typing.Optional[typing.Union[str, DrawingContext.LinearGradient]] = None,
                 border: typing.Optional[CellBorder] = None,
                 padding: typing.Optional[Geometry.IntSize] = None) -> None:
        super().__init__(background_color, border, padding)
        if bitmap:
            assert isinstance(bitmap, Bitmap.Bitmap)
        self.__bitmap = bitmap
        self.__data: typing.Optional[DrawingContext.GrayscaleF32Type] = None
        self.__display_limits: typing.Optional[typing.Tuple[float, float]] = None
        self.__color_map_data: typing.Optional[DrawingContext.RGBA32Type] = None

    def set_bitmap(self, bitmap: Bitmap.Bitmap | None, trigger_update: bool = True) -> None:
        if bitmap:
            assert isinstance(bitmap, Bitmap.Bitmap)
        self.__bitmap = bitmap
        self.__data = None
        self.__display_limits = None
        self.__color_map_data = None
        if trigger_update:
            self._update()

    def set_data(self, data: typing.Optional[DrawingContext.GrayscaleF32Type],
                 display_limits: typing.Optional[typing.Tuple[float, float]],
                 color_map_data: typing.Optional[DrawingContext.RGBA32Type], trigger_update: bool = True) -> None:
        self.__bitmap = None
        self.__data = data
        self.__display_limits = display_limits
        self.__color_map_data = color_map_data
        if trigger_update:
            self._update()

    @property
    def data(self) -> typing.Optional[DrawingContext.GrayscaleF32Type]:
        return self.__data

    @property
    def bitmap(self) -> Bitmap.Bitmap | None:
        return self.__bitmap

    @bitmap.setter
    def bitmap(self, bitmap: Bitmap.Bitmap | None) -> None:
        self.set_bitmap(bitmap)

    def _size_to_content(self, get_font_metrics_fn: typing.Callable[[str, str], UserInterface.FontMetrics]) -> Geometry.IntSize:
        """ Size the canvas item to the text content without padding."""
        if self.__bitmap:
            return self.__bitmap.computed_shape
        if self.__data is not None:
            return Geometry.IntSize.make(typing.cast(Geometry.IntSizeTuple, self.__data.shape))
        return Geometry.IntSize()

    def _get_background_and_overlay_colors(self, style: typing.Set[str]) -> typing.Tuple[typing.Optional[typing.Union[str, DrawingContext.LinearGradient]], typing.Optional[str]]:
        # bitmaps are disabled by dimming them
        background_color, overlay_color = super()._get_background_and_overlay_colors(style)
        return background_color, None if "disabled" in style and "checked" not in style else overlay_color

    def _update_bitmap_data(self, bitmap_data: DrawingContext.RGBA32Type, style: typing.Set[str]) -> DrawingContext.RGBA32Type:
        if 'disabled' in style:
            bitmap_rgba = numpy.copy(numpy.array(bitmap_data, copy=False).view(numpy.uint8).reshape(bitmap_data.shape + (4,)))
            bitmap_gray_mix = 0.66
            bitmap_gray = (1.0 - bitmap_gray_mix) * 255 + bitmap_gray_mix * (0.0722 * bitmap_rgba[..., 0] + 0.7152 * bitmap_rgba[..., 1] + 0.2126 * bitmap_rgba[..., 2])
            bitmap_rgba[..., 0] = bitmap_gray
            bitmap_rgba[..., 1] = bitmap_gray
            bitmap_rgba[..., 2] = bitmap_gray
            return numpy.array(bitmap_rgba, copy=False).view(numpy.uint32).reshape(bitmap_rgba.shape[:-1])
        return bitmap_data

    def _paint_cell(self, drawing_context: DrawingContext.DrawingContext, rect: Geometry.FloatRect, style: typing.Set[str]) -> None:
        # draw the bitmap
        if self.__bitmap and self.__bitmap.rgba_bitmap_data is not None:
            image_size = self.__bitmap.computed_shape
            if image_size.height > 0 and image_size.width > 0:
                display_rect = Geometry.fit_to_size(rect, image_size)
                display_height = display_rect.height
                display_width = display_rect.width
                if display_rect and display_width > 0 and display_height > 0:
                    display_top = display_rect.top
                    display_left = display_rect.left
                    drawing_context.draw_image(self._update_bitmap_data(self.__bitmap.rgba_bitmap_data, style), display_left, display_top, display_width, display_height)
        if self.__data is not None:
            image_size = Geometry.IntSize.make(typing.cast(Geometry.IntSizeTuple, self.__data.shape))
            if image_size.height > 0 and image_size.width > 0:
                display_rect = Geometry.fit_to_size(rect, image_size)
                display_height = display_rect.height
                display_width = display_rect.width
                if display_rect and display_width > 0 and display_height > 0:
                    display_top = display_rect.top
                    display_left = display_rect.left
                    display_limits = self.__display_limits or (0.0, 0.0)
                    color_map_data = self.__color_map_data
                    drawing_context.draw_data(self.__data, display_left, display_top, display_width, display_height, display_limits[0], display_limits[1], color_map_data)


class BitmapCanvasItem(CellCanvasItem):

    """ Canvas item to draw rgba bitmap in bgra uint32 ndarray format. """

    def __init__(self, *,
                 bitmap: typing.Optional[Bitmap.Bitmap] = None,
                 background_color: typing.Optional[typing.Union[str, DrawingContext.LinearGradient]] = None,
                 border_color: typing.Optional[str] = None,
                 padding: typing.Optional[Geometry.IntSize] = None,
                 group_controller: CellGroupController | None = None) -> None:
        super().__init__(group_controller=group_controller)
        padding = padding or Geometry.IntSize()  # for backwards compatibility
        border = CellBorder()
        if border_color:
            border.border = CellBorderProperties(Color.Color(border_color))
        self.__bitmap_cell = BitmapCell(bitmap, background_color, border, padding)
        self.cell = self.__bitmap_cell

    def set_rgba_bitmap_data(self, rgba_bitmap_data: typing.Optional[DrawingContext.RGBA32Type], rgba_bitmap_shape: typing.Optional[Geometry.IntSize] = None, trigger_update: bool = True) -> None:
        self.__bitmap_cell.set_bitmap(Bitmap.Bitmap(rgba_bitmap_data=rgba_bitmap_data), trigger_update=trigger_update)

    def set_data(self, data: typing.Optional[DrawingContext.GrayscaleF32Type],
                 display_limits: typing.Optional[typing.Tuple[float, float]],
                 color_map_data: typing.Optional[DrawingContext.RGBA32Type], trigger_update: bool = True) -> None:
        self.__bitmap_cell.set_data(data, display_limits, color_map_data, trigger_update)

    @property
    def data(self) -> typing.Optional[DrawingContext.GrayscaleF32Type]:
        return self.__bitmap_cell.data

    @property
    def bitmap(self) -> typing.Optional[Bitmap.Bitmap]:
        return self.__bitmap_cell.bitmap

    @bitmap.setter
    def bitmap(self, bitmap: typing.Optional[Bitmap.Bitmap]) -> None:
        self.__bitmap_cell.bitmap = bitmap

    @property
    def rgba_bitmap_data(self) -> typing.Optional[DrawingContext.RGBA32Type]:
        return self.__bitmap_cell.bitmap.rgba_bitmap_data if self.__bitmap_cell.bitmap else None

    @rgba_bitmap_data.setter
    def rgba_bitmap_data(self, rgba_bitmap_data: typing.Optional[DrawingContext.RGBA32Type]) -> None:
        self.__bitmap_cell.bitmap = Bitmap.Bitmap(rgba_bitmap_data=rgba_bitmap_data)


class BitmapButtonCanvasItem(BitmapCanvasItem):
    """ Canvas item button to draw rgba bitmap in bgra uint32 ndarray format. """

    def __init__(self, bitmap: typing.Optional[Bitmap.BitmapOrArray] = None, *,
                 background_color: typing.Optional[typing.Union[str, DrawingContext.LinearGradient]] = None,
                 border_color: typing.Optional[str] = None,
                 padding: typing.Optional[Geometry.IntSize] = None,
                 group_controller: CellGroupController | None = None) -> None:
        bitmap = Bitmap.promote_bitmap(bitmap)
        super().__init__(bitmap=bitmap, background_color=background_color, border_color=border_color, padding=padding, group_controller=group_controller)
        self.wants_mouse_events = True


class StaticTextCanvasItem(TextCanvasItem):
    # for backwards compatibility

    def __init__(self, text: typing.Optional[str] = None, *, group_controller: CellGroupController | None = None) -> None:
        super().__init__(text, padding=Geometry.IntSize(4, 4), group_controller=group_controller)

    @property
    def font(self) -> typing.Optional[str]:
        return self.text_font

    @font.setter
    def font(self, value: typing.Optional[str]) -> None:
        self.text_font = value


class CheckBoxCanvasItemComposer(BaseComposer):
    def __init__(self, canvas_item: AbstractCanvasItem, layout_sizing: Sizing, cache: ComposerCache,
                    check_state: str, enabled: bool, mouse_inside: bool, mouse_pressed: bool, focused: bool,
                    text: str, text_color: str, text_disabled_color: str, font: str) -> None:
        super().__init__(canvas_item, layout_sizing, cache)
        self.__check_state = check_state
        self.__enabled = enabled
        self.__mouse_inside = mouse_inside
        self.__mouse_pressed = mouse_pressed
        self.__focused = focused
        self.__text = text
        self.__text_color = text_color
        self.__text_disabled_color = text_disabled_color
        self.__font = font

    def _repaint(self, drawing_context: DrawingContext.DrawingContext, canvas_rect: Geometry.IntRect, composer_cache: ComposerCache) -> None:
        canvas_size = canvas_rect.size
        check_state = self.__check_state
        enabled = self.__enabled
        mouse_inside = self.__mouse_inside
        mouse_pressed = self.__mouse_pressed
        font = self.__font
        text_color = self.__text_color
        text_disabled_color = self.__text_disabled_color
        text = self.__text
        with drawing_context.saver():
            drawing_context.translate(canvas_rect.left, canvas_rect.top)
            drawing_context.begin_path()
            tx = 4 + 14 + 4
            cx = 4 + 7
            cy = canvas_size.height * 0.5
            size = 14
            size_half = 7
            drawing_context.round_rect(4, cy - size_half, size, size, 4.0)
            if check_state in ("checked", "partial"):
                drawing_context.fill_style = "#FFF"
                drawing_context.fill()
            if enabled and mouse_inside and mouse_pressed:
                drawing_context.fill_style = "rgba(128, 128, 128, 0.5)"
                drawing_context.fill()
            elif enabled and mouse_inside:
                drawing_context.fill_style = "rgba(128, 128, 128, 0.1)"
                drawing_context.fill()
            drawing_context.stroke_style = "#000"
            drawing_context.line_width = 1.0
            drawing_context.stroke()
            if check_state == "checked":
                drawing_context.begin_path()
                drawing_context.move_to(cx - 3, cy - 2)
                drawing_context.line_to(cx + 0, cy + 2)
                drawing_context.line_to(cx + 8, cy - 9)
                drawing_context.stroke_style = "#000"
                drawing_context.line_width = 2.0
                drawing_context.stroke()
            elif check_state == "partial":
                drawing_context.begin_path()
                drawing_context.move_to(cx - 5, cy)
                drawing_context.line_to(cx + 5, cy)
                drawing_context.stroke_style = "#000"
                drawing_context.line_width = 2.0
                drawing_context.stroke()
            drawing_context.font = font
            drawing_context.text_align = 'left'
            drawing_context.text_baseline = 'middle'
            drawing_context.fill_style = text_color if enabled else text_disabled_color
            drawing_context.fill_text(text, tx, cy + 1)
        if self.__focused:
            draw_focus_ring(drawing_context, canvas_rect)


class CheckBoxCanvasItem(AbstractCanvasItem):
    """A check box which can be toggled by the mouse, and by the space bar once it is focusable.

    It is not focusable to begin with: a check box drawn among other content takes the focus away from that content
    when it is clicked, which is right for a check box standing on its own as a control and wrong for one drawn as
    part of something else. Whatever draws it says which it is.
    """

    def __init__(self, text: typing.Optional[str] = None) -> None:
        super().__init__()
        self.wants_mouse_events = True
        self.__enabled = True
        self.__mouse_inside = False
        self.__mouse_pressed = False
        self.__check_state = "unchecked"
        self.__tristate = False
        self.__text = text if text is not None else str()
        self.__text_color = "#000"
        self.__text_disabled_color = "#888"
        self.__font = "12px"
        self.on_checked_changed: typing.Optional[typing.Callable[[bool], None]] = None
        self.on_check_state_changed: typing.Optional[typing.Callable[[str], None]] = None

    def close(self) -> None:
        self.on_checked_changed = None
        self.on_check_state_changed = None
        super().close()

    @property
    def enabled(self) -> bool:
        return self.__enabled

    @enabled.setter
    def enabled(self, value: bool) -> None:
        self.__enabled = value
        self.update()

    @property
    def tristate(self) -> bool:
        return self.__tristate

    @tristate.setter
    def tristate(self, value: bool) -> None:
        self.__tristate = value
        if not self.__tristate:
            self.checked = self.check_state == "checked"
        self.update()

    @property
    def check_state(self) -> str:
        return self.__check_state

    @check_state.setter
    def check_state(self, value: str) -> None:
        if self.tristate and value not in ("unchecked", "checked", "partial"):
            value = "unchecked"
        elif not self.tristate and value not in ("unchecked", "checked"):
            value = "unchecked"
        self.__check_state = value
        self.update()

    @property
    def checked(self) -> bool:
        return self.check_state == "checked"

    @checked.setter
    def checked(self, value: bool) -> None:
        self.check_state = "checked" if value else "unchecked"

    @property
    def text(self) -> str:
        return self.__text

    @text.setter
    def text(self, text: typing.Optional[str]) -> None:
        text = text if text is not None else str()
        if self.__text != text:
            self.__text = text
            self.update()

    @property
    def text_color(self) -> str:
        return self.__text_color

    @text_color.setter
    def text_color(self, value: str) -> None:
        if self.__text_color != value:
            self.__text_color = value
            self.update()

    @property
    def text_disabled_color(self) -> str:
        return self.__text_disabled_color

    @text_disabled_color.setter
    def text_disabled_color(self, value: str) -> None:
        if self.__text_disabled_color != value:
            self.__text_disabled_color = value
            self.update()

    @property
    def font(self) -> str:
        return self.__font

    @font.setter
    def font(self, value: str) -> None:
        if self.__font != value:
            self.__font = value
            self.update()

    def mouse_entered(self) -> bool:
        self.__mouse_inside = True
        self.update()
        return True

    def mouse_exited(self) -> bool:
        self.__mouse_inside = False
        self.update()
        return True

    def mouse_pressed(self, x: int, y: int, modifiers: UserInterface.KeyboardModifiers) -> bool:
        self.__mouse_pressed = True
        self.update()
        return True

    def mouse_released(self, x: int, y: int, modifiers: UserInterface.KeyboardModifiers) -> bool:
        self.__mouse_pressed = False
        self.update()
        return True

    def mouse_clicked(self, x: int, y: int, modifiers: UserInterface.KeyboardModifiers) -> bool:
        self._toggle_checked()
        return True

    def key_pressed(self, key: UserInterface.Key) -> bool:
        # the space bar toggles the check box, the way clicking it does. this only happens if the check box has
        # been made focusable, which is for whatever is drawing it to decide -- see the class comment.
        if self.enabled and key.text == " ":
            self._toggle_checked()
            return True
        return super().key_pressed(key)

    def _toggle_checked(self) -> None:
        if self.enabled:
            if self.check_state == "checked":
                self.check_state = "unchecked"
            else:
                self.check_state = "checked"
            if callable(self.on_checked_changed):
                self.on_checked_changed(self.check_state == "checked")
            if callable(self.on_check_state_changed):
                self.on_check_state_changed(self.check_state)

    @property
    def _mouse_inside(self) -> bool:
        return self.__mouse_inside

    @property
    def _mouse_pressed(self) -> bool:
        return self.__mouse_pressed

    def size_to_content(self, get_font_metrics_fn: typing.Callable[[str, str], UserInterface.FontMetrics]) -> None:
        """ Size the canvas item to the text content. """
        horizontal_padding = 4
        vertical_padding = 1
        check_box_size = 14
        font_metrics = get_font_metrics_fn(self.__font, self.__text)
        new_width = font_metrics.width + 2 * horizontal_padding + 14 + 4
        new_height = max(font_metrics.height, check_box_size) + 2 * vertical_padding
        self.intrinsic_size = Geometry.IntSize(new_height, new_width)

    def _get_composer(self, composer_cache: ComposerCache) -> typing.Optional[BaseComposer]:
        return CheckBoxCanvasItemComposer(self, self.layout_sizing, composer_cache, self.check_state, self.enabled, self.__mouse_inside, self.__mouse_pressed, self.focused, self.__text, self.__text_color, self.__text_disabled_color, self.__font)


class EmptyCanvasItemComposer(BaseComposer):
    def _repaint(self, drawing_context: DrawingContext.DrawingContext, canvas_rect: Geometry.IntRect, composer_cache: ComposerCache) -> None:
        pass


class EmptyCanvasItem(CellCanvasItem):
    """ Canvas item to act as a placeholder (spacer or stretch). """

    def __init__(self, background_color: typing.Optional[typing.Union[str, DrawingContext.LinearGradient]] = None, border: typing.Optional[CellBorder] = None) -> None:
        super().__init__()
        self.cell = Cell(background_color, border)


class RadioButtonGroup:

    def __init__(self, buttons: typing.Sequence[BitmapButtonCanvasItem]) -> None:
        self.__buttons = copy.copy(buttons)
        self.__current_index = 0
        self.on_current_index_changed: typing.Optional[typing.Callable[[int], None]] = None

        for index, button in enumerate(self.__buttons):
            button.checked = index == self.__current_index

        for index, button in enumerate(self.__buttons):
            def current_index_changed(index: int) -> None:
                self.__current_index = index
                for index, button in enumerate(self.__buttons):
                    button.checked = index == self.__current_index
                if callable(self.on_current_index_changed):
                    self.on_current_index_changed(self.__current_index)

            button.on_button_clicked = functools.partial(current_index_changed, index)

    def close(self) -> None:
        for button in self.__buttons:
            button.on_button_clicked = None
        self.on_current_index_changed = None

    @property
    def current_index(self) -> int:
        return self.__current_index

    @current_index.setter
    def current_index(self, value: int) -> None:
        self.__current_index = value
        for index, button in enumerate(self.__buttons):
            button.checked = index == self.__current_index


class DrawCanvasItemComposer(BaseComposer):
    def __init__(self, canvas_item: AbstractCanvasItem, layout_sizing: Sizing, composer_cache: ComposerCache, drawing_fn: typing.Callable[[DrawingContext.DrawingContext, Geometry.IntSize], None]) -> None:
        super().__init__(canvas_item, layout_sizing, composer_cache)
        self.__drawing_fn = drawing_fn

    def _repaint(self, drawing_context: DrawingContext.DrawingContext, canvas_rect: Geometry.IntRect, composer_cache: ComposerCache) -> None:
        with drawing_context.saver():
            drawing_context.translate(canvas_rect.left, canvas_rect.top)
            self.__drawing_fn(drawing_context, canvas_rect.size)


class DrawCanvasItem(AbstractCanvasItem):
    def __init__(self, drawing_fn: typing.Callable[[DrawingContext.DrawingContext, Geometry.IntSize], None]) -> None:
        super().__init__()
        self.__drawing_fn = drawing_fn

    def _get_composer(self, composer_cache: ComposerCache) -> typing.Optional[BaseComposer]:
        return DrawCanvasItemComposer(self, self.layout_sizing, composer_cache, self.__drawing_fn)


class DividerCanvasItemComposer(BaseComposer):
    def __init__(self, canvas_item: AbstractCanvasItem, layout_sizing: Sizing, composer_cache: ComposerCache, orientation: str, color: str) -> None:
        super().__init__(canvas_item, layout_sizing, composer_cache)
        self.__orientation = orientation
        self.__color = color

    def _repaint(self, drawing_context: DrawingContext.DrawingContext, canvas_rect: Geometry.IntRect, composer_cache: ComposerCache) -> None:
        with drawing_context.saver():
            drawing_context.begin_path()
            if self.__orientation == "vertical":
                drawing_context.move_to(canvas_rect.center.x, canvas_rect.top)
                drawing_context.line_to(canvas_rect.center.x, canvas_rect.bottom)
            else:
                drawing_context.move_to(canvas_rect.left, canvas_rect.center.y)
                drawing_context.line_to(canvas_rect.right, canvas_rect.center.y)
            drawing_context.stroke_style = self.__color
            drawing_context.stroke()


class DividerCanvasItem(AbstractCanvasItem):
    def __init__(self, *, orientation: typing.Optional[str] = None, color: typing.Optional[str] = None):
        super().__init__()
        self.__orientation = orientation or "vertical"
        if self.__orientation == "vertical":
            self.update_sizing(self.sizing.with_fixed_width(2))
        else:
            self.update_sizing(self.sizing.with_fixed_height(2))
        self.__color = color or "#CCC"

    def _get_composer(self, composer_cache: ComposerCache) -> typing.Optional[BaseComposer]:
        return DividerCanvasItemComposer(self, self.layout_sizing, composer_cache, self.__orientation, self.__color)


class ProgressBarCanvasItemComposer(BaseComposer):
    def __init__(self, canvas_item: AbstractCanvasItem, layout_sizing: Sizing, cache: ComposerCache, progress: float) -> None:
        super().__init__(canvas_item, layout_sizing, cache)
        self.__progress = progress

    def _repaint(self, drawing_context: DrawingContext.DrawingContext, canvas_rect: Geometry.IntRect, composer_cache: ComposerCache) -> None:
        progress = self.__progress
        canvas_size = canvas_rect.size
        canvas_rect_center = canvas_rect.center
        with drawing_context.saver():
            drawing_context.translate(canvas_rect.left, canvas_rect.top)
            drawing_context.begin_path()
            drawing_context.rect(0, 0, canvas_size.width, canvas_size.height)
            drawing_context.close_path()
            drawing_context.stroke_style = "#CCC"
            drawing_context.fill_style = "#CCC"
            drawing_context.fill()
            drawing_context.stroke()
            if canvas_size.width * progress >= 1:
                drawing_context.begin_path()
                drawing_context.rect(0, 0, canvas_size.width * progress, canvas_size.height)
                drawing_context.close_path()
                drawing_context.stroke_style = "#6AB"
                drawing_context.fill_style = "#6AB"
                drawing_context.fill()
                drawing_context.stroke()
            if canvas_size.height >= 16 and canvas_size.width * progress >= 50:  # TODO: use font metrics to find length of text
                progress_text = str(round(progress * 100)) + "%"
                drawing_context.begin_path()
                drawing_context.font = "12px sans-serif"
                drawing_context.text_align = 'right'
                drawing_context.text_baseline = 'middle'
                drawing_context.fill_style = "#fff"
                drawing_context.line_width = 2
                drawing_context.fill_text(progress_text, (canvas_size.width - 6) * progress, canvas_rect_center.y + 1)
                drawing_context.fill()
                drawing_context.close_path()
            elif canvas_size.height >= 16 and canvas_size.width * (1.0 - progress) >= 50 and progress > 0.0:  # TODO: use font metrics to find length of text
                progress_text = str(round(progress * 100)) + "%"
                drawing_context.begin_path()
                drawing_context.font = "12px sans-serif"
                drawing_context.text_align = 'left'
                drawing_context.text_baseline = 'middle'
                drawing_context.fill_style = "#000"
                drawing_context.line_width = 2
                drawing_context.fill_text(progress_text, (canvas_size.width - 6) * progress + 4, canvas_rect_center.y + 1)
                drawing_context.fill()
                drawing_context.close_path()


class ProgressBarCanvasItem(AbstractCanvasItem):
    def __init__(self) -> None:
        super().__init__()
        self.__enabled = True
        self.__progress = 0.0  # 0.0 to 1.0
        self.update_sizing(self.sizing.with_fixed_height(4))

    def _get_composer(self, composer_cache: ComposerCache) -> typing.Optional[BaseComposer]:
        return ProgressBarCanvasItemComposer(self, self.layout_sizing, composer_cache, self.__progress)

    @property
    def enabled(self) -> bool:
        return self.__enabled

    @enabled.setter
    def enabled(self, value: bool) -> None:
        self.__enabled = value
        self.update()

    @property
    def progress(self) -> float:
        return self.__progress

    @progress.setter
    def progress(self, value: float) -> None:
        self.__progress = min(max(value, 0.0), 1.0)
        self.update()


class TimestampCanvasItemComposer(BaseComposer):
    def __init__(self, canvas_item: AbstractCanvasItem, layout_sizing: Sizing, cache: ComposerCache, timestamp_str: str) -> None:
        super().__init__(canvas_item, layout_sizing, cache)
        self.__timestamp_str = timestamp_str

    def _repaint(self, drawing_context: DrawingContext.DrawingContext, canvas_rect: Geometry.IntRect, composer_cache: ComposerCache) -> None:
        timestamp_str = self.__timestamp_str
        if timestamp_str:
            with drawing_context.saver():
                drawing_context.translate(canvas_rect.left, canvas_rect.top)
                drawing_context.timestamp(timestamp_str)


class TimestampCanvasItem(AbstractCanvasItem):
    def __init__(self) -> None:
        super().__init__()
        self.timestamp: typing.Optional[datetime.datetime] = None
        self.__timestamp_ns = 0
        self.__used_timestamp_ns = 0

    @property
    def timestamp_ns(self) -> int:
        return self.__timestamp_ns

    @timestamp_ns.setter
    def timestamp_ns(self, value: int) -> None:
        if value != self.__timestamp_ns or value != self.__used_timestamp_ns:
            self.__timestamp_ns = value
            self.__used_timestamp_ns = value
            self._invalidate_composer()

    def _get_composer(self, composer_cache: ComposerCache) -> typing.Optional[BaseComposer]:
        timestamp_str = str()
        if self.__used_timestamp_ns:
            timestamp_str = str(self.__used_timestamp_ns)
            self.__used_timestamp = 0
        elif self.__timestamp_ns:
            # tell host to use last timestamp it knows about.
            timestamp_str = "last"
        return TimestampCanvasItemComposer(self, self.layout_sizing, composer_cache, timestamp_str)


def load_rgba_data_from_bytes(b: bytes, format: typing.Optional[str] = None) -> typing.Optional[DrawingContext.RGBA32Type]:
    extension = "." + format if format else None
    image_argb = imageio.imread(typing.cast(typing.BinaryIO, b), extension=typing.cast(str, extension))
    if image_argb is not None:
        image_rgba = numpy.zeros_like(image_argb)
        image_rgba[:, :, 0] = image_argb[:, :, 2]
        image_rgba[:, :, 1] = image_argb[:, :, 1]
        image_rgba[:, :, 2] = image_argb[:, :, 0]
        image_rgba[:, :, 3] = image_argb[:, :, 3]
        return image_rgba.view(numpy.uint32).reshape(image_rgba.shape[:-1])
    return None


def load_bitmap_from_bytes(b: bytes, format: typing.Optional[str] = None) -> typing.Optional[Bitmap.Bitmap]:
    return Bitmap.promote_bitmap(load_rgba_data_from_bytes(b, format))
