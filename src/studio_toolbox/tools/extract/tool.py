from studio_toolbox.app.tool import ToolDefinition
from studio_toolbox.tools.extract.view import REQUIRED_BINARIES, TOOL_ID, ExtractView

TOOL = ToolDefinition(
    id=TOOL_ID,
    title="Extract from Video",
    icon=None,
    required_binaries=REQUIRED_BINARIES,
    create_view=ExtractView,
)
