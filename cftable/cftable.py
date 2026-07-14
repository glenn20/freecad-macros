"""variant_links.py: Create a configuration table and generate variants of a PartDesign Body.

FreeCAD script to create a configuration table in a spreadsheet and generate variants of a
PartDesign Body based on the values in the configuration table.

The script creates an Enum property on the body with the variant names as options, and sets up
expressions to update the variable values in the VarSet based on the selected variant.
It then creates new variants of the body as Std::Link objects with the appropriate property
values and placements.

"""

from __future__ import annotations

import itertools
import re
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Self

import FreeCAD as fc  # pyright: ignore[reportMissingModuleSource]
import Part  # pyright: ignore[reportMissingModuleSource]

if TYPE_CHECKING:
    from collections.abc import Generator, Iterable, Sequence

    import Spreadsheet  # pyright: ignore[reportMissingModuleSource]


DEFAULT_VARIANT_SELECTOR_NAME = "VariantName"
DEFAULT_VARSET_NAME = "VarSet"
DEFAULT_SPREADSHEET_NAME = "Configuration_Table"
LINK_COPY_ON_CHANGE_MODE = "Enabled"
HEADER_FORMAT = {"center", "bold"}
DYNAMIC_ROW_FORMAT = {"right", "bold", "italic"}
VALUES_FORMAT = {"right"}
DEFAULT_VARIANT_NAMES = ("Variant1", "Variant2")

SPREADSHEET_NUM_LETTERS = 26


ROW_RIGHT = (1, 0)
ROW_LEFT = (-1, 0)
COL_DOWN = (0, 1)
COL_UP = (0, -1)


# Script functions
# def check_type[T](value: Any, expected_type: type[T]) -> T:
#     """Ensure that a value is of the expected type, or raise a TypeError with a descriptive message."""
#     if not isinstance(value, expected_type):
#         msg = f"Invalid value '{value}': expected {expected_type.__name__}, got {type(value).__name__}."
#         raise TypeError(msg)
#     return value


def check_name(value: Any) -> str:
    """Ensure that a value is a non-empty string, or raise a ValueError with a descriptive message."""
    if not isinstance(value, str):
        msg = f"Invalid value '{value}': expected str, got {type(value).__name__}."
        raise TypeError(msg)
    v = value.strip()
    if not v:
        msg = f"Invalid value '{value}': expected a non-empty string."
        raise ValueError(msg)
    if not re.match(r"^[a-zA-Z_][a-zA-Z0-9_ ]*$", v):
        msg = (
            f"Invalid name '{value}': expected a name (alphanumeric characters "
            "and underscores, not starting with a digit)."
        )
        raise ValueError(msg)
    return v


def split_cellref(cell_str: str) -> tuple[str, str]:
    """Split a cell reference string like "A1" into its column and row components."""
    if not (match := re.match(r"([a-zA-Z]+)(\d+)", cell_str)):
        msg = f"Invalid cell format: {cell_str}. Expected format like 'A1'."
        raise ValueError(msg)
    colstr, rowstr = match.groups()
    return colstr.upper(), rowstr


def from_cellref(cell_str: str) -> tuple[int, int]:
    """Get the row and column numbers for a given spreadsheet cell reference.

    Eg. "A1" -> (0, 0), "B1" -> (1, 0), "Z3" -> (25, 2), "AA1" -> (26, 0), etc.
    Possible exceptions: (ValueError).
    """
    colstr, rowstr = split_cellref(cell_str)

    col = 0
    for c in colstr.upper():
        if not c.isalpha():
            msg = f"Invalid column string: {colstr}. Expected only letters."
            raise ValueError(msg)
        col = col * SPREADSHEET_NUM_LETTERS + (ord(c) - ord("A") + 1)
    col = col - 1

    row = int(rowstr) - 1

    return col, row


