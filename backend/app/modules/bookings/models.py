"""Modelos SQLAlchemy del módulo bookings (schema `bookings`, migraciones 0007 a 0009).

La migración es la fuente de verdad (CHECKs, FKs compuestas, policies, triggers); acá solo el
mapeo, sin `relationship()`: los joins se escriben explícitos.
"""

from datetime import date, datetime, time
from decimal import Decimal
from uuid import UUID

from sqlalchemy import Date, DateTime, FetchedValue, MetaData, Numeric, Text, Time, text
from sqlalchemy.dialects.postgresql import BYTEA, CITEXT, INET
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

SCHEMA = "bookings"


class Base(DeclarativeBase):
    metadata = MetaData(schema=SCHEMA)


def _pk() -> Mapped[UUID]:
    return mapped_column(primary_key=True, server_default=text("gen_random_uuid()"))


def _tenant() -> Mapped[UUID]:
    return mapped_column(server_default=text("platform.current_tenant_id()"))


def _tenant_pk() -> Mapped[UUID]:
    return mapped_column(primary_key=True, server_default=text("platform.current_tenant_id()"))


def _ts() -> Mapped[datetime]:
    return mapped_column(DateTime(timezone=True))


def _opt_ts() -> Mapped[datetime | None]:
    return mapped_column(DateTime(timezone=True))


def _created() -> Mapped[datetime]:
    return mapped_column(DateTime(timezone=True), server_default=text("now()"))


def _updated() -> Mapped[datetime]:
    return mapped_column(DateTime(timezone=True), server_default=text("now()"), server_onupdate=FetchedValue())


def _money(default: bool = True) -> Mapped[Decimal]:
    return mapped_column(Numeric(12, 2), server_default="0" if default else None)


class Settings(Base):
    __tablename__ = "settings"

    tenant_id: Mapped[UUID] = _tenant_pk()
    deposit_percent: Mapped[Decimal] = mapped_column(Numeric(5, 2), server_default="50")
    retain_deposit_on_cancel: Mapped[bool] = mapped_column(server_default=text("true"))
    next_number: Mapped[int] = mapped_column(server_default="1")
    quote_validity_days: Mapped[int] = mapped_column(server_default="3")
    setup_duration_minutes: Mapped[int] = mapped_column(server_default="120")
    teardown_duration_minutes: Mapped[int] = mapped_column(server_default="30")
    quote_terms: Mapped[str | None] = mapped_column(Text)
    contact_phone: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = _created()
    updated_at: Mapped[datetime] = _updated()


class Customer(Base):
    __tablename__ = "customers"

    id: Mapped[UUID] = _pk()
    tenant_id: Mapped[UUID] = _tenant()
    name: Mapped[str] = mapped_column(Text)
    phone: Mapped[str | None] = mapped_column(Text)
    email: Mapped[str | None] = mapped_column(CITEXT)
    notes: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[UUID | None]
    created_at: Mapped[datetime] = _created()
    updated_at: Mapped[datetime] = _updated()


class Booking(Base):
    __tablename__ = "bookings"

    id: Mapped[UUID] = _pk()
    tenant_id: Mapped[UUID] = _tenant()
    number: Mapped[int]
    customer_id: Mapped[UUID]
    title: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text, server_default="draft")
    setup_start: Mapped[datetime] = _ts()
    event_start: Mapped[datetime] = _ts()
    event_end: Mapped[datetime] = _ts()
    pickup_end: Mapped[datetime] = _ts()
    venue_address: Mapped[str | None] = mapped_column(Text)
    venue_notes: Mapped[str | None] = mapped_column(Text)
    subtotal: Mapped[Decimal] = _money()
    discount_total: Mapped[Decimal] = _money()
    total: Mapped[Decimal] = _money()
    deposit_percent: Mapped[Decimal] = mapped_column(Numeric(5, 2))
    deposit_amount: Mapped[Decimal] = _money()
    deposit_manual: Mapped[bool] = mapped_column(server_default=text("false"))
    confirmed_at: Mapped[datetime | None] = _opt_ts()
    completed_at: Mapped[datetime | None] = _opt_ts()
    cancelled_at: Mapped[datetime | None] = _opt_ts()
    cancel_reason: Mapped[str | None] = mapped_column(Text)
    deposit_retained: Mapped[bool | None]
    overbooking_forced: Mapped[bool] = mapped_column(server_default=text("false"))
    notes: Mapped[str | None] = mapped_column(Text)
    zone_id: Mapped[UUID | None]
    quote_expires_at: Mapped[datetime | None] = _opt_ts()
    quote_version: Mapped[int] = mapped_column(server_default="0")
    quote_issued_at: Mapped[datetime | None] = _opt_ts()
    accepted_at: Mapped[datetime | None] = _opt_ts()
    created_by: Mapped[UUID | None]
    created_at: Mapped[datetime] = _created()
    updated_at: Mapped[datetime] = _updated()


