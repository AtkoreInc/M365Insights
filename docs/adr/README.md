# Architecture Decision Records

| ADR | Title | Status |
|---|---|---|
| [0001](ADR-0001-M365-Insights-Portal-Platform-Strategy.md) | M365 Insights Portal Platform Strategy | Proposed |
| [0002](ADR-0002-Technology-Stack.md) | Technology Stack | Proposed |
| [0003](ADR-0003-Graph-Data-Collection.md) | Graph Data Collection | Proposed |
| [0004](ADR-0004-Authentication-Strategy.md) | Authentication Strategy | Proposed — portal sign-in partially superseded by 0007 |
| [0005](ADR-0005-Data-Storage-Strategy.md) | Data Storage Strategy | Proposed |
| [0006](ADR-0006-Reporting-Scheduling-Framework.md) | Reporting & Scheduling Framework | Proposed |
| [0007](ADR-0007-Portal-Access-Model.md) | Portal Access Model — Open Access on the Internal Network | Accepted |

ADR-0005 is the storage decision ADR-0001 deferred. ADR-0002 through ADR-0006
elaborate decisions ADR-0001 established in principle.

ADR-0007 supersedes the portal sign-in half of ADR-0004 (Identity 1) because
Entra ID cannot register a redirect URI for a plain-http deployment. The data
collection half (Identity 2) and the role model remain in force.