def to_cellref(col: int, row: int) -> str:
    """Get the spreadsheet cell reference for a given column and row number."""
    col_str = ""
    col += 1
    while col > 0:
        col, remainder = divmod(col - 1, SPREADSHEET_NUM_LETTERS)
        col_str = chr(remainder + ord("A")) + col_str
    row_str = str(row + 1)
    return f"{col_str}{row_str}"


@dataclass(frozen=True)
class Cell(str):
    """A class to hold a cell reference in the spreadsheet.

    Cells are represented as strings like "A1", and adds the `col` and `row`
    attributes to easily access them as column and row numbers.
    """

    __slots__ = ("col", "row")

    col: int
    row: int

    def __new__(cls, col: int, row: int) -> Self:
        """Create a cell from a cell column and row."""
        return super().__new__(cls, to_cellref(col, row))

    @classmethod
    def from_str(cls, cell_ref: str) -> Cell:
        """Create a cell from a cell reference string like "A1"."""
        col, row = from_cellref(cell_ref)
        return Cell(col, row)

    def ref(self) -> str:
        """Get the full spreadsheet cell reference for this cell."""
        return str(self)

    def col_ref(self) -> str:
        """Get the column reference for this cell."""
        colstr, _rowstr = split_cellref(str(self))
        return colstr

    def row_ref(self) -> str:
        """Get the row reference for this cell."""
        _colstr, rowstr = split_cellref(str(self))
        return rowstr

    def next(
        self,
        step: tuple[int, int] = ROW_RIGHT,
        *,
        count: int | None = None,
        stop: Cell | None = None,
    ) -> Generator[Cell, None, None]:
        """Yield references to the next cells in the given direction."""
        cell = self
        while True:
            if stop and (cell.col >= stop.col or cell.row >= stop.row):
                break
            if count is not None and (count := count - 1) < 0:
                break
            yield cell
            cell = cell.add(step)

    def row_right(self, count: int | None = None) -> Generator[Cell, None, None]:
        """Yield references to the next cells to the right of this cell."""
        return self.next(ROW_RIGHT, count=count)

    def row_left(self, count: int | None = None) -> Generator[Cell, None, None]:
        """Yield references to the next cells to the left of this cell."""
        return self.next(ROW_LEFT, count=count)

    def col_down(self, count: int | None = None) -> Generator[Cell, None, None]:
        """Yield references to the next cells down from this cell."""
        return self.next(COL_DOWN, count=count)

    def col_up(self, count: int | None = None) -> Generator[Cell, None, None]:
        """Yield references to the next cells up from this cell."""
        return self.next(COL_UP, count=count)

    def range(
        self,
        *,
        end: str | tuple[int, int] | None = None,
        delta: str | tuple[int, int] | None = None,
    ) -> str:
        """Return a cell range string suitable for use in a spreadsheet formula."""
        if delta is not None:
            end = self.add(delta)
        elif end is not None:
            if isinstance(end, tuple):
                end = Cell(*end)
        else:
            msg = "Either `end` or `delta` must be provided."
            raise ValueError(msg)
        return f"{self!s}:{end!s}"

    def add(self, other: str | tuple[int, int] | int, row: int | None = None) -> Cell:
        """Return a new Cell with the given column and row deltas added to this cell."""
        if isinstance(other, tuple):
            col, row = other
        elif isinstance(other, Cell):
            col, row = other.col, other.row
        elif isinstance(other, str):
            col, row = from_cellref(other)
        elif isinstance(other, int) and row is not None:
            col = other
        else:
            msg = f"Unsupported type(s) for add: {type(self).__name__} and '{type(other).__name__}'."
            raise TypeError(msg)
        return Cell(self.col + col, self.row + row)

    def __add__(self, other: str) -> Cell:
        """Add two cells together by adding their column and row numbers."""
        return self.add(other)


