# Infrahub Check Creator - Rule Sections

1. **Architecture (architecture-)** -- CRITICAL. Three-
   component structure (query + Python + config), global
   vs targeted checks, when each runs. Foundational
   understanding required before writing checks.

2. **Python Class (python-)** -- CRITICAL. InfrahubCheck
   base class, validate() method signature, log_error()
   causes failure, log_info() is safe, no log_warning().
   Getting logging wrong causes silent pass or
   unexpected fail.

3. **API Reference (api-)** -- HIGH. Class attributes
   (query, timeout), instance properties (client,
   branch_name, params), execution lifecycle
   (collect_data, validate, count errors), and how a
   rejection surfaces: HTTP 200 with a populated
   `errors` array, so branching on the status code
   fails open.

4. **Registration (registration-)** -- HIGH.
   .infrahub.yml check_definitions config, query name
   matching, targets for targeted checks, parameters
   mapping.

5. **Patterns (patterns-)** -- MEDIUM, except the
   shared-module pattern which is HIGH. Error collection
   before logging, shared utility functions (common.py),
   scoped validation for performance on large datasets,
   relationship-traversal validation (comparing a node
   against a related node's fetched state), and sharing
   one module across checks, generators and transforms
   (a package at the repository root, imported relative
   to the commit with an absolute fallback for local
   runs, or installed in a custom worker image).

6. **Testing (testing-)** -- HIGH. Resources Testing Framework (YAML-driven pytest tests: smoke, unit, integration), infrahubctl check commands, and which repository commit a proposed change's checks run. Always create tests alongside new checks.
