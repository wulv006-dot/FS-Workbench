"""The official Admin image uploader; signing material never leaves process memory."""
from __future__ import annotations

import hashlib
import json
import re
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

from 球员维护工具.admin_client import AdminAuthError, AdminContractError, _multipart_body, _NoRedirect

AUTH_MODULE_URL = "https://admin.p2pah.cn/assets/uploadAuth-016d2418.js"
AUTH_MODULE_SHA = "26a7d9444ba9a56c84395587038396bf572fdc005d2559176041f4f9e28330d5"
UPLOAD_URL = "https://b2c-api.p2pah.cn/upload/file"


class ImageUploadNotStarted(AdminContractError):
    """Upload preparation failed before the single POST could be dispatched."""


class ImageUploadError(AdminContractError):
    """Upload was dispatched and needs evidence before any new attempt."""


def _upload_error(payload: dict, picture: Any) -> ImageUploadError:
    diagnostic = {}
    for node in (picture, payload.get("data"), payload):
        if not isinstance(node, dict):
            continue
        code = str(node.get("code", ""))
        if "upstream_code" not in diagnostic and re.fullmatch(r"-?[0-9]{1,3}", code) and code not in {"1", "200"}:
            diagnostic["upstream_code"] = int(code)
        message = str(node.get("msg") or node.get("message") or "")[:512]
        if re.search(r"unsupported (?:mime|image|file)|(?:mime|file type|file extension|file format).*(?:not allowed|invalid)|格式.*不支持|不允许.*(?:文件|类型)|文件.*(?:类型|后缀).*不", message, re.I):
            diagnostic["upstream_reason"] = "unsupported_file_format"
        elif re.search(r"invalid token|signature.*(?:invalid|failed)|token.*(?:无效|错误)|签名.*(?:无效|错误)", message, re.I):
            diagnostic["upstream_reason"] = "invalid_upload_signature"
        elif re.search(r"file too large|size limit|文件.*(?:太大|超出)|超过.*(?:大小|限制)", message, re.I):
            diagnostic["upstream_reason"] = "file_size_rejected"
    if "upstream_code" in diagnostic or "upstream_reason" in diagnostic:
        return ImageUploadError("IMAGE_UPLOAD_REJECTED", diagnostic=diagnostic)
    if not isinstance(picture, dict):
        return ImageUploadError("IMAGE_UPLOAD_RECEIPT_MISSING")
    return ImageUploadError("IMAGE_UPLOAD_RESPONSE_INVALID")


def upload_image(client: Any, path: Path) -> dict[str, Any]:
    if not getattr(client, "authenticated", False):
        raise AdminAuthError("尚未登录")
    opener = urllib.request.build_opener(_NoRedirect()).open
    # Load the very same public signer as the official page, pinned to its reviewed hash.
    # Never persist its source, signing material, timestamp or generated token.
    try:
        with opener(urllib.request.Request(AUTH_MODULE_URL), timeout=15) as response:
            script = response.read(65537)
        if hashlib.sha256(script).hexdigest() != AUTH_MODULE_SHA:
            raise ImageUploadNotStarted("IMAGE_UPLOAD_CONTRACT_CHANGED")
        match = re.search(r'UPLOAD_AUTH_SECRET\s*=\s*("(?:[^"\\]|\\.)*")', script.decode("utf-8"))
        if not match:
            raise ImageUploadNotStarted("IMAGE_UPLOAD_CONTRACT_CHANGED")
        material = json.loads(match.group(1))
        timestamp = int(time.time() * 1000)
        token = hashlib.md5((str(timestamp) + material).encode()).hexdigest()
        body, content_type = _multipart_body(
            {"token": token, "timestamp": timestamp, "id": 0, "view": 1, "type": 0, "watermark": 0},
            "file", path.name, path.read_bytes())
        request = urllib.request.Request(UPLOAD_URL, data=body, method="POST",
                                         headers={"Content-Type": content_type, "Accept": "application/json"})
    except urllib.error.HTTPError as exc:
        code = "IMAGE_UPLOAD_SIGNER_NOT_FOUND" if exc.code in {404, 410} else "IMAGE_UPLOAD_PRECHECK_FAILED"
        exc.close()
        raise ImageUploadNotStarted(code) from None
    except (urllib.error.URLError, TimeoutError, OSError, ValueError, TypeError, KeyError):
        raise ImageUploadNotStarted("IMAGE_UPLOAD_PRECHECK_FAILED") from None
    try:
        # This official media endpoint uses its own upload signature, not the Admin login token.
        # POST is performed once. Any missing response is left unknown, never retransmitted.
        with opener(request, timeout=client.timeout) as response:
            raw = response.read(262145)
        if len(raw) > 262144:
            raise ImageUploadError("IMAGE_UPLOAD_RESPONSE_INVALID")
        payload = json.loads(raw)
        if not isinstance(payload, dict):
            raise ImageUploadError("IMAGE_UPLOAD_RESPONSE_INVALID")
        data = payload.get("data", payload)
        if not isinstance(data, dict):
            raise ImageUploadError("IMAGE_UPLOAD_RESPONSE_INVALID")
        upload = data.get("upload", {})
        picture = (upload.get("picture") if isinstance(upload, dict) else None) or data.get("picture")
        if not isinstance(picture, dict) or picture.get("code") != 200:
            raise _upload_error(payload, picture)
        file = picture.get("file")
        if not isinstance(file, dict) or isinstance(file.get("id"), bool) or not str(file.get("id", "")).isascii() or not str(file.get("id", "")).isdigit() or int(file["id"]) < 1:
            raise ImageUploadError("IMAGE_UPLOAD_RESPONSE_INVALID")
        return {"attachment_id": int(file["id"]), "url": str(file.get("full_url") or "")}
    except urllib.error.HTTPError as exc:
        with exc:
            raise ImageUploadError("IMAGE_UPLOAD_UNKNOWN", diagnostic={"upstream_http_status": exc.code}) from None
    except (urllib.error.URLError, TimeoutError, OSError, ValueError, TypeError, KeyError):
        # Never surface an upstream body or a multipart request containing the upload signature.
        raise ImageUploadError("IMAGE_UPLOAD_UNKNOWN") from None


def edit_model_icon(client: Any, model_id: int, attachment_id: int) -> None:
    # The official model form writes `icon` as an attachment ID, never as a path or URL.
    client._edit_fields("/admin/goods.GoodsMould/edit", {"id": model_id, "icon": attachment_id},
                        allowed_fields={"icon"}, label="模型图片")
