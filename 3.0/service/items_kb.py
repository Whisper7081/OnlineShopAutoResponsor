"""本地商品资料库：保存闲鱼抓取快照、人工补充文字、识别关键词与图片发送说明。

数据只落本地目录（默认 `service/data/items/`，打包态落在 `userData/data/items/`，不进仓库）。
每个商品一个子目录 `<items_dir>/<safe_item_id>/`：
- `meta.json`：闲鱼原始快照、别名关键词、已上传图片清单（含发送说明与可选公网 URL）
- `notes.md`：运营录入的补充文字资料（规格、定制说明、常见答疑等）
- `images/`：运营上传的本地图片文件
"""

from __future__ import annotations

import contextlib
import json
import re
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

from core.atomic import atomic_write
from xianyu.protocol import ItemInfo

#: 允许上传的图片 MIME 与扩展名映射。
ALLOWED_IMAGE_MIME: dict[str, str] = {
    "image/png": ".png",
    "image/jpeg": ".jpg",
    "image/jpg": ".jpg",
    "image/webp": ".webp",
    "image/gif": ".gif",
}

#: 单张图片最大 8 MB（避免本地磁盘与 base64 内存失控）。
MAX_IMAGE_BYTES = 8 * 1024 * 1024
MAX_IMAGES_PER_ITEM = 20
_SAFE_ID_RE = re.compile(r"^[A-Za-z0-9_.-]{1,100}$")


class ItemKnowledgeError(ValueError):
    """商品 ID 非法、图片格式不支持或超限时抛出。"""


def _now_iso() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def _validate_item_id(item_id: str) -> str:
    cleaned = item_id.strip()
    if not _SAFE_ID_RE.match(cleaned) or cleaned in {".", ".."}:
        raise ItemKnowledgeError("商品 ID 只能包含字母、数字、点、横杠或下划线（1–100 位）")
    return cleaned


@dataclass(frozen=True, slots=True)
class ItemImageRecord:
    image_id: str
    filename: str
    mime_type: str
    send_note: str
    public_url: str = ""
    created_at: str = ""


@dataclass(frozen=True, slots=True)
class ItemKnowledgeRecord:
    item_id: str
    title: str = ""
    description: str = ""
    price: str = ""
    condition: str = ""
    attributes: dict[str, str] = field(default_factory=dict)
    source_image_urls: tuple[str, ...] = ()
    notes: str = ""
    aliases: tuple[str, ...] = ()
    images: tuple[ItemImageRecord, ...] = ()
    updated_at: str = ""


