"""Routes this build can dispatch; planning refuses the rest before approval.

Kept free of provider imports so an offline plan never touches an HTTP client.
``imagen_cli.execution.configured`` maps exactly these routes to adapters.
"""

from imagen_cli.i18n import t

__all__ = ["SUPPORTED_ROUTES", "edit_input_limit", "validate_primary_inputs"]

SUPPORTED_ROUTES = frozenset(
    {("gemini", "generate_content"), ("openai", "images"), ("novelai", "generate_image")}
)


def edit_input_limit(provider: str, family: str, model: str) -> int:
    match provider, family:
        case "openai", "images":
            return 16
        case "gemini", "generate_content":
            # Flash 2.5 recommends three images, not a hard limit. Retain the schema cap.
            return 100 if model.rsplit("/", 1)[-1] == "gemini-2.5-flash-image" else 14
        case "novelai", "generate_image":
            return 1
        case _:
            return 0


def validate_primary_inputs(
    provider: str, family: str, model: str, *, operation: str, primary_count: int, mask: str | None
) -> None:
    if (provider, family) == ("novelai", "generate_image"):
        from .novelai_parameters import validate_request_shape

        validate_request_shape(operation=operation, primary_count=primary_count, mask=mask)
        return
    if operation == "generate" and primary_count:
        raise ValueError(
            t("Use edit with input images, not generate.", "有输入图请用 edit，不用 generate。")
        )
    limit = edit_input_limit(provider, family, model)
    if primary_count > limit:
        raise ValueError(
            t(
                f"{provider}/{family} edit accepts up to {limit} images; got {primary_count}.",
                f"{provider}/{family} 编辑最多支持 {limit} 张输入图，已选 {primary_count} 张。",
            )
        )
