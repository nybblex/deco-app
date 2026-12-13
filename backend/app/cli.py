"""Admin CLI: `python -m app.cli <command> ...` (English only: operator tool, not user-facing).

On a droplet (from /srv/deco):
    docker compose --env-file .env --env-file release.env run --rm api python -m app.cli <command> ...

Commands:
    create-platform-user --email E --name N --role admin|superadmin   (asks for the password)
    create-tenant --slug S --name N --owner-email E --owner-name N [--timezone TZ] [--locale es|en]
                  [--country SV]
    reset-link --email E        password reset link (24 h, single use): last-resort recovery
    seed-demo-catalog --tenant S [--force]
                                sample catalog (idempotent); refuses unless the tenant is `demo`
    seed-demo-bookings --tenant S [--force]
                                sample customers and bookings (idempotent; needs the sample catalog)
"""

import argparse
import asyncio
import getpass
import sys

from app.core.config import get_settings
from app.core.db import get_engine
from app.core.errors import DomainError
from app.modules.bookings.seed_demo import CatalogMissing, seed_demo_bookings
from app.modules.catalog.seed_demo import SeedRefused, seed_demo_catalog
from app.modules.platform import accounts, service


def _read_password() -> str:
    first = getpass.getpass("Password: ")
    service.validate_password(first)
    if getpass.getpass("Repeat password: ") != first:
        raise SystemExit("error: passwords do not match")
    return first


async def _create_platform_user(args: argparse.Namespace) -> None:
    password = _read_password()
    user = await service.create_platform_user(args.email, args.name, args.role, password)
    print(f"Created {user.platform_role} {user.email} (id {user.id})")


async def _create_tenant(args: argparse.Namespace) -> None:
    created = await service.create_tenant(
        slug=args.slug,
        name=args.name,
        timezone=args.timezone,
        owner_email=args.owner_email,
        owner_name=args.owner_name,
        created_by=None,
        locale=args.locale,
        country=args.country,
    )
    base = get_settings().public_base_url.rstrip("/")
    print(f"Created tenant {service.validate_slug(args.slug)} (id {created.tenant_id})")
    print(f"Owner invitation link (shown only once, expires in {service.INVITE_TTL.days} days):")
    print(f"{base}/console/invite/{created.invite_token}")


async def _reset_link(args: argparse.Namespace) -> None:
    link = await accounts.reset_link_for_email(args.email)
    print(f"Password reset link for {args.email.strip().lower()} (shown only once, expires in 24 hours):")
    print(link)


async def _seed_demo_catalog(args: argparse.Namespace) -> None:
    created = await seed_demo_catalog(args.tenant, force=args.force)
    tenant = created.pop("tenant")
    if any(created.values()):
        summary = ", ".join(f"{n} {what}" for what, n in created.items())
        print(f"Seeded demo catalog for tenant {tenant}: created {summary}")
    else:
        print(f"Demo catalog for tenant {tenant} is already complete: nothing to do")


async def _seed_demo_bookings(args: argparse.Namespace) -> None:
    created = await seed_demo_bookings(args.tenant, force=args.force)
    tenant = created.pop("tenant")
    if any(created.values()):
        summary = ", ".join(f"{n} {what}" for what, n in created.items())
        print(f"Seeded demo bookings for tenant {tenant}: created {summary}")
    else:
        print(f"Demo bookings for tenant {tenant} are already complete: nothing to do")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m app.cli", description="Deco admin CLI")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("create-platform-user", help="create a platform admin or superadmin")
    p.add_argument("--email", required=True)
    p.add_argument("--name", required=True)
    p.add_argument("--role", required=True, choices=service.PLATFORM_ROLES)
    p.set_defaults(func=_create_platform_user)

    p = sub.add_parser("create-tenant", help="create a tenant and print the owner invitation link")
    p.add_argument("--slug", required=True)
    p.add_argument("--name", required=True)
    p.add_argument("--owner-email", required=True)
    p.add_argument("--owner-name", required=True)
    p.add_argument("--timezone", default=service.DEFAULT_TIMEZONE)
    p.add_argument("--locale", default=service.DEFAULT_LOCALE, choices=("es", "en"))
    p.add_argument("--country", default=service.DEFAULT_COUNTRY, help="ISO 3166-1 alpha-2 (default SV)")
    p.set_defaults(func=_create_tenant)

    p = sub.add_parser("reset-link", help="print a single-use password reset link for a user")
    p.add_argument("--email", required=True)
    p.set_defaults(func=_reset_link)

    p = sub.add_parser("seed-demo-catalog", help="create a sample catalog (idempotent)")
    p.add_argument("--tenant", required=True, help="tenant slug")
    p.add_argument("--force", action="store_true", help="allow a tenant other than `demo`")
    p.set_defaults(func=_seed_demo_catalog)

    p = sub.add_parser("seed-demo-bookings", help="create sample customers and bookings (idempotent)")
    p.add_argument("--tenant", required=True, help="tenant slug")
    p.add_argument("--force", action="store_true", help="allow a tenant other than `demo`")
    p.set_defaults(func=_seed_demo_bookings)
    return parser


async def _run(args: argparse.Namespace) -> None:
    try:
        await args.func(args)
    finally:
        await get_engine().dispose()


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        asyncio.run(_run(args))
    except DomainError as exc:
        print(f"error: {exc} [{exc.code}]", file=sys.stderr)
        return 1
    except SeedRefused as exc:
        print(f"error: tenant {exc} is not `demo`; pass --force to seed it anyway", file=sys.stderr)
        return 1
    except CatalogMissing as exc:
        print(f"error: the sample catalog is missing ({exc}); run seed-demo-catalog first", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