class CFTable:
    """A class to hold data about the configuration table.

    A FreeCAD Configuration Table is a table in a spreadsheet that holds variable values for different
    variants of a Body. The table has a specific structure, with the column headings in the first row,
    the dynamic values in the second row, and the variable values for each variant in the subsequent rows.

    eg. for a configuration table with 3 variables and 4 variants, starting at cell A1, the structure
    would be:

        | |      A      |      B     |     C      |     D      |
        |1| VariantName | variable_1 | variable_2 | variable_3 |  # Headings row
        |2|-------------|------------|------------|------------|
        |3|   Medium    |          4 |          5 |          6 |  # Dynamic row
        |4|-------------|------------|------------|------------|
        |5| Small       |          1 |          2 |          3 |  # Variants rows
        |6| Medium      |          4 |          5 |          6 |
        |7| Large       |          7 |          8 |          9 |
        |8| Extra Large |         10 |         11 |         12 |

    The values in the dynamic row are automatically updated using expressions based on the "selected
    variant" and should NOT be manually edited.

    The "selected variant" is determined by the value of an Enum property on the Body. The Enum
    property is linked to the `Variant` cell in the configuration table. You can edit, add, or
    remove variants by editing the rows in the spreadsheet, and the Enum property will automatically
    update to reflect the changes (may need to perform a recompute).

    The Configuration Table can be placed anywhere in the spreadsheet and defaults to cell "A1".
    """

    # fmt: off
    # Type declarations for the instance variables
    sheet:                  Spreadsheet.Sheet
    body:                   Part.BodyBase
    is_active:              bool
    variant_selector_name:  str

    # Initial cell references for the different parts of the table,
    # which will be updated based on the starting cell in the constructor.
    cell_start:             Cell = Cell.from_str("A1")
    cell_header1:           Cell = Cell.from_str("A1")
    cell_variable1:         Cell = Cell.from_str("B1")
    cell_dynamic_row1:      Cell = Cell.from_str("A2")
    cell_variant1:          Cell = Cell.from_str("A3")
    cell_values1:           Cell = Cell.from_str("B3")
    # fmt: on

    def __init__(
        self,
        *,
        body: Part.BodyBase,
        sheet: Spreadsheet.Sheet,
        cell: str = "A1",
        variant_selector_name: str = "",
    ) -> None:
        """Parse a cell reference in the format 'A1' into its column and row components."""
        # fmt: off
        self.sheet                  = sheet
        self.body                   = body
        self.is_active              = False

        cls                         = type(self)
        start                       = Cell.from_str(cell)
        self.cell_start             = cls.cell_start.add(start)
        self.cell_header1           = cls.cell_header1.add(start)
        self.cell_variant1          = cls.cell_variant1.add(start)
        self.cell_variable1         = cls.cell_variable1.add(start)
        self.cell_values1           = cls.cell_values1.add(start)
        # fmt: on

        self.variant_selector_name = (
            variant_selector_name or self.get_variant_selector_name() or DEFAULT_VARIANT_SELECTOR_NAME
        )
        self.format_table()

    def get(self, cell: Cell) -> str | float | int | None:
        """Get the value of a cell in the spreadsheet."""
        try:
            v = self.sheet.get(cell)
        except ValueError:
            return None
        if not isinstance(v, (str, int, float)) and v is not None:
            msg = f"Unexpected value type in cell {cell}: {type(v).__name__}. Expected str, int, float, or None."
            raise TypeError(msg)
        return v

    def set(self, cell: Cell, value: str) -> None:
        """Set the value of a cell in the spreadsheet."""
        self.sheet.set(cell, value)

    def clear(self, cell: Cell) -> None:
        """Clear the value of a cell in the spreadsheet."""
        self.sheet.clear(cell)

    def get_variant_selector_name(self) -> str:
        """Get the name of the variant selector property from the top-left cell of the table (eg. "VariantName")."""
        value = self.get(self.cell_header1)
        return check_name(value) if value else ""

    def get_variant_names_from_sheet(self) -> tuple[str, ...]:
        """Get variant names from the first column of the table, starting from the 3rd row.

        The variant names are expected to be in the first column of the table, starting from the
        third row. The method will read consecutive non-empty cells in that column and return
        their values as a tuple of strings.
        """
        values = self._get_consecutive_cells(self.cell_variant1, "|")
        return tuple(check_name(v) for v in values)

    def get_variable_names_from_sheet(self) -> tuple[str, ...]:
        """Get variable names from the column headings of the table, starting from the 2nd column.

        The variable names are expected to be in the first row of the table, starting from the
        second column. The method will read consecutive non-empty cells in that row and return
        their values as a tuple of strings.
        """
        values = self._get_consecutive_cells(self.cell_variable1, "-")
        return tuple(check_name(v) for v in values)

    def _get_consecutive_cells(self, cell: Cell, direction: str) -> tuple[str | float, ...]:
        """Get a tuple of values from consecutive non-empty cells starting from a given cell."""
        values = self.sheet.cells[f"{cell}:{direction}"]  # type: ignore[index]
        # We need to handle None values and empty strings, as the spreadsheet may return None for empty cells,
        # and we want to stop at the first empty cell.
        return tuple(itertools.takewhile(lambda v: v is not None and v != "", values))

    def write_column(self, start_cell: Cell, values: Iterable[str | float | None]) -> None:
        """Fill a column of the table with the given values, starting from the specified row."""
        for cell, value in zip(start_cell.col_down(), values):
            if value is not None:
                self.set(cell, str(value))
            else:
                self.clear(cell)

    def populate(
        self,
        variable_values: dict[str, Sequence[float]] | None = None,
        variants: Sequence[str] = (),
    ) -> None:
        """Populate the configuration table with the given variable and variant names."""
        if not variable_values:
            variable_values = {var: [] for var in self.get_variable_names_from_sheet()}
        if not variants:
            variants = self.get_variant_names_from_sheet() or DEFAULT_VARIANT_NAMES

        # First column: remember to ensure there is a blank cell after the last row
        self.write_column(self.cell_header1, (self.variant_selector_name, None, *variants, None))
        # Remaining columns:
        variablename_cells = self.cell_variable1.row_right()
        for (var_name, values), cell in zip(variable_values.items(), variablename_cells):
            # Only write new values if the first value in the column is empty, to avoid overwriting existing values.
            vstr = (str(v) for v in values) if self.get(cell.add(0, 2)) is None else []
            self.write_column(cell, (var_name, None, *vstr))
        # Ensure the cell after the last variable in the first row is cleared so we can identify
        # the last variable column.
        self.clear(cell := cell.add(ROW_RIGHT))
        self.sheet.recompute()

        # Fill in missing values in the table with the previous value in the column.
        for column in self.cell_values1.row_right(len(variable_values)):
            prev_value = "0"
            for cell in column.col_down(len(variants)):
                if (value := self.get(cell)) is None or value == "":
                    self.set(cell, prev_value)
                else:
                    prev_value = str(value)

        self.format_table()
        self.sheet.recompute()
        self.sheet.Document.recompute()

    def format_table(self) -> None:
        """Apply formatting to the configuration table to make it easier to read and use."""
        # Create some nice formatting for the header and dynamic rows and variantnames column.
        self.sheet.recompute()
        num_cols = len(self.get_variable_names_from_sheet()) + 1
        num_rows = len(self.get_variant_names_from_sheet()) + 2
        self.sheet.setStyle(self.cell_header1.range(delta=(num_cols - 1, 0)), HEADER_FORMAT, "add")
        self.sheet.setStyle(self.cell_header1.range(delta=(0, num_rows - 1)), HEADER_FORMAT, "add")
        self.sheet.setStyle(self.cell_dynamic_row1.range(delta=(num_cols - 1, 0)), DYNAMIC_ROW_FORMAT, "add")

    def activate(self) -> None:
        """Initialise the dynamic row of the config table and add the selector property to the body.

        The cells in the dynamic row show the variant name selected in the body and the variant values.
        """
        ### Activate the Enum property on the Body.

        # Create an Enum property on the body which the user will use to select which variant is
        # active. The enum values are linked to the variant names in the first column of the table,
        # and will update automatically when variants are added, edited, or removed in the
        # spreadsheet.
        self.body.addProperty(
            "App::PropertyEnumeration",
            self.variant_selector_name,
            doc="Variant name to select from the Configuration Table",
        )
        # The `.cells[<<A3:|>>]` expression will return all consecutive non-empty cells
        # in the first column of the table starting from the 3rd row, which are the variant names.
        self.body.setExpression(
            f"{self.variant_selector_name}.Enum",
            f"{self.sheet.FullName}.cells[<<{self.cell_variant1}:|>>]",
        )
        self.body.recompute()

        ### Activate the dynamic row in the spreadsheet.

        # Setup the dynamic row of the configuration table to update based on the value of the
        # Enum property on the body. The dynamic row will show the variant name and
        # variable values for the selected variant.
        self.sheet.recompute()
        variant_selector_fullname = f"{self.body.FullName}.{self.variant_selector_name}"
        self.set(self.cell_dynamic_row1, f"=hiddenref({variant_selector_fullname}.String)")

        variable_names = self.get_variable_names_from_sheet()
        firstcell = self.cell_dynamic_row1.add(ROW_RIGHT)
        lastcell = firstcell.add(len(variable_names) - 1, 0)
        values_row1_ref = self.cell_values1.row_ref()  # Row of the first variant
        self.sheet.setExpression(
            f".cells.Bind.{firstcell}.{lastcell}",
            f"tuple("
            f"  .cells,"
            f"  <<{firstcell.col_ref()}>> + str(hiddenref({variant_selector_fullname})+{values_row1_ref}),"
            f"  <<{lastcell.col_ref()}>> + str(hiddenref({variant_selector_fullname})+{values_row1_ref})"
            f")",
        )

        ### Activate the Spreadsheet aliases.

        # Use the name in the header row as an alias for the cells in the dynamic row.
        # These aliases are used by varsets and expressions in sketches, etc to reference
        # dimensions from the configuration table.
        dynamic_row = self.cell_dynamic_row1.row_right()
        self.sheet.setAlias(next(dynamic_row), self.variant_selector_name)
        for cell, var_name in zip(dynamic_row, variable_names):
            self.sheet.setAlias(cell, var_name)

        self.body.recompute()  # Recompute the Enum property from the sheet
        self.sheet.recompute()  # Recompute the dynamic row from the Enum property
        self.body.recompute()  # Recompute expressions in the body which reference the configuration table.
        self.body.Document.recompute()
        # VarSets which reference the configuration table will also need to be recomputed

        self.is_active = True

    def deactivate(self) -> None:
        """Clear the dynamic row of the configuration table."""
        ### Disable the dynamic row in the spreadsheet.

        num_variables = len(self.get_variable_names_from_sheet())
        firstcell = self.cell_dynamic_row1.add(ROW_RIGHT)
        lastcell = firstcell.add(num_variables - 1, 0)
        self.sheet.setExpression(f".cells.Bind.{firstcell}.{lastcell}", None)

        ### Disable the Spreadsheet aliases.

        for cell in self.cell_dynamic_row1.row_right(count=num_variables + 1):
            self.sheet.clear(cell)
            self.sheet.setAlias(cell, "")
        self.sheet.recompute()  # Recompute the dynamic row from the Enum property

        ### Disable the Enum property on the Body.

        # Remove the variant_selector_name property Enum from the body.
        self.body.setExpression(f"{self.variant_selector_name}.Enum", None)
        self.body.removeProperty(self.variant_selector_name)
        self.body.recompute()  # Recompute the Enum property from the sheet
        self.body.Document.recompute()

        self.is_active = False


