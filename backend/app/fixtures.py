"""Deterministic test fixtures.

A hand-written CRM AppModelIR lets the deterministic half of the pipeline
(S3->S4->S5->S6) be exercised and demonstrated without any LLM call — the same
artifact S2 would produce for the canonical "CRM" prompt. Used by smoke tests
and the determinism harness.
"""

from __future__ import annotations

from .ir.appmodel import (
    Action,
    AppModelIR,
    BusinessRule,
    Entity,
    EntityField,
    FieldType,
    Page,
    PageType,
    Permission,
    Scope,
)


def crm_appmodel() -> AppModelIR:
    return AppModelIR(
        app_name="CRM",
        entities=[
            Entity(
                name="User",
                fields=[
                    EntityField(name="id", type=FieldType.UUID, pk=True),
                    EntityField(name="email", type=FieldType.STRING, required=True, unique=True),
                    EntityField(name="role", type=FieldType.ENUM, required=True,
                                enum_values=["admin", "user"]),
                    EntityField(name="plan", type=FieldType.ENUM, required=True,
                                enum_values=["free", "premium"]),
                ],
            ),
            Entity(
                name="Contact",
                fields=[
                    EntityField(name="id", type=FieldType.UUID, pk=True),
                    EntityField(name="name", type=FieldType.STRING, required=True),
                    EntityField(name="email", type=FieldType.STRING),
                    EntityField(name="owner_id", type=FieldType.UUID, ref="User.id"),
                ],
            ),
            Entity(
                name="Analytics",
                fields=[
                    EntityField(name="id", type=FieldType.UUID, pk=True),
                    EntityField(name="metric", type=FieldType.STRING, required=True),
                    EntityField(name="value", type=FieldType.FLOAT),
                ],
            ),
        ],
        roles=["admin", "user"],
        permissions=[
            Permission(role="user", entity="Contact",
                       actions=[Action.CREATE, Action.READ, Action.UPDATE, Action.DELETE],
                       scope=Scope.OWN),
            Permission(role="admin", entity="Contact",
                       actions=[Action.READ, Action.UPDATE, Action.DELETE], scope=Scope.ALL),
            Permission(role="admin", entity="Analytics",
                       actions=[Action.READ], scope=Scope.ALL),
        ],
        business_rules=[
            BusinessRule(
                id="premium_gate",
                when="user.plan != 'premium'",
                deny=["Analytics.read"],
                message="Upgrade to premium to view analytics.",
            )
        ],
        pages=[
            Page(name="Contacts", type=PageType.LIST, entity="Contact"),
            Page(name="New Contact", type=PageType.FORM, entity="Contact"),
            Page(name="Dashboard", type=PageType.DASHBOARD,
                 widgets=["total_contacts", "premium_users"]),
        ],
    )


def saas_appmodel() -> AppModelIR:
    """A four-entity SaaS app (User, Contact, Product, Subscription).

    Exercises the full runtime: RBAC (admin vs user), row-level 'own' scope,
    and a premium business rule gating subscription creation.
    """
    return AppModelIR(
        app_name="SaaS Starter",
        entities=[
            Entity(name="User", fields=[
                EntityField(name="id", type=FieldType.UUID, pk=True),
                EntityField(name="email", type=FieldType.STRING, required=True, unique=True),
                EntityField(name="role", type=FieldType.ENUM, required=True,
                            enum_values=["admin", "user"]),
                EntityField(name="plan", type=FieldType.ENUM, required=True,
                            enum_values=["free", "premium"]),
            ]),
            Entity(name="Contact", fields=[
                EntityField(name="id", type=FieldType.UUID, pk=True),
                EntityField(name="name", type=FieldType.STRING, required=True),
                EntityField(name="email", type=FieldType.STRING),
                EntityField(name="owner_id", type=FieldType.UUID, ref="User.id"),
            ]),
            Entity(name="Product", fields=[
                EntityField(name="id", type=FieldType.UUID, pk=True),
                EntityField(name="name", type=FieldType.STRING, required=True),
                EntityField(name="price", type=FieldType.FLOAT),
                EntityField(name="premium_only", type=FieldType.BOOLEAN),
            ]),
            Entity(name="Subscription", fields=[
                EntityField(name="id", type=FieldType.UUID, pk=True),
                EntityField(name="user_id", type=FieldType.UUID, ref="User.id"),
                EntityField(name="plan", type=FieldType.ENUM, required=True,
                            enum_values=["free", "premium"]),
                EntityField(name="status", type=FieldType.ENUM, required=True,
                            enum_values=["active", "canceled"]),
            ]),
        ],
        roles=["admin", "user"],
        permissions=[
            # Users manage their own contacts and subscriptions, browse products.
            Permission(role="user", entity="Contact",
                       actions=[Action.CREATE, Action.READ, Action.UPDATE, Action.DELETE],
                       scope=Scope.OWN),
            Permission(role="user", entity="Product", actions=[Action.READ], scope=Scope.ALL),
            Permission(role="user", entity="Subscription",
                       actions=[Action.CREATE, Action.READ, Action.UPDATE], scope=Scope.OWN),
            # Admins see everything.
            Permission(role="admin", entity="User", actions=[Action.READ], scope=Scope.ALL),
            Permission(role="admin", entity="Contact", actions=[Action.READ, Action.DELETE], scope=Scope.ALL),
            Permission(role="admin", entity="Product",
                       actions=[Action.CREATE, Action.READ, Action.UPDATE, Action.DELETE], scope=Scope.ALL),
            Permission(role="admin", entity="Subscription", actions=[Action.READ], scope=Scope.ALL),
        ],
        business_rules=[
            BusinessRule(
                id="premium_gate",
                when="user.plan != 'premium'",
                deny=["Subscription.create"],
                message="Upgrade to premium to start a subscription.",
            )
        ],
        pages=[
            Page(name="Contacts", type=PageType.LIST, entity="Contact"),
            Page(name="Products", type=PageType.LIST, entity="Product"),
            Page(name="Subscriptions", type=PageType.LIST, entity="Subscription"),
            Page(name="Dashboard", type=PageType.DASHBOARD, widgets=["mrr", "active_subs"]),
        ],
    )