class BookingLine(Base):
    __tablename__ = "booking_lines"

    id: Mapped[UUID] = _pk()
    tenant_id: Mapped[UUID] = _tenant()
    booking_id: Mapped[UUID]
    position: Mapped[int] = mapped_column(server_default="0")
    kind: Mapped[str] = mapped_column(Text)
    item_id: Mapped[UUID | None]
    pack_id: Mapped[UUID | None]
    description: Mapped[str] = mapped_column(Text)
    quantity: Mapped[int]
    unit_price: Mapped[Decimal] = _money(default=False)
    line_total: Mapped[Decimal] = _money(default=False)
    logistics_concept: Mapped[str | None] = mapped_column(Text)
    edited: Mapped[bool] = mapped_column(server_default=text("false"))
    created_at: Mapped[datetime] = _created()
    updated_at: Mapped[datetime] = _updated()


class LineComponent(Base):
    __tablename__ = "booking_line_components"

    tenant_id: Mapped[UUID] = _tenant_pk()
    line_id: Mapped[UUID] = mapped_column(primary_key=True)
    item_id: Mapped[UUID] = mapped_column(primary_key=True)
    quantity: Mapped[int]


class Payment(Base):
    __tablename__ = "payments"

    id: Mapped[UUID] = _pk()
    tenant_id: Mapped[UUID] = _tenant()
    booking_id: Mapped[UUID]
    kind: Mapped[str] = mapped_column(Text)
    amount: Mapped[Decimal] = _money(default=False)
    paid_on: Mapped[date] = mapped_column(Date)
    method: Mapped[str] = mapped_column(Text)
    note: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[UUID | None]
    created_at: Mapped[datetime] = _created()
    updated_at: Mapped[datetime] = _updated()


class Zone(Base):
    __tablename__ = "booking_zones"

    id: Mapped[UUID] = _pk()
    tenant_id: Mapped[UUID] = _tenant()
    name: Mapped[str] = mapped_column(Text)
    sort_order: Mapped[int] = mapped_column(server_default="0")
    active: Mapped[bool] = mapped_column(server_default=text("true"))
    transport_out_price: Mapped[Decimal] = _money()
    transport_back_price: Mapped[Decimal] = _money()
    setup_price: Mapped[Decimal] = _money()
    teardown_price: Mapped[Decimal] = _money()
    created_at: Mapped[datetime] = _created()
    updated_at: Mapped[datetime] = _updated()


class TimeSurcharge(Base):
    __tablename__ = "booking_time_surcharges"

    id: Mapped[UUID] = _pk()
    tenant_id: Mapped[UUID] = _tenant()
    name: Mapped[str] = mapped_column(Text)
    start_time: Mapped[time] = mapped_column(Time)
    end_time: Mapped[time] = mapped_column(Time)
    active: Mapped[bool] = mapped_column(server_default=text("true"))
    transport_out_extra: Mapped[Decimal] = _money()
    transport_back_extra: Mapped[Decimal] = _money()
    setup_extra: Mapped[Decimal] = _money()
    teardown_extra: Mapped[Decimal] = _money()
    created_at: Mapped[datetime] = _created()
    updated_at: Mapped[datetime] = _updated()


class QuoteLink(Base):
    __tablename__ = "booking_quote_links"

    id: Mapped[UUID] = _pk()
    tenant_id: Mapped[UUID] = _tenant()
    booking_id: Mapped[UUID]
    token: Mapped[str] = mapped_column(Text)
    token_hash: Mapped[bytes] = mapped_column(BYTEA)
    created_by: Mapped[UUID | None]
    created_at: Mapped[datetime] = _created()
    revoked_at: Mapped[datetime | None] = _opt_ts()


class Acceptance(Base):
    __tablename__ = "booking_acceptances"

    id: Mapped[UUID] = _pk()
    tenant_id: Mapped[UUID] = _tenant()
    booking_id: Mapped[UUID]
    quote_version: Mapped[int]
    accepted_at: Mapped[datetime] = _created()
    total: Mapped[Decimal] = _money(default=False)
    deposit_amount: Mapped[Decimal] = _money(default=False)
    terms_text: Mapped[str] = mapped_column(Text)
    customer_name: Mapped[str] = mapped_column(Text)
    ip: Mapped[str | None] = mapped_column(INET)
    user_agent: Mapped[str | None] = mapped_column(Text)