class CFTableWithVarset(CFTable):
    """Class to hold information about the configuration table and its links to the body and VarSet."""

    varset: fc.DocumentObject

    def __init__(
        self,
        body: Part.BodyBase,
        sheet: Spreadsheet.Sheet,
        varset: fc.DocumentObject,
        *,
        cell: str = "A1",
        variant_selector_name: str = "",
    ) -> None:
        """Initialize the configuration table and set up the links to the body and VarSet."""
        super().__init__(sheet=sheet, body=body, cell=cell, variant_selector_name=variant_selector_name)
        self.varset = varset

    def populate_from_varset(
        self,
        variables: Sequence[str] = (),
        variants: Sequence[str] = (),
    ) -> None:
        """Populate the configuration table with variable values from the VarSet."""
        variables = variables or self.get_variable_names_from_sheet()
        variable_values = dict(self.get_variable_values_from_varset(variables))

        # Fill in/update the spreadsheet with the variable and variant names and values.
        super().populate(variable_values, variants)

    def activate(self) -> None:
        """Activate the configuration table to control the body variants.

        - set up the dynamic row in the spreadsheet,
        - create a new Enum property on the body which is used to select the variant, and
        - update the VarSet with expressions linked to the dynamic row in the spreadsheet.
        """
        variables = self.get_variable_names_from_sheet()  # Get the variable names from the spreadsheet
        # Check variables in the spreadsheet are valid and exist in the VarSet before we set any expressions.
        for _ in self.get_variable_values_from_varset(variables):
            pass

        # Install the expressions for the cells in the dynamic row of the configuration table.
        super().activate()

        # Create expressions in the VarSet to reference the cells in the dynamic row of the spreadsheet.
        for var in variables:
            self.varset.setExpression(var, f"{self.sheet.FullName}.{var}")

        self.varset.recompute()
        self.body.recompute()
        self.varset.recompute()
        self.body.Document.recompute()

    def deactivate(self) -> None:
        """Deactivate the configuration table and remove all links from the body and VarSet."""
        # Deactivate the varset expressions which reference the spreadsheet cells
        for var, expression in self.varset.ExpressionEngine:
            if self.sheet.Name in expression:
                # Sets the variable to its current value and removes the expression.
                self.varset.clearExpression(var)
        super().deactivate()
        self.varset.recompute()
        self.body.recompute()
        self.body.Document.recompute()

    def get_variable_values_from_varset(
        self,
        variables: Sequence[str] | None = None,
        *,
        skip_missing: bool = True,
    ) -> Generator[tuple[str, Sequence[float]], None, None]:
        """Get the variable values from the VarSet and return them as a generator of (name, value) tuples.

        If no variable names provided, use all the editable, numeric variables in the VarSet.
        """
        skip_var_on_error = not variables
        variables = variables or self.varset.PropertiesList
        expression_vars = {var for var, _ in self.varset.ExpressionEngine}

        def err(var: str, value: Any, reason: str) -> None:
            if not skip_var_on_error:
                msg = f"Error: variable '{self.varset.FullName}.{var}'={value!r}: {reason}."
                raise ValueError(msg)

        for var in variables:
            value = getattr(self.varset, var, None)
            if value is None:
                if not skip_missing:
                    err(var, value, "does not exist")
                yield var, ()
            elif var in expression_vars:
                err(var, value, "has an expression defined")
            elif self.varset.getEditorMode(var):
                err(var, value, "is not editable")
            elif type(value).__name__ == "Quantity":
                yield var, (value.Value,)
            elif isinstance(value, (int, float)):
                yield var, (value,)
            else:
                err(var, value, "is not numeric")
        return None


