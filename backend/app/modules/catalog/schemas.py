"""Modelos de entrada y salida de la API del catálogo.

Exponen el contrato en el OpenAPI: la console genera sus tipos de acá (`pnpm api:gen`).
Los montos son strings decimales ("25.00"), nunca números: un JSON number en un monto da 422.
"""

from datetime import datetime
from decimal import Decimal
from typing import Annotated, Any, ClassVar, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

MONEY_PATTERN = r"^\d{1,10}(\.\d{1,2})?$"
Money = Annotated[str, Field(pattern=MONEY_PATTERN, examples=["25.00"], description="Monto decimal como string")]
Weight = Annotated[Decimal, Field(ge=0, max_digits=8, decimal_places=2)]
Length = Annotated[Decimal, Field(ge=0, max_digits=8, decimal_places=1)]
Name = Annotated[str, Field(max_length=200)]
Code = Annotated[str, Field(max_length=50)]
LongText = Annotated[str, Field(max_length=5000)]
ShortText = Annotated[str, Field(max_length=100)]
TagName = Annotated[str, Field(max_length=200)]  # el largo real lo valida el servicio
TagList = Annotated[list[TagName], Field(max_length=50)]

TagKind = Literal["color", "style", "theme", "tag"]
ItemStatus = Literal["active", "archived"]
StatusFilter = Literal["active", "archived", "all"]
UnitStatus = Literal["available", "maintenance", "retired"]
RelationKind = Literal["goes_with", "requires", "substitutes"]
TagsMode = Literal["any", "all"]
ItemSort = Literal[
    "name", "-name", "updated_at", "-updated_at", "rental_price", "-rental_price", "stock_quantity", "-stock_quantity",
]


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid")


class _Patch(_In):
    """PATCH: solo cuenta lo enviado. Los campos de NOT_NULL no aceptan null explícito."""

    NOT_NULL: ClassVar[tuple[str, ...]] = ()

    @model_validator(mode="after")
    def _no_nulls(self):
        bad = [f for f in self.NOT_NULL if f in self.model_fields_set and getattr(self, f) is None]
        if bad:
            raise ValueError(f"null not allowed: {', '.join(bad)}")
        return self

    def changes(self) -> dict[str, Any]:
        return {f: getattr(self, f) for f in self.model_fields_set}


# ------------------------------------------------------------------- etiquetas


class TagsIn(_In):
    """Etiquetas por nombre y por tipo. Se crean las que no existen ("Rosa" = "rosa" = "rósa").
    En un PATCH, un grupo que no se manda (o null) no se toca; `[]` lo vacía."""

    colors: TagList | None = None
    styles: TagList | None = None
    themes: TagList | None = None
    tags: TagList | None = None


class TagRef(BaseModel):
    id: UUID
    name: str


class TagGroups(BaseModel):
    colors: list[TagRef]
    styles: list[TagRef]
    themes: list[TagRef]
    tags: list[TagRef]


class TagOut(BaseModel):
    id: UUID
    kind: TagKind
    name: str
    item_count: int
    pack_count: int
    usage_count: int


class TagRenameIn(_In):
    name: TagName


class TagMergeIn(_In):
    into_tag_id: UUID


# ------------------------------------------------------------------ categorías


class CategoryIn(_In):
    name: Name
    parent_id: UUID | None = None
    position: Annotated[int, Field(ge=0, le=100_000)] | None = None


class CategoryPatchIn(_Patch):
    NOT_NULL = ("name", "position", "archived")
    name: Name | None = None
    parent_id: UUID | None = None  # null = mover a la raíz
    position: Annotated[int, Field(ge=0, le=100_000)] | None = None
    archived: bool | None = None


class CategoryOut(BaseModel):
    id: UUID
    parent_id: UUID | None
    name: str
    position: int
    archived: bool
    archived_at: datetime | None
    created_at: datetime
    updated_at: datetime


class CategoryNode(CategoryOut):
    item_count: int  # items activos en esta categoría
    total_item_count: int  # incluyendo subcategorías
    children: list["CategoryNode"]


# ----------------------------------------------------------------------- items


