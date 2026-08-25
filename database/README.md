# Database

The schema (see `shared/database/models.py`, spec section 19) is created from
SQLAlchemy metadata via `init_db()` (`Base.metadata.create_all`) on application
startup — identical on SQLite and PostgreSQL. This keeps the demo dependency-free
(no migration step to run). `migrations/` is reserved for Alembic if the project
graduates to versioned migrations; `seed/` documents seeding.

**Seeding:** synthetic data is generated at runtime by the event generator and a
startup bootstrap burst (`app/runtime.py::_bootstrap_data`) — the production
database is never manually seeded.
