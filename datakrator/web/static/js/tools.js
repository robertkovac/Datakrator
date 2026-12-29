// Tools menu: the wizards of the advanced tools, each in its own tab.
import { Wizard, TOOLS, toolIcon } from "./wizard.js";
import { schemaTool } from "./tool_schema.js";
import { datacmpTool } from "./tool_datacmp.js";
import { pumpTool } from "./tool_pump.js";
import { importTool } from "./tool_import.js";
import { searchTool } from "./tool_search.js";
import { backupTool, restoreTool } from "./tool_backup.js";
import { structSearchTool } from "./tool_structsearch.js";
import { traceTool } from "./tool_trace.js";
import { gttTool } from "./tool_gtt.js";

const BUILD = { schema: schemaTool, datacmp: datacmpTool, pump: pumpTool, import: importTool, search: searchTool, backup: backupTool,
  restore: restoreTool, structsearch: structSearchTool, trace: traceTool, gtt: gttTool };
export const TOOL_ORDER = ["schema", "datacmp", "-", "pump", "import", "backup", "restore", "-", "search", "structsearch", "-", "trace", "gtt"];
export { TOOLS, toolIcon };

/** start the wizard of a tool in host (a tab page); ctx: {conns, connect, openQuery, openObject} */
export function startTool(key, host, ctx, init) {
  const w = new Wizard(host, key, ctx);
  if (init) Object.assign(w.s, init);
  BUILD[key](w);
  return w;
}