class ItemKnowledgeStore:
    """文件系统实现的商品资料库（只读/写入均原子安全、隔离非法路径）。"""

    def __init__(self, root_dir: Path) -> None:
        self._root = root_dir

    @property
    def root_dir(self) -> Path:
        return self._root

    def list_items(self) -> list[ItemKnowledgeRecord]:
        if not self._root.exists():
            return []
        records: list[ItemKnowledgeRecord] = []
        for child in self._root.iterdir():
            if not child.is_dir():
                continue
            record = self._read_dir(child)
            if record is not None:
                records.append(record)
        records.sort(key=lambda r: r.updated_at, reverse=True)
        return records

    def get_item(self, item_id: str) -> ItemKnowledgeRecord | None:
        try:
            safe_id = _validate_item_id(item_id)
        except ItemKnowledgeError:
            return None
        item_dir = self._root / safe_id
        if not item_dir.is_dir():
            return None
        return self._read_dir(item_dir)

    def upsert_snapshot(self, info: ItemInfo) -> ItemKnowledgeRecord:
        """写入或刷新闲鱼抓取的商品快照，保留运营已录入的 notes / aliases / images。"""
        safe_id = _validate_item_id(info.item_id)
        existing = self.get_item(safe_id)
        record = ItemKnowledgeRecord(
            item_id=safe_id,
            title=info.title or (existing.title if existing else ""),
            description=info.description or (existing.description if existing else ""),
            price=info.price or (existing.price if existing else ""),
            condition=info.condition or (existing.condition if existing else ""),
            attributes=dict(info.attributes)
            if info.attributes
            else (dict(existing.attributes) if existing else {}),
            source_image_urls=tuple(info.image_urls)
            if info.image_urls
            else (existing.source_image_urls if existing else ()),
            notes=existing.notes if existing else "",
            aliases=existing.aliases if existing else (),
            images=existing.images if existing else (),
            updated_at=_now_iso(),
        )
        self._write_record(record)
        return record

    def save_knowledge(
        self,
        item_id: str,
        *,
        notes: str,
        aliases: list[str],
        title: str | None = None,
    ) -> ItemKnowledgeRecord:
        safe_id = _validate_item_id(item_id)
        existing = self.get_item(safe_id)
        cleaned_aliases = tuple(dict.fromkeys(a.strip() for a in aliases if a.strip()))
        next_title = (
            title.strip()
            if title is not None and title.strip()
            else (existing.title if existing else "")
        )
        record = ItemKnowledgeRecord(
            item_id=safe_id,
            title=next_title,
            description=existing.description if existing else "",
            price=existing.price if existing else "",
            condition=existing.condition if existing else "",
            attributes=dict(existing.attributes) if existing else {},
            source_image_urls=existing.source_image_urls if existing else (),
            notes=notes.strip(),
            aliases=cleaned_aliases,
            images=existing.images if existing else (),
            updated_at=_now_iso(),
        )
        self._write_record(record)
        return record

    def add_image(
        self,
        item_id: str,
        *,
        data: bytes,
        mime_type: str,
        send_note: str,
        public_url: str = "",
    ) -> ItemImageRecord:
        safe_id = _validate_item_id(item_id)
        normalized_mime = mime_type.strip().lower()
        ext = ALLOWED_IMAGE_MIME.get(normalized_mime)
        if ext is None:
            raise ItemKnowledgeError("仅支持 PNG / JPG / WEBP / GIF 图片格式")
        if not data:
            raise ItemKnowledgeError("图片内容不能为空")
        if len(data) > MAX_IMAGE_BYTES:
            raise ItemKnowledgeError("单张图片大小不能超过 8 MB")
        note = send_note.strip()
        if not note:
            raise ItemKnowledgeError("请填写图片发送说明（例如：买家问尺寸时发送）")

        existing = self.get_item(safe_id) or ItemKnowledgeRecord(
            item_id=safe_id, updated_at=_now_iso()
        )
        if len(existing.images) >= MAX_IMAGES_PER_ITEM:
            raise ItemKnowledgeError(f"单个商品最多上传 {MAX_IMAGES_PER_ITEM} 张图片")

        image_id = f"img_{uuid4().hex[:8]}"
        filename = f"{image_id}{ext}"
        images_dir = self._root / safe_id / "images"
        images_dir.mkdir(parents=True, exist_ok=True)
        atomic_write(images_dir / filename, data)

        image_rec = ItemImageRecord(
            image_id=image_id,
            filename=filename,
            mime_type=normalized_mime,
            send_note=note,
            public_url=public_url.strip(),
            created_at=_now_iso(),
        )
        updated = ItemKnowledgeRecord(
            item_id=existing.item_id,
            title=existing.title,
            description=existing.description,
            price=existing.price,
            condition=existing.condition,
            attributes=dict(existing.attributes),
            source_image_urls=existing.source_image_urls,
            notes=existing.notes,
            aliases=existing.aliases,
            images=(*existing.images, image_rec),
            updated_at=_now_iso(),
        )
        try:
            self._write_record(updated)
        except Exception:
            (images_dir / filename).unlink(missing_ok=True)
            raise
        return image_rec

    def get_image_file(self, item_id: str, image_id: str) -> tuple[Path, ItemImageRecord] | None:
        record = self.get_item(item_id)
        if record is None:
            return None
        for image in record.images:
            if image.image_id == image_id:
                path = self._root / record.item_id / "images" / image.filename
                if path.is_file():
                    return path, image
                return None
        return None

    def delete_image(self, item_id: str, image_id: str) -> bool:
        record = self.get_item(item_id)
        if record is None:
            return False
        kept: list[ItemImageRecord] = []
        removed: ItemImageRecord | None = None
        for image in record.images:
            if image.image_id == image_id and removed is None:
                removed = image
            else:
                kept.append(image)
        if removed is None:
            return False
        file_path = self._root / record.item_id / "images" / removed.filename
        updated = ItemKnowledgeRecord(
            item_id=record.item_id,
            title=record.title,
            description=record.description,
            price=record.price,
            condition=record.condition,
            attributes=dict(record.attributes),
            source_image_urls=record.source_image_urls,
            notes=record.notes,
            aliases=record.aliases,
            images=tuple(kept),
            updated_at=_now_iso(),
        )
        self._write_record(updated)
        # 元数据先提交；清理失败只留下可清理的孤儿文件，不留下悬空引用。
        with contextlib.suppress(OSError):
            file_path.unlink(missing_ok=True)
        return True

    def match_item_in_text(self, text: str) -> str | None:
        """按已登记商品的标题或别名关键词匹配买家提问中的商品；唯一命中时返回 item_id。"""
        lowered = text.strip().lower()
        if len(lowered) < 2:
            return None
        matched_ids: list[str] = []
        for record in self.list_items():
            candidates = [record.title, *record.aliases]
            if any(len(term) >= 2 and term.lower() in lowered for term in candidates if term):
                matched_ids.append(record.item_id)
        if len(matched_ids) == 1:
            return matched_ids[0]
        return None

    def catalog_summary(self, limit: int = 30) -> str:
        """生成店内已登记商品极简目录，用于防串货兜底提示。"""
        items = self.list_items()[: max(1, limit)]
        if not items:
            return ""
        lines = [
            "[店内已登记商品目录]"
            "（若买家明显在问另一款商品但未说清，请先确认具体款式，勿拿当前商品参数硬答）"
        ]
        for rec in items:
            alias_part = f"（别名：{'/'.join(rec.aliases)}）" if rec.aliases else ""
            title = rec.title or "未命名商品"
            lines.append(f"- {rec.item_id}：{title}{alias_part}")
        return "\n".join(lines)

    # -------------------------------------------------------------- 内部读写
    def _write_record(self, record: ItemKnowledgeRecord) -> None:
        item_dir = self._root / record.item_id
        item_dir.mkdir(parents=True, exist_ok=True)
        meta: dict[str, Any] = {
            "item_id": record.item_id,
            "title": record.title,
            "description": record.description,
            "price": record.price,
            "condition": record.condition,
            "attributes": dict(record.attributes),
            "source_image_urls": list(record.source_image_urls),
            "aliases": list(record.aliases),
            "updated_at": record.updated_at,
            "notes": record.notes,
            "images": [
                {
                    "image_id": img.image_id,
                    "filename": img.filename,
                    "mime_type": img.mime_type,
                    "send_note": img.send_note,
                    "public_url": img.public_url,
                    "created_at": img.created_at,
                }
                for img in record.images
            ],
        }
        # notes 与其它资料合并到同一个提交点；兼容读取旧 notes.md。
        atomic_write(
            item_dir / "meta.json",
            (json.dumps(meta, ensure_ascii=False, indent=2) + "\n").encode("utf-8"),
        )

    def _read_dir(self, item_dir: Path) -> ItemKnowledgeRecord | None:
        meta_path = item_dir / "meta.json"
        if not meta_path.is_file():
            return None
        try:
            raw = json.loads(meta_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        if not isinstance(raw, dict):
            return None
        item_id = str(raw.get("item_id") or item_dir.name)
        notes_path = item_dir / "notes.md"
        notes = (
            str(raw["notes"])
            if "notes" in raw
            else notes_path.read_text(encoding="utf-8")
            if notes_path.is_file()
            else ""
        )
        raw_images = raw.get("images") or []
        images: list[ItemImageRecord] = []
        if isinstance(raw_images, list):
            for entry in raw_images:
                if not isinstance(entry, dict):
                    continue
                img_id = str(entry.get("image_id") or "")
                filename = str(entry.get("filename") or "")
                if not img_id or not filename:
                    continue
                images.append(
                    ItemImageRecord(
                        image_id=img_id,
                        filename=filename,
                        mime_type=str(entry.get("mime_type") or "image/png"),
                        send_note=str(entry.get("send_note") or ""),
                        public_url=str(entry.get("public_url") or ""),
                        created_at=str(entry.get("created_at") or ""),
                    )
                )
        raw_attrs = raw.get("attributes")
        attrs = (
            {str(k): str(v) for k, v in raw_attrs.items()} if isinstance(raw_attrs, dict) else {}
        )
        raw_urls = raw.get("source_image_urls")
        urls = tuple(str(u) for u in raw_urls) if isinstance(raw_urls, list) else ()
        raw_aliases = raw.get("aliases")
        aliases = tuple(str(a) for a in raw_aliases) if isinstance(raw_aliases, list) else ()
        return ItemKnowledgeRecord(
            item_id=item_id,
            title=str(raw.get("title") or ""),
            description=str(raw.get("description") or ""),
            price=str(raw.get("price") or ""),
            condition=str(raw.get("condition") or ""),
            attributes=attrs,
            source_image_urls=urls,
            notes=notes,
            aliases=aliases,
            images=tuple(images),
            updated_at=str(raw.get("updated_at") or ""),
        )