def get_object(
    obj: fc.DocumentObject | None,
    doc: fc.Document,
    name: str,
    obj_type: str,
    *,
    add: bool = True,
) -> fc.DocumentObject:
    """Get an object by name from the document, or add it if it doesn't exist."""
    new = obj or doc.getObjectsByLabel(name) or doc.getObject(name) or (doc.addObject(obj_type, name) if add else None)
    if isinstance(new, list):  # getObjectsByLabel returns a list of objects with the same label
        if len(new) == 1:
            new = new[0]
        elif len(new) > 1:
            msg = f"Multiple objects with label '{name}' found in the document. Please ensure labels are unique."
            raise ValueError(msg)
    if new is None or not isinstance(new, fc.DocumentObject):
        msg = f"Object '{name}' is not a valid FreeCAD DocumentObject."
        raise TypeError(msg)
    if new.TypeId != obj_type:
        msg = f"Object '{name}' is not of type '{obj_type}'. Found type: '{new.TypeId}'."
        raise TypeError(msg)
    return new


def get_object_by_type(  # noqa: PLR0913
    obj: Any | None,
    doc: fc.Document,
    name: str,
    obj_type: str,
    expected_type: type,
    *,
    add: bool = True,
) -> Any:
    """Get an object by name from the document, or add it if it doesn't exist, and ensure it is of the expected type."""
    new = get_object(obj, doc, name, obj_type, add=add)
    if not isinstance(new, expected_type):
        msg = f"Object '{name}' is not of type '{expected_type.__name__}'. Found type: '{type(new).__name__}'."
        raise TypeError(msg)
    return new


