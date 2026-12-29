Create a file named `developmentInfo.md` in the root directory of the project if it does not already exist.

This document is the **single source of truth** for the entire project and must provide a complete, continuously maintained overview of the codebase. Before making any changes, always read this document to gain a detailed understanding of the project architecture, implementation, and previous development decisions.

The document should include, but is not limited to, the following sections:

# Project Overview

- The overall purpose of the project.
- The primary goals and features.
- The high-level architecture.
- The technologies, frameworks, and major libraries used.

# Project Structure

- A complete breakdown of the project's directory structure.
- The responsibility of every important package, module, and file.
- Relationships between different modules.

# System Architecture

- How the different parts of the system interact.
- Data flow throughout the application.
- Execution flow for major processes.
- Any architectural patterns being followed (MVC, Clean Architecture, Hexagonal, layered architecture, etc.).

# Modules and Components

For every significant module or package, document:

- Its purpose.
- Public APIs.
- Important classes.
- Important functions.
- Dependencies.
- How it communicates with other modules.
- Any extension points or customization mechanisms.

# Code Organization

Document:

- Important base classes.
- Shared utilities.
- Helper functions.
- Configuration files.
- Constants.
- Environment variables.
- Dependency injection (if applicable).
- Plugin systems (if applicable).

# State and Data Management

Explain:

- How application state is managed.
- Data models.
- Database structure.
- ORM models.
- Data validation.
- Serialization/deserialization.
- Caching mechanisms.
- Background jobs.
- Queues.
- Session handling.

# API Layer

If applicable, document:

- API architecture.
- Routes/endpoints.
- Request lifecycle.
- Middleware.
- Authentication.
- Authorization.
- Error handling.
- Rate limiting.
- Versioning.

# Business Logic

Explain:

- Core business rules.
- Important workflows.
- Validation rules.
- Processing pipelines.
- Decision-making logic.
- Domain-specific behaviors.

# External Integrations

Document:

- Third-party services.
- External APIs.
- SDKs.
- Message brokers.
- Cloud services.
- Storage systems.
- Their purpose and interaction with the project.

# Development Conventions

Include:

- Naming conventions.
- Folder conventions.
- Coding standards.
- Architectural principles.
- Design patterns.
- Reusable abstractions.
- Best practices followed throughout the project.

# Dependencies

Maintain a list of:

- Major libraries.
- Frameworks.
- Internal packages.
- Why each dependency exists.
- Where each dependency is used.

# Configuration

Explain:

- Configuration files.
- Environment variables.
- Startup process.
- Build process.
- Deployment considerations.
- Runtime configuration.

# Known Limitations and Technical Debt

Document:

- Existing limitations.
- Areas that need improvement.
- Temporary workarounds.
- Planned refactors.
- Performance considerations.

# Development History

Maintain a chronological log of meaningful development changes, including:

- New features.
- Refactors.
- Bug fixes.
- Architectural changes.
- Database changes.
- Dependency updates.
- Major implementation decisions.
- Deprecated functionality.

For every significant change, include:

- Date (if available).
- What changed.
- Why it changed.
- Which modules/files were affected.
- Any migration or compatibility considerations.

# Current Project Status

Maintain a summary of:

- Completed features.
- Features currently in development.
- Pending work.
- Known issues.
- Future improvements.

---

## Maintenance Rules

This document must always remain synchronized with the implementation.

Whenever any code is:

- added,
- removed,
- modified,
- refactored,
- renamed,
- reorganized,
- optimized,
- or deprecated,

update `developmentInfo.md` accordingly.

Before implementing any new feature or modification:

1. Read `developmentInfo.md` completely to understand the existing architecture and implementation.
2. Use it as the primary reference for understanding the project.
3. Ensure all new work aligns with the documented architecture and conventions.

After completing any implementation:

- Update every affected section.
- Add newly introduced modules, classes, functions, APIs, workflows, or architectural decisions.
- Remove obsolete documentation.
- Update folder structures if changed.
- Record the change in the Development History section.
- Ensure the document accurately reflects the latest state of the codebase.

If `developmentInfo.md` already exists:

- Never delete or overwrite it.
- Read it first.
- Preserve all information that is still accurate.
- Improve incomplete sections.
- Correct outdated information.
- Remove obsolete content.
- Expand documentation where necessary.

Treat `developmentInfo.md` as a living document and the definitive reference for understanding, maintaining, debugging, and extending the project. It should always provide enough detail that a new developer—or an AI assistant—can understand the project's architecture, design decisions, workflows, and implementation without needing to inspect the entire codebase first.