class _ItemFields(_In):
    code: Code | None = None
    name: Name
    description: LongText | None = None
    category_id: UUID | None = None
    size_label: ShortText | None = None
    material: ShortText | None = None
    weight_kg: Weight | None = None
    length_cm: Length | None = None
    width_cm: Length | None = None
    height_cm: Length | None = None
    stock_quantity: Annotated[int, Field(ge=0, le=1_000_000)] | None = None
    track_units: bool = False
    rental_price: Money
    replacement_cost: Money | None = None
    setup_minutes: Annotated[int, Field(ge=0, le=100_000)] | None = None
    notes: LongText | None = None
    tags: TagsIn | None = None


class ItemIn(_ItemFields):
    pass


class ItemPatchIn(_Patch):
    NOT_NULL = ("name", "rental_price", "track_units", "stock_quantity")
    code: Code | None = None
    name: Name | None = None
    description: LongText | None = None
    category_id: UUID | None = None
    size_label: ShortText | None = None
    material: ShortText | None = None
    weight_kg: Weight | None = None
    length_cm: Length | None = None
    width_cm: Length | None = None
    height_cm: Length | None = None
    stock_quantity: Annotated[int, Field(ge=0, le=1_000_000)] | None = None
    track_units: bool | None = None
    rental_price: Money | None = None
    replacement_cost: Money | None = None
    setup_minutes: Annotated[int, Field(ge=0, le=100_000)] | None = None
    notes: LongText | None = None
    tags: TagsIn | None = None

    def changes(self) -> dict[str, Any]:
        out = super().changes()
        if self.tags is not None:
            out["tags"] = self.tags.model_dump()
        return out


class CategoryRef(BaseModel):
    id: UUID
    name: str


class WarningOut(BaseModel):
    """Aviso (la operación se hizo igual). `message` en el idioma del request."""

    code: str
    message: str
    params: dict[str, Any]


class CoverOut(BaseModel):
    """Portada (variante `thumb`) para listados."""

    image_id: UUID
    alt_text: str | None
    url: str
    width: int
    height: int
    urls_expire_at: datetime


class VariantOut(BaseModel):
    url: str  # firmada; la misma durante toda la hora
    width: int
    height: int
    bytes: int


class ImageVariants(BaseModel):
    thumb: VariantOut  # lado mayor 320 px
    medium: VariantOut  # 1024 px
    large: VariantOut  # 2048 px (nunca se agranda: una foto chica sale igual en las tres)


ImageStatus = Literal["pending", "processing", "ready", "failed"]


class ImageOut(BaseModel):
    id: UUID
    status: ImageStatus
    error_code: str | None  # solo `failed`: clave i18n (catalog.image_invalid, ...)
    position: int
    is_cover: bool  # la `ready` de menor posición
    alt_text: str | None
    original_filename: str | None
    content_type: str
    size_bytes: int
    width: int | None
    height: int | None
    variants: ImageVariants | None  # solo `ready`
    urls_expire_at: datetime | None
    created_at: datetime
    updated_at: datetime


class ImageUploadIn(_In):
    filename: Annotated[str, Field(max_length=255)] | None = None
    content_type: Annotated[str, Field(max_length=100, examples=["image/jpeg"])]
    size_bytes: Annotated[int, Field(gt=0, description="Tamaño exacto del archivo, en bytes")]


class ImageUploadOut(BaseModel):
    """Subir con `PUT upload_url`, el archivo como cuerpo y estos `headers` tal cual."""

    image_id: UUID
    upload_url: str
    headers: dict[str, str]
    expires_at: datetime


class ImagePatchIn(_Patch):
    NOT_NULL = ("position",)

    alt_text: Annotated[str, Field(max_length=500)] | None = None
    position: Annotated[int, Field(ge=0)] | None = None


class ImageOrderIn(_In):
    image_ids: Annotated[list[UUID], Field(max_length=100)]


class ItemOut(BaseModel):
    id: UUID
    code: str | None
    name: str
    description: str | None
    category: CategoryRef | None
    size_label: str | None
    material: str | None
    weight_kg: str | None
    length_cm: str | None
    width_cm: str | None
    height_cm: str | None
    stock_quantity: int
    track_units: bool
    rental_price: str
    replacement_cost: str | None
    currency: str
    setup_minutes: int | None
    notes: str | None
    status: ItemStatus
    tags: TagGroups
    cover: CoverOut | None
    created_at: datetime
    updated_at: datetime


