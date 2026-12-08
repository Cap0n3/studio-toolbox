"""The tools the app offers, in sidebar order. Adding a tool is one line here."""

from studio_toolbox.app.tool import ToolDefinition
from studio_toolbox.tools.convert.tool import TOOL as CONVERT
from studio_toolbox.tools.extract.tool import TOOL as EXTRACT

TOOLS: tuple[ToolDefinition, ...] = (CONVERT, EXTRACT)
