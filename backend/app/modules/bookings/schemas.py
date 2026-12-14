"""Modelos de entrada y salida de la API de reservas y clientes.

Montos: strings decimales ("25.00"); un JSON number en un monto da 422. Instantes: ISO 8601 CON
offset (sin offset, 422); salen en la zona horaria del negocio.
"""

from datetime import date, datetime, time
from typing import Annotated, Any, ClassVar, Literal
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator

from app.modules.catalog.schemas import ItemStatus, LongText, Money, Name, WarningOut

SignedMoney = Annotated[
    str, Field(pattern=r"^-?\d{1,10}(\.\d{1,2})?$", examples=["-15.00"], description="Monto decimal como string"),
]
Percent = Annotated[str, Field(pattern=r"^\d{1,3}(\.\d{1,2})?$", examples=["50"], description="0 a 100")]
Phone = Annotated[str, Field(max_length=40)]
Email = Annotated[str, Field(max_length=254)]
Text500 = Annotated[str, Field(max_length=500)]
Quantity = Annotated[int, Field(ge=1, le=100_000)]

BookingStatus = Literal["draft", "quoted", "confirmed", "completed", "cancelled"]
LineKind = Literal["item", "pack", "custom", "logistics", "logistics_surcharge"]
LogisticsConcept = Literal["transport_out", "transport_back", "setup", "teardown"]
LocalTime = Annotated[
    str, Field(pattern=r"^([01]\d|2[0-3]):[0-5]\d$", examples=["19:00"], description="Hora local del negocio (HH:MM)"),
]
PaymentKind = Literal["deposit", "balance", "other", "refund"]
PaymentMethod = Literal["transfer", "cash", "card", "other"]
BookingSort = Literal[
    "number", "-number", "setup_start", "-setup_start", "event_start", "-event_start", "updated_at", "-updated_at",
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


# ---------------------------------------------------------------------- clientes


class CustomerIn(_In):
    name: Name
    phone: Phone | None = None
    email: Email | None = None
    notes: LongText | None = None


class CustomerPatchIn(_Patch):
    NOT_NULL = ("name",)
    name: Name | None = None
    phone: Phone | None = None
    email: Email | None = None
    notes: LongText | None = None


class CustomerRef(BaseModel):
    id: UUID
    name: str
    phone: str | None


class CustomerOut(BaseModel):
    id: UUID
    name: str
    phone: str | None  # E.164 cuando se puede (`+50377778888`)
    email: str | None
    notes: str | None
    booking_count: int
    last_booking_at: datetime | None  # fecha de evento de su reserva más reciente
    created_at: datetime
    updated_at: datetime


class CustomersPage(BaseModel):
    items: list[CustomerOut]
    total: int
    limit: int
    offset: int


# ---------------------------------------------------------------------- líneas


class LineIn(_In):
    """Con `id`: una línea existente (conserva su precio congelado y la copia del pack; cambian
    cantidad, descripción y, si es libre, el precio). Sin `id`: nueva, de tipo `kind`.

    Logística (`logistics`, `logistics_surcharge`): la genera el servicio. Con `id` se respeta
    (precio y descripción, solo MANAGE; la cantidad no cambia); sin `id` se ignora; si no viene,
    se conserva."""

    id: UUID | None = None
    kind: LineKind | None = None
    item_id: UUID | None = None
    pack_id: UUID | None = None
    description: Text500 | None = None  # item/pack: default el nombre; custom: obligatoria
    quantity: Quantity = 1
    unit_price: SignedMoney | None = None  # solo custom (negativo = descuento)

    @model_validator(mode="after")
    def _shape(self):
        if self.id is not None:
            if self.item_id is not None or self.pack_id is not None:
                raise ValueError("an existing line keeps its kind, item and pack")
            if self.kind is not None and self.kind not in ("logistics", "logistics_surcharge"):
                raise ValueError("an existing line keeps its kind, item and pack")
            return self
        if self.kind is None:
            raise ValueError("kind is required for a new line")
        if self.kind in ("logistics", "logistics_surcharge"):
            return self  # se ignora
        expected = {"item": (True, False), "pack": (False, True), "custom": (False, False)}[self.kind]
        if (self.item_id is not None, self.pack_id is not None) != expected:
            raise ValueError(f"a {self.kind} line needs exactly its own reference")
        if (self.kind == "custom") != (self.unit_price is not None):
            raise ValueError("custom lines need unit_price; item and pack lines take the catalog price")
        return self


Lines = Annotated[list[LineIn], Field(max_length=300)]


class LinesIn(_In):
    lines: Lines
    force: bool = False  # en una confirmada sin stock: confirmar igual (MANAGE)


class ItemRefOut(BaseModel):
    id: UUID
    code: str | None
    name: str
    status: ItemStatus


class LineComponentOut(BaseModel):
    item: ItemRefOut
    quantity: int  # por cada pack
    total_quantity: int  # × la cantidad de la línea


class LineAvailability(BaseModel):
    """De un elemento de la línea, para toda la reserva."""

    item_id: UUID
    needed: int  # lo que pide la reserva entera (todas sus líneas)
    stock: int
    reserved: int  # pico de las OTRAS reservas confirmadas en la ventana de esta
    available: int  # stock − reserved
    conflict: bool  # needed > available


class LineOut(BaseModel):
    id: UUID
    position: int
    kind: LineKind
    item: ItemRefOut | None
    pack: ItemRefOut | None
    description: str
    quantity: int
    unit_price: str  # congelado al agregarla
    line_total: str
    catalog_price: str | None  # item/pack: el precio de hoy en el catálogo (referencia); custom: null
    logistics_concept: LogisticsConcept | None  # solo logistics y logistics_surcharge
    edited: bool  # logística cambiada a mano (MANAGE): un recálculo la pisa
    components: list[LineComponentOut]  # solo pack: la copia de cuando se agregó
    availability: list[LineAvailability]  # solo en borrador, cotizada y confirmada


# ---------------------------------------------------------------------- reservas


class BookingIn(_In):
    customer_id: UUID | None = None
    customer: CustomerIn | None = None  # alta al vuelo (en vez de customer_id)
    title: Name
    setup_start: AwareDatetime
    event_start: AwareDatetime
    event_end: AwareDatetime
    pickup_end: AwareDatetime
    venue_address: Text500 | None = None
    venue_notes: LongText | None = None
    notes: LongText | None = None
    deposit_percent: Percent | None = None  # default: el del negocio
    deposit_amount: Money | None = None  # fija la seña a mano
    lines: Lines | None = None
    zone_id: UUID | None = None  # sin zona: sin logística (p. ej. retiro en el local)

    @model_validator(mode="after")
    def _one_customer(self):
        if (self.customer_id is None) == (self.customer is None):
            raise ValueError("send customer_id or customer")
        return self

    def data(self) -> dict[str, Any]:
        out = self.model_dump(exclude={"customer", "lines"})
        out["customer"] = self.customer.model_dump() if self.customer else None
        out["lines"] = [line.model_dump() for line in self.lines] if self.lines else None
        return out


class BookingPatchIn(_Patch):
    NOT_NULL = ("customer_id", "title", "setup_start", "event_start", "event_end", "pickup_end", "deposit_percent")
    customer_id: UUID | None = None
    title: Name | None = None
    setup_start: AwareDatetime | None = None
    event_start: AwareDatetime | None = None
    event_end: AwareDatetime | None = None
    pickup_end: AwareDatetime | None = None
    venue_address: Text500 | None = None
    venue_notes: LongText | None = None
    notes: LongText | None = None
    deposit_percent: Percent | None = None
    deposit_amount: Money | None = None  # null = volver a calcularla con el porcentaje
    zone_id: UUID | None = None  # null = sin zona; solo activas (o la que ya tenía)
    force: bool = False  # en una confirmada sin stock al mover fechas: guardar igual (MANAGE)


class TransitionIn(_In):
    to: BookingStatus
    force: bool = False  # confirmar sin stock (MANAGE)
    cancel_reason: Text500 | None = None  # obligatorio al cancelar
    deposit_retained: bool | None = None  # al cancelar; default: la configuración del negocio


class PaymentIn(_In):
    kind: PaymentKind
    amount: Money  # > 0; una devolución resta por su tipo
    paid_on: date | None = None  # default: hoy en la zona del negocio
    method: PaymentMethod
    note: Text500 | None = None


class DepositIn(_In):
    """Registrar seña y confirmar: los datos del pago (el tipo es siempre seña)."""

    amount: Money
    paid_on: date | None = None
    method: PaymentMethod
    note: Text500 | None = None
    force: bool = False  # confirmar sin stock (MANAGE)


class QuoteLinkOut(BaseModel):
    active: bool
    url: str | None  # {PUBLIC_BASE_URL}/q/{token}
    created_at: datetime | None


class PaymentOut(BaseModel):
    id: UUID
    kind: PaymentKind
    amount: str
    paid_on: date
    method: PaymentMethod
    note: str | None
    created_at: datetime


class BookingOut(BaseModel):
    id: UUID
    number: int
    code: str  # R-0001
    title: str
    status: BookingStatus
    customer: CustomerRef
    setup_start: datetime
    event_start: datetime
    event_end: datetime
    pickup_end: datetime
    venue_address: str | None
    currency: str
    total: str
    deposit_amount: str
    paid_total: str  # Σ pagos − devoluciones
    balance: str  # total − paid_total
    has_conflict: bool  # algún elemento no alcanza (solo borrador, cotizada y confirmada)
    overbooking_forced: bool
    quote_expires_at: datetime | None  # al cotizar: fin del día de hoy + quote_validity_days
    quote_version: int  # sube con cada cambio que ve el cliente mientras está cotizada (0: nunca se cotizó)
    accepted_at: datetime | None  # aceptación vigente del cliente (null si no aceptó o si la anuló un cambio)
    created_at: datetime
    updated_at: datetime


class BookingsPage(BaseModel):
    items: list[BookingOut]
    total: int
    limit: int
    offset: int


class ZoneRef(BaseModel):
    id: UUID
    name: str
    active: bool


class AcceptanceOut(BaseModel):
    customer_name: str
    accepted_at: datetime
    quote_version: int


class BookingDetail(BookingOut):
    venue_notes: str | None
    notes: str | None
    zone: ZoneRef | None
    logistics_edited: bool  # alguna línea de logística editada a mano (un recálculo la pisa)
    subtotal: str  # Σ líneas positivas
    discount_total: str  # Σ |líneas negativas|
    deposit_percent: str
    deposit_manual: bool
    deposit_paid: str  # Σ pagos de tipo seña
    refunded_total: str
    confirmed_at: datetime | None
    completed_at: datetime | None
    cancelled_at: datetime | None
    cancel_reason: str | None
    deposit_retained: bool | None
    quote_issued_at: datetime | None  # cuándo salió la versión actual de la cotización
    quote_link_active: bool
    last_acceptance: AcceptanceOut | None  # la última; anulada si `accepted_at` es null
    lines: list[LineOut]
    payments: list[PaymentOut]
    warnings: list[WarningOut]


class CustomerDetail(CustomerOut):
    bookings: list[BookingOut]


# ------------------------------------------------------ disponibilidad y calendario


class CustomerMini(BaseModel):
    id: UUID
    name: str


class UsageOut(BaseModel):
    booking_id: UUID
    number: int
    code: str
    title: str
    status: BookingStatus
    customer: CustomerMini
    setup_start: datetime
    event_start: datetime
    event_end: datetime
    pickup_end: datetime
    quantity: int


class ItemAvailabilityOut(BaseModel):
    item: ItemRefOut
    stock: int
    peak_reserved: int  # pico de uso simultáneo de las confirmadas en la ventana
    available: int  # stock − peak_reserved (negativo si se forzó)
    bookings: list[UsageOut]


class PackComponentRef(BaseModel):
    item_id: UUID
    quantity: int


class PackAvailabilityOut(BaseModel):
    pack: ItemRefOut
    items: list[PackComponentRef]  # componentes actuales
    available: int  # cuántos packs se pueden armar con lo disponible


class AvailabilityOut(BaseModel):
    start: datetime
    end: datetime
    items: list[ItemAvailabilityOut]
    packs: list[PackAvailabilityOut]


class CalendarItem(BaseModel):
    item: ItemRefOut
    stock: int
    peak_reserved: int
    available: int
    blocks: list[UsageOut]


class CalendarOut(BaseModel):
    start: datetime
    end: datetime
    items: list[CalendarItem]


# ------------------------------------------------------------------ configuración


ValidityDays = Annotated[int, Field(ge=1, le=60)]
TermsText = Annotated[str, Field(max_length=10_000)]
Minutes = Annotated[int, Field(ge=0, le=1440)]


class SettingsOut(BaseModel):
    deposit_percent: str
    retain_deposit_on_cancel: bool
    next_number: int
    next_code: str
    quote_validity_days: int
    setup_duration_minutes: int  # el montaje empieza esto antes del evento (propuesta de la pantalla)
    teardown_duration_minutes: int  # el retiro termina esto después del evento
    quote_terms: str | None  # null = el texto por defecto en el idioma del negocio
    contact_phone: str | None  # WhatsApp del negocio en la cotización pública


class SettingsPatchIn(_Patch):
    NOT_NULL = (
        "deposit_percent", "retain_deposit_on_cancel", "quote_validity_days", "setup_duration_minutes",
        "teardown_duration_minutes",
    )
    deposit_percent: Percent | None = None
    retain_deposit_on_cancel: bool | None = None
    quote_validity_days: ValidityDays | None = None
    setup_duration_minutes: Minutes | None = None
    teardown_duration_minutes: Minutes | None = None
    quote_terms: TermsText | None = None  # "" o null = volver al texto por defecto
    contact_phone: Phone | None = None


class QuoteTermsIn(_In):
    text: TermsText | None = None  # null o vacío = el texto por defecto


class TermsBlock(BaseModel):
    type: Literal["heading", "paragraph", "list"]
    text: str | None = None
    items: list[str] | None = None


class QuoteTermsOut(BaseModel):
    text: str  # el texto (con variables)
    rendered: str  # con valores de ejemplo
    blocks: list[TermsBlock]  # `rendered` en bloques, como se muestra
    variables: list[str]


# -------------------------------------------------------- zonas y recargos horarios


def _to_time(value: str | None) -> time | None:
    return None if value is None else time.fromisoformat(value)


class ZoneIn(_In):
    name: Name
    transport_out_price: Money = "0"
    transport_back_price: Money = "0"
    setup_price: Money = "0"
    teardown_price: Money = "0"
    active: bool = True


class ZonePatchIn(_Patch):
    NOT_NULL = ("name", "transport_out_price", "transport_back_price", "setup_price", "teardown_price", "active")
    name: Name | None = None
    transport_out_price: Money | None = None
    transport_back_price: Money | None = None
    setup_price: Money | None = None
    teardown_price: Money | None = None
    active: bool | None = None


class ZoneOrderIn(_In):
    ids: Annotated[list[UUID], Field(max_length=500)]  # todas las zonas, en el orden nuevo


class ZoneOut(BaseModel):
    id: UUID
    name: str
    active: bool
    sort_order: int
    transport_out_price: str
    transport_back_price: str
    setup_price: str
    teardown_price: str
    in_use: bool  # alguna reserva la usa: no se puede borrar, solo desactivar


class SurchargeIn(_In):
    """Franja `[start_time, end_time)` en hora local; si start > end cruza la medianoche."""

    name: Name
    start_time: LocalTime
    end_time: LocalTime
    transport_out_extra: Money = "0"
    transport_back_extra: Money = "0"
    setup_extra: Money = "0"
    teardown_extra: Money = "0"
    active: bool = True

    def data(self) -> dict[str, Any]:
        out = self.model_dump()
        out["start_time"], out["end_time"] = _to_time(self.start_time), _to_time(self.end_time)
        return out


class SurchargePatchIn(_Patch):
    NOT_NULL = (
        "name", "start_time", "end_time", "transport_out_extra", "transport_back_extra", "setup_extra",
        "teardown_extra", "active",
    )
    name: Name | None = None
    start_time: LocalTime | None = None
    end_time: LocalTime | None = None
    transport_out_extra: Money | None = None
    transport_back_extra: Money | None = None
    setup_extra: Money | None = None
    teardown_extra: Money | None = None
    active: bool | None = None

    def changes(self) -> dict[str, Any]:
        out = super().changes()
        for key in ("start_time", "end_time"):
            if key in out:
                out[key] = _to_time(out[key])
        return out


class SurchargeOut(BaseModel):
    id: UUID
    name: str
    start_time: str  # HH:MM
    end_time: str
    active: bool
    transport_out_extra: str
    transport_back_extra: str
    setup_extra: str
    teardown_extra: str
