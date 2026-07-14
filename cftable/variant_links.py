"""variant_links.py: Create a configuration table and generate variants of a PartDesign Body.

FreeCAD script to create a configuration table in a spreadsheet and generate variants of a
PartDesign Body based on the values in the configuration table.

The script creates an Enum property on the body with the variant names as options, and sets up
expressions to update the variable values in the VarSet based on the selected variant.
It then creates new variants of the body as Std::Link objects with the appropriate property
values and placements.

"""

from __future__ import annotations

import math

import FreeCAD as fc  # pyright: ignore[reportMissingModuleSource]
import Part  # pyright: ignore[reportMissingModuleSource]

LINK_COPY_ON_CHANGE_MODE = "Enabled"


def translation_increment(x: float) -> float:
    """Calculate a base translation delta based on the size of the bounding box.

    To be used for placing the variants.
    """
    x *= 1.1
    num = x / 10.0
    exponent = math.floor(math.log10(num))
    digit = int(num // (10**exponent))  # Get the leading digit of the number
    return (10 if digit > 7 else 5 if digit > 3 else digit) * (10**exponent)  # noqa: PLR2004


def normalise_offset(x: float, *, increment: float | bool = True) -> float:
    """Normalise the offset to be at least 10mm, or 10% of the original size, whichever is larger."""
    if increment is False:
        return x
    if increment is True:
        increment = translation_increment(x)
    return ((x // increment) + 1) * increment


X = fc.Vector(1, 0, 0)
Y = fc.Vector(0, 1, 0)
Z = fc.Vector(0, 0, 1)
ZERO = fc.Vector(0, 0, 0)


def create_variant_links(
    body: Part.BodyBase,
    variant_selector_name: str,
    *,
    spacing: fc.Vector = X * 1.1,
    offset: fc.Vector = ZERO,
    increment: bool | float = True,
) -> tuple[fc.DocumentObject, ...]:
    """Create variant links of the body as Std::Link objects.

    The links are created based on the variant names in the configuration table.
    """
    # Sanity checks
    if variant_selector_name not in body.PropertiesList:
        msg = (
            f"The body does not contain the property '{variant_selector_name}'. "
            "Please create the Enum property on the body before running this method."
        )
        raise AttributeError(msg)
    variants = body.getEnumerationsOfProperty(variant_selector_name)
    if not variants:
        msg = f"The property '{variant_selector_name}' does not have any enumeration values."
        raise ValueError(msg)

    # Set the property status to 'CopyOnChange' so that when we copy the body to create a new variant,
    # the value of the Enum property will be copied to the new variant. This allows us to have different
    # variants of the body with different values of the Enum property.
    body.setPropertyStatus(variant_selector_name, "CopyOnChange")
    variant_links = []
    doc = body.Document
    base = body.Placement.Base
    offset = fc.Vector(0, 0, 0)
    for variant in variants:
        if variant == getattr(body, variant_selector_name):
            continue  # Skip the variant used by the original body
        # Create a new variant by creating a Std::Link and giving it a label based on the variant name.
        link = doc.addObject("App::Link", "Link")
        link.setLink(body)
        link.Label = f"{body.Label} - {variant}"
        link.LinkCopyOnChange = LINK_COPY_ON_CHANGE_MODE
        # Set the value of the `VariantName` property on the link to the current variant name.
        # This will cause the expressions in the configuration table to update the variable values.
        setattr(link, variant_selector_name, variant)

        # Move the variant away from the original body based on the bounding box size and the specified direction.
        link.recompute()
        bbox = link.Shape.BoundBox
        offset += (spacing * bbox) + offset
        if increment:
            offset = fc.Vector(
                normalise_offset(offset.x, increment=increment),
                normalise_offset(offset.y, increment=increment),
                normalise_offset(offset.z, increment=increment),
            )

        link.Placement = fc.Placement(base + offset, fc.Rotation())
        link.recompute()
        variant_links.append(link)
    doc.recompute()
    return tuple(variant_links)


def delete_variant_links(body: Part.BodyBase | None = None) -> None:
    """Delete the variant links created by this configuration table."""
    if body is None:
        try:
            body = fc.Gui.activeView().getActiveO   bject("pdbody")
        except AttributeError:
            raise RuntimeError("No active body found.")
        if body is None:
            raise RuntimeError("No active body found.")
    if (doc := body.Document) is None:
        raise RuntimeError("No active document found.")
     # Find all the Std::Link objects in the document that are linked to the body and have the same value of the Enum property.
    for link in doc.findObjects("App::Link"):
        if not isinstance(link, fc.DocumentObject):
            continue
        if link.TypeId == "App::Link" and link.getLinkedObject() == body:
            doc.removeObject(link.Name)
    doc.recompute()
