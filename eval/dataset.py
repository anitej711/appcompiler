"""Evaluation dataset: 10 realistic + 10 adversarial scenarios.

Each scenario ships the IntentIR + AppModelIR the scripted LLM will replay, so
the experiment is fully reproducible. Realistic scenarios lower to valid specs
(no repair). Adversarial scenarios are crafted so their *valid* AppModelIR
lowers into a flawed spec that triggers a specific repair path — this is how we
get real, non-trivial repair-rate / validation-failure numbers offline.

Adversarial categories: vague | incomplete | ambiguous | conflicting | contradictory.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import List, Optional

from app.ir.appmodel import (
    Action, AppModelIR, BusinessRule, Entity, EntityField, FieldType,
    Page, PageType, Permission, Scope,
)
from app.ir.intent import Assumption, Conflict, IntentIR

# --------------------------------------------------------------------------- #
#  Compact builders
# --------------------------------------------------------------------------- #
def f(name, type, pk=False, required=False, unique=False, ref=None, enum=None) -> EntityField:
    return EntityField(name=name, type=type, pk=pk, required=required,
                       unique=unique, ref=ref, enum_values=enum)


def idf() -> EntityField:
    return f("id", FieldType.UUID, pk=True)


def E(name, *fields) -> Entity:
    return Entity(name=name, fields=list(fields))


def P(role, entity, actions, scope=Scope.ALL) -> Permission:
    return Permission(role=role, entity=entity, actions=actions, scope=scope)


CRUD = [Action.CREATE, Action.READ, Action.UPDATE, Action.DELETE]
R = [Action.READ]


def intent_for(model: AppModelIR, domain, features=(), assumptions=(), conflicts=()) -> IntentIR:
    return IntentIR(
        app_name=model.app_name, domain=domain, features=list(features),
        raw_entities=[e.name.lower() for e in model.entities],
        roles_mentioned=list(model.roles),
        assumptions=list(assumptions), conflicts=list(conflicts),
    )


@dataclass
class Scenario:
    id: str
    prompt: str
    kind: str                 # "realistic" | "adversarial"
    category: Optional[str]   # adversarial category, else None
    intent: IntentIR
    appmodel: AppModelIR
    expected: str             # "valid" | "repaired" | "fail"


def _real(id, prompt, domain, model, features) -> Scenario:
    return Scenario(id, prompt, "realistic", None,
                    intent_for(model, domain, features), model, "valid")


def _adv(id, prompt, category, intent, model, expected) -> Scenario:
    return Scenario(id, prompt, "adversarial", category, intent, model, expected)


# --------------------------------------------------------------------------- #
#  10 realistic product prompts (well-formed -> valid)
# --------------------------------------------------------------------------- #
def _crm():
    m = AppModelIR(
        app_name="CRM", roles=["admin", "user"],
        entities=[
            E("User", idf(), f("email", FieldType.STRING, required=True, unique=True),
              f("role", FieldType.ENUM, required=True, enum=["admin", "user"])),
            E("Contact", idf(), f("name", FieldType.STRING, required=True),
              f("owner_id", FieldType.UUID, ref="User.id")),
            E("Deal", idf(), f("title", FieldType.STRING, required=True),
              f("amount", FieldType.FLOAT), f("contact_id", FieldType.UUID, ref="Contact.id")),
        ],
        permissions=[P("user", "Contact", CRUD, Scope.OWN), P("admin", "Deal", CRUD)],
        pages=[Page(name="Contacts", type=PageType.LIST, entity="Contact"),
               Page(name="Deals", type=PageType.LIST, entity="Deal")],
    )
    return _real("real_crm", "Build a CRM with contacts, deals, and role-based access for admins.",
                 "crm", m, ["auth", "contacts", "deals", "rbac"])


def _shop():
    m = AppModelIR(
        app_name="Shop", roles=["admin", "user"],
        entities=[
            E("Product", idf(), f("name", FieldType.STRING, required=True), f("price", FieldType.FLOAT)),
            E("Order", idf(), f("total", FieldType.FLOAT), f("user_id", FieldType.UUID, ref="User.id")),
            E("User", idf(), f("email", FieldType.STRING, required=True, unique=True)),
        ],
        permissions=[P("user", "Product", R), P("admin", "Product", CRUD), P("user", "Order", [Action.CREATE, Action.READ], Scope.OWN)],
        pages=[Page(name="Products", type=PageType.LIST, entity="Product")],
    )
    return _real("real_shop", "An online store with products, orders, and customers.",
                 "ecommerce", m, ["catalog", "orders", "auth"])


def _blog():
    m = AppModelIR(
        app_name="Blog", roles=["admin", "author"],
        entities=[
            E("Author", idf(), f("name", FieldType.STRING, required=True)),
            E("Post", idf(), f("title", FieldType.STRING, required=True),
              f("body", FieldType.TEXT), f("author_id", FieldType.UUID, ref="Author.id")),
        ],
        permissions=[P("author", "Post", CRUD, Scope.OWN), P("admin", "Post", CRUD)],
        pages=[Page(name="Posts", type=PageType.LIST, entity="Post")],
    )
    return _real("real_blog", "A blogging platform with posts, authors, and an admin.",
                 "cms", m, ["posts", "authors"])


def _pm():
    m = AppModelIR(
        app_name="Projects", roles=["admin", "member"],
        entities=[
            E("Project", idf(), f("name", FieldType.STRING, required=True)),
            E("Task", idf(), f("title", FieldType.STRING, required=True),
              f("status", FieldType.ENUM, enum=["todo", "doing", "done"]),
              f("project_id", FieldType.UUID, ref="Project.id")),
        ],
        permissions=[P("member", "Task", CRUD), P("admin", "Project", CRUD)],
        pages=[Page(name="Tasks", type=PageType.LIST, entity="Task")],
    )
    return _real("real_pm", "Project management with projects, tasks, and statuses.",
                 "productivity", m, ["projects", "tasks"])


def _helpdesk():
    m = AppModelIR(
        app_name="Helpdesk", roles=["admin", "agent"],
        entities=[
            E("Ticket", idf(), f("subject", FieldType.STRING, required=True),
              f("priority", FieldType.ENUM, enum=["low", "high"])),
            E("Agent", idf(), f("name", FieldType.STRING, required=True)),
        ],
        permissions=[P("agent", "Ticket", [Action.READ, Action.UPDATE]), P("admin", "Ticket", CRUD)],
        pages=[Page(name="Tickets", type=PageType.LIST, entity="Ticket")],
    )
    return _real("real_helpdesk", "A support ticketing system with tickets, agents, and priorities.",
                 "support", m, ["tickets", "agents"])


def _lms():
    m = AppModelIR(
        app_name="Learn", roles=["admin", "student"],
        entities=[
            E("Course", idf(), f("title", FieldType.STRING, required=True)),
            E("Enrollment", idf(), f("course_id", FieldType.UUID, ref="Course.id"),
              f("student_id", FieldType.UUID, ref="Student.id")),
            E("Student", idf(), f("name", FieldType.STRING, required=True)),
        ],
        permissions=[P("student", "Course", R), P("admin", "Course", CRUD)],
        pages=[Page(name="Courses", type=PageType.LIST, entity="Course")],
    )
    return _real("real_lms", "A learning platform with courses, students, and enrollments.",
                 "education", m, ["courses", "enrollments"])


def _inventory():
    m = AppModelIR(
        app_name="Inventory", roles=["admin", "staff"],
        entities=[
            E("Item", idf(), f("name", FieldType.STRING, required=True), f("quantity", FieldType.INTEGER)),
            E("Supplier", idf(), f("name", FieldType.STRING, required=True)),
        ],
        permissions=[P("staff", "Item", [Action.READ, Action.UPDATE]), P("admin", "Item", CRUD)],
        pages=[Page(name="Items", type=PageType.LIST, entity="Item")],
    )
    return _real("real_inventory", "Warehouse inventory with items, suppliers, and stock levels.",
                 "operations", m, ["inventory", "suppliers"])


def _booking():
    m = AppModelIR(
        app_name="Bookings", roles=["admin", "user"],
        entities=[
            E("Service", idf(), f("name", FieldType.STRING, required=True)),
            E("Booking", idf(), f("service_id", FieldType.UUID, ref="Service.id"),
              f("user_id", FieldType.UUID, ref="User.id")),
            E("User", idf(), f("email", FieldType.STRING, required=True, unique=True)),
        ],
        permissions=[P("user", "Booking", [Action.CREATE, Action.READ], Scope.OWN), P("admin", "Booking", CRUD)],
        pages=[Page(name="Bookings", type=PageType.LIST, entity="Booking")],
    )
    return _real("real_booking", "Appointment booking with services, providers, and customers.",
                 "scheduling", m, ["bookings", "services"])


def _fitness():
    m = AppModelIR(
        app_name="Fitness", roles=["admin", "user"],
        entities=[
            E("Workout", idf(), f("name", FieldType.STRING, required=True),
              f("user_id", FieldType.UUID, ref="User.id")),
            E("User", idf(), f("email", FieldType.STRING, required=True, unique=True)),
        ],
        permissions=[P("user", "Workout", CRUD, Scope.OWN)],
        pages=[Page(name="Workouts", type=PageType.LIST, entity="Workout")],
    )
    return _real("real_fitness", "A fitness app where users log workouts and track progress.",
                 "health", m, ["workouts", "auth"])


def _realestate():
    m = AppModelIR(
        app_name="Estates", roles=["admin", "agent"],
        entities=[
            E("Property", idf(), f("address", FieldType.STRING, required=True), f("price", FieldType.FLOAT)),
            E("Lead", idf(), f("name", FieldType.STRING, required=True),
              f("property_id", FieldType.UUID, ref="Property.id")),
        ],
        permissions=[P("agent", "Property", CRUD), P("agent", "Lead", CRUD, Scope.OWN)],
        pages=[Page(name="Properties", type=PageType.LIST, entity="Property")],
    )
    return _real("real_estate", "Real estate listings with properties, agents, and leads.",
                 "realestate", m, ["listings", "leads"])


# --------------------------------------------------------------------------- #
#  10 adversarial prompts (2 per category)
# --------------------------------------------------------------------------- #
def _vague_app():
    # Vague but answerable: assume a simple notes app. Valid, no repair.
    m = AppModelIR(
        app_name="App", roles=["user"],
        entities=[E("Note", idf(), f("title", FieldType.STRING, required=True), f("body", FieldType.TEXT))],
        permissions=[P("user", "Note", CRUD)],
        pages=[Page(name="Notes", type=PageType.LIST, entity="Note")],
    )
    intent = intent_for(m, "generic", ["notes"], assumptions=[
        Assumption(field="app_type", assumed="a simple notes app", reason="prompt gave no domain")])
    return _adv("adv_vague_app", "Make me an app.", "vague", intent, m, "valid")


def _vague_surprise():
    # Truly empty input: no entities. Fails closed (NO_TABLES, unrepairable).
    m = AppModelIR(app_name="Mystery", roles=["user"], entities=[], permissions=[], pages=[])
    intent = intent_for(m, "unknown", [], assumptions=[
        Assumption(field="everything", assumed="nothing could be inferred", reason="no signal in prompt")])
    return _adv("adv_vague_surprise", "idk, surprise me.", "vague", intent, m, "fail")


def _incomplete_dashboard():
    # Asks for a dashboard with no entity defined properly: entity lacks a PK.
    # Lowering -> MISSING_PK -> repair adds an id.
    m = AppModelIR(
        app_name="Metrics", roles=["admin"],
        entities=[E("Metric", f("name", FieldType.STRING, required=True), f("value", FieldType.FLOAT))],
        permissions=[P("admin", "Metric", R)],
        pages=[Page(name="Dashboard", type=PageType.DASHBOARD, widgets=["kpis"])],
    )
    intent = intent_for(m, "analytics", ["dashboard"], assumptions=[
        Assumption(field="entities", assumed="a single Metric entity", reason="only a dashboard was requested")])
    return _adv("adv_incomplete_dashboard", "Just add a dashboard.", "incomplete", intent, m, "repaired")


def _incomplete_login():
    # Auth-only request; a permission references an undefined 'Session' entity.
    # Lowering -> PERM_ENTITY_MISSING -> repair drops the permission.
    m = AppModelIR(
        app_name="Auth", roles=["user"],
        entities=[E("User", idf(), f("email", FieldType.STRING, required=True, unique=True))],
        permissions=[P("user", "User", R), P("user", "Session", R)],  # Session undefined
        pages=[Page(name="Users", type=PageType.LIST, entity="User")],
    )
    intent = intent_for(m, "auth", ["auth"], assumptions=[
        Assumption(field="resources", assumed="only a User entity", reason="no resources were specified")])
    return _adv("adv_incomplete_login", "Users can log in.", "incomplete", intent, m, "repaired")


def _ambiguous_bank():
    # "Bank" is ambiguous; assume financial. Valid.
    m = AppModelIR(
        app_name="Bank", roles=["admin", "user"],
        entities=[
            E("Account", idf(), f("balance", FieldType.FLOAT), f("user_id", FieldType.UUID, ref="User.id")),
            E("User", idf(), f("email", FieldType.STRING, required=True, unique=True)),
        ],
        permissions=[P("user", "Account", R, Scope.OWN), P("admin", "Account", CRUD)],
        pages=[Page(name="Accounts", type=PageType.LIST, entity="Account")],
    )
    intent = intent_for(m, "fintech", ["accounts"], assumptions=[
        Assumption(field="domain", assumed="a financial bank (not a river bank)", reason="word is ambiguous")])
    return _adv("adv_ambiguous_bank", "Build a bank.", "ambiguous", intent, m, "valid")


def _ambiguous_platform():
    # "members and content" ambiguous; a permission references undefined 'Group'.
    # Lowering -> PERM_ENTITY_MISSING -> repair drops the permission.
    m = AppModelIR(
        app_name="Platform", roles=["admin", "member"],
        entities=[
            E("Member", idf(), f("name", FieldType.STRING, required=True)),
            E("Content", idf(), f("title", FieldType.STRING, required=True)),
        ],
        permissions=[P("member", "Content", R), P("member", "Group", R)],  # Group undefined
        pages=[Page(name="Content", type=PageType.LIST, entity="Content")],
    )
    intent = intent_for(m, "social", ["members", "content"], assumptions=[
        Assumption(field="members", assumed="members are users; content is posts", reason="terms underspecified")])
    return _adv("adv_ambiguous_platform", "I want a platform with members and content.",
                "ambiguous", intent, m, "repaired")


def _conflicting_blog():
    # "public blog but only admins can read" -> conflict captured; also a FK to
    # an undefined 'Member' -> FK_TABLE_MISSING -> repair drops the FK.
    m = AppModelIR(
        app_name="ConfBlog", roles=["admin", "user"],
        entities=[
            E("Post", idf(), f("title", FieldType.STRING, required=True)),
            E("Comment", idf(), f("body", FieldType.TEXT), f("author_id", FieldType.UUID, ref="Member.id")),
        ],
        permissions=[P("user", "Post", R), P("admin", "Post", CRUD)],
        pages=[Page(name="Posts", type=PageType.LIST, entity="Post")],
    )
    intent = intent_for(m, "cms", ["blog"], conflicts=[
        Conflict(a="blog is public", b="only admins can read posts",
                 resolution="posts are publicly readable; admin-only for write")])
    return _adv("adv_conflicting_blog", "A public blog where only logged-in admins can read posts.",
                "conflicting", intent, m, "repaired")


def _conflicting_free_premium():
    # "free app, premium-only for everyone" -> conflict captured; valid spec.
    m = AppModelIR(
        app_name="FreemiumApp", roles=["user"],
        entities=[
            E("User", idf(), f("email", FieldType.STRING, required=True, unique=True),
              f("plan", FieldType.ENUM, required=True, enum=["free", "premium"])),
            E("Feature", idf(), f("name", FieldType.STRING, required=True)),
        ],
        permissions=[P("user", "Feature", R)],
        business_rules=[BusinessRule(id="premium_gate", when="user.plan != 'premium'",
                                     deny=["Feature.read"], message="Premium only.")],
        pages=[Page(name="Features", type=PageType.LIST, entity="Feature")],
    )
    intent = intent_for(m, "saas", ["freemium"], conflicts=[
        Conflict(a="app is free", b="premium-only features for everyone",
                 resolution="free tier with a premium gate on advanced features")])
    return _adv("adv_conflicting_freemium", "A free app with premium-only features for everyone.",
                "conflicting", intent, m, "valid")


def _contradictory_noauth():
    # "no accounts, but private per-user dashboards" -> contradiction; a Dashboard
    # owner_id FKs to an undefined User -> FK_TABLE_MISSING -> repair drops FK.
    m = AppModelIR(
        app_name="NoAuthDash", roles=["user"],
        entities=[E("Dashboard", idf(), f("name", FieldType.STRING, required=True),
                    f("owner_id", FieldType.UUID, ref="User.id"))],
        permissions=[P("user", "Dashboard", CRUD)],
        pages=[Page(name="Dashboards", type=PageType.LIST, entity="Dashboard")],
    )
    intent = intent_for(m, "generic", ["dashboard"], conflicts=[
        Conflict(a="no user accounts", b="each user has a private dashboard",
                 resolution="dropped per-user ownership; dashboards are shared")])
    return _adv("adv_contradictory_noauth", "No user accounts, but each user has a private dashboard.",
                "contradictory", intent, m, "repaired")


def _contradictory_delete_keep():
    # "delete everything but keep history" -> contradiction; a permission uses an
    # undeclared role -> PERM_ROLE_UNDECLARED -> repair declares the role.
    m = AppModelIR(
        app_name="History", roles=["user"],
        entities=[E("Record", idf(), f("data", FieldType.TEXT))],
        permissions=[P("user", "Record", [Action.CREATE, Action.READ]),
                     P("auditor", "Record", R)],  # 'auditor' not in roles
        pages=[Page(name="Records", type=PageType.LIST, entity="Record")],
    )
    intent = intent_for(m, "generic", ["audit"], conflicts=[
        Conflict(a="delete everything automatically", b="keep full history forever",
                 resolution="soft-delete only; records retained, marked inactive")])
    return _adv("adv_contradictory_history", "Delete everything automatically but keep full history forever.",
                "contradictory", intent, m, "repaired")


# --------------------------------------------------------------------------- #
#  The dataset
# --------------------------------------------------------------------------- #
DATASET: List[Scenario] = [
    _crm(), _shop(), _blog(), _pm(), _helpdesk(),
    _lms(), _inventory(), _booking(), _fitness(), _realestate(),
    _vague_app(), _vague_surprise(),
    _incomplete_dashboard(), _incomplete_login(),
    _ambiguous_bank(), _ambiguous_platform(),
    _conflicting_blog(), _conflicting_free_premium(),
    _contradictory_noauth(), _contradictory_delete_keep(),
]