def create_configuration_table_from_varset(
    *,
    body_name: str = "",
    varset_name: str = DEFAULT_VARSET_NAME,
    sheet_name: str = DEFAULT_SPREADSHEET_NAME,
    cell: str = "A1",
) -> CFTableWithVarset:
    """Create a `configuration table` in a spreadsheet from variables in a VarSet.

    This helper functions is designed to simplify the creation of a configuration table and the
    setup of the links between the table, the Part Body and the VarSet and should do the right
    thing in most cases with just the default arguments.
    - `body_name`: The Part Body to which the configuration table will be linked (default: active object).
    - `varset_name`: The VarSet containing the variables to be used in the configuration table
      (default: a VarSet named "VarSet" in the document).
    - `sheet_name`: An optional existing spreadsheet to use for the configuration table. If not provided,
      an existing or new spreadsheet named "Configuration_Table" will be used.
    - `cell`: The top-left cell of the configuration table in the spreadsheet (default "A1").
    """
    doc = fc.ActiveDocument
    assert isinstance(doc, fc.Document), "No active document found."
    body = get_object_by_type(None, doc, body_name, "PartDesign::Body", Part.BodyBase, add=False)
    varset = get_object_by_type(None, doc, varset_name, "App::VarSet", fc.DocumentObject, add=False)
    sheet = get_object(None, doc, sheet_name, "Spreadsheet::Sheet", add=True)
    assert isinstance(sheet, Spreadsheet.Sheet), "Failed to create or find a valid Spreadsheet::Sheet."

    return CFTableWithVarset(
        body=body,
        varset=varset,
        sheet=sheet,
        cell=cell,
    )


def get_active_body() -> Part.BodyBase:
    """Get the active Part Body in the active document."""
    doc = fc.Gui.ActiveDocument
    assert isinstance(doc, fc.Document), "No active document found."
    view = doc.ActiveView
    assert isinstance(view, fc.Gui.MDIViewPy), "No active view found in the document."
    body = view.getActiveObject("pdbody")
    assert isinstance(body, Part.BodyBase), "No active Part Body found in the view."
    return body


def run_cftable(body_name: str = "") -> CFTable:
    """Exercise the creation of a configuration table and variants."""
    if not body_name:
        body = get_active_body()
        body_name = body.Name if body else ""

    table = create_configuration_table_from_varset(body_name=body_name)

    table.populate_from_varset(
        # variables=["top_width", "groove_offset", "bolt_hole_x", "bolt_hole_y"],
        # variants=["front right", "front left", "rear right", "rear left"],
    )
    return table


t = run_cftable("Body")
