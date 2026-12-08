from studio_toolbox.app.tool import ToolDefinition
from studio_toolbox.tools.convert.view import REQUIRED_BINARIES, TOOL_ID, ConvertView

TOOL = ToolDefinition(
    id=TOOL_ID,
    title="Convert Audio",
    icon=None,
    required_binaries=REQUIRED_BINARIES,
    create_view=ConvertView,
)
