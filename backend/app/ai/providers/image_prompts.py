"""Shared product-photo prompts used by all image editing providers."""

from __future__ import annotations

from typing import Any

IMAGE_VARIANTS: tuple[tuple[str, str], ...] = (
    (
        "studio",
        "Create a high-end clean studio product photograph. Preserve the exact source product identity, "
        "geometry, proportions, colors, materials, logos and visible labels. Change only background and studio lighting.",
    ),
    (
        "lifestyle",
        "Create a realistic lifestyle product photograph in an appropriate environment. Preserve the product itself "
        "as faithfully as possible. Change the surroundings and lighting, not the product design.",
    ),
    (
        "editorial",
        "Create a premium editorial product photograph with sophisticated composition and background. Keep the source "
        "product recognizable and faithful. Do not add, remove or redesign product components.",
    ),
)


def build_variant_prompt(instruction: str, description: dict[str, Any]) -> str:
    """Add the product facts/constraints to a shared variant instruction."""
    subject = str(description.get("subject") or "the product").strip()
    product_description = str(
        description.get("description_en") or description.get("description") or ""
    ).strip()
    constraints_value = description.get("preservation_constraints") or []
    if isinstance(constraints_value, str):
        constraints = constraints_value.strip()
    else:
        constraints = "; ".join(str(item).strip() for item in constraints_value if str(item).strip())
    colors_value = description.get("colors") or []
    colors = ", ".join(str(item) for item in colors_value) if not isinstance(colors_value, str) else colors_value
    materials_value = description.get("materials") or []
    materials = ", ".join(str(item) for item in materials_value) if not isinstance(materials_value, str) else materials_value

    context = [f"Subject: {subject}."]
    if product_description:
        context.append(f"Product description: {product_description}.")
    if colors:
        context.append(f"Known product colors: {colors}.")
    if materials:
        context.append(f"Known product materials: {materials}.")
    if constraints:
        context.append(f"Preservation constraints: {constraints}.")
    context.append(
        "The input image is the authoritative reference. Do not invent, rewrite, replace or distort visible "
        "brand names, packaging, logos, labels, symbols, product parts or text."
    )
    return f"{instruction}\n" + "\n".join(context)
