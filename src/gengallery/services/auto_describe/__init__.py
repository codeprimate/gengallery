"""Auto-describe: vision LLM → image sidecar YAML (CLI-driven)."""

from gengallery.services.auto_describe.config import (
    AutoDescribeConfig,
    parse_auto_describe_config,
)
from gengallery.services.auto_describe.merge import (
    field_is_empty,
    filter_non_person_tags,
    merge_describe_into_sidecar,
    needs_describe,
    person_tags_from,
    tags_are_empty,
)
from gengallery.services.auto_describe.prompt import (
    DescribePrompt,
    format_extra_guidance,
    load_describe_prompt,
    reset_prompt_cache_for_tests,
)
from gengallery.services.auto_describe.providers import (
    DescribeLlmResult,
    OllamaDescribeProvider,
    OpenRouterDescribeProvider,
    VisionDescribeProvider,
    build_provider,
    parse_describe_json,
    strip_llm_json_text,
)
from gengallery.services.auto_describe.runner import (
    AutoDescribeResult,
    discover_images,
    encode_image_jpeg_b64,
    prepare_image_for_describe,
    run_describe,
)

__all__ = [
    "AutoDescribeConfig",
    "AutoDescribeResult",
    "DescribeLlmResult",
    "DescribePrompt",
    "OllamaDescribeProvider",
    "OpenRouterDescribeProvider",
    "VisionDescribeProvider",
    "build_provider",
    "discover_images",
    "encode_image_jpeg_b64",
    "field_is_empty",
    "filter_non_person_tags",
    "format_extra_guidance",
    "load_describe_prompt",
    "merge_describe_into_sidecar",
    "needs_describe",
    "parse_auto_describe_config",
    "parse_describe_json",
    "person_tags_from",
    "prepare_image_for_describe",
    "reset_prompt_cache_for_tests",
    "run_describe",
    "strip_llm_json_text",
    "tags_are_empty",
]
