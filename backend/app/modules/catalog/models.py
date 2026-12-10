"""Modelos SQLAlchemy del módulo catalog (schema `catalog`, migraciones 0005 y 0006).

La migración es la fuente de verdad (CHECKs, FKs compuestas, policies, triggers); acá solo el
mapeo. Sin `relationship()` ni ForeignKey en el ORM: los joins se escriben explícitos y las FKs
las garantiza la base.
"""

from datetime import datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import BigInteger, DateTime, FetchedValue, MetaData, Numeric, Text, text
from sqlalchemy.dialects.postgresql import CITEXT, JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

SCHEMA = "catalog"


class Base(DeclarativeBase):
    metadata = MetaData(schema=SCHEMA)


def _pk() -> Mapped[UUID]:
    return mapped_column(primary_key=True, server_default=text("gen_random_uuid()"))


def _tenant() -> Mapped[UUID]:
    return mapped_column(server_default=text("platform.current_tenant_id()"))


def _tenant_pk() -> Mapped[UUID]:
    return mapped_column(primary_key=True, server_default=text("platform.current_tenant_id()"))


def _created() -> Mapped[datetime]:
    return mapped_column(DateTime(timezone=True), server_default=text("now()"))


def _updated() -> Mapped[datetime]:
    return mapped_column(DateTime(timezone=True), server_default=text("now()"), server_onupdate=FetchedValue())


class Category(Base):
    __tablename__ = "categories"

    id: Mapped[UUID] = _pk()
    tenant_id: Mapped[UUID] = _tenant()
    parent_id: Mapped[UUID | None]
    name: Mapped[str] = mapped_column(Text)
    position: Mapped[int] = mapped_column(server_default="0")
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = _created()
    updated_at: Mapped[datetime] = _updated()


class Tag(Base):
    __tablename__ = "tags"

    id: Mapped[UUID] = _pk()
    tenant_id: Mapped[UUID] = _tenant()
    kind: Mapped[str] = mapped_column(Text)
    name: Mapped[str] = mapped_column(Text)
    normalized_name: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = _created()
    updated_at: Mapped[datetime] = _updated()


class Item(Base):
    __tablename__ = "items"

    id: Mapped[UUID] = _pk()
    tenant_id: Mapped[UUID] = _tenant()
    code: Mapped[str | None] = mapped_column(CITEXT)
    name: Mapped[str] = mapped_column(Text)
    description: Mapped[str | None] = mapped_column(Text)
    category_id: Mapped[UUID | None]
    size_label: Mapped[str | None] = mapped_column(Text)
    material: Mapped[str | None] = mapped_column(Text)
    weight_kg: Mapped[Decimal | None] = mapped_column(Numeric(8, 2))
    length_cm: Mapped[Decimal | None] = mapped_column(Numeric(8, 1))
    width_cm: Mapped[Decimal | None] = mapped_column(Numeric(8, 1))
    height_cm: Mapped[Decimal | None] = mapped_column(Numeric(8, 1))
    stock_quantity: Mapped[int] = mapped_column(server_default="0")
    track_units: Mapped[bool] = mapped_column(server_default=text("false"))
    rental_price: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    replacement_cost: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    setup_minutes: Mapped[int | None]
    notes: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text, server_default="active")
    created_by: Mapped[UUID | None]
    created_at: Mapped[datetime] = _created()
    updated_at: Mapped[datetime] = _updated()


class ItemTag(Base):
    __tablename__ = "item_tags"

    tenant_id: Mapped[UUID] = _tenant_pk()
    item_id: Mapped[UUID] = mapped_column(primary_key=True)
    tag_id: Mapped[UUID] = mapped_column(primary_key=True)


class ItemUnit(Base):
    __tablename__ = "item_units"

    id: Mapped[UUID] = _pk()
    tenant_id: Mapped[UUID] = _tenant()
    item_id: Mapped[UUID]
    code: Mapped[str] = mapped_column(CITEXT)
    status: Mapped[str] = mapped_column(Text, server_default="available")
    notes: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = _created()
    updated_at: Mapped[datetime] = _updated()


class ItemRelation(Base):
    __tablename__ = "item_relations"

    tenant_id: Mapped[UUID] = _tenant_pk()
    item_id: Mapped[UUID] = mapped_column(primary_key=True)
    related_item_id: Mapped[UUID] = mapped_column(primary_key=True)
    kind: Mapped[str] = mapped_column(Text, primary_key=True)
    note: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = _created()


class Pack(Base):
    __tablename__ = "packs"

    id: Mapped[UUID] = _pk()
    tenant_id: Mapped[UUID] = _tenant()
    code: Mapped[str | None] = mapped_column(CITEXT)
    name: Mapped[str] = mapped_column(Text)
    description: Mapped[str | None] = mapped_column(Text)
    price: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    status: Mapped[str] = mapped_column(Text, server_default="active")
    created_by: Mapped[UUID | None]
    created_at: Mapped[datetime] = _created()
    updated_at: Mapped[datetime] = _updated()


class PackItem(Base):
    __tablename__ = "pack_items"

    tenant_id: Mapped[UUID] = _tenant_pk()
    pack_id: Mapped[UUID] = mapped_column(primary_key=True)
    item_id: Mapped[UUID] = mapped_column(primary_key=True)
    quantity: Mapped[int]


class PackTag(Base):
    __tablename__ = "pack_tags"

    tenant_id: Mapped[UUID] = _tenant_pk()
    pack_id: Mapped[UUID] = mapped_column(primary_key=True)
    tag_id: Mapped[UUID] = mapped_column(primary_key=True)


class Image(Base):
    __tablename__ = "images"

    id: Mapped[UUID] = _pk()
    tenant_id: Mapped[UUID] = _tenant()
    item_id: Mapped[UUID | None]
    pack_id: Mapped[UUID | None]
    storage_key: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text, server_default="pending")
    error_code: Mapped[str | None] = mapped_column(Text)
    original_filename: Mapped[str | None] = mapped_column(Text)
    content_type: Mapped[str] = mapped_column(Text)
    size_bytes: Mapped[int] = mapped_column(BigInteger)
    width: Mapped[int | None]
    height: Mapped[int | None]
    variants: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))
    position: Mapped[int] = mapped_column(server_default="0")
    alt_text: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[UUID | None]
    created_at: Mapped[datetime] = _created()
    updated_at: Mapped[datetime] = _updated()
