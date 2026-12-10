"""Backend adapter metadata for rgthree Power Lora Loader."""

from .base import CustomNodeIntegrationInfo, CustomNodeModelAdapter

ADAPTER_ID = "rgthree-power-lora-loader"
NODE_TYPES = ("Power Lora Loader (rgthree)",)

ADAPTER = CustomNodeModelAdapter(
    adapter_id=ADAPTER_ID,
    node_types=NODE_TYPES,
    category_hint="loras",
    integration_info=CustomNodeIntegrationInfo(
        display_name="rgthree Power Lora Loader",
        package_name="rgthree-comfy",
        repo_url="https://github.com/rgthree/rgthree-comfy",
        summary=(
            "Integrates dynamic lora_N dictionary widgets via nested_key matching "
            "and observes canvas mutations for live Loaded Models updates."
        ),
        supports=(
            "Missing Models detection and workflow relinking",
            "Loaded Models and live slot/strength updates",
            "Selection toolbox (M) popover and node context menu",
            "Metadata Transfer (Replace, Merge / Add, Replace + Add)",
        ),
        limitations=(
            "Disabled (off) or zero-strength LoRA slots are skipped during workflow analysis.",
        ),
    ),
)
