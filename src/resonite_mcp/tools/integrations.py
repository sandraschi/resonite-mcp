#!/usr/bin/env python3
"""Integration tools for cross-server workflows between Resonite and other MCPs.

No mocks. All functions make real HTTP/OSC calls.
"""

import logging
import tempfile
import uuid
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit
from urllib.request import url2pathname

import httpx

logger = logging.getLogger(__name__)

_TEMP_DIR = Path(tempfile.gettempdir()) / "resonite-mcp"

_NO_FILE_IMPORT = (
    "File is ready at {path}, but was not imported: ResoniteLink 0.13.1 has no model file import. "
    "Drag the file into the Resonite window to import it."
)


async def _download_to_temp(url: str, suffix: str) -> str:
    """Return a local path for the asset: local files as they are, http(s) URLs downloaded to temp."""
    if url.lower().startswith("file:"):
        url = url2pathname(urlsplit(url).path)
    if not url.lower().startswith(("http://", "https://")):
        if not Path(url).is_file():
            raise FileNotFoundError(f"No such file: {url}")
        return str(Path(url))
    _TEMP_DIR.mkdir(parents=True, exist_ok=True)
    dest = _TEMP_DIR / f"wl_{uuid.uuid4().hex[:16]}{suffix}"
    if dest.exists():
        return str(dest)
    async with httpx.AsyncClient(timeout=300, follow_redirects=True) as client:
        async with client.stream("GET", url) as resp:
            resp.raise_for_status()
            with open(dest, "wb") as f:
                async for chunk in resp.aiter_bytes(65536):
                    f.write(chunk)
    return str(dest)


async def resonite_import_worldlabs_url(
    splat_url: str,
    mesh_url: str = "",
    world_name: str = "WorldLabs_World",
    target_slot: str = "root",
) -> dict[str, Any]:
    """Download a WorldLabs splat and announce it to Resonite over OSC.

    ResoniteLink has no file import, so the asset only appears in-world if the user built a
    ProtoFlux receiver for /worldlabs/import, or drags the downloaded file into Resonite.

    Returns status "sent_unconfirmed" (or "error" when the download failed) with local file paths.
    """
    results: dict[str, Any] = {
        "world_name": world_name,
        "target_slot": target_slot,
        "files": {},
    }

    # 1. Download the splat file
    try:
        splat_path = await _download_to_temp(splat_url, ".spz")
        results["files"]["splat"] = splat_path
    except Exception as e:
        results["files"]["splat_error"] = str(e)

    # 2. Download the mesh file (optional)
    if mesh_url:
        try:
            mesh_path = await _download_to_temp(mesh_url, ".glb")
            results["files"]["mesh"] = mesh_path
        except Exception as e:
            results["files"]["mesh_error"] = str(e)

    # 3. Announce over OSC for a user-built in-world receiver
    try:
        from ..models import OSCMessageInput
        from .osc import send_osc

        msg = OSCMessageInput(
            host="127.0.0.1",
            port=9000,
            address="/worldlabs/import",
            values=[splat_url, mesh_url, world_name],
        )
        await send_osc(msg)
        results["osc"] = "sent"
    except Exception as e:
        results["osc"] = f"OSC failed: {e}"

    splat = results["files"].get("splat")
    if not splat:
        results["status"] = "error"
        results["message"] = f"Could not fetch the splat: {results['files'].get('splat_error')}"
    else:
        results["status"] = "sent_unconfirmed"
        results["message"] = _NO_FILE_IMPORT.format(path=splat) + " An OSC import request was also sent, unconfirmed."
    return results


async def resonite_import_worldlabs_batch(
    manifest: list[dict[str, Any]],
    *,
    target_slot: str = "root",
) -> dict[str, Any]:
    """Import multiple World Labs / Marble splats from a manifest."""
    imports: list[dict[str, Any]] = []
    ok = 0
    for entry in manifest:
        splat_url = str(entry.get("splat_url") or entry.get("url") or "")
        if not splat_url:
            imports.append({"success": False, "error": "missing splat_url", "entry": entry})
            continue
        result = await resonite_import_worldlabs_url(
            splat_url=splat_url,
            mesh_url=str(entry.get("mesh_url") or ""),
            world_name=str(entry.get("world_name") or entry.get("name") or "Marble_World"),
            target_slot=str(entry.get("target_slot") or target_slot),
        )
        sent = result.get("status") == "sent_unconfirmed"
        imports.append({"success": False, "sent": sent, "entry": entry, "detail": result})
        if sent:
            ok += 1
    return {
        "status": "sent_unconfirmed" if ok else "error",
        "imported": 0,  # nothing in Resonite confirms an import
        "sent": ok,
        "total": len(manifest),
        "imports": imports,
    }


async def resonite_import_blender(object_name: str, export_format: str = "glb") -> dict[str, Any]:
    """Export an object from Blender (via blender-mcp on port 10849) and fetch the file.

    Does not import it: ResoniteLink has no model file import. Returns status
    "not_implemented" with the local path to drag into Resonite.
    """
    results: dict[str, Any] = {"object_name": object_name}

    # 1. Call blender-mcp to export via /tool bridge
    try:
        async with httpx.AsyncClient(timeout=60) as client:
            resp = await client.post(
                "http://127.0.0.1:10849/tool",
                json={
                    "tool": "blender_export_presets",
                    "params": {
                        "operation": "export_with_preset",
                        "platform": "RESONITE",
                        "target_objects": [object_name],
                        "output_path": f"//{object_name}_resonite.glb",
                    },
                },
            )
            resp.raise_for_status()
            tool_result = resp.json()
            if tool_result.get("success") and tool_result.get("data"):
                export_data = tool_result["data"]
                file_url = export_data.get("url") or export_data.get("file_path", "") or str(export_data)
            else:
                file_url = ""
            results["blender_export"] = "ok" if file_url else "no_file_path"
    except Exception as e:
        results["blender_export"] = f"Blender MCP not available: {e}"
        results["status"] = "error"
        results["message"] = results["blender_export"]
        return results

    # 2. Download the exported file
    try:
        local_path = await _download_to_temp(file_url, f".{export_format}")
        results["local_path"] = local_path
    except Exception as e:
        results["download_error"] = str(e)
        results["status"] = "error"
        results["message"] = f"Could not fetch the Blender export: {e}"
        return results

    results["status"] = "not_implemented"
    results["message"] = _NO_FILE_IMPORT.format(path=local_path)
    return results


async def resonite_avatar_unity(
    avatar_model_path: str,
    unity_package_path: str | None = None,
) -> dict[str, Any]:
    """Fetch an avatar model exported from Unity.

    Does not import it: ResoniteLink has no model file import. Returns status
    "not_implemented" with the local path to drag into Resonite.
    """
    results: dict[str, Any] = {"avatar_path": avatar_model_path}

    try:
        local_path = await _download_to_temp(avatar_model_path, ".glb")
        results["local_path"] = local_path
    except Exception as e:
        results["download_error"] = str(e)
        results["status"] = "error"
        results["message"] = f"Could not fetch the avatar model: {e}"
        return results

    results["status"] = "not_implemented"
    results["message"] = _NO_FILE_IMPORT.format(path=local_path)
    return results