class ItemsPage(BaseModel):
    items: list[ItemOut]
    total: int
    limit: int
    offset: int


class ItemRef(BaseModel):
    id: UUID
    code: str | None
    name: str
    status: ItemStatus


class UnitOut(BaseModel):
    id: UUID
    item_id: UUID
    code: str
    status: UnitStatus
    notes: str | None
    created_at: datetime
    updated_at: datetime


class RelationOut(BaseModel):
    kind: RelationKind
    note: str | None
    item: ItemRef  # el otro item


class ItemRelations(BaseModel):
    outgoing: list[RelationOut]  # este item → otro (goes_with aparece acá, en las dos direcciones)
    incoming: list[RelationOut]  # otro → este item (solo requires y substitutes)


class ItemPackRef(BaseModel):
    id: UUID
    code: str | None
    name: str
    status: ItemStatus
    quantity: int


class ItemDetail(ItemOut):
    units: list[UnitOut]  # solo con track_units
    relations: ItemRelations
    packs: list[ItemPackRef]
    images: list[ImageOut]  # las `ready`, en orden (la primera es la portada)
    warnings: list[WarningOut]  # solo en respuestas de escritura


class BulkSetIn(_In):
    category_id: UUID | None = None  # null = sin categoría
    status: ItemStatus | None = None
    rental_price: Money | None = None
    add_tags: TagsIn | None = None
    remove_tags: TagsIn | None = None

    def changes(self) -> dict[str, Any]:
        out = {f: getattr(self, f) for f in self.model_fields_set}
        for f in ("add_tags", "remove_tags"):
            if out.get(f) is not None:
                out[f] = out[f].model_dump()
        return out


class BulkIn(_In):
    item_ids: Annotated[list[UUID], Field(min_length=1, max_length=500)]
    set: BulkSetIn


class BulkOut(BaseModel):
    updated: int
    warnings: list[WarningOut]


# -------------------------------------------------------------------- unidades


class UnitIn(_In):
    code: Code
    status: UnitStatus = "available"
    notes: LongText | None = None


class UnitPatchIn(_Patch):
    NOT_NULL = ("code", "status")
    code: Code | None = None
    status: UnitStatus | None = None
    notes: LongText | None = None


# ------------------------------------------------------------------ relaciones


class RelationIn(_In):
    related_item_id: UUID
    kind: RelationKind
    note: Annotated[str, Field(max_length=500)] | None = None


class RelationCreatedOut(BaseModel):
    item_id: UUID
    related_item_id: UUID
    kind: RelationKind
    note: str | None
    item: ItemRef  # el relacionado


# ----------------------------------------------------------------------- packs


class PackLineIn(_In):
    item_id: UUID
    quantity: Annotated[int, Field(ge=1, le=100_000)] = 1


class PackIn(_In):
    code: Code | None = None
    name: Name
    description: LongText | None = None
    price: Money
    items: Annotated[list[PackLineIn], Field(max_length=200)]
    tags: TagsIn | None = None


class PackPatchIn(_Patch):
    NOT_NULL = ("name", "price", "items")
    code: Code | None = None
    name: Name | None = None
    description: LongText | None = None
    price: Money | None = None
    items: Annotated[list[PackLineIn], Field(max_length=200)] | None = None  # reemplaza la lista
    tags: TagsIn | None = None

    def changes(self) -> dict[str, Any]:
        out = super().changes()
        if self.items is not None:
            out["items"] = [line.model_dump() for line in self.items]
        if self.tags is not None:
            out["tags"] = self.tags.model_dump()
        return out


class PackLineOut(BaseModel):
    item_id: UUID
    code: str | None
    name: str
    status: ItemStatus
    quantity: int
    rental_price: str


class PackOut(BaseModel):
    id: UUID
    code: str | None
    name: str
    description: str | None
    price: str
    currency: str
    status: ItemStatus
    items: list[PackLineOut]
    item_count: int
    items_rental_total: str  # referencia: Σ rental_price × cantidad de sus items
    tags: TagGroups
    cover: CoverOut | None
    created_at: datetime
    updated_at: datetime


class PackDetail(PackOut):
    images: list[ImageOut]  # las `ready`, en orden (la primera es la portada)


class PacksPage(BaseModel):
    items: list[PackOut]
    total: int
    limit: int
    offset: int
