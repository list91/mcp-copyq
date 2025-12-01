"""mcp_read tool implementation."""

from ..copyq_client import client
from ..errors import (
    MCPCopyQError,
    InvalidModeError,
    TabNotFoundError,
    IndexOutOfBoundsError,
    MissingParamError,
)
from ..models import (
    ReadMode,
    ReadRequest,
    MCP_ROOT,
    ALLOWED_ROOT_TABS,
    PREVIEW_LENGTH,
)


async def mcp_read(
    mode: str,
    tab: str = "",
    index: int | None = None,
    query: str | None = None,
    search_in: str = "all",
    max_depth: int = 2,
    max_items: int = 20,
    skip: int = 0,
    include_text: bool = True,
    include_tags: bool = True,
    include_note: bool = False,
) -> str:
    """
    Universal read operation for CopyQ MCP.

    Modes:
    - tree: Get tab structure with metadata
    - list: Get items from a specific tab
    - item: Get single item fully
    - search: Search across tabs

    Returns compact pipe-separated format.
    """
    try:
        # Validate mode
        valid_modes = [m.value for m in ReadMode]
        if mode not in valid_modes:
            raise InvalidModeError(mode, valid_modes)

        if mode == "tree":
            return await _read_tree(max_depth, max_items, include_text, include_tags)

        elif mode == "list":
            if not tab:
                raise MissingParamError("tab", mode)
            return await _read_list(
                tab, max_items, skip, include_text, include_tags, include_note
            )

        elif mode == "item":
            if not tab:
                raise MissingParamError("tab", mode)
            if index is None:
                raise MissingParamError("index", mode)
            return await _read_item(tab, index, include_text, include_tags, include_note)

        elif mode == "search":
            if not query:
                raise MissingParamError("query", mode)
            return await _read_search(
                query, search_in, max_items, skip, include_text, include_tags
            )

        return "error|INVALID_MODE|Unknown mode"

    except MCPCopyQError as e:
        return e.to_response()
    except Exception as e:
        return f"error|INTERNAL|{str(e)}"


async def _read_tree(
    max_depth: int,
    max_items: int,
    include_text: bool,
    include_tags: bool,
) -> str:
    """Build tree structure of tabs."""
    tabs = await client.list_tabs()
    lines = []

    # Group tabs by hierarchy
    tree: dict = {}
    for tab in tabs:
        parts = tab.split("/")
        current = tree
        for part in parts:
            if part not in current:
                current[part] = {}
            current = current[part]

    async def format_tab(
        path: str,
        depth: int,
        indent: str = ""
    ) -> None:
        if depth > max_depth:
            return

        count = await client.get_count(path)
        # Clean path for display (remove mcp/ prefix)
        display_path = path[len(MCP_ROOT) + 1:] if path.startswith(f"{MCP_ROOT}/") else path
        lines.append(f"{indent}{display_path} [{count}]")

        # Add preview items
        preview_count = min(count, max_items)
        for i in range(preview_count):
            preview = await client.read_item_preview(path, i)

            parts = [f"{indent}  {i}:"]
            if include_text:
                parts.append(f'"{preview["text_preview"]}"')
            if include_tags and preview["tags"]:
                parts.append(f"[{','.join(preview['tags'])}]")
            if preview["has_note"]:
                parts.append("+note")

            lines.append("|".join(parts) if len(parts) > 1 else parts[0])

        # Find child tabs
        child_tabs = [t for t in tabs if t.startswith(path + "/") and t.count("/") == path.count("/") + 1]
        for child in child_tabs:
            await format_tab(child, depth + 1, indent + "  ")

    # Start from root tabs
    for root in ALLOWED_ROOT_TABS:
        full_path = f"{MCP_ROOT}/{root}"
        if full_path in tabs or any(t.startswith(full_path + "/") for t in tabs):
            await format_tab(full_path, 1)

    return "\n".join(lines) if lines else "empty|no tabs found"


async def _read_list(
    tab: str,
    max_items: int,
    skip: int,
    include_text: bool,
    include_tags: bool,
    include_note: bool,
) -> str:
    """List items in a tab."""
    # Check tab exists
    if not await client.tab_exists(tab):
        raise TabNotFoundError(tab)

    count = await client.get_count(tab)
    end = min(skip + max_items, count)

    lines = [f"mode:list|tab:{tab}|full_path:{MCP_ROOT}/{tab}|total:{count}|showing:{skip}-{end - 1}"]

    for i in range(skip, end):
        if include_note:
            item = await client.read_item_full(tab, i)
            parts = [str(i)]
            if include_text:
                text_preview = item["text"][:PREVIEW_LENGTH]
                if len(item["text"]) > PREVIEW_LENGTH:
                    text_preview += "..."
                parts.append(f'"{text_preview.replace(chr(10), " ").strip()}"')
            if include_tags:
                parts.append(f"[{','.join(item['tags'])}]" if item["tags"] else "[]")
            if item["note"]:
                note_preview = item["note"][:50]
                if len(item["note"]) > 50:
                    note_preview += "..."
                parts.append(f"note:{note_preview.replace(chr(10), ' ')}")
            lines.append("|".join(parts))
        else:
            preview = await client.read_item_preview(tab, i)
            parts = [str(i)]
            if include_text:
                parts.append(f'"{preview["text_preview"]}"')
            if include_tags:
                parts.append(f"[{','.join(preview['tags'])}]" if preview["tags"] else "[]")
            if preview["has_note"]:
                parts.append("+note")
            lines.append("|".join(parts))

    return "\n".join(lines)


async def _read_item(
    tab: str,
    index: int,
    include_text: bool,
    include_tags: bool,
    include_note: bool,
) -> str:
    """Read single item fully."""
    # Check tab exists
    if not await client.tab_exists(tab):
        raise TabNotFoundError(tab)

    item = await client.read_item_full(tab, index)

    lines = [f"mode:item|tab:{tab}|full_path:{MCP_ROOT}/{tab}|index:{index}"]

    if include_text:
        lines.append(f"text:{item['text']}")

    if include_tags:
        lines.append(f"tags:[{','.join(item['tags'])}]")

    if include_note:
        lines.append(f"note:{item['note']}")

    return "\n".join(lines)


async def _read_search(
    query: str,
    search_in: str,
    max_items: int,
    skip: int,
    include_text: bool,
    include_tags: bool,
) -> str:
    """Search across tabs."""
    results = await client.search(
        query=query,
        search_in=search_in,
        max_items=max_items,
        skip=skip,
    )

    if not results:
        return f"mode:search|query:{query}|results:0"

    lines = [f"mode:search|query:{query}|results:{len(results)}"]

    for r in results:
        parts = [f"{r['tab']}[{r['index']}]"]
        if include_text:
            parts.append(f'"{r["text_preview"]}"')
        if include_tags and r["tags"]:
            parts.append(f"[{','.join(r['tags'])}]")
        parts.append(f"match:{r['match_in']}")
        lines.append("|".join(parts))

    return "\n".join(lines)
